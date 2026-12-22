"""Chuẩn hóa chỉ dẫn CASH/BANK và QR cho sổ dòng tiền GĐ2."""
import base64
from io import BytesIO
from decimal import Decimal, InvalidOperation
from django.db import IntegrityError, transaction
from django.utils import timezone

import segno

from . import vietqr
from .models import MoneyFlow, MoneyFlowPayment


TOPUP_PREFIX='deposit:'


def is_topup(qr):
    """Only a reference reserved by this application can extend a deposit across dates."""
    code=qr.transfer_content
    return (len(code)==12 and code.isascii() and code.isdigit() and
            qr.qr_key==TOPUP_PREFIX+code and code.startswith(timezone.localdate(qr.created_at).strftime('%y%m%d')))


def current_instruction(flow, qr):
    if flow.source_type!='gold_bill_deposit':
        return qr.transfer_content==transfer_content(flow)
    if not qr.transfer_content.startswith(timezone.localdate().strftime('%y%m%d')):
        return False
    return is_topup(qr) or qr.transfer_content==transfer_content(flow)


def bill_variants(code):
    return {code,f'{code[:2]}-{code[2:4]}-{code[4:6]}-{code[6:]}'}


def topup_reference(day):
    """Preview only. The unique qr_key reserves the number atomically on POST."""
    from .models import GoldBill
    prefix=day.strftime('%y%m%d')
    last=MoneyFlowPayment.objects.filter(qr_key__startswith=TOPUP_PREFIX+prefix).order_by('qr_key').values_list('qr_key',flat=True).first()
    first=int(last[-6:])-1 if last else 999999
    for n in range(first,899999,-1):
        code=prefix+f'{n:06d}'
        variants=bill_variants(code)
        if not (GoldBill.all_objects.filter(target='kk',bill_code__in=variants).exists() or
                MoneyFlow.objects.filter(source_system='KHBL',source_bill_code__in=variants).exists()):
            return code
    raise ValueError('Hết số tham chiếu bổ sung trong ngày. Cần đối chiếu trước khi tạo QR.')


def instruction_content(flow, received):
    code=transfer_content(flow)
    if needs_topup_reference(flow,received):
        return topup_reference(timezone.localdate())
    return code


def needs_topup_reference(flow,received):
    return flow.source_type=='gold_bill_deposit' and bool(received or flow.business_date!=timezone.localdate()
            or 'declared_bank' in (flow.source_snapshot or {}))


def deposit_bank_due(flow,received):
    if flow.source_type!='gold_bill_deposit':
        return None
    from .models import GoldBill
    plan=GoldBill.all_objects.values_list('payment_plan',flat=True).get(target='kk',trn_id=flow.source_id) or {}
    outstanding=Decimal(plan.get('declared_bank',plan.get('initial_bank',0)) or 0)-received
    return outstanding if outstanding>0 else None


def account_received(flow, bank_code, bank_account):
    from .pawn_bank_reconcile import same_bank
    return sum((r.amount for r in flow.bank_receipts.filter(status='applied', bank_account=bank_account)
                if same_bank(r.evidence.get('bank_name', ''), bank_code)), Decimal(0))


def refresh_verified_instructions(flow):
    """Only applied evidence can complete QR; keep completed history immutable."""
    received = sum((r.amount for r in flow.bank_receipts.filter(status='applied')), Decimal(0))
    for qr in MoneyFlowPayment.objects.filter(flow=flow, method='BANK', status__in=['ready', 'superseded']):
        if flow.source_type=='gold_bill_deposit' and is_topup(qr):
            covered=sum((r.amount for r in flow.bank_receipts.filter(status='applied',direction='IN',
                        bill_code=qr.transfer_content,bank_account=qr.bank_account)),Decimal(0))>=qr.amount
        else:
            covered = (account_received(flow, qr.bank_code, qr.bank_account) >= qr.received_account_before + qr.amount
                       if qr.received_account_before is not None else received >= qr.received_before + qr.amount)
        if covered and qr.amount > 0:
            MoneyFlowPayment.objects.filter(pk=qr.pk, status__in=['ready', 'superseded']).update(
                status='success', active_key=None, updated_at=timezone.now())


class DuplicateInstruction(ValueError):
    def __init__(self, bank_account, amount, ids):
        self.qr_ids = ids
        money = format(amount, ',.0f').replace(',', '.')
        super().__init__(f'QR {bank_account} - {money} Đang chờ xác minh. Mở lại QR để đối soát.')


def check_duplicate_instruction(flow, bank_code, bank_account, amount, *, exclude_id=None):
    # Scope to the same invoice: another bill has a different transfer reference.
    from .pawn_bank_reconcile import same_bank
    ids = []
    for qr in MoneyFlowPayment.objects.filter(flow=flow, method='BANK', bank_account=bank_account, amount=amount):
        if flow.source_type=='gold_bill_deposit' and not current_instruction(flow,qr):
            continue
        if qr.pk != exclude_id and same_bank(qr.bank_code, bank_code) and qr.status != 'success':
            ids.append(qr.pk)
    if ids:raise DuplicateInstruction(bank_account, amount, ids)


@transaction.atomic
def reopen_instruction(flow, instruction_id, user):
    """Explicit POST: resume an eligible saved QR without regenerating its payload."""
    from .money_in import check_source
    from .models import MoneyFlowSourceWrite
    from django.shortcuts import get_object_or_404
    flow = MoneyFlow.objects.select_for_update().get(pk=flow.pk)
    qr = get_object_or_404(MoneyFlowPayment, pk=instruction_id, flow=flow, method='BANK')
    if flow.direction != 'IN' or flow.is_void or qr.status == 'cancelled':
        raise ValueError('QR không còn hợp lệ.')
    if qr.status == 'success':
        return qr
    check_source(flow, creating=True)
    if not current_instruction(flow,qr):
        raise ValueError('Mã chuyển khoản không khớp phiếu hoặc đã qua ngày. Tạo QR mới cho khoản còn lại.')
    if MoneyFlowSourceWrite.objects.filter(flow=flow,status='pending').exists():
        raise ValueError('Đang đồng bộ chứng từ; vui lòng thử lại sau.')
    received = sum((r.amount for r in flow.bank_receipts.filter(status='applied')), Decimal(0))
    if qr.amount <= 0 or qr.amount > flow.expected_amount-received:
        raise ValueError('Số tiền QR vượt phần còn lại của phiếu.')
    refresh_verified_instructions(flow)
    qr.refresh_from_db()
    if qr.status == 'success':return qr
    check_duplicate_instruction(flow, qr.bank_code, qr.bank_account, qr.amount, exclude_id=qr.pk)
    MoneyFlowPayment.objects.filter(flow=flow,method='BANK',status='ready').exclude(pk=qr.pk).update(status='superseded',active_key=None)
    if qr.status != 'ready':
        qr.status = 'ready'
        qr.active_key = f'in:{flow.pk}'
        qr.updated_by = getattr(user,'username','')
        qr.save(update_fields=['status','active_key','updated_by','updated_at'])
    return qr


def channel_amount(flow, method):
    if method == MoneyFlowPayment.CASH:
        return flow.cash_amount
    # Trên app IN, phương thức được chọn trước khi khách quét. Với chứng từ cũ
    # chưa tách BANK, dùng toàn bộ số phải thu nhưng không sửa phân bổ ở nguồn.
    if flow.direction == MoneyFlow.IN and flow.bank_amount <= 0:
        return flow.expected_amount
    return flow.bank_amount


def transfer_content(flow):
    if flow.source_system == 'KHCD' and flow.source_type == 'cd_loan_log':
        from .payment_reference import pawn_reference
        return pawn_reference(flow.business_date, flow.source_group_id, flow.source_id)
    raw = flow.source_bill_code or f"{flow.source_system}{flow.source_id}"
    if flow.source_system == 'KHBL' and flow.source_type == 'gold_bill_deposit':
        from .models import GoldBill
        from .ma_chung_tu_ck import gon
        # Resolve old projections by their stable TrnID; never issue another TDC QR.
        bill = GoldBill.all_objects.only('bill_code','trn_date').get(target='kk', trn_id=flow.source_id)
        raw = gon(bill.bill_code)
        if not bill.trn_date or len(raw) != 12 or not raw.isdigit() or not raw.startswith(bill.trn_date.strftime('%y%m%d')):
            raise ValueError('Phiếu cọc chưa có BillCode 12 số hợp lệ; cần đồng bộ số phiếu trước khi tạo QR.')
    if flow.direction == MoneyFlow.IN:
        return ''.join(c for c in raw if c.isalnum())[:25]
    return "".join(c for c in raw if c.isalnum() or c in " -").strip()[:25]


def validate_split(total, bank, cash):
    try:
        bank, cash = Decimal(str(bank)), Decimal(str(cash))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('Số tiền không hợp lệ.')
    if not bank.is_finite() or not cash.is_finite() or bank <= 0 or cash < 0:
        raise ValueError('Tiền CK phải lớn hơn 0, tiền mặt không được âm.')
    if bank != bank.to_integral_value() or cash != cash.to_integral_value() or bank + cash != total:
        raise ValueError('CK + tiền mặt phải bằng tổng phiếu, theo đồng nguyên.')
    return bank, cash


def outgoing_bank(flow):
    snap = flow.source_snapshot or {}
    bank = snap.get("bank_snapshot") or {}
    return {
        "bank_code": snap.get("bank_code") or bank.get("bank_code") or bank.get("bank") or bank.get("bin") or "",
        "bank_account": snap.get("bank_account") or bank.get("bank_account") or bank.get("account") or bank.get("account_no") or "",
        "bank_owner": snap.get("bank_owner") or bank.get("bank_owner") or bank.get("owner") or bank.get("account_name") or "",
    }


def qr_image(payload):
    buf = BytesIO()
    segno.make(payload, error="m").save(buf, kind="png", scale=7, border=4)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@transaction.atomic
def save_instruction(flow, method, user, *, company_bank=None, bank_code="",
                     bank_account="", bank_owner="", custom_bank=None, custom_cash=None, note=None):
    import uuid
    from .models import MoneyFlowSourceWrite
    flow=MoneyFlow.objects.select_for_update().get(pk=flow.pk)
    if flow.is_void:raise ValueError('Dòng tiền đã vô hiệu lực.')
    in_bank=flow.direction=='IN' and method=='BANK'
    received=sum((r.amount for r in flow.bank_receipts.filter(status='applied')),Decimal(0)) if in_bank else Decimal(0)
    if in_bank:
        from .money_in import check_source, import_verified_deposit_receipts
        check_source(flow,creating=True)
        if MoneyFlowSourceWrite.objects.filter(flow=flow,status='pending').exists():
            raise ValueError('Đang đồng bộ chứng từ đã nhận; không tạo lại QR hoặc chuyển lại tiền.')
        if flow.source_type=='gold_bill_deposit':
            import_verified_deposit_receipts(flow)
            received=sum((r.amount for r in flow.bank_receipts.filter(status='applied')),Decimal(0))
        if not company_bank:raise ValueError('Chưa chọn tài khoản nhận.')
        bank_code=company_bank.get('bank_bin') or ''
        bank_account=company_bank.get('bank_number') or ''
        bank_owner=company_bank.get('bank_user') or ''
        bank_name=company_bank.get('bank_name') or vietqr.bank_ten(bank_code)
        content=instruction_content(flow,received)
        if note is not None and str(note).replace('-','').replace(' ','')!=content:
            raise ValueError('Nội dung chuyển khoản phải giữ nguyên mã phiếu chuẩn hóa.')
        try:
            amount=Decimal(str(custom_bank)) if custom_bank is not None else (
                deposit_bank_due(flow,received) or flow.expected_amount-received)
        except InvalidOperation:raise ValueError('Số tiền không hợp lệ.')
    else:
        amount=channel_amount(flow,method)
        bank_name=vietqr.bank_ten(bank_code)
        content=transfer_content(flow) if method=='BANK' else ''
    if not amount.is_finite() or amount<=0 or amount!=amount.to_integral_value():raise ValueError('Số tiền phải là đồng nguyên và lớn hơn 0.')
    existing=None if in_bank else MoneyFlowPayment.objects.filter(flow=flow,method=method).first()
    if in_bank:
        refresh_verified_instructions(flow)
        check_duplicate_instruction(flow, bank_code, bank_account, amount)
        validate_split(flow.expected_amount-received,amount,custom_cash if custom_cash is not None else flow.expected_amount-received-amount)
        # Retain old QR payloads/accounts for late transfers; only one active instruction.
        MoneyFlowPayment.objects.filter(flow=flow,method=method,status='ready').update(status='superseded',active_key=None)
        if flow.service=='DEPOSIT':
            from .models import GoldBill
            from .deposit_models import DepositMoneyOperation
            if DepositMoneyOperation.objects.filter(trn_id=flow.source_id,kind='bank_reconcile',status__in=['running','queued']).exists():
                raise ValueError('Bộ đối soát cọc cũ đang chạy; thử lại sau khi kết thúc.')
            bill=GoldBill.all_objects.select_for_update().only('payment_plan','fulfilment','status','is_del').get(target='kk',trn_id=flow.source_id)
            if bill.is_del or bill.status in ('C','D') or bill.fulfilment in ('delivered','applied','cancelled'):
                raise ValueError('Phiếu cọc đã đóng. Không tạo QR mới.')
            plan=bill.payment_plan or {}
            if plan.get('bank_status')=='review' or plan.get('application_status')=='applied':
                raise ValueError('Phiếu đã sử dụng hoặc cần xác minh chứng từ trước khi tạo QR.')
            if (plan.get('bank_status')=='matched' and plan.get('money_flow_in_v2')
                    and (received!=flow.bank_amount or received<Decimal(plan.get('declared_bank') or 0))):
                raise ValueError('CK đã xác minh thiếu bằng chứng ngân hàng. Kiểm tra trước khi tạo QR.')
            # A QR declares intent only. Never count it as a bank receipt or lower a previous declaration.
            declared=max(received+amount,Decimal(plan.get('declared_bank',plan.get('initial_bank',0)) or 0))
            if declared>flow.expected_amount:
                raise ValueError('Tiền CK đã khai vượt tổng phiếu. Kiểm tra lại trước khi tạo QR.')
            bill.payment_plan={**plan,'money_flow_in_v2':True,'reconcile_enabled':False,
                'declared_bank':str(declared),'declared_cash':str(flow.expected_amount-declared),
                'verified_bank':str(received),'bank_status':'partial' if received else 'waiting',
                'bank_message':'Đang chờ xác minh chuyển khoản.'}
            bill.save(update_fields=['payment_plan','updated_at'])
            from .deposit_workspace import invalidate
            transaction.on_commit(lambda: invalidate('kk'))
    values=dict(amount=amount,received_before=received,status='ready',updated_by=getattr(user,'username','') or '',
                bank_code=bank_code if method=='BANK' else '',bank_name=bank_name if method=='BANK' else '',
                bank_account=bank_account if method=='BANK' else '',bank_owner=bank_owner if method=='BANK' else '',
                transfer_content=content,qr_payload=vietqr.payload(bank_code,bank_account,amount,content,bank_owner,exact_amount=True) if method=='BANK' else '')
    if in_bank:
        topup=flow.source_type=='gold_bill_deposit' and content!=transfer_content(flow)
        key=TOPUP_PREFIX+content if topup else uuid.uuid4().hex
        try:
            qr=MoneyFlowPayment.objects.create(flow=flow,method=method,qr_key=key,active_key=f'in:{flow.pk}',
                received_account_before=account_received(flow, bank_code, bank_account),
                created_by=getattr(user,'username','') or '',**values)
        except IntegrityError:
            if not topup:raise
            raise ValueError('Mã CK vừa được cấp cho phiếu khác. Tạo lại QR để nhận mã mới.') from None
        if topup and not is_topup(qr):
            raise ValueError('Đã qua ngày. Tạo lại QR cho khoản còn lại.')
        return qr
    if existing:
        for k,v in values.items():setattr(existing,k,v)
        existing.save(update_fields=[*values,'updated_at']);return existing
    return MoneyFlowPayment.objects.create(flow=flow,method=method,created_by=getattr(user,'username','') or '',**values)
