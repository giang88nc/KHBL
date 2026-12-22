"""Outbox UPDATE bền: metadata được lưu trước; kết quả PMV được đọc lại khi mất phản hồi."""
import base64
import datetime as dt
import hashlib
from decimal import Decimal
from xml.etree import ElementTree as ET
from django.db import transaction
from django.utils import timezone
from .deposit_models import DepositUpdateSync, DepositOrderState, DepositEvent
from . import deposit_orders as O


def pending(target,pk):
    return DepositUpdateSync.objects.filter(target=target,trn_id=pk).exclude(status__in=['done','unsent']).order_by('-id').first()


@transaction.atomic
def release_unsent(intent, submission_token_hash):
    """Release only failures *before* save() persisted the XML and crossed into PMV."""
    from .models import DepositSubmission
    op=DepositUpdateSync.objects.select_for_update().get(pk=intent.pk)
    if op.kind!='full' or op.status!='executing' or 'expected_xml' in op.payload:
        return False
    # Keep the audit record while freeing both unique keys for a corrected submission.
    op.status='unsent'
    op.active_key=None
    op.token=hashlib.sha256(f'{op.token}:unsent:{op.pk}'.encode()).hexdigest()
    op.message='Chưa gửi UPDATE sang PMV. Kiểm tra thông tin và lưu lại.'
    op.photos={}
    op.save(update_fields=['status','active_key','token','message','photos','updated_at'])
    DepositSubmission.objects.filter(token=submission_token_hash).update(completed=False)
    return True


def make_payload(h,promise,employee,name,notes,progress,post,**extra):
    from .deposit_photos import removed
    return {'expected':{'Description':h.get('Description') or '', 'EmpID':h.get('EmpID') or ''},
            'desired':{'Description':O.pack_description(promise,notes,h.get('estimate')), 'EmpID':employee},
            'promise':promise.isoformat() if promise else None,'employee_name':name,'notes':notes,'progress':progress,
            'remove':removed(post),**extra}


def create(c,pk,token,payload,photos,kind='metadata'):
    return DepositUpdateSync.objects.create(target=c.target,trn_id=pk,token=hashlib.sha256((token+':update-sync').encode()).hexdigest(),
        active_key=c.target+':'+pk,payload=payload,photos={k:base64.b64encode(v).decode() for k,v in photos.items()},kind=kind,
        status='executing' if kind=='full' else 'pending')


def canonical_xml(text):
    numeric={'SL','TotalWeight','GoldWeight','DiamondWeight','TaskPrice'}
    result=[]
    for row in ET.fromstring(text):
        result.append(tuple((node.tag,format(Decimal(node.text or '0').normalize(),'f') if node.tag in numeric else node.text or '') for node in row if node.tag!='TrnID'))
    return sorted(result)


def execute(pk):
    from apps.pmv.client import PmvClient
    from apps.pmv import gateway
    from . import deposits as D, deposit_editing as X, deposit_operations as OP, deposit_photos as P
    try:
        with transaction.atomic():
            op=DepositUpdateSync.objects.select_for_update().get(pk=pk)
            if op.status in ('done','unsent'): return op
            c=PmvClient(op.target,tag='deposit-update-sync')
            data=op.payload
            state=DepositOrderState.objects.select_for_update().filter(target=op.target,trn_id=op.trn_id).first()
            from .deposit_application import assert_unlinked
            h=D.header(c,op.trn_id)
            if not h:
                raise ValueError('Phiếu không còn tồn tại. Kiểm tra trước khi đồng bộ.')
            # The metadata path persists its own requested progress before sync.
            # A later close, or a link from PMV, must never be overwritten on retry.
            local=state
            if (op.kind=='metadata' and data.get('progress')=='delivered' and state and
                    state.fulfilment=='delivered' and state.payment_plan.get('metadata_sync_status')=='pending'):
                from types import SimpleNamespace
                local=SimpleNamespace(payment_plan=state.payment_plan)
            assert_unlinked(c,op.trn_id,header=h,state=local)
            tien_do=None
            if op.kind=='metadata':
                from .deposit_models import DepositMoneyOperation
                if not state: raise ValueError('Thiếu metadata đã lưu; cần kiểm tra phục hồi.')
                if DepositMoneyOperation.objects.filter(target=op.target,trn_id=op.trn_id,active_key__isnull=False).exists():
                    raise RuntimeError('Đang xử lý tiền; thông tin sẽ đồng bộ sau khi hoàn tất.')
                gateway.pmv_deposit_metadata(op.trn_id,data['expected'],data['desired'],target=op.target)
                state.extra_notes=[]
            else:
                wanted=data['desired']
                if not h or any(str(h.get(k) or '')!=str(wanted.get(k) or '') for k in ('EmpID','CustID')) or Decimal(h.get('TienCoc') or 0)!=Decimal(wanted['TienCoc']):
                    raise ValueError('Chưa xác minh UPDATE PMV; không tự gửi lại. Mở phiếu để kiểm tra.')
                if O.note_entries(h.get('Description'))!=data['notes'] or str(O.parse_description(h.get('Description'))['promise_date'])!=str(data['promise']) or O.parse_description(h.get('Description')).get('estimate')!=O.parse_description(wanted['Description']).get('estimate'):
                    raise ValueError('Thông tin PMV chưa khớp yêu cầu UPDATE; không ghi lại tự động.')
                if data.get('full_tender') and any(Decimal(h.get(column) or 0)!=Decimal(data['full_tender'][field]) for field,column in [('cash','CashPay'),('bank','CardPay')]):raise ValueError('Tiền UPDATE chưa khớp; không gửi lại.')
                items=D.lines(c,op.trn_id)
                if not data.get('expected_xml') or canonical_xml(D.xml_lines(items,op.trn_id))!=canonical_xml(data['expected_xml']):
                    raise ValueError('Chi tiết PMV chưa khớp yêu cầu UPDATE; cần kiểm tra kết quả.')
                state=state or OP.base_state(c,h,[O.item_info(i) for i in items])
                if state.version!=data['local_version']: raise ValueError('Metadata đã đổi ngoài lượt phục hồi; cần kiểm tra.')
                if 'requirements_flags' in data:state.payment_plan={**state.payment_plan,**data['requirements_flags']}
                if data.get('order_kind') in O.ORDER_KINDS:state.payment_plan={**state.payment_plan,'order_kind':data['order_kind']}
                # 23/12/2026: work phải mang tình trạng THẬT — thiếu 'fulfilment' thì current_progress luôn ra 'new':
                # 'Phiếu mới' trên phiếu đang hủy bị bỏ qua, giữ nguyên tiến độ lại bị ghi đè (partial về 0, đòi lý do hủy lần 2).
                work={'fulfilment':state.fulfilment or 'new','application_applied':data['progress']=='applied'}
                truoc=X.current_progress(state,{'fulfilment':state.fulfilment or 'new'})
                X.set_progress(state,data['progress'],[O.item_info(i) for i in items],type('Actor',(),{'username':data['username']})(),work,data.get('new_notes',[]))
                tien_do={'before':{'progress':truoc},'after':{'progress':X.current_progress(state,{'fulfilment':state.fulfilment or 'new'})}}
                state.cust_id=h['CustID'];state.emp_id=wanted['EmpID']
                state.status=h['Status'];state.promise=dt.date.fromisoformat(data['promise']) if data['promise'] else None
                state.employee_id=wanted['EmpID'];state.employee_name=data['employee_name'];state.extra_notes=[]
                if data.get('pricing') is not None:
                    state.pricing=data['pricing'];state.quote_amount=Decimal(data['quote_amount']);state.quote_status='estimate'
                    state.payment_plan={**state.payment_plan,'cash':data['cash'],'bank':data['bank']}
                if data.get('full_tender'):
                    tender=data['full_tender']
                    declared=Decimal(data.get('declared_bank',data['bank']))
                    if data.get('auto_deposit_since'):
                        state.payment_plan['auto_deposit_since']=data['auto_deposit_since']
                    if h.get('BillCode'):state.bill_code=h['BillCode']
                    review=state.payment_plan.get('bank_status')=='review'
                    state.payment_plan={**state.payment_plan,'cash':tender['cash'],'bank':tender['bank'],
                        'declared_cash':str(Decimal(wanted['TienCoc'])-declared),'declared_bank':str(declared),
                        'auto_deposit_code':bool(data.get('auto_deposit_code') or state.payment_plan.get('auto_deposit_code')),
                        'money_flow_in_v2':bool(tender['direct']),'reconcile_enabled':False,
                        'bank_status':'review' if review else ('waiting' if declared else 'none'),
                        'bank_message':state.payment_plan.get('bank_message','') if review else ''}
                changes={'remove_photo_'+k:'1' for k in data['remove']}
                P.save(state,{k:base64.b64decode(v) for k,v in op.photos.items()},changes,
                       sync_samples=bool(data.get('sync_sample_photos')),sync_finished=bool(data.get('sync_finished')))
                X.finish_progress(state,type('Actor',(),{'username':data['username']})())
            if 'requirements_html' in data:
                from .deposit_requirements import clean
                state.requirements_html=clean(data['requirements_html'])
            state.payment_plan={k:v for k,v in state.payment_plan.items() if k!='metadata_sync_notes'}
            state.payment_plan={**state.payment_plan,'metadata_sync_status':'done'}
            state.version+=1;state.save()
            if op.kind=='full' and op.payload.get('full_tender',{}).get('direct') and op.target=='kk':confirm_full_cash(op)
            op.status='done';op.active_key=None;op.message='Đã đọc lại và đồng bộ thông tin.';op.photos={};op.save()
            DepositEvent.objects.create(target=op.target,trn_id=op.trn_id,action='update_synced',username=data['username'],token='update-sync-'+str(op.pk),data={'sync':op.pk,'kind':op.kind,'returned_samples':data.get('returned_samples',[]),**(tien_do or {})})
        D.W.invalidate(op.target)
    except Exception as exc:
        # Nếu PMV đã commit nhưng MySQL lỗi, intent trước đó vẫn tồn tại. Retry chỉ đọc lại/đồng bộ thông tin.
        status='review' if isinstance(exc,ValueError) else 'pending'
        DepositUpdateSync.objects.filter(pk=pk).exclude(status__in=['done','unsent']).update(status=status,message=str(exc)[:1000],updated_at=timezone.now())
    return DepositUpdateSync.objects.get(pk=pk)


def process(target):
    cutoff=timezone.now()-dt.timedelta(seconds=60)
    ids=DepositUpdateSync.objects.filter(target=target,status__in=['pending','executing'],updated_at__lt=cutoff).order_by('id').values_list('pk',flat=True)[:20]
    for pk in list(ids): execute(pk)


from django.views.decorators.http import require_POST

@require_POST
def retry(request,pk):
    from . import deposits as D
    from .deposit_messages import saved
    from apps.pmv.client import PmvClient
    D.authorize(request,'can_edit')
    op=pending(PmvClient().target,pk)
    if not op: return saved('Phiếu đã đồng bộ. Tải lại để xem thông tin mới nhất.')
    result=execute(op.pk)
    if result.status!='done':
        return saved('Chưa đồng bộ: '+result.message,'warning')
    state=DepositOrderState.objects.filter(target=op.target,trn_id=pk).only('pricing','fulfilment').first()
    return saved('Đã đồng bộ thông tin và ảnh.',sample_pk=pk,pricing=state.pricing if state else None,
                 stage=state.fulfilment if state else '')


def confirm_full_cash(op):
    """Rebase receipt evidence to the staff-confirmed new total, retain real bank receipts."""
    from django.db.models import Sum
    from .models import MoneyFlow,MoneyFlowBankReceipt,MoneyFlowSourceWrite
    from .money_flow import project_now
    project_now(op.trn_id,target=op.target)
    with transaction.atomic():
        flow=MoneyFlow.objects.select_for_update().filter(source_system='KHBL',source_type='gold_bill_deposit',source_id=op.trn_id,direction='IN',is_void=False).first()
        if not flow:return
        data=op.payload;tender=data['full_tender'];total=Decimal(data['desired']['TienCoc']);bank=Decimal(tender['bank']);cash=Decimal(tender['cash'])
        state=DepositOrderState.objects.select_for_update().only('payment_plan').get(target=op.target,trn_id=op.trn_id)
        if state.payment_plan.get('bank_status')=='review':
            return
        from .money_in import import_verified_deposit_receipts
        import_verified_deposit_receipts(flow,bank)
        received=MoneyFlowBankReceipt.objects.filter(flow=flow,status='applied',direction='IN').aggregate(n=Sum('amount'))['n'] or Decimal(0)
        declared=Decimal(data.get('declared_bank',data['bank']))
        if received!=bank:
            status='review'
            message='CK đã khai chưa khớp bằng chứng ngân hàng. Kiểm tra trước khi áp dụng.'
        elif declared>received:
            status='partial' if received else 'waiting'
            message='Đang chờ xác minh phần chuyển khoản bổ sung.'
        else:
            status='matched' if received else 'none'
            message='Đã xác minh chuyển khoản.' if received else ''
        state.payment_plan={**state.payment_plan,'verified_bank':str(received),'bank_status':status,'bank_message':message}
        state.save(update_fields=['payment_plan','updated_at'])
        if received!=bank or declared>received:return
        if (flow.expected_amount,flow.cash_amount,flow.bank_amount)!=(total,cash,bank):raise ValueError('Projection tiền UPDATE chưa khớp; cần kiểm tra đồng bộ.')
        MoneyFlowSourceWrite.objects.get_or_create(flow=flow,status='applied',total=total,cash=cash,bank=bank,defaults={'expected':{'full_update':op.pk,'staff':data['username']}})
