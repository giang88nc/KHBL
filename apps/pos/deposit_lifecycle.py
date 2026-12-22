"""Ba trạng thái độc lập; chỉ chiếu dữ liệu, không phát sinh giao dịch tiền."""
import datetime as dt
from decimal import Decimal
from django.utils import timezone

PROGRESS = {'waiting':'Phiếu mới','new':'Phiếu mới','ordering':'Đang đặt hàng',
            'crafting':'Thợ đang làm','ready':'Sẵn sàng','delivered':'Hoàn thành',
            'applied':'Hoàn thành','cancelled':'Hủy','shipping':'Đang giao',
            'partial':'Giao một phần','unknown':'Cần xác nhận tiến độ'}


def usage_datetime(value, clock=None):
    if not value:return None
    try:
        result=value if isinstance(value,dt.datetime) else dt.datetime.fromisoformat(str(value))
        if clock:
            result=dt.datetime.combine(result.date(),clock if isinstance(clock,dt.time) else dt.time.fromisoformat(str(clock)))
        return timezone.make_aware(result) if timezone.is_naive(result) else result
    except (ValueError,TypeError):
        return None


def bank_proof(plan, bank, status=None, *, direct_valid=None):
    """Latest declared CK and actually verified CK, never inferred from a cash remainder."""
    plan=plan or {}
    bank=Decimal(bank or 0)
    status=plan.get('bank_status','') if status is None else status
    declared=Decimal(plan.get('declared_bank',plan.get('initial_bank',plan.get('bank',bank))) or 0)
    required=max(declared,bank)
    if direct_valid:
        verified=bank
    elif direct_valid is False and plan.get('money_flow_in_v2') and bank and declared<=bank:
        # A plan flag cannot replace missing settlement evidence.
        verified=Decimal(0)
    elif 'verified_bank' in plan:
        verified=max(Decimal(0),min(bank,Decimal(plan['verified_bank'] or 0)))
    elif status=='matched':
        # Old reconciliation marked the initial declaration matched as a whole.
        verified=bank if 'declared_bank' in plan or plan.get('money_flow_in_v2') else required
    elif plan.get('money_flow_in_v2') and status in ('partial','waiting','none'):
        # A full UPDATE keeps the old verified allocation in CardPay until the next receipt.
        verified=bank if status=='partial' or 'declared_bank' in plan else Decimal(0)
    else:
        verified=Decimal(0)
    return required, max(Decimal(0),required-verified)


def project(row, plan=None):
    plan=plan if plan is not None else row.get('_lifecycle_plan',{})
    row['_lifecycle_plan']=plan
    bank=Decimal(row.get('CardPay') or 0)
    refunded=row.get('money_name') in ('Đã hoàn toàn bộ','Đã hoàn')
    status=row.get('bank_status',plan.get('bank_status',''))
    required,due=bank_proof(plan,bank,status,direct_valid=row.get('direct_valid'))
    row['bank_due']=Decimal(0) if refunded else due
    row['bank_verified']=Decimal(0) if refunded else max(Decimal(0),required-due)
    # The draft invoice reserves a valid receipt, it does not invalidate its cash proof.
    evidence=row.get('money_confirmed',False) or (row.get('settlement_valid') and row.get('Status')=='P')
    waiting=due and status in ('waiting','partial') and plan.get('money_flow_in_v2') and 'declared_bank' in plan
    inconsistent = status=='matched' and bool(due) and bool(plan.get('money_flow_in_v2'))
    warning=not refunded and ((not evidence and not waiting) or status=='review' or inconsistent)
    if warning and not evidence:
        row['bank_verified']=Decimal(0)
        row['bank_due']=required
    row['financial_warning']=warning
    row['money_status']='refunded' if refunded else 'pending' if due or warning or row.get('Status')=='W' else 'received'
    row['money_status_name']={'refunded':'Đã hoàn','pending':'Chờ đối soát','received':'Đã thu'}[row['money_status']]
    cash=Decimal(row.get('CashPay') or 0)
    method='TM + CK' if cash>0 and bank>0 else 'CK' if bank>0 else 'TM' if cash>0 else ''
    if row['money_status']=='received':
        row['payment_label']=('Đã thu '+method).strip()
    elif warning:
        row['payment_label']='Cần xác minh CK' if required else 'Cần xác minh'
    elif row['bank_due']:
        row['payment_label']='Chờ đối soát CK'
    else:
        row['payment_label']=row['money_status_name']
    row['progress_name']=PROGRESS.get(row.get('fulfilment'),'Cần xác nhận tiến độ')
    row['application_status']='applied' if row.get('application_applied') else 'review' if row.get('application_links') or row.get('application_changes') else 'used' if row.get('fulfilment') in ('delivered','applied') else 'cancelled' if plan.get('application_status')=='cancelled' else 'unused'
    row['application_name']={'applied':'Đã áp dụng','cancelled':'Hủy áp dụng','unused':'Chưa áp dụng','used':'Đã sử dụng','review':'Chờ xác minh'}[row['application_status']]
    invoice_dates=[usage_datetime(link.get('invoice_date'),link.get('invoice_time')) for link in row.get('application_links',[]) if link.get('Status')=='C']
    row['used_at']=max((stamp for stamp in invoice_dates if stamp),default=None) if row.get('application_links') else usage_datetime(row.get('delivered_at')) if row['application_status']=='used' else None
    return row
