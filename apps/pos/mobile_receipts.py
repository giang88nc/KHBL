"""Read linked IN receipts without treating generated QR instructions as money."""
from collections import defaultdict
from decimal import Decimal
from django.db import connection
from django.db.models import Q
from .deposit_models import DepositMoneyOperation
from .models import MoneyFlowBankReceipt


def amounts_by_flow(flows):
    """{flow.pk: [số tiền CK đã xác nhận > 0]} — trang mobile hiện "đã nhận"."""
    result = receipts_by_flow(flows)
    return {f.pk: [v for v in result[f.pk].values() if v > 0] for f in flows}


def receipts_by_flow(flows):
    """{flow.pk: {khóa: số tiền}} — khóa là id bank_notifications (chuỗi); riêng KHCD là 'cd:<id cd_payments>'
    (khác không gian id, tách tiền tố để không trùng). CHECK BILL dùng khóa để biết khoản CK nào đã có chủ."""
    flow_ids = {f.pk for f in flows}
    legacy = {}
    by_source = {f.source_id: f for f in flows if f.source_system == 'KHBL'}
    for op in DepositMoneyOperation.objects.filter(trn_id__in=by_source, kind='bank_reconcile', status='done').order_by('id'):
        bank = (op.evidence or {}).get('bank') or {}
        if bank.get('id') and str(bank['id']).isdecimal() and bank.get('direction') == 'in':
            legacy[int(bank['id'])] = (by_source[op.trn_id].pk, bank.get('trans_amount'))
    if by_source and connection.vendor == 'mysql':
        with connection.cursor() as cur:
            cur.execute("SELECT id,bill_code_raw,trans_amount FROM bank_notifications WHERE direction='in' "
                        "AND is_check=1 AND bill_code_raw IN (" + ','.join(['%s'] * len(by_source))
                        + ') ORDER BY transaction_time,id', list(by_source))
            for pk, source, amount in cur.fetchall():
                legacy[pk] = (by_source[source].pk, amount)

    # is_check=1 giữ chỗ ngay cả khi KK chưa ghi xong. Nếu đã có biên nhận, chỉ sổ mới
    # quyết định chủ và số tiền, kể cả khi chủ nằm ngoài danh sách đang hiển thị.
    result = defaultdict(dict)
    receipts = MoneyFlowBankReceipt.objects.filter(
        Q(flow_id__in=flow_ids) | Q(notification_id__in=legacy)
    ).order_by('id').values_list('notification_id', 'flow_id', 'direction', 'status', 'amount')
    for pk, flow_id, direction, status, amount in receipts:
        legacy.pop(pk, None)
        if flow_id in flow_ids and direction == 'IN' and status == 'applied':
            result[flow_id][str(pk)] = amount
    for pk, (flow_id, amount) in legacy.items():
        result[flow_id][str(pk)] = Decimal(str(amount or 0))
    if connection.vendor == 'mysql':
        cd = {f.source_id: f for f in flows if f.source_system == 'KHCD'}
        if cd:
            with connection.cursor() as cur:
                cur.execute("SELECT id,log_id,amount FROM khj_cd.cd_payments WHERE channel='BANK' AND direction='IN' AND reconciliation_state IN ('MATCHED','RECONCILED','CONFIRMED') AND log_id IN (" + ','.join(['%s'] * len(cd)) + ') ORDER BY id', list(cd))
                for pk, log, amount in cur.fetchall():
                    result[cd[str(log)].pk]['cd:' + str(pk)] = Decimal(str(amount or 0))
    return result
