"""Đồng bộ hoàn thành đặt/áp dụng từ chứng từ thật; không tự ghi tiền PMV."""
import uuid
from django.db import transaction
from django.utils import timezone
from .deposit_models import DepositOrderState, DepositEvent, DepositStockHold, DepositMoneyOperation

_CON_TRO = 0   # id phiếu cọc quét cuối ở process (theo tiến trình; khởi động lại thì quét lại từ đầu)


def confirmed_release(c, invoice_id):
    """Mất liên kết đơn thuần không chứng minh HĐ đã được gỡ hoặc xóa."""
    if not invoice_id:
        return False
    invoices = c.query('SELECT Status,TienCoc,IsDel FROM TRN_RT_BUYSELL WHERE TrnID=?', (invoice_id,))
    if c.query('SELECT TOP 1 TillTxnID FROM T_TILL_TXN WHERE TrnRefID=?', (invoice_id,)):
        return False
    if invoices:
        invoice = invoices[0]
        return len(invoices) == 1 and invoice['Status'] == 'W' and (
            str(invoice.get('IsDel')) == '1' or invoice.get('TienCoc') == 0)
    # Hủy đơn chờ qua TRN_RT_BUYSELL_Del xóa dòng chính, chuyển sang nhật ký.
    return bool(c.query('SELECT TOP 1 TrnID FROM TRN_RT_BUYSELL_Log '
                        'WHERE TrnID=? AND isLuuTam=1 AND DelUserID IS NOT NULL', (invoice_id,)))


def sync(c, pk, *, financial=None, detached=False, username='system', invoice_id=''):
    from .deposit_money import financial as read_financial
    from .deposit_operations import base_state
    from . import deposits as D
    f = financial if financial is not None else read_financial(c, pk)
    with transaction.atomic():
        state = DepositOrderState.objects.select_for_update().filter(target=c.target,trn_id=pk).first()
        if f['applied']:
            progress = 'applied'
        elif not f['changes'] and f['h']['Status'] in ('P','R','W'):
            if detached:
                # Hủy thanh toán có thể vẫn giữ cọc trên chính HĐ nay về nháp.
                if f['links'] and not (len(f['links']) == 1 and f['links'][0]['Status']=='W'
                                        and f['links'][0]['TrnID']==invoice_id):
                    return False
            else:
                if (not state or state.fulfilment!='applied' or f['links'] or f['h']['Status']!='P'
                        or not f.get('settlement_valid',f.get('valid'))):
                    return False
                previous = list(DepositMoneyOperation.objects.filter(
                    target=c.target,trn_id=pk,kind='apply',status='done'
                ).values_list('invoice_id',flat=True).distinct()[:2])
                if len(previous)!=1 or not confirmed_release(c,previous[0]):
                    return False
                invoice_id=previous[0]
            progress = 'ready'
        else:
            return False
        released=0
        if progress=='ready' and not f['links'] and invoice_id:
            # Nháp bị xóa khi phiếu vẫn Sẵn sàng cũng phải giải phóng active_key.
            released=DepositMoneyOperation.objects.filter(target=c.target,trn_id=pk,kind='apply',
                    invoice_id=invoice_id,status__in=['linked','running','uncertain','done']).update(
                status='cancelled',active_key=None,bank_key=None,completed_at=timezone.now(),
                message='Đã bỏ áp dụng hóa đơn; '+('đơn vẫn giữ trạng thái đã hủy.' if state and state.fulfilment=='cancelled' else 'hàng sẵn sàng.'))
        if state and state.fulfilment==progress and not (progress=='ready' and state.payment_plan.get('application_status')=='applied'):
            if released:
                D.W.invalidate(c.target)
            return bool(released)
        if detached and progress=='ready' and state and state.fulfilment=='cancelled':
            # 23/12/2026: Đặt hàng đã HỦY (hoàn/không hoàn cọc) khi thao tác cấn còn treo → chỉ giải phóng khóa cấn,
            # KHÔNG bỏ hủy: hủy là quyết định của người dùng (CHECK BILL / Chốt ngày dựa vào nó).
            if released:
                D.W.invalidate(c.target)
            return bool(released)
        state = state or base_state(c,f['h'],D.lines(c,pk))
        state.payment_plan={**state.payment_plan,'application_status':'applied' if progress=='applied' else 'cancelled'}
        previous = state.fulfilment
        state.fulfilment=progress; state.delivered_at=(state.delivered_at or timezone.now()) if progress=='applied' else None
        state.ready_at=state.ready_at or timezone.now(); state.cancellation_policy=''; state.status=f['h']['Status']
        for item in state.items:
            item['ready']=item.get('quantity',0)
            item['delivered']=item.get('quantity',0) if progress=='applied' else 0
        state.next_contact=None; state.version+=1; state.save()
        DepositStockHold.objects.filter(target=c.target,trn_id=pk,active_key__isnull=False).update(
            active_key=None,released_at=timezone.now(),released_by=username)
        DepositEvent.objects.create(target=c.target,trn_id=pk,action='completion_sync',username=username,
            token=uuid.uuid4().hex,note='Hoàn thành - áp dụng' if progress=='applied' else 'Hàng sẵn sàng',
            data={'before':previous,'after':progress,'invoices':[x['TrnID'] for x in f['links']]})
    D.W.invalidate(c.target)
    return True


def after_detach(c, ids, username='system', *, invoice_id):
    from . import deposits as D
    for pk in set(ids):
        try: sync(c,pk,detached=True,username=username,invoice_id=invoice_id)
        except Exception: D.log.exception('Chưa đồng bộ tình trạng cọc sau gỡ hóa đơn: %s',pk)


def process(c):
    from . import deposits as D
    # Khôi phục metadata nếu hóa đơn đã chốt nhưng lần ghi trạng thái trước gián đoạn.
    applied_ids=DepositOrderState.objects.filter(target=c.target,fulfilment='applied').values_list('trn_id',flat=True)
    for pk in DepositMoneyOperation.objects.filter(target=c.target,kind='apply',status='done').exclude(
            trn_id__in=applied_ids).order_by('-id').values_list('trn_id',flat=True)[:30]:
        try: sync(c,pk)
        except Exception: D.log.exception('Chưa phục hồi trạng thái áp dụng cọc: %s',pk)
    # Luân phiên để nhận cả thay đổi từ PMV desktop, kể cả thao tác apply đã done.
    # 01/11/2026: luân phiên bằng CON TRỎ theo id (mỗi lượt 30 phiếu, hết thì quay vòng) thay cho đẩy updated_at.
    # Trước đây mỗi phiếu quét xong đều .update(updated_at) → gold_bill (dòng chứa ẢNH cọc) ghi lại 30 phiếu/phút
    # dù không đổi gì ⇒ binlog MySQL ~5,5 GB/ngày. sync() vốn chỉ save() khi tình trạng thật sự đổi.
    global _CON_TRO
    qs = DepositOrderState.objects.filter(target=c.target,fulfilment__in=['applied','delivered']).order_by('pk')
    states = list(qs.filter(pk__gt=_CON_TRO)[:30])
    if len(states) < 30:
        da_co = {s.pk for s in states}
        states += [s for s in qs[:30 - len(states)] if s.pk not in da_co]
    if states:
        _CON_TRO = states[-1].pk
    for state in states:
        try: sync(c,state.trn_id)
        except Exception: D.log.exception('Chưa đối soát tình trạng hoàn thành cọc: %s',state.trn_id)
