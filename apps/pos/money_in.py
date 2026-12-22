"""IN reconciliation only. MySQL evidence first, durable MSSQL allocation second."""
import datetime as dt
import json
import re
from decimal import Decimal
from contextlib import contextmanager
from django.db import connection, transaction
from django.utils import timezone
from apps.pmv import gateway
from .models import (MoneyFlow, MoneyFlowPayment, MoneyFlowBankReceipt, MoneyFlowSourceWrite,
                     GoldBill, BankReconcileState, ThauPaymentLink)
from . import pawn_bank_reconcile as P

WINDOW_HOURS = 3

class Busy(ValueError):
    pass


class AmbiguousReceipt(ValueError):
    """Multiple eligible same-day document references; require explicit review."""
    pass


@contextmanager
def flow_lock(pk):
    """Also spans the remote commit, unlike a local transaction alone."""
    key=f'money-in:{pk}'
    if connection.vendor=='mysql':
        if P.query('SELECT GET_LOCK(%s,0) ok',[key])[0]['ok']!=1:
            raise Busy('Một tác vụ đang đối soát phiếu này; thử lại sau.')
    try:yield
    finally:
        if connection.vendor=='mysql':P.query('SELECT RELEASE_LOCK(%s) ok',[key])


def source(flow):
    if flow.direction!='IN' or flow.is_void:raise ValueError('Phiếu không còn hiệu lực IN.')
    if flow.source_system=='KHBL':
        bill=GoldBill.all_objects.only('fulfilment','status','is_del','payment_plan','bill_kind','trn_date','bill_code').get(trn_id=flow.source_id,target='kk')
        if bill.is_del or bill.fulfilment=='cancelled':raise ValueError('Phiếu đã hủy/xóa.')
        if flow.source_type=='gold_bill_deposit' and (bill.status=='C' or bill.fulfilment in ('delivered','applied')):
            raise ValueError('Phiếu cọc đã hoàn thành. Không nhận thêm chuyển khoản.')
        service='DEPOSIT' if flow.source_type=='gold_bill_deposit' else 'RETAIL'
        if flow.source_type not in ('gold_bill_deposit','gold_bill_retail'):raise ValueError('Nguồn chưa hỗ trợ IN.')
        snap=gateway.pmv_in_snapshot(service,flow.source_bill_code,flow.source_id)
        if service=='DEPOSIT':
            from apps.pmv.client import PmvClient
            from .deposit_application import assert_unlinked
            if (bill.bill_kind!='deposit' or (bill.payment_plan or {}).get('application_status')=='applied'
                    or bill.trn_date!=flow.business_date or dt.date.fromisoformat(snap['TrnDate'][:10])!=bill.trn_date
                    or snap.get('BillCode')!=bill.bill_code):
                raise ValueError('Phiếu cọc đã sử dụng hoặc thông tin nguồn vừa thay đổi. Kiểm tra lại phiếu.')
            assert_unlinked(PmvClient('kk',tag='money-in-deposit'),flow.source_id,header=snap,state=bill)
        total=Decimal(snap['TienCoc' if service=='DEPOSIT' else 'PayAmount'])
        stamp=dt.datetime.combine(dt.datetime.fromisoformat(snap['TrnDate']).date(),dt.time.fromisoformat(snap['TrnTime'] or '00:00:00'))
        return stamp,total,snap
    rows=P.query('SELECT l.happened_at,l.operation_id,p.amount,p.direction FROM khj_cd.cd_loan_logs l '
                 'JOIN khj_cd.cd_payments p ON p.log_id=l.id WHERE l.id=%s AND l.loan_id=%s',[flow.source_id,flow.source_group_id])
    if not rows or any(r['direction']!='IN' or r['operation_id'] in (0,8) for r in rows):raise ValueError('Phiên cầm đồ đã hủy hoặc không có tiền IN.')
    return rows[0]['happened_at'],sum((Decimal(r['amount']) for r in rows),Decimal(0)),{}


def check_source(flow, *, creating=False):
    stamp,total,snap=source(flow)
    if total!=flow.expected_amount:raise ValueError('Tổng tiền nguồn đã thay đổi. Cần đồng bộ lại phiếu trước khi tạo/đối soát QR.')
    if creating:
        now=timezone.localtime().replace(tzinfo=None)
        if flow.source_system=='KHBL' and flow.source_type!='gold_bill_deposit' and stamp.date()!=now.date():
            raise ValueError('Chỉ tạo QR tự đối soát cho hóa đơn trong ngày.')
        if flow.source_system=='KHCD' and now>stamp+dt.timedelta(hours=WINDOW_HOURS):
            raise ValueError('Phiên cầm đồ đã ngoài cửa sổ tự đối soát 3 giờ.')
    return stamp,total,snap


def codes(text, day=None):
    """Use the shared document recognizer, anchored to the bank transaction day."""
    from .ma_chung_tu_ck import nhan_dien, HD, CAM_DO
    return {m.ma for m in nhan_dien(text, 'in', day) if m.loai in (HD, CAM_DO)}


@transaction.atomic
def sync_deposit_bank_codes(flow):
    """Publish codes only from applied deposit evidence; no source-money writes."""
    if flow.source_system != 'KHBL' or flow.source_type != 'gold_bill_deposit':
        return 0
    flow = MoneyFlow.objects.select_for_update().get(pk=flow.pk)
    bill = GoldBill.all_objects.select_for_update().get(target='kk', trn_id=flow.source_id)
    if flow.is_void or bill.is_del or bill.fulfilment == 'cancelled' or bill.bill_kind != 'deposit':
        raise ValueError('Phiếu cọc đã hủy hoặc không còn đúng nguồn.')
    if bill.trn_date != flow.business_date:
        raise ValueError('Ngày phiếu cọc không khớp dòng tiền.')
    from .ma_chung_tu_ck import gan_ma_lien_ket
    from .money_flow_payment import TOPUP_PREFIX, is_topup
    count = 0
    for receipt in MoneyFlowBankReceipt.objects.select_for_update().filter(flow=flow, status='applied', direction='IN'):
        reference,day=bill.bill_code,bill.trn_date
        if receipt.evidence.get('deposit_qr_reference'):
            reference=receipt.evidence['deposit_qr_reference']
            qr=MoneyFlowPayment.objects.filter(flow=flow,method='BANK',qr_key=TOPUP_PREFIX+reference).first()
            if not qr or not is_topup(qr) or receipt.bill_code!=reference or qr.transfer_content!=reference:
                raise ValueError('Không xác minh được mã CK bổ sung của phiếu cọc.')
            day=timezone.localdate(qr.created_at)
        with connection.cursor() as cur:
            count += gan_ma_lien_ket(cur, receipt.notification_id, reference, day,
                                    receipt.amount, receipt.evidence)
    return count


def import_verified_deposit_receipts(flow, expected_bank=None):
    """Move real, completed old evidence into the cumulative ledger; never infer a receipt."""
    if flow.source_type!='gold_bill_deposit':return
    from .deposit_models import DepositMoneyOperation
    from .deposit_bank import fingerprint, COLUMNS
    prior=list(DepositMoneyOperation.objects.filter(target='kk',trn_id=flow.source_id,kind='bank_reconcile',status='done').order_by('id'))
    if not prior:return
    existing=list(MoneyFlowBankReceipt.objects.filter(flow=flow,status='applied'))
    applied_ids={r.notification_id for r in existing}
    if all(o.evidence['bank']['id'] in applied_ids for o in prior):return
    rows={}
    for op in prior:
        saved=op.evidence['bank']
        found=P.query('SELECT '+COLUMNS+',ref_code,bank_name FROM bank_notifications WHERE id=%s FOR UPDATE',[saved['id']])
        if len(found)!=1 or fingerprint(found[0])!=op.evidence['bank_fingerprint']:
            raise ValueError('CK cũ đã xác minh bị sửa/xóa; không cộng dồn tự động.')
        row=found[0]
        if not row['is_check'] or row['direction']!='in' or Decimal(row['trans_amount'])<=0:
            raise ValueError('Bằng chứng CK cũ không còn hợp lệ.')
        rows[row['id']]=row
    covered={r.notification_id:r.amount for r in existing}
    covered.update({pk:Decimal(row['trans_amount']) for pk,row in rows.items()})
    bank=Decimal(expected_bank if expected_bank is not None else flow.bank_amount)
    if sum(covered.values(),Decimal(0))!=bank:
        raise ValueError('CK cũ chưa đủ bằng chứng khớp CardPay; cần đối chiếu, không ghi đè tiền cũ.')
    for row in rows.values():
        identity=P.identity(row)
        if MoneyFlowBankReceipt.objects.filter(notification_id=row['id']).exclude(flow=flow).exists() or MoneyFlowBankReceipt.objects.filter(bank_identity=identity).exclude(flow=flow).exists():
            raise ValueError('CK cũ thuộc phiếu khác; không dùng lại.')
        MoneyFlowBankReceipt.objects.get_or_create(flow=flow,notification_id=row['id'],defaults={
            'bank_identity':identity,'amount':row['trans_amount'],'bill_code':flow.source_id,'direction':'IN',
            'source_system':'KHBL','bank_account':row['bank_number'],'bank_ref':row['ref_code'],'status':'applied',
            'evidence':json.loads(json.dumps(row,default=str))})


def validate_receipt(receipt, row):
    if not row or not row['is_check'] or Decimal(row['trans_amount']) != receipt.amount or any(
            str(row[k]) != str(receipt.evidence.get(k))
            for k in ('ref_code', 'bank_number', 'direction', 'description', 'transaction_time')):
        raise ValueError('Chứng từ ngân hàng đã dùng bị sửa/xóa, cần kiểm tra.')
    if receipt.evidence.get('check_bill') and (
            P.identity(row) != receipt.bank_identity or row.get('ma_chung_tu') != receipt.bill_code):
        raise ValueError('Mã chứng từ đã gán thủ công bị thay đổi, cần kiểm tra.')


def lock_deposit_candidates(columns,found,ids):
    """After a non-locking scan, re-read only selected evidence by primary key."""
    if not ids or not connection.features.has_select_for_update:
        return
    locked=P.query(f"SELECT {columns} FROM bank_notifications WHERE id IN ({','.join(['%s']*len(ids))}) "
                   "ORDER BY id FOR UPDATE",sorted(ids))
    if len(locked)!=len(ids) or any(row!=found.get(row['id']) for row in locked):
        raise ValueError('Chứng từ ngân hàng vừa thay đổi, cần đối soát lại.')


def collect(flow, start, end, *, deposit_accounts=(), deposit_since=None):
    """Caller holds transaction/flow lock; accept accounts from old AND new QR logs."""
    from .money_flow_payment import transfer_content, is_topup, bill_variants, TOPUP_PREFIX
    ref=transfer_content(flow)
    deposit=flow.source_type=='gold_bill_deposit'
    logs=list(MoneyFlowPayment.objects.filter(flow=flow,method='BANK').exclude(status='cancelled'))
    supplements={p.transfer_content:p for p in logs if deposit and is_topup(p)}
    variants=bill_variants(ref) if len(ref)==12 else {ref}
    if len(ref)==12 and MoneyFlowPayment.objects.filter(qr_key=TOPUP_PREFIX+ref).exists():
        raise AmbiguousReceipt('Mã chứng từ trùng với mã chuyển khoản bổ sung.')
    if supplements:
        extra={item for code in supplements for item in bill_variants(code)}
        if GoldBill.all_objects.filter(target='kk',bill_code__in=extra).exists():
            raise AmbiguousReceipt('Mã chuyển khoản bổ sung trùng chứng từ khác.')
        variants.update(extra)
    if MoneyFlow.objects.filter(source_system=flow.source_system,direction='IN',source_bill_code__in=variants,is_void=False).exclude(pk=flow.pk).exists():
        raise ValueError('Mã chứng từ trùng trên nhiều dòng tiền; cần xác minh nguồn.')
    legacy_ref = flow.source_id if flow.source_type == 'gold_bill_deposit' else ''
    references_by_qr={ref,*supplements}
    if legacy_ref:references_by_qr.add(legacy_ref)
    logs=[p for p in logs if p.transfer_content.replace('-','').replace(' ','') in references_by_qr]
    accounts={p.bank_account for p in logs}
    if deposit:
        accounts.update(account for account,bank in deposit_accounts)
    old=list(MoneyFlowBankReceipt.objects.filter(flow=flow).order_by('id'))
    seen={r.bank_identity:r.amount for r in old}
    # CHECK BILL có thể nhận CK ngoài giờ/tài khoản tạo QR. Chỉ đọc lại các ID
    # đã xác minh, không mở rộng cửa sổ tìm CK mới cho luồng tự động.
    manual = [r for r in old if r.evidence.get('check_bill') or (deposit and r.bank_account and r.bank_account not in accounts)]
    manual_ids={r.notification_id for r in manual}
    if manual:
        manual_rows = P.query(
            'SELECT id,ref_code,bank_number,transaction_time,trans_amount,direction,description,is_check,ma_chung_tu '
            'FROM bank_notifications WHERE id IN (' + ','.join(['%s'] * len(manual)) + ') ORDER BY id' +
            (' FOR UPDATE' if connection.features.has_select_for_update else ''), [r.notification_id for r in manual])
        by_id = {r['id']: r for r in manual_rows}
        for receipt in manual:
            validate_receipt(receipt, by_id.get(receipt.notification_id))
    if not accounts:return old,[]
    extra_columns=',ma_chung_tu,loai_chung_tu' if supplements or deposit_accounts else ''
    columns='id,ref_code,bank_number,bank_name,transaction_time,trans_amount,direction,description,is_check'+extra_columns
    params=['in',*sorted(accounts),str(start),str(end)]
    scope=''
    old_ids={r.notification_id for r in old}-manual_ids
    if deposit:
        days={timezone.localdate(qr.created_at) for qr in supplements.values()}
        if any(p.transfer_content.replace('-','').replace(' ','')==ref for p in logs):
            days.add(flow.business_date)
        conditions=[]
        for day in sorted(days):
            conditions.append('(transaction_time>=%s AND transaction_time<%s)')
            params.extend([str(day),str(day+dt.timedelta(days=1))])
        if old_ids:
            conditions.append('id IN ('+','.join(['%s']*len(old_ids))+')')
            params.extend(sorted(old_ids))
        if deposit_accounts or any(p.transfer_content==legacy_ref for p in logs):
            conditions.append('UPPER(description) LIKE %s')
            params.append('%'+legacy_ref.upper()+'%')
        if not conditions:return old,[]
        scope=' AND ('+' OR '.join(conditions)+')'
    rows=P.query(f'SELECT {columns} FROM bank_notifications WHERE direction=%s AND bank_number IN ('
                 +','.join(['%s']*len(accounts))+') AND transaction_time>=%s AND transaction_time<=%s'
                 +scope+' ORDER BY id'+(' FOR UPDATE' if not deposit and connection.features.has_select_for_update else ''),params)
    found={r['id']:r for r in rows}
    for receipt in old:
        if receipt.notification_id not in manual_ids:
            validate_receipt(receipt, found.get(receipt.notification_id))
    new=[]
    for row in rows:
        # These rows were verified by ID above, even if the original QR is no longer active.
        if row['id'] in manual_ids or (deposit_accounts and row['id'] in old_ids):
            continue
        try:
            stamp=dt.datetime.fromisoformat(str(row['transaction_time']))
            if stamp.tzinfo:stamp=timezone.localtime(stamp).replace(tzinfo=None)
        except (TypeError,ValueError):raise ValueError('Thời gian chứng từ ngân hàng không hợp lệ.')
        if not start<=stamp<=end:continue
        references=codes(row['description'],stamp.date())
        eligible_logs=logs
        by_deposit_code=False
        if deposit:
            from .ma_chung_tu_ck import MA_COC, QR_MOI
            description=str(row['description']).upper()
            legacy_codes=set(MA_COC.findall(description))
            matches=references & references_by_qr
            if not matches and legacy_ref.upper() not in legacy_codes:continue
            if not matches and deposit_accounts and deposit_since and stamp.date()<deposit_since:
                continue
            if (len(references)>1 or legacy_codes-{legacy_ref.upper()} or
                    (legacy_codes and references) or QR_MOI.search(description)):
                raise AmbiguousReceipt('Nội dung chứa nhiều mã chứng từ trong ngày; cần kiểm tra phân bổ.')
            code=next(iter(matches),legacy_ref)
            eligible_logs=[p for p in logs if p.transfer_content.replace('-','').replace(' ','')==code]
            by_deposit_code=bool(deposit_accounts and code==legacy_ref)
            if by_deposit_code:
                if re.search(re.escape(legacy_ref.upper())+r'\d',description):
                    raise AmbiguousReceipt('Nội dung CK có mã cọc dài hơn mã trên phiếu.')
                if row.get('ma_chung_tu') not in (None,'',ref) or row.get('loai_chung_tu') not in (None,'','HD'):
                    raise AmbiguousReceipt('Thông báo đã mang mã hoặc loại chứng từ khác.')
            if not eligible_logs and not by_deposit_code:continue
            if code in supplements:
                qr=supplements[code]
                issued=timezone.localtime(qr.created_at).replace(tzinfo=None,microsecond=0)
                if stamp.date()!=issued.date() or stamp<issued:continue
                if row.get('ma_chung_tu') not in (None,'',code) or row.get('loai_chung_tu') not in (None,'','HD'):
                    raise AmbiguousReceipt('Thông báo đã mang mã hoặc loại chứng từ khác.')
                row={**row,'deposit_qr_reference':code}
            elif code==ref and stamp.date()!=flow.business_date:continue
        elif ref not in references:continue
        elif references!={ref}:raise AmbiguousReceipt('Nội dung chứa nhiều mã chứng từ trong ngày; cần kiểm tra phân bổ.')
        if by_deposit_code:
            if not any(account==row['bank_number'] and P.same_bank(row['bank_name'],bank)
                       for account,bank in deposit_accounts):
                raise ValueError('Tài khoản nhận CK không khớp tài khoản đang bật.')
        elif not any(p.bank_account==row['bank_number'] and P.same_bank(row['bank_name'],p.bank_code) for p in eligible_logs):
            raise ValueError('Ngân hàng thông báo không khớp tài khoản QR.')
        key=P.identity(row)
        if key in seen:
            if seen[key]!=row['trans_amount']:raise ValueError('Trùng mã ngân hàng nhưng khác tiền.')
            continue
        if (row['is_check'] or MoneyFlowBankReceipt.objects.filter(notification_id=row['id']).exists()
                or MoneyFlowBankReceipt.objects.filter(bank_identity=key).exists()
                or BankReconcileState.objects.filter(notification_id=row['id']).exclude(trn_id='').exclude(trn_id__isnull=True).exists()
                or ThauPaymentLink.objects.filter(active_notification_id=row['id']).exists()):
            raise ValueError('Chứng từ đã dùng ở tác vụ khác; cần đối chiếu trước khi tiếp tục.')
        seen[key]=row['trans_amount'];new.append((row,key))
    P.checked_total(flow.expected_amount,[r.amount for r in old]+[r['trans_amount'] for r,key in new])
    if deposit:
        lock_deposit_candidates(columns,found,old_ids|{r['id'] for r,_ in new})
    return old,new


def persist(flow, new, status):
    from .money_flow_payment import transfer_content
    for row,key in new:
        MoneyFlowBankReceipt.objects.create(flow=flow,notification_id=row['id'],bank_identity=key,amount=row['trans_amount'],
            bill_code=row.get('deposit_qr_reference') or transfer_content(flow),direction='IN',source_system=flow.source_system,bank_account=row['bank_number'],
            bank_ref=row['ref_code'],status=status,evidence=json.loads(json.dumps(row,default=str)))
        with connection.cursor() as cur:
            cur.execute('UPDATE bank_notifications SET is_check=1 WHERE id=%s AND is_check=0',[row['id']])
            if cur.rowcount!=1:raise ValueError('Thông báo vừa được tác vụ khác nhận.')


def _check_bill_evidence(flow, pk, code, actor):
    """Lock the selected transfer, others carrying that code and prior QR receipts."""
    from django.db.models import Q
    old = {r.notification_id: r for r in flow.bank_receipts.select_for_update().all()}
    ids = sorted({pk, *old})
    rows = P.query(
        'SELECT id,ref_code,bank_number,bank_name,transaction_time,trans_amount,direction,description,'
        'is_check,ma_chung_tu FROM bank_notifications WHERE direction=%s AND '
        '(ma_chung_tu=%s OR id IN (' + ','.join(['%s'] * len(ids)) + ')) ORDER BY id' +
        (' FOR UPDATE' if connection.features.has_select_for_update else ''), ['in', code, *ids])
    found = {r['id']: r for r in rows}
    if pk not in found:
        raise ValueError('Không còn giao dịch tiền vào đã chọn.')
    for key, receipt in old.items():
        validate_receipt(receipt, found.get(key))
        if receipt.status not in ('pending', 'applied') or receipt.direction != 'IN':
            raise ValueError('Chứng từ cũ chưa đủ điều kiện cộng dồn.')
    new, seen = [], {r.bank_identity for r in old.values()}
    for row in rows:
        key = row['id']
        if key in old:
            continue
        identity = P.identity(row)
        if (not str(row['bank_number'] or '').strip() or identity in seen or row['is_check']
                or MoneyFlowBankReceipt.objects.filter(Q(notification_id=key) | Q(bank_identity=identity)).exists()
                or BankReconcileState.objects.filter(notification_id=key).exclude(trn_id='').exclude(trn_id__isnull=True).exists()
                or ThauPaymentLink.objects.filter(active_notification_id=key).exists()):
            raise ValueError('Khoản CK trùng, thiếu tài khoản hoặc đã dùng ở phiếu khác. Cần đối chiếu lại.')
        row['check_bill'] = {'actor': str(actor), 'code': code}
        new.append((row, identity))
        seen.add(identity)
    bank, cash = P.checked_total(flow.expected_amount, [r['trans_amount'] for r in rows])
    if found[pk]['ma_chung_tu'] != code:
        with connection.cursor() as cur:
            cur.execute("UPDATE bank_notifications SET ma_chung_tu=%s, loai_chung_tu='HD', nhan_dien_luc=%s "
                        "WHERE id=%s AND direction='in'", [code, timezone.localtime().replace(tzinfo=None, microsecond=0), pk])
            if cur.rowcount != 1:
                raise ValueError('Giao dịch vừa thay đổi, cần kiểm tra lại.')
    return new, bank, cash


def assign_retail_receipts(trn_id, bill_code, total, pk, actor):
    """CHECK BILL and QR share one ledger and one retryable allocation per invoice."""
    from .money_flow import sync_gold_bills
    if connection.vendor == 'mysql':
        P.ensure_transactional()
    flows = MoneyFlow.objects.filter(source_system='KHBL', service='RETAIL', source_type='gold_bill_retail',
                                     source_id=trn_id, flow_role='settlement')
    flow_id = flows.values_list('pk', flat=True).first()
    if not flow_id:
        sync_gold_bills(trn_ids=[trn_id], target='kk')
        flow_id = flows.values_list('pk', flat=True).first()
    if not flow_id:
        raise ValueError('Không tìm thấy dòng tiền bán hợp lệ.')
    code = bill_code.replace('-', '')
    with flow_lock(flow_id):
        with transaction.atomic():
            flow = flows.select_for_update().get(pk=flow_id)
            bill = GoldBill.objects.select_for_update().get(target='kk', trn_id=trn_id)
            if (flow.direction != 'IN' or flow.is_void or flow.source_bill_code != bill_code
                    or bill.is_del or bill.fulfilment == 'cancelled' or bill.bill_code != bill_code
                    or bill.status != 'C' or bill.tong != total or flow.expected_amount != total
                    or flow.business_date != bill.trn_date or total <= 0):
                raise ValueError('Bản lưu hóa đơn hoặc dòng tiền không khớp phiếu bán đã chốt trên KK.')
            if MoneyFlow.objects.filter(source_system='KHBL', direction='IN', is_void=False,
                                        source_bill_code__in=[bill_code, code]).exclude(pk=flow_id).exists():
                raise ValueError('Mã chứng từ trùng trên nhiều dòng tiền.')
            stamp, _, snap = check_source(flow)
            if (snap['Status'] != 'C' or snap['TrnID'] != trn_id or snap['BillCode'] != bill_code
                    or stamp.date() != bill.trn_date):
                raise ValueError('Hóa đơn trên KK đã thay đổi, vui lòng kiểm tra lại.')
            new, bank, cash = _check_bill_evidence(flow, pk, code, actor)
            if bank < Decimal(snap['CardPay'] or 0):
                raise ValueError('Chứng từ chưa đủ tiền CK đã ghi trên KK. Không giảm CardPay cũ.')
            op = MoneyFlowSourceWrite.objects.select_for_update().filter(flow=flow, status='pending').first()
            if op:
                if new or (op.total, op.bank, op.cash) != (total, bank, cash):
                    raise Busy('Đang đồng bộ khoản trước. Hãy hoàn tất khoản đó trước khi gán thêm.')
            elif flow.bank_receipts.filter(status='pending').exists():
                raise ValueError('Chứng từ đang chờ nhưng thiếu yêu cầu đồng bộ.')
            elif new:
                persist(flow, new, 'pending')
                op = MoneyFlowSourceWrite.objects.create(flow=flow, active_key=f'in:{flow.pk}', expected=snap,
                                                        total=total, bank=bank, cash=cash)
            elif (Decimal(snap['CardPay'] or 0), Decimal(snap['CashPay'] or 0)) != (bank, cash):
                raise ValueError('Tiền KK khác chứng từ đã ghi nhận. Cần kiểm tra trước khi xử lý lại.')
        if op:
            try:
                finish(op)
            except Exception as exc:
                MoneyFlowSourceWrite.objects.filter(pk=op.pk, status='pending').update(error=str(exc)[:2000])
                raise Busy('Đã giữ chứng từ, chưa xác nhận xong. Thử lại cùng mã, không chuyển tiền lại.') from exc
        return bank


def finish(op):
    """This function is safe to retry after an unknown MSSQL commit outcome."""
    flow=op.flow
    service='DEPOSIT' if flow.source_type=='gold_bill_deposit' else 'RETAIL'
    if service=='DEPOSIT':
        from .deposit_application import is_locked
        bill=GoldBill.all_objects.only('status','fulfilment','is_del','payment_plan').get(trn_id=flow.source_id,target='kk')
        if (flow.is_void or bill.is_del or bill.status in ('C','D') or bill.fulfilment=='cancelled'
                or is_locked({'h':op.expected},bill)):
            raise ValueError('Phiếu cọc đã đóng. Kiểm tra chứng từ trước khi tiếp tục.')
        proof=sum((r.amount for r in flow.bank_receipts.filter(direction='IN',status__in=['pending','applied'])),Decimal(0))
        if proof!=op.bank or op.bank+op.cash!=op.total or op.total!=flow.expected_amount:
            raise ValueError('Chứng từ CK chưa khớp phân bổ hoặc tổng cọc. Không ghi đè.')
    # Gán tay chỉ phân bổ CashPay/CardPay như trước, giữ Desc4 có sẵn trên KK,
    # kể cả khi tác vụ được thử lại qua luồng QR.
    manual = service == 'RETAIL' and any(
        evidence.get('check_bill') for evidence in
        MoneyFlowBankReceipt.objects.filter(flow=flow,status='pending').values_list('evidence',flat=True))
    receiving_account='' if manual else (MoneyFlowBankReceipt.objects.filter(flow=flow,status__in=['pending','applied'])
                       .exclude(bank_account='').order_by('-id').values_list('bank_account',flat=True).first() or '')
    gateway.pmv_in_allocate(service,op.expected,op.bank,bank_account=receiving_account)
    with transaction.atomic():
        flow=MoneyFlow.objects.select_for_update().get(pk=flow.pk)
        op=MoneyFlowSourceWrite.objects.select_for_update().get(pk=op.pk)
        bill=GoldBill.all_objects.select_for_update().get(trn_id=flow.source_id,target='kk')
        if bill.is_del:raise ValueError('Phiếu vừa bị hủy; cần kiểm tra kết quả nguồn.')
        if service == 'RETAIL' and (flow.is_void or flow.expected_amount != op.total or
                bill.bill_code != op.expected['BillCode'] or bill.tong != op.total or
                flow.source_bill_code != bill.bill_code or bill.fulfilment == 'cancelled'):
            raise ValueError('Phiếu bán đã thay đổi, cần kiểm tra trước khi cập nhật bản lưu.')
        if service=='DEPOSIT':
            plan=bill.payment_plan or {}
            declared=Decimal(plan.get('declared_bank',plan.get('initial_bank',plan.get('bank',0))) or 0)
            matched=op.bank>=declared
            bill.payment_plan={**plan,'cash':str(op.cash),'bank':str(op.bank),'verified_bank':str(op.bank),
                'reconcile_enabled':False,'money_flow_in_v2':True,'bank_status':'matched' if matched else 'partial',
                'bank_message':'Đã xác minh chuyển khoản.' if matched else 'Đang chờ xác minh phần chuyển khoản còn lại.'}
            bill.save(update_fields=['payment_plan','updated_at'])
            from .deposit_workspace import invalidate
            transaction.on_commit(lambda: invalidate('kk'))
        else:
            bill.tien_mat,bill.tien_ck,bill.tien_the=op.cash,op.bank,0
            bill.pay_method='bank' if op.cash==0 else 'mixed'
            bill.save(update_fields=['tien_mat','tien_ck','tien_the','pay_method','updated_at'])
            flow.source_snapshot = {**(flow.source_snapshot or {}), 'pay_method': bill.pay_method}
        MoneyFlowBankReceipt.objects.filter(flow=flow,status='pending').update(status='applied')
        if service == 'DEPOSIT':
            sync_deposit_bank_codes(flow)
            flow.source_snapshot={**(flow.source_snapshot or {}),'bank_status':bill.payment_plan['bank_status']}
        if flow.cash_amount != op.cash or flow.bank_amount != op.bank:
            from .money_flow import invalidate_tender
            flow.cash_amount,flow.bank_amount=op.cash,op.bank
            invalidate_tender(flow, 'Đã nhận thêm chuyển khoản; cần xác nhận lại tiền mặt còn lại.')
        else:flow.cash_amount,flow.bank_amount=op.cash,op.bank
        flow.payment_status=MoneyFlow.CONFIRMED if op.bank==op.total or (service=='DEPOSIT' and matched) else MoneyFlow.PARTIAL
        flow.save(update_fields=['cash_amount','bank_amount','payment_status','source_snapshot','cus_cash','cus_change','synced_at'])
        from .money_flow_payment import refresh_verified_instructions
        refresh_verified_instructions(flow)
        op.status,op.active_key,op.error='applied',None,''
        op.save(update_fields=['status','active_key','error','updated_at'])


def apply_verified_retail_on_checkout(trn_id, bill_code, total, *, target='kk'):
    """Áp lại phần CK đã xác nhận khi hóa đơn bán được mở SỬA rồi thanh toán lại.

    Proc cập nhật hóa đơn có thể đưa phân bổ về mặc định. Bằng chứng ngân hàng
    ``applied`` vẫn thuộc đúng TrnID, nên ghi lại CardPay bằng tổng bằng chứng và
    CashPay bằng phần còn lại của tổng hóa đơn mới. Không có bằng chứng thì không ghi.
    """
    flow = MoneyFlow.objects.filter(
        source_system='KHBL', source_type='gold_bill_retail', source_id=trn_id,
        source_bill_code=bill_code, direction='IN', is_void=False,
    ).first()
    if not flow:
        return None
    with flow_lock(flow.pk):
        return _apply_verified_retail_on_checkout(flow, trn_id, bill_code, total, target=target)


def _apply_verified_retail_on_checkout(flow, trn_id, bill_code, total, *, target):
    from django.db.models import Sum
    if MoneyFlowSourceWrite.objects.filter(flow=flow, status='pending').exists():
        raise ValueError('Chứng từ ngân hàng đang đồng bộ; chờ hoàn tất trước khi thanh toán lại HĐ.')
    bank = MoneyFlowBankReceipt.objects.filter(
        flow=flow, status='applied', direction='IN',
    ).aggregate(total=Sum('amount'))['total'] or Decimal(0)
    total = Decimal(total or 0)
    if bank <= 0:
        return None
    if bank > total:
        raise ValueError('Tiền chuyển khoản đã xác nhận lớn hơn tổng hóa đơn sau khi sửa; cần đối soát trước khi thanh toán.')
    accounts = MoneyFlowBankReceipt.objects.filter(
        flow=flow, status='applied', direction='IN',
    ).exclude(bank_account='').order_by('-id').values_list('bank_account', 'evidence')
    account = next((number for number, evidence in accounts if not evidence.get('check_bill')), '')
    snapshot = gateway.pmv_in_snapshot('RETAIL', bill_code, trn_id, target=target)
    gateway.pmv_in_allocate('RETAIL', snapshot, bank, bank_account=account, target=target)
    return {'cash': total-bank, 'bank': bank, 'flow_id': flow.pk}


def response(flow, instruction):
    from .money_flow_payment import refresh_verified_instructions
    refresh_verified_instructions(flow)
    if instruction is None:
        received=sum((r.amount for r in flow.bank_receipts.filter(status='applied',direction='IN')),Decimal(0))
        return dict(status='success' if received else 'waiting',received=str(received),cash=str(flow.expected_amount-received))
    instruction.refresh_from_db()
    if instruction.status in ('superseded','cancelled'):
        return dict(status='review',received='0',message='QR đã được thay thế hoặc hủy. Mở lại phiếu.')
    received=sum((r.amount for r in flow.bank_receipts.filter(status='applied')),Decimal(0))
    if instruction.status=='success' or (flow.source_type=='gold_bill_deposit' and received==flow.expected_amount):
        state='success'
    else:state='partial' if received else 'waiting'
    return dict(status=state,received=str(received),cash=str(flow.expected_amount-received),
                fully_bank_paid=received==flow.expected_amount,message='Đã xác minh' if state=='success' else 'Chờ ngân hàng')


def unscanned_deposit_flows(exclude_ids):
    """Chỉ dò các phiếu dùng ô tổng mới, có phát sinh CK theo mã phiếu mà chưa tạo QR."""
    from .ma_chung_tu_ck import MA_COC
    eligible=GoldBill.all_objects.filter(target='kk',bill_kind='deposit',is_del=False,
        payment_plan__auto_deposit_code=True,payment_plan__money_flow_in_v2=True).exclude(
        status__in=['C','D']).exclude(fulfilment__in=['cancelled','delivered','applied'])
    flows=MoneyFlow.objects.filter(source_system='KHBL',source_type='gold_bill_deposit',direction='IN',
        service='DEPOSIT',flow_role='settlement',is_void=False,cash_amount__gt=0,
        source_id__in=eligible.order_by().values('trn_id')).exclude(pk__in=exclude_ids)
    available={code:(pk,day) for pk,code,day in flows.values_list('pk','source_id','business_date') if MA_COC.fullmatch(code)}
    if not available: return []
    first=min(day for pk,day in available.values())
    rows=P.query("SELECT description,transaction_time FROM bank_notifications WHERE direction='in' AND is_check=0 "
                 "AND transaction_time>=%s AND transaction_time<=%s "
                 "AND (UPPER(description) LIKE %s OR UPPER(description) LIKE %s)",
                 [str(first),str(timezone.localtime().replace(tzinfo=None)),'%TDC%','%TRC%'])
    latest={}
    for row in rows:
        day=str(row['transaction_time'])[:10]
        for code in MA_COC.findall(str(row['description']).upper()):
            if code in available:
                latest[code]=max(day,latest.get(code,''))
    if not latest:return []
    result=[]
    for code,plan in eligible.filter(trn_id__in=latest.keys()).order_by().values_list('trn_id','payment_plan'):
        if plan.get('bank_status')=='review' or plan.get('application_status')=='applied':continue
        if latest[code]>=max(available[code][1].isoformat(),plan.get('auto_deposit_since') or ''):
            result.append(available[code][0])
    return sorted(result)


def reconcile(flow_id, instruction_id=None):
    P.ensure_transactional()
    with flow_lock(flow_id):
        flow=MoneyFlow.objects.get(pk=flow_id)
        qs=MoneyFlowPayment.objects.filter(flow=flow,method='BANK')
        instruction=qs.filter(pk=instruction_id).first() if instruction_id else (
            qs.filter(status='ready').order_by('-id').first() or qs.filter(status='success').order_by('-id').first())
        deposit_auto=(flow.source_system=='KHBL' and flow.source_type=='gold_bill_deposit' and
                      flow.direction=='IN' and flow.service=='DEPOSIT' and flow.flow_role=='settlement' and
                      instruction_id is None)
        if not instruction and not deposit_auto:raise ValueError('Chưa có QR để đối soát.')
        if instruction and instruction.status in ('cancelled','superseded'):raise ValueError('QR đã thay thế. Đóng và mở lại phiếu.')
        if flow.is_void:raise ValueError('Phiếu đã hủy.')
        if flow.source_system=='KHCD':
            # KHCD evidence + allocation can commit atomically on the same MySQL server.
            P.reconcile(flow_id)
            result=response(flow,instruction)
            stamp,_,_=source(flow)
            if timezone.localtime().replace(tzinfo=None)>stamp+dt.timedelta(hours=WINDOW_HOURS) and result['status']!='success':
                result.update(status='review',message='Đã ngoài cửa sổ đối soát 3 giờ; cần kiểm tra khoản đến muộn.')
            return result
        from .deposit_models import DepositMoneyOperation
        deposit_accounts=()
        deposit_since=None
        if flow.source_type=='gold_bill_deposit':
            with transaction.atomic():
                bill=GoldBill.all_objects.select_for_update().only('is_del','status','fulfilment','payment_plan').get(trn_id=flow.source_id,target='kk')
                if (bill.is_del or bill.status in ('C','D') or bill.fulfilment in ('cancelled','applied','delivered')
                        or (bill.payment_plan or {}).get('application_status')=='applied'):
                    raise ValueError('Phiếu cọc đã đóng. Không đối soát thêm.')
                plan=bill.payment_plan or {}
                if plan.get('auto_deposit_code') and plan.get('money_flow_in_v2'):
                    from . import vietqr
                    from .deposit_update_sync import pending as pending_update
                    if pending_update('kk',flow.source_id) or DepositMoneyOperation.objects.filter(
                            target='kk',trn_id=flow.source_id,active_key__isnull=False).exists():
                        raise Busy('Phiếu đang cập nhật. Chờ hoàn tất trước khi đối soát.')
                    if plan.get('auto_deposit_since'):
                        deposit_since=dt.date.fromisoformat(plan['auto_deposit_since'])
                    deposit_accounts={(str(b['bank_number']).strip(),b['bank_bin']) for b in vietqr.active_banks()
                                      if b.get('bank_number') and b.get('bank_bin')}
                if plan.get('bank_status')=='review':
                    raise ValueError('Phiếu cọc cần xác minh chứng từ. Dừng đối soát tự động.')
                if not instruction and not plan.get('auto_deposit_code'):
                    raise ValueError('Chưa có QR để đối soát.')
                if plan.get('bank_status')=='matched' and plan.get('money_flow_in_v2'):
                    from django.db.models import Sum
                    paid=flow.bank_receipts.filter(status='applied',direction='IN').aggregate(total=Sum('amount'))['total'] or 0
                    if paid!=flow.bank_amount or paid<Decimal(plan.get('declared_bank') or 0):
                        raise ValueError('CK đã xác minh thiếu bằng chứng ngân hàng. Cần kiểm tra trước khi đối soát.')
                if DepositMoneyOperation.objects.filter(target='kk',trn_id=flow.source_id,kind='bank_reconcile',
                                                       status__in=['running','queued','uncertain']).exists():
                    raise Busy('Bộ đối soát cũ chưa hoàn tất.')
        pending=MoneyFlowSourceWrite.objects.filter(flow=flow,status='pending').first()
        if pending:
            try:finish(pending)
            except Exception as exc:
                MoneyFlowSourceWrite.objects.filter(pk=pending.pk).update(error=str(exc)[:2000])
                return dict(status='pending',received='0',message='Đã giữ chứng từ; chờ đồng bộ nguồn. Không chuyển lại tiền.')
        if not instruction and not deposit_accounts:
            if pending:
                return response(flow,None)
            raise ValueError('Chưa có QR hoặc tài khoản nhận cọc hợp lệ để đối soát.')
        # Poll MySQL only when no new evidence. Re-read MSSQL immediately before a write.
        bill=GoldBill.all_objects.only('is_del','fulfilment','trn_date','trn_time').get(trn_id=flow.source_id,target='kk')
        if bill.is_del or bill.fulfilment=='cancelled':raise ValueError('Phiếu đã hủy/xóa.')
        start=dt.datetime.combine(bill.trn_date,dt.time.fromisoformat(bill.trn_time or '00:00:00'))
        total=flow.expected_amount
        now=timezone.localtime().replace(tzinfo=None)
        end=now if flow.source_type=='gold_bill_deposit' else min(now,dt.datetime.combine(start.date(),dt.time.max))
        if flow.source_type!='gold_bill_deposit' and now.date()!=start.date():
            result=response(flow,instruction)
            if result['status']!='success':result.update(status='review',message='Chỉ tự đối soát hóa đơn trong ngày.')
            return result
        if now<start:raise ValueError('Thời điểm nguồn nằm trong tương lai.')
        with transaction.atomic():
            flow=MoneyFlow.objects.select_for_update().get(pk=flow_id)
            # Không ghi bù lịch sử khi chỉ dò giao dịch. Chỉ nhập bằng chứng cũ khi NV
            # xác nhận UPDATE hoặc tạo QR, trong cùng giao dịch với thao tác đó.
            old,new=collect(flow,start,end,deposit_accounts=deposit_accounts,deposit_since=deposit_since)
            if new:
                if flow.source_type=='gold_bill_deposit':
                    prior=DepositMoneyOperation.objects.filter(target='kk',trn_id=flow.source_id,
                        kind='bank_reconcile',status='done').values_list('evidence',flat=True)
                    covered={r.notification_id for r in old if r.status=='applied'}
                    if any((p.get('bank') or {}).get('id') not in covered for p in prior):
                        raise ValueError('Cọc còn chứng từ ở bộ đối soát cũ. Kiểm tra trước khi tạo QR bổ sung.')
                if not old and (DepositMoneyOperation.objects.filter(trn_id=flow.source_id,kind='bank_reconcile',status='done').exists()
                                or BankReconcileState.objects.filter(trn_id=flow.source_id).exists()):
                    raise ValueError('Phiếu có chứng từ ở bộ đối soát cũ; cần chuyển bằng chứng trước, không ghi đè tiền đã thu.')
                actual_start,total,snap=check_source(flow)
                if actual_start!=start:
                    # Some local rows only preserve HH:MM. Recheck candidates using
                    # exact source seconds; never widen the source time window.
                    start=actual_start
                    end=now if flow.source_type=='gold_bill_deposit' else min(now,dt.datetime.combine(start.date(),dt.time.max))
                    old,new=collect(flow,start,end,deposit_accounts=deposit_accounts,deposit_since=deposit_since)
                    if flow.source_type!='gold_bill_deposit':
                        GoldBill.all_objects.filter(pk=bill.pk).update(trn_date=start.date(),trn_time=start.strftime('%H:%M:%S'))
                if new:
                    if deposit_accounts:
                        prior_bank=sum((r.amount for r in old if r.status=='applied'),Decimal(0))
                        if (prior_bank!=Decimal(snap['CardPay'] or 0) or prior_bank!=flow.bank_amount
                                or Decimal(snap['CashPay'] or 0)!=total-prior_bank or flow.cash_amount!=total-prior_bank):
                            raise ValueError('Phân bổ cọc khác bằng chứng đã nhận. Kiểm tra trước khi cộng CK.')
                    bank,cash=P.checked_total(total,[r.amount for r in old]+[r['trans_amount'] for r,k in new])
                    if bank<Decimal(snap['CardPay'] or 0):raise ValueError('Bằng chứng CK chưa đủ khoản đã xác minh; không giảm CardPay cũ.')
                    persist(flow,new,'pending')
                    op=MoneyFlowSourceWrite.objects.create(flow=flow,active_key=f'in:{flow.pk}',expected=snap,total=total,bank=bank,cash=cash)
                else:op=None
            else:op=None
        if op:
            try:finish(op)
            except Exception as exc:
                MoneyFlowSourceWrite.objects.filter(pk=op.pk).update(error=str(exc)[:2000])
                return dict(status='pending',received='0',message='Đã giữ chứng từ; chờ đồng bộ nguồn. Không chuyển lại tiền.')
        result=response(flow,instruction)
        if flow.source_type!='gold_bill_deposit' and now.date()!=start.date() and result['status']!='success':
            result.update(status='review',message='Hóa đơn khác ngày; cần đối chiếu thủ công.')
        return result
