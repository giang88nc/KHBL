"""Quyền sửa phiếu và tiến độ; không dùng Passcode để vượt khóa chứng từ PMV."""
import hashlib
from decimal import Decimal

from django import forms
from django.core import signing
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import deposits as D, deposit_orders as O, deposit_operations as OP, deposit_photos as P
from .deposit_models import DepositOrderState, DepositEvent, DepositStockHold, DepositMoneyOperation

PROGRESS = [('new','Phiếu mới'),('ordering','Đang đặt hàng'),('crafting','Thợ đang làm'),
            ('ready','Sẵn sàng'),
            ('cancel_refund','Đã hủy - hoàn cọc'),('cancel_keep','Đã hủy - không hoàn cọc'),('delivered','Hoàn thành')]


def entries(h, state):
    if state and state.payment_plan.get('metadata_sync_status')!='done' and 'metadata_sync_notes' in state.payment_plan:
        return state.payment_plan['metadata_sync_notes']
    return O.note_entries(h.get('Description')) + (state.extra_notes if state else [])


def current_progress(state, work):
    if work.get('application_applied'): return 'applied'
    value=work.get('fulfilment','new')
    if value=='cancelled' and state and state.cancellation_policy:
        return 'cancel_'+state.cancellation_policy
    return 'new' if value=='waiting' else value


def configure(form, state, work):
    current=current_progress(state,work)
    choices=list(PROGRESS)
    if current=='applied': choices=[('applied','Hoàn thành')]
    if current not in dict(choices): choices.insert(0,(current,D.W.FULFILMENT.get(current,'Giữ tiến độ hiện tại')))
    form.fields['Progress']=forms.ChoiceField(label='Tiến độ',choices=choices,initial=current)
    form.initial['Progress']=current
    if form.is_bound and 'Progress' not in form.data:
        form.data=form.data.copy(); form.data['Progress']=current


def check_notes(old, submitted):
    result=O.validate_notes(submitted)
    if result[:len(old)]!=old:
        raise ValueError('Không được xóa hoặc sửa ghi chú đã lưu. Hãy thêm ghi chú mới để đính chính.')
    # Ngày của ghi chú mới do máy chủ quyết định.
    return old + [{'date':timezone.localdate().isoformat(),'text':x['text']} for x in result[len(old):]]


def check_stamp(request,c,h,state):
    stamp=signing.loads(request.POST.get('token',''),salt='datcoc',max_age=7200)
    stamp.pop('nonce',None)
    local=stamp.pop('local',None)
    source=stamp.pop('source',None)
    if stamp!=D.version(c,h) or local!=(state.version if state else 0) or source!=source_stamp(h):
        raise ValueError('Phiếu vừa thay đổi. Đóng và mở lại popup trước khi lưu.')


def source_stamp(h):
    return {'status':str(h.get('Status') or ''),'money':[str(h.get(k) or 0) for k in ('TienCoc','CashPay','CardPay')]} if h else {}


def grant_stamp(request,c,pk):
    return {'target':c.target,'id':pk,'user':str(request.user.pk),
            'session':hashlib.sha256(str(request.session.session_key or '').encode()).hexdigest(),
            'form':hashlib.sha256(request.POST.get('token','').encode()).hexdigest()}


def unlocked(request,c,pk):
    token=request.POST.get('edit_grant','')
    if not token: return False
    try:
        if signing.loads(token,salt='dc-edit-grant',max_age=600)==grant_stamp(request,c,pk): return True
    except signing.BadSignature: pass
    raise ValueError('Xác nhận Passcode đã hết hạn hoặc không thuộc phiếu này. Xác nhận lại.')


@require_POST
def unlock(request,pk):
    D.authorize(request,'can_view')
    from apps.pmv.client import PmvClient
    from .views import _passcode_dung, _passcode_khoa
    c=PmvClient(tag='datcoc-unlock:'+request.user.username)
    try:
        h=D.header(c,pk)
        if not h: raise ValueError('Không tìm thấy phiếu.')
        state=DepositOrderState.objects.filter(target=c.target,trn_id=pk).first()
        from .deposit_application import lock_reason
        from .deposit_money import financial
        reason=lock_reason(financial(c,pk,header=h),state)
        if reason: raise ValueError(reason)
        check_stamp(request,c,h,state)
        if h['Status'] not in ('W','R','P'):raise ValueError('Phiếu đã hủy; không mở sửa full.')
        from .views import _passcode_cua
        if not _passcode_cua(request.user):raise ValueError('Tài khoản chưa đặt PASSCODE riêng. Đặt mã tại nút chìa khóa trước khi mở sửa.')
        if not _passcode_dung(request,request.POST.get('passcode')):
            wait=_passcode_khoa(request)
            raise ValueError(f'Tạm khóa Passcode. Thử lại sau {wait} giây.' if wait else 'Passcode không đúng.')
        return JsonResponse({'grant':signing.dumps(grant_stamp(request,c,pk),salt='dc-edit-grant')})
    except (ValueError,signing.BadSignature) as exc:
        return JsonResponse({'error':str(exc)},status=400)


def set_progress(state,value,items,user,work,new_notes=None):
    before=current_progress(state,work)
    if value=='applied' and not work.get('application_applied'):
        raise ValueError('Hoàn thành - áp dụng được cập nhật tự động khi hóa đơn chốt thành công.')
    if work.get('application_applied') and value!='applied':
        raise ValueError('Phiếu đang áp dụng hóa đơn; gỡ áp dụng trên hóa đơn trước khi đổi tình trạng.')
    state.payment_plan={**(state.payment_plan or {}),'order_kind':O.order_kind(items,value,(state.payment_plan or {}).get('order_kind') or work.get('order_kind') or state.fulfilment,requirements_enabled=(state.payment_plan or {}).get('requirements_enabled',bool(state.requirements_html)))}
    state.payment_plan['document_type']='deposit' if state.payment_plan['order_kind']=='stock' else 'order'
    # 23/12/2026: GIỮ NGUYÊN hủy (cùng chính sách) là không đổi gì — kể cả khi món đổi (UPDATE đầy đủ đọc lại dòng PMV
    # mới / dòng định dạng cũ): không đòi lý do hủy lần 2 sau khi PMV đã ghi (lượt UPDATE kẹt 'review').
    if value==before and state.fulfilment and (state.item_signature==OP.signature(items) or before.startswith('cancel_')): return
    target='cancelled' if value.startswith('cancel_') else value
    if target=='cancelled' and not any(str(n.get('text') or '').strip() for n in (new_notes or [])):
        raise ValueError('Hủy hoàn cọc hoặc không hoàn cọc phải có lý do trong ghi chú mới.')
    previous=state.items if state.item_signature==OP.signature(items) else []
    now=timezone.now()
    state.fulfilment=target
    state.cancellation_policy=value.removeprefix('cancel_') if target=='cancelled' else ''
    if target in ('ready','shipping','applied') and not state.ready_at: state.ready_at=now
    elif target not in ('ready','shipping','delivered','applied'): state.ready_at=None
    if target in ('delivered','applied') and not state.delivered_at: state.delivered_at=now
    elif target not in ('delivered','applied'): state.delivered_at=None
    if target in ('delivered','applied','cancelled'): state.next_contact=None
    if target!='cancelled':
        state.items=[{'quantity':i.get('SL') or 1,'code':i.get('ProductCode',''),
                      'ready':(i.get('SL') or 1) if target in ('ready','shipping','applied') else previous[n].get('ready',0) if target=='delivered' and n<len(previous) else 0,
                      'delivered':(i.get('SL') or 1) if target=='applied' else previous[n].get('delivered',0) if target=='delivered' and n<len(previous) else 0}
                     for n,i in enumerate(items)]
        state.item_signature=OP.signature(items)


def finish_progress(state,user):
    if state.fulfilment in ('cancelled','delivered','applied'):
        DepositStockHold.objects.filter(target=state.target,trn_id=state.trn_id,active_key__isnull=False).update(
            active_key=None,released_at=timezone.now(),released_by=user.username)
    if state.fulfilment=='cancelled':
        DepositMoneyOperation.objects.filter(target=state.target,trn_id=state.trn_id,kind='receive',status='queued').update(
            status='cancelled',active_key=None,message='Dừng yêu cầu thu vì đơn đã hủy.')


def saved_response(pk,progress,request,pricing=None):
    from .deposit_messages import saved
    message='Đã cập nhật phiếu đặt hàng.'
    if progress.startswith('cancel_'):
        message='Đã cập nhật '+dict(PROGRESS)[progress]+'.'
    return saved(message,sample_pk=pk,pricing=pricing,stage=progress)


def save_direct(request,c,h,state,form,work,old_lines,money,*,revised=None,finished_ids=()):
    """Sửa thường: giữ nguyên hàng/tiền; W lưu JSON qua proc, phiếu đã khóa lưu phần vận hành KHBL."""
    check_stamp(request,c,h,state)
    if request.POST.get('CustID',h['CustID'])!=h['CustID'] or any(k.startswith('items-') for k in request.POST) or any(k in request.POST for k in ('CashDeposit','BankDeposit','TienCoc')):
        raise ValueError('Thay đổi khách hàng, sản phẩm hoặc cọc cần xác nhận Passcode.')
    if request.POST.get('payment_action')=='receive': raise ValueError('Thu cọc qua Chứng từ cọc hoặc xác nhận Passcode trước khi sửa phiếu.')
    notes=check_notes(entries(h,state),form.raw_description)
    promise=form.cleaned_data.get('PromiseDate'); employee=form.cleaned_data['EmpID']; progress=form.cleaned_data['Progress']
    from . import deposit_editor as E,deposit_finished as Z
    prepared=P.prepare(request.FILES,finished_ids=finished_ids)
    with D.SAVE_LOCK, transaction.atomic():
        locked=DepositOrderState.objects.select_for_update().filter(target=c.target,trn_id=h['TrnID']).first()
        fresh=D.header(c,h['TrnID']); check_stamp(request,c,fresh,locked)
        from .deposit_application import assert_unlinked
        assert_unlinked(c,h['TrnID'],header=fresh,state=locked)
        s=locked or OP.base_state(c,h,[O.item_info(i) for i in old_lines])
        before={'progress':current_progress(s,work),'promise':str(s.promise),'employee':s.employee_id}
        set_progress(s,progress,[O.item_info(i) for i in old_lines],request.user,work,notes[len(entries(h,state)):])
        from . import deposit_update_sync as U
        if U.pending(c.target,h['TrnID']): raise ValueError('Lượt UPDATE trước đang đồng bộ hoặc cần kiểm tra. Chưa ghi thêm; tải lại phiếu.')
        if revised:
            pricing,total=revised
            if E.held_samples(s.pricing)!=E.held_samples(pricing):
                raise ValueError('Mẫu đang giữ không khớp dòng đặt. Kiểm tra lại phiếu.')
            s.pricing=E.index_samples({**s.pricing,**pricing})
            s.quote_amount=total
            s.quote_status='estimate'
            h={**h,'estimate':total}
        returned=Z.confirm_return(s.pricing,request.POST,progress)
        payload=U.make_payload(h,promise,employee,dict(form.fields['EmpID'].choices).get(employee,''),notes,progress,request.POST,username=request.user.username)
        if revised and O.description_length(payload['desired']['Description'])>500:
            raise ValueError('Ghi chú và tạm tính vượt 500 ký tự của PMV. Rút gọn ghi chú mới.')
        intent=U.create(c,h['TrnID'],request.POST['token'],payload,prepared)
        s.extra_notes=notes[len(O.note_entries(h.get('Description'))):]
        s.payment_plan={**s.payment_plan,'metadata_sync_status':'pending','metadata_sync_notes':notes}
        s.status=fresh['Status']; s.promise=promise; s.employee_id=employee; s.employee_name=dict(form.fields['EmpID'].choices).get(employee,'')
        s.version+=1; P.save(s,prepared,request.POST,sync_finished=bool(revised)); finish_progress(s,request.user)
        DepositEvent.objects.create(target=c.target,trn_id=h['TrnID'],action='edit_info',username=request.user.username,
            token=hashlib.sha256(request.POST['token'].encode()).hexdigest(),
            data={'before':before,'after':{'progress':progress,'promise':str(promise),'employee':employee},'notes_added':len(notes)-len(entries(h,state)),
                  'returned_samples':returned,'finished_count':len(finished_ids)})
    D.W.invalidate(c.target)
    result=U.execute(intent.pk)
    if result.status!='done':
        from .deposit_messages import saved
        return saved('Đã lưu thông tin và ảnh trên web. '+('Cần kiểm tra đồng bộ PMV: ' if result.status=='review' else 'Đang chờ đồng bộ PMV: ')+result.message,'warning')
    return saved_response(h['TrnID'],Z.save_notice(request,progress) if progress!=before['progress'] else '',request,s.pricing)
