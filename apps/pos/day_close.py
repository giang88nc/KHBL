"""Kiểm kê cuối ngày: lưu số thực tế trong KHBL, số sổ sách chỉ đọc từ KK."""
import datetime as dt
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.pmv import money as M
from . import services as S
from .models import DayCloseInventory
from .day_close_gold_sync import queue_gold, sync_gold_inventory

AGES = ('610', '980', '9999', 'bk')
GOLD_AGES = {'D18K': '610', 'D24K': '980', 'D9999': '9999', 'DSJC': '9999', 'SJC': '9999', 'DBK': 'bk'}
GROUPS = (('18k', 'Dẻ 18K', ('610',)), ('24k', 'Dẻ 24K', ('980', '9999')), ('bk', 'BK', ('bk',)))
FIELDS = (("cash", "Tiền mặt", "₫", 0), ("bank", "Tiền CK", "₫", 0)) + tuple(
    (f'{source}_{group}', f'{label} · {name}', 'gram' if group == 'bk' else 'chỉ', 3)
    for source, label in (('exchange', 'Vàng đổi'), ('purchase', 'Vàng thâu')) for group, name, _ in GROUPS)
RETAIL_FIELDS = (('retail_counted', 'Kỳ này TT', '₫', 0), ('retail_opening', 'Tiền mặt kỳ trước', '₫', 0)) + FIELDS[1:2]
CARD_FIELDS = (('retail_till', 'Tiền tủ', '₫', 0), ('retail_sales', 'Tiền bán', '₫', 0), ('retail_change', 'Tiền thối', '₫', 0))
GOLD_FIELDS = FIELDS[2:]
PAWN_FIELDS = (('pawn_counted', 'Kỳ này TT', '₫', 0), ('pawn_opening', 'Tiền mặt kỳ trước', '₫', 0))
TOTALS = (('total_18k', 'Dẻ 18K', ('exchange_18k', 'purchase_18k'), ''),
          ('total_24k', 'Dẻ 24K', ('exchange_24k', 'purchase_24k'), ''))


def grouped_actual(actual):
    result = dict(actual)
    for source in ('exchange', 'purchase'):
        for group, _, ages in GROUPS:
            key = f'{source}_{group}'
            if key not in result:
                values = [actual.get(f'{source}_{age}') for age in ages]
                if all(v not in (None, '') for v in values):
                    result[key] = format(sum((M.dec(v) for v in values), M.D0), 'f')
    if result.get('gold_units_version') != 2:
        for source in ('exchange', 'purchase'):
            key = f'{source}_bk'
            if result.get(key) is not None:
                result[key] = format(M.dec(result[key]) * 100, 'f')
        result['gold_units_version'] = 2
    return result


def gold_breakdown(rows):
    """Group gross scrap weight (gold + stones + loss); gold in chi, BK in grams."""
    result = {age: M.D0 for age in AGES}
    result['other'] = M.D0
    for row in rows:
        age = GOLD_AGES.get(str(row.get('ma') or '').strip().upper(), 'other')
        result[age] += M.dec(row.get('ly')) / (1 if age == 'bk' else 100)
    return result


STAT_TYPES = (('sale', 'Bán'), ('purchase', 'Thâu'), ('deposit', 'Cọc'))


def retail_statistics(bills, purchases, refunds=()):
    """Dòng tiền sổ sách; cọc cấn trên HĐ không phải khoản thu mới lần hai.
    refunds = phiếu cọc HOÀN trong ngày (hoan_coc_trong_ngay) → tiền RA ở dòng Cọc, đúng TM/CK lúc thu."""
    result = {f'retail_stat_{kind}_{key}': M.D0
              for kind, _ in STAT_TYPES
              for key in ('count', 'cash_count', 'cash_in', 'cash_out', 'bank_in', 'bank_out')}

    def add(kind, cash, bank):
        prefix = f'retail_stat_{kind}_'
        result[prefix + 'count'] += 1
        if cash != 0:
            result[prefix + 'cash_count'] += 1
        for method, value in (('cash', cash), ('bank', bank)):
            result[prefix + method + ('_in' if value >= 0 else '_out')] += abs(value)

    for bill in bills:
        kind = 'deposit' if bill.get('source_type') == 'DEPOSIT' else 'sale'
        add(kind, M.dec(bill.get('cash')), M.dec(bill.get('card')))
    for refund in refunds:
        add('deposit', -abs(M.dec(refund.get('cash'))), -abs(M.dec(refund.get('card'))))
    for purchase in purchases:
        # KK lưu CardPay phiếu thâu là số âm; nguồn cũ có thể lưu dương.
        bank_out = abs(M.dec(purchase.get('CardPay')))
        add('purchase', bank_out - M.dec(purchase.get('TotalAmount')), -bank_out)
    return result


def statistics_context(book):
    if not book or 'retail_stat_sale_count' not in book:
        return None
    rows = []
    for kind, label in STAT_TYPES:
        row = {key: book[f'retail_stat_{kind}_{key}']
               for key in ('count', 'cash_in', 'cash_out', 'bank_in', 'bank_out')}
        row.update(label=label, cash=row['cash_in'] - row['cash_out'],
                   bank=row['bank_in'] - row['bank_out'])
        row['incoming'] = row['cash_in'] + row['bank_in']
        row['outgoing'] = row['cash_out'] + row['bank_out']
        row['net'] = row['incoming'] - row['outgoing']
        rows.append(row)
    totals = {key: sum((r[key] for r in rows), M.D0)
              for key in ('count', 'cash_in', 'cash_out', 'bank_in', 'bank_out', 'cash', 'bank', 'net')}
    ck = None
    if 'retail_stat_ck_in' in book:
        ck = dict(label='Tiền CK', count=book['retail_stat_ck_count'],
                  incoming=book['retail_stat_ck_in'], outgoing=book['retail_stat_ck_out'])
        ck['net'] = ck['incoming'] - ck['outgoing']
    cash_in = totals['cash_in'] + book.get('pawn_stat_cash_in', M.D0)
    cash_out = totals['cash_out'] + book.get('pawn_stat_cash_out', M.D0)
    cash_count = sum((book.get(f'retail_stat_{kind}_cash_count', M.D0) for kind, _ in STAT_TYPES), M.D0) + book.get('pawn_stat_cash_count', M.D0)
    payment_rows = [dict(label='Tiền mặt', count=cash_count, incoming=cash_in, outgoing=cash_out, net=cash_in-cash_out)]
    if ck is not None:
        payment_rows.append(ck)
    payment_totals = {key: sum((r[key] for r in payment_rows), M.D0) for key in ('count', 'incoming', 'outgoing', 'net')} if ck is not None else None
    return dict(rows=rows, totals=totals, ck=ck, payment_rows=payment_rows, payment_totals=payment_totals,
                cash_ss=totals['net'] - ck['net'] if ck is not None else None,
                incoming=totals['cash_in'] + totals['bank_in'], outgoing=totals['cash_out'] + totals['bank_out'])


def bank_day_totals(day):
    """Tất cả báo ngân hàng IN/OUT; không giới hạn nghiệp vụ hay tài khoản active."""
    from .transfers import query
    rows = query(
        "SELECT direction, COUNT(*) count, SUM(ABS(COALESCE(trans_amount,0))) amount "
        "FROM bank_notifications WHERE transaction_time >= %s AND transaction_time < %s "
        "AND direction IN ('in','out') GROUP BY direction",
        [day.isoformat(), (day + dt.timedelta(days=1)).isoformat()])
    result = dict(retail_stat_ck_count=M.D0, retail_stat_ck_in=M.D0, retail_stat_ck_out=M.D0)
    for row in rows:
        result['retail_stat_ck_count'] += M.dec(row['count'])
        result['retail_stat_ck_' + row['direction']] += M.dec(row['amount'])
    return result


def book_values(client, day):
    from .check_bill import hd_trong_ngay, thieu_tien_mat
    end = (day + dt.timedelta(days=1)).isoformat()
    args = (day.isoformat(), end)
    rows = hd_trong_ngay(client, day)
    giu_tien_vao_da_hoan(client, rows)
    cash = sum((r['cash'] for r in rows if r['cash'] > 0), M.D0) + thieu_tien_mat(rows)['tra_khach']
    bank = sum((r['card'] for r in rows if r['card'] > 0), M.D0)
    exchange = client.query(
        "SELECT s.GoldCode ma, SUM(ISNULL(s.GoldWeight,0)+ISNULL(s.DiamondWeight,0)+ISNULL(s.Dirty,0)) ly FROM TRN_RT_BUYSELL_BUYGOLD s WITH (NOLOCK) "
        "JOIN TRN_RT_BUYSELL b WITH (NOLOCK) ON b.TrnID=s.TrnID "
        "WHERE b.IsDel='0' AND b.Status='C' AND b.CreatedDate >= ? AND b.CreatedDate < ? GROUP BY s.GoldCode", args)
    purchase = client.query(
        "SELECT GoldCode ma, SUM(ISNULL(GoldWeight,0)+ISNULL(DiamondWeight,0)+ISNULL(Dirty,0)) ly FROM TRN_RT_BUYGOLD WITH (NOLOCK) "
        "WHERE IsDel='0' AND Status='C' AND CreatedDate >= ? AND CreatedDate < ? GROUP BY GoldCode", args)
    purchases = client.query(
        "SELECT TotalAmount, ISNULL(CardPay,0) CardPay FROM TRN_RT_BUYGOLD WITH (NOLOCK) "
        "WHERE IsDel='0' AND Status='C' AND CreatedDate >= ? AND CreatedDate < ?", args)
    result = {'cash': cash, 'bank': bank}
    result.update(retail_statistics(rows, purchases, hoan_coc_trong_ngay(client, day)))
    for source, rows in (('exchange', exchange), ('purchase', purchase)):
        values = gold_breakdown(rows)
        result.update({f'{source}_{age}': value for age, value in values.items()})
        for group, _, ages in GROUPS:
            result[f'{source}_{group}'] = sum((values[age] for age in ages), M.D0)
    return result


# Hành động LUÔN đưa phiếu ra khỏi trạng thái hủy (dù không ghi tên tình trạng mới).
_RA_KHOI_HUY = {'progress': 'progress',     # deposit_operations · Tiến độ món: đặt lại fulfilment, xóa chính sách hủy
                'money_apply': 'applied',   # ban_coc · cọc đã cấn vào hóa đơn
                'delete': 'deleted'}        # deposits.don_sau_khi_xoa · KK có thể cấp lại TrnID cho phiếu khác


def _tien_do_su_kien(action, data, yeu_cau=None):
    """(trước, sau): tình trạng Đặt hàng 1 sự kiện ghi nhận. sau=None → sự kiện không đổi tình trạng; trước=None → không rõ.
    Nơi ghi (rà 23/12/2026):
    · deposit_operations: 'cancel' (before.state, after.policy) · 'progress' Tiến độ món (luôn bỏ hủy)
    · deposit_editing.save_direct: 'edit_info' (before.progress → after.progress), cùng giao dịch lưu tình trạng
    · deposits: 'create'/'edit_info' (progress) cùng giao dịch · 'update_requested' (progress) CHỈ là yêu cầu —
      tình trạng đổi khi 'update_synced' kind='full' thành công (deposit_update_sync.execute); yeu_cau = {sync: progress}
    · deposit_completion: 'completion_sync' (after là chuỗi) · ban_coc: 'money_apply' (có hoa_don) · deposits: 'delete'."""
    data = data if isinstance(data, dict) else {}
    before, after = data.get('before'), data.get('after')
    if action == 'money_apply' and not data.get('hoa_don'):
        return None, None       # deposit_money.log_event: đổi trạng thái thao tác cấn — tự nó không đổi tình trạng
    if action in _RA_KHOI_HUY:
        return None, _RA_KHOI_HUY[action]
    if action == 'cancel':
        policy = after.get('policy') if isinstance(after, dict) else ''
        truoc = before.get('state') if isinstance(before, dict) else None
        return (None if truoc in (None, '', 'cancelled') else str(truoc)), 'cancel_' + (policy or 'keep')
    if action == 'update_requested':
        return None, None
    if action == 'update_synced':
        if isinstance(after, dict) and after.get('progress'):     # nếu bộ ghi có ghi trước/sau thật thì dùng luôn
            truoc = before.get('progress') if isinstance(before, dict) else None
            return (str(truoc) if truoc else None), str(after['progress'])
        p = (yeu_cau or {}).get(data.get('sync')) if data.get('kind') == 'full' else None
        # deposit_update_sync gọi set_progress với work thiếu 'fulfilment' → 'new' trên phiếu đang hủy (món không đổi)
        # bị bỏ qua, phiếu VẪN hủy; nếu món đổi thì phiếu ra khỏi hủy và không còn là ứng viên nữa.
        return None, (None if p == 'new' else p)
    if action == 'completion_sync':
        return None, (after if isinstance(after, str) and after else None)
    if isinstance(after, dict) and after.get('progress'):
        truoc = before.get('progress') if isinstance(before, dict) else None
        return (str(truoc) if truoc else None), str(after['progress'])
    if isinstance(data.get('progress'), str) and data['progress']:
        return None, data['progress']
    return None, None


def ngay_hoan_coc(target, trn_ids):
    """{TrnID: ngày (giờ VN) LẦN CUỐI chuyển sang "Đã hủy - hoàn cọc"} theo sổ sự kiện Đặt hàng.
    Chuyển = sự kiện ghi sau là hoàn cọc mà TRƯỚC đó chưa phải hoàn cọc (ưu tiên 'trước' ghi trong sự kiện, không có thì
    theo diễn tiến đã đọc) → sửa lại phiếu đang hoàn cọc không dời ngày; bỏ hủy rồi hủy lại lấy ngày mới.
    Phiếu đã bỏ hủy / đổi sang không hoàn cọc / bị xóa sau đó → không có trong kết quả.
    GĐ chốt 23/12/2026 — "NGÀY HỦY SAU CÙNG": bỏ hủy ở ngày SAU rồi hủy lại → dòng RA chuyển sang ngày hủy cuối
    (ngày hủy cũ không còn dòng RA; ngày bỏ hủy không ghi gì) — test bo_huy_bang_tien_do_mon_xoa_can_coc_roi_huy_lai_lay_ngay_moi.
    Từ 23/12/2026 01:45 update_synced (UPDATE đầy đủ) ghi trước/sau. Sự kiện cũ hơn không có: 'Phiếu mới' vừa đổi món
    trên phiếu đang hủy khi đó coi như vẫn hủy; hủy lại cũng bằng UPDATE đầy đủ thì giữ ngày hủy cũ."""
    from .deposit_models import DepositEvent
    qs = DepositEvent.objects.filter(trn_id__in=list(trn_ids))
    if isinstance(target, str) and target:
        qs = qs.filter(target=target)
    trang, ngay, yeu_cau = {}, {}, {}
    for t, action, data, luc in qs.order_by('created_at', 'id').values_list('trn_id', 'action', 'data', 'created_at'):
        if action == 'update_requested' and isinstance(data, dict) and data.get('progress'):
            yeu_cau[data.get('sync')] = data['progress']
        truoc, sau = _tien_do_su_kien(action, data, yeu_cau)
        if sau is None:
            continue
        if sau == 'cancel_refund':
            if (truoc if truoc is not None else trang.get(t)) != 'cancel_refund':
                ngay[t] = timezone.localtime(luc).date()
        else:
            ngay.pop(t, None)
        trang[t] = sau
    return ngay


def hoan_chinh_thuc_sau_ngay_lap(target, rows):
    """{TrnID: DepositMoneyOperation} cho dòng phiếu cọc KK đã về W 0/0 vì thao tác "Hoàn cọc" chính thức
    (deposit_money kind=refund) làm XONG ở ngày SAU ngày lập. Hoàn trong chính ngày lập → không có (vào/ra cùng 0)."""
    def ngay(x):
        return timezone.localtime(x).date()
    can = [r for r in rows if r.get('source_type') == 'DEPOSIT' and r.get('kk_status') == 'W' and r.get('lap_luc')
           and not r['cash'] and not r['card']]
    if not can:
        return {}
    from .deposit_models import DepositMoneyOperation
    ops = DepositMoneyOperation.objects.filter(kind='refund', status='done', trn_id__in=[r['trn_id'] for r in can])
    if isinstance(target, str) and target:
        ops = ops.filter(target=target)
    cuoi = {op.trn_id: op for op in ops.order_by('id')}
    kq = {}
    for r in can:
        op = cuoi.get(r['trn_id'])
        if op and op.created_at >= r['lap_luc'] and ngay(op.completed_at or op.created_at) > ngay(r['lap_luc']):
            kq[r['trn_id']] = op
    return kq


def giu_tien_vao_da_hoan(client, rows):
    """Ngày lập cọc giữ tiền VÀO như lúc thu dù sau đó phiếu Hủy cọc · hoàn cọc đã làm "Hoàn cọc" chính thức
    (KK xóa TM/CK) — đối xứng với dòng RA ở ngày hủy (hoan_coc_trong_ngay). Sửa tại chỗ các dòng rows."""
    can = [r for r in rows if r.get('source_type') == 'DEPOSIT' and r.get('kk_status') == 'W' and not r['cash'] and not r['card']]
    if not can:
        return
    from .check_bill import coc_da_huy
    huy = coc_da_huy(client, can)
    ops = hoan_chinh_thuc_sau_ngay_lap(getattr(client, 'target', None), [r for r in can if huy.get(r['trn_id']) == 'refund'])
    for r in can:
        op = ops.get(r['trn_id'])
        if op:
            r['cash'], r['card'] = M.dec(op.cash), M.dec(op.bank)


def hoan_coc_trong_ngay(client, day):
    """Phiếu cọc HOÀN trong ngày `day` — Chốt ngày "THEO NGÀY HỦY" (GĐ chốt 22/12/2026):
    · ngày lập cọc vẫn tính tiền vào như cũ (hd_trong_ngay);
    · phiếu Hủy cọc "hoàn cọc" → ngày hủy ghi tiền RA đúng TM/CK lúc thu (hủy cùng ngày thì vào/ra bù nhau);
    · "không hoàn cọc" → không ghi gì (tiền vẫn ở két / ngân hàng).
    Cùng quy tắc nhận diện hủy với CHECK BILL (check_bill.coc_da_huy: khớp mã HĐ, đúng đích, KK đã dùng cọc → không hủy).
    Số tiền lấy từ KK (CashPay/CardPay). Thao tác "Hoàn cọc" chính thức (deposit_money kind=refund) xóa TM/CK của phiếu
    trên KK (về W, 0/0): làm xong SAU ngày lập → cả ngày lập (giu_tien_vao_da_hoan) lẫn ngày hủy lấy số ở chứng từ
    thao tác; xong trong chính ngày lập → cả vào lẫn ra đều 0."""
    from .check_bill import COT, _dong, coc_da_huy
    from .deposit_models import DepositEvent
    from .models import DepositOrderState
    target = getattr(client, 'target', None)
    qs = DepositOrderState.objects.filter(fulfilment='cancelled', cancellation_policy='refund')
    if isinstance(target, str) and target:
        qs = qs.filter(target=target)
    ung_vien = list(qs.values_list('trn_id', flat=True))
    if not ung_vien:
        return []
    dau = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
    ev = DepositEvent.objects.filter(trn_id__in=ung_vien, created_at__gte=dau, created_at__lt=dau + dt.timedelta(days=1))
    if isinstance(target, str) and target:
        ev = ev.filter(target=target)
    co_su_kien = set(ev.values_list('trn_id', flat=True))
    if not co_su_kien:
        return []
    ids = sorted(t for t, d in ngay_hoan_coc(target, co_su_kien).items() if d == day)
    if not ids:
        return []
    rows = [_dong(r) for r in client.query(
        "SELECT " + COT + "WHERE b.source_type='DEPOSIT' AND b.IsDel='0' AND b.Status='C' AND b.TrnID IN ("
        + ','.join('?' * len(ids)) + ")", tuple(ids))]
    huy = coc_da_huy(client, rows)

    def ngay_lap(r):
        return timezone.localtime(r['lap_luc']).date() if r.get('lap_luc') else None
    # Ngày hoàn TRƯỚC ngày lập phiếu đang mang TrnID = lịch sử phiếu cũ (KK cấp lại TrnID) → bỏ.
    rows = [r for r in rows if huy.get(r['trn_id']) == 'refund' and not (ngay_lap(r) and ngay_lap(r) > day)]
    ops = hoan_chinh_thuc_sau_ngay_lap(target, rows)
    for r in rows:
        op = ops.get(r['trn_id'])
        if op:
            r['cash'], r['card'] = M.dec(op.cash), M.dec(op.bank)
    return [r for r in rows if r['cash'] or r['card']]


def bank_actual(day):
    from .check_bill import _ck_ngan_hang
    return sum((M.dec(r['trans_amount']) for r in _ck_ngan_hang(day)), M.D0)


def transfer_rows(day, target, actual):
    from . import vietqr
    from .transfers import query
    banks = vietqr.active_banks()
    if not banks:
        return []
    start, end = day.isoformat(), (day + dt.timedelta(days=1)).isoformat()
    accounts = list({str(b['bank_number']).strip() for b in banks})
    notifications = query(
        "SELECT bank_number, bank_name, direction, SUM(ABS(COALESCE(trans_amount,0))) amount "
        "FROM bank_notifications WHERE transaction_time >= %s AND transaction_time < %s "
        "AND bank_number IN (" + ','.join(['%s'] * len(accounts)) + ") "
        "AND direction IN ('in','out') GROUP BY bank_number,bank_name,direction", [start, end, *accounts])
    rows, seen = [], set()
    for bank in banks:
        account = str(bank['bank_number']).strip()
        code = vietqr.bank_bin(bank['bank_bin']) or str(bank['bank_bin']).strip().upper()
        identity = (code, account)
        if identity in seen:
            continue
        seen.add(identity)
        prefix = f"transfer_{bank['id']}"
        opening, opening_day, locked = cash_opening(day, target, actual, prefix)
        incoming, outgoing = M.D0, M.D0
        for n in notifications:
            source_code = vietqr.bank_bin(n['bank_name']) or str(n['bank_name'] or '').strip().upper()
            if str(n['bank_number']).strip() != account or source_code != code:
                continue
            if n['direction'] == 'in':
                incoming += M.dec(n['amount'])
            else:
                outgoing += M.dec(n['amount'])
        net = incoming - outgoing
        rows.append(dict(prefix=prefix, account=account, name=bank['bank_name'], opening=opening,
                         opening_day=opening_day, locked=locked, incoming=incoming, outgoing=outgoing,
                         net=net, closing=M.dec(opening) + net))
    return rows


def pawn_payment_statistics(rows):
    live = [r for r in rows if not r['huy']]
    result = dict(pawn_stat_count=M.dec(len(live)))
    for method, source in (('cash', 'tien_mat'), ('bank', 'ck')):
        result.update({f'pawn_stat_{method}_{key}': M.D0 for key in ('count', 'in', 'out')})
        for row in live:
            value = abs(M.dec(row.get(source)))
            if value == 0:
                continue
            result[f'pawn_stat_{method}_count'] += 1
            result[f'pawn_stat_{method}_' + ('out' if row['ra_tien'] else 'in')] += value
    return result


def pawn_statistics_context(book):
    if not book or 'pawn_stat_count' not in book:
        return None
    rows = [dict(label=label, count=book[f'pawn_stat_{method}_count'],
                 incoming=book[f'pawn_stat_{method}_in'], outgoing=book[f'pawn_stat_{method}_out'])
            for method, label in (('cash', 'Tiền mặt'), ('bank', 'Tiền CK'))]
    for row in rows:
        row['net'] = row['incoming'] - row['outgoing']
    return dict(rows=rows, count=book['pawn_stat_count'],
                incoming=sum((r['incoming'] for r in rows), M.D0),
                outgoing=sum((r['outgoing'] for r in rows), M.D0),
                net=sum((r['net'] for r in rows), M.D0))


def pawn_book_values(day):
    from .check_gold import ds_cam_do
    rows, _ = ds_cam_do(day)
    live = [r for r in rows if not r['huy']]
    outgoing = sum((M.dec(r['tong']) for r in live if r['nghiep_vu'] in ('Cầm mới', 'Cầm thêm')), M.D0)
    incoming = sum((M.dec(r['tong']) for r in live if r['nghiep_vu'] in ('Gia hạn', 'Trả bớt', 'Chuộc đồ')), M.D0)
    cash = sum(((-1 if r['ra_tien'] else 1) * abs(M.dec(r['tien_mat'])) for r in live), M.D0)
    return dict(pawn_out=outgoing, pawn_in=incoming, pawn_net=incoming - outgoing, pawn_cash=cash,
                **pawn_payment_statistics(rows))


def actual_cards_context(day, target, actual, bank):
    previous_value, previous_day = retail_previous(day, target)
    previous = DayCloseInventory.objects.filter(target=target, business_date=previous_day).first() if previous_day else None
    old = previous.actual if previous else {}
    previous_bank = sum((r['closing'] for r in transfer_rows(previous_day or day - dt.timedelta(days=1), target, old)), M.D0)
    previous_total = M.dec(previous_value) + previous_bank if previous_value is not None else None
    current_cash = actual.get('retail_counted')
    if current_cash is not None:
        try:
            if not Decimal(str(current_cash)).is_finite() or abs(Decimal(str(current_cash))) > Decimal('999999999999999'):
                current_cash = None
        except InvalidOperation:
            current_cash = None
    return dict(previous_actual_day=previous_day or day - dt.timedelta(days=1),
                previous_actual_cards=[dict(label=label, value=old.get(key)) for key, label, *_ in CARD_FIELDS] +
                    [dict(label='Chuyển khoản', value=previous_bank), dict(label='TỔNG TIỀN', value=previous_total)],
                current_actual_cards=[dict(key=key, label=label, actual=actual.get(key) or '') for key, label, *_ in CARD_FIELDS],
                card_bank=bank, card_cash_legacy=current_cash if current_cash is not None else '',
                card_total=M.dec(current_cash) + bank if current_cash is not None and bank is not None else None)


def parse_cards(data, bank):
    parsed = parse_actual(data, CARD_FIELDS)
    if any(value is None for value in parsed.values()):
        raise ValueError('Nhập đủ Tiền tủ, Tiền bán và Tiền thối; nhập 0 nếu không có.')
    if bank is None:
        raise ValueError('Chưa tải được số chuyển khoản thực tế từ ngân hàng.')
    cash = sum((Decimal(value) for value in parsed.values()), M.D0)
    parsed.update(retail_counted=format(cash, 'f'), retail_closing=format(cash, 'f'),
                  retail_actual_bank=format(bank, 'f'), retail_actual_total=format(cash + bank, 'f'))
    return parsed


def retail_previous(day, target):
    previous = DayCloseInventory.objects.filter(target=target, business_date__lt=day).order_by('-business_date')
    for record in previous:
        value = record.actual.get('retail_counted')
        if value is None:
            value = record.actual.get('retail_closing')
        if value is not None:
            return value, record.business_date
    return None, None


def cash_opening(day, target, actual, prefix):
    closing_key, opening_key = f'{prefix}_closing', f'{prefix}_opening'
    if prefix == 'retail':
        previous_value, previous_day = retail_previous(day, target)
        if previous_value is not None:
            # Chỉ giữ số nhập tay nếu đã lưu với đúng số TT kỳ trước hiện tại.
            # Dữ liệu cũ hoặc kỳ trước vừa sửa phải chuyển lại số TT mới.
            source = actual.get('retail_opening_source')
            if source is not None and M.dec(source) == M.dec(previous_value) and actual.get(opening_key) is not None:
                return actual[opening_key], previous_day, True
            return previous_value, previous_day, True
        return actual.get(opening_key, '0'), None, False
    # Các nghiệp vụ khác giữ số đầu kỳ đã dùng khi chốt.
    if actual.get(opening_key) is not None and actual.get(closing_key) is not None:
        return actual[opening_key], None, True
    previous = DayCloseInventory.objects.filter(target=target, business_date__lt=day).order_by('-business_date')
    for record in previous:
        value = record.actual.get(closing_key)
        if value is not None:
            return value, record.business_date, True
    return actual.get(opening_key, '0'), None, False


def pawn_opening(day, target, actual):
    return cash_opening(day, target, actual, 'pawn')


def parse_actual(data, fields=FIELDS):
    actual = {}
    for key, label, unit, places in fields:
        raw = str(data.get(key) or '').strip()
        if not raw:
            actual[key] = None
            continue
        try:
            value = Decimal(raw)
            if not value.is_finite() or (value < 0 and key not in ('pawn_counted', 'pawn_opening') and not key.startswith('transfer_')) or abs(value) > Decimal('999999999999999'):
                raise ValueError()
            if value != value.quantize(Decimal(1).scaleb(-places)):
                raise ValueError()
        except (ValueError, InvalidOperation):
            raise ValueError(f'{label} thực tế không hợp lệ (tối đa {places} chữ số thập phân).')
        actual[key] = format(value, 'f')
    return actual


def parse_popup_actual(data, transfers, actual):
    parsed = parse_actual(data, GOLD_FIELDS)
    fields = tuple((r['prefix'] + '_opening', r['account'], '₫', 0) for r in transfers)
    parsed.update(parse_actual(data, fields))
    for row in transfers:
        key = row['prefix'] + '_opening'
        if parsed[key] is None:
            raise ValueError('Nhập số dư kỳ trước cho từng tài khoản.')
        row['opening'] = parsed[key]
        row['closing'] = Decimal(parsed[key]) + row['net']
        parsed[row['prefix'] + '_closing'] = format(row['closing'], 'f')
    bank = sum((r['closing'] for r in transfers), M.D0)
    if any(str(data.get(key) or '').strip() for key, *_ in CARD_FIELDS):
        parsed.update(parse_cards(data, bank))
    elif actual.get('retail_counted') is not None:
        parsed.update(retail_actual_bank=format(bank, 'f'),
                      retail_actual_total=format(M.dec(actual['retail_counted']) + bank, 'f'))
    return parsed


def save_inventory(day, target, actual, book, revision, actor):
    with transaction.atomic():
        record, _ = DayCloseInventory.objects.select_for_update().get_or_create(business_date=day, target=target)
        if record.revision != revision:
            raise ValueError('Kiểm kê vừa được lưu ở cửa sổ khác. Đóng và mở lại Chốt ngày trước khi lưu.')
        # Giữ số TT tổng đã lưu trước khi có chia tuổi; không tự phân bổ số cũ vào từng tuổi.
        previous = grouped_actual(record.actual)
        record.actual = dict(previous, **actual)
        record.updated_by = actor[:150]
        queue_gold(record, actual, previous)
        record.book_snapshot = dict(record.book_snapshot, **{k: format(v, 'f') for k, v in book.items()})
        record.updated_by = actor[:150]
        record.revision += 1
        record.save()
        return record


@login_not_required
@require_http_methods(['GET', 'POST'])
def popup(request):
    from .check_bill import _nguoi
    from .customer import error_message
    try:
        day = dt.date.fromisoformat(request.POST.get('d') or request.GET.get('d') or '')
        if day > timezone.localdate():
            raise ValueError()
    except ValueError:
        return HttpResponseBadRequest('Ngày kiểm kê không hợp lệ.')
    active_tab = request.POST.get('tab') or request.GET.get('tab') or 'retail'
    if active_tab not in ('retail', 'pawn', 'gold', 'bank'):
        active_tab = 'retail'
    fields = {'pawn': PAWN_FIELDS, 'retail': RETAIL_FIELDS, 'gold': GOLD_FIELDS, 'bank': ()}[active_tab]
    save_all = request.method == 'POST' and request.POST.get('section') == 'all'
    if save_all:
        fields = GOLD_FIELDS + CARD_FIELDS
    cards_only = active_tab == 'retail' and request.POST.get('section') == 'actual_cards'
    if cards_only:
        fields = CARD_FIELDS
    ctx = {'day': day, 'active_tab': active_tab}
    actual, book, sources_ready = {}, None, False
    transfers = []
    try:
        client = S.client('day-close')
        record = DayCloseInventory.objects.filter(business_date=day, target=client.target).first()
        actual = grouped_actual(record.actual) if record else {}
        ctx['revision'] = record.revision if record else 0
        opening, opening_day, opening_locked = pawn_opening(day, client.target, actual)
        actual['pawn_opening'] = opening
        ctx.update(pawn_opening_day=opening_day, pawn_opening_locked=opening_locked)
        retail_opening, retail_opening_day, retail_opening_locked = cash_opening(day, client.target, actual, 'retail')
        actual['retail_opening'] = retail_opening
        ctx.update(retail_opening_day=retail_opening_day, retail_opening_locked=retail_opening_locked)
        if request.method == 'POST':
            actual.update({key: request.POST.get(key, '') for key, *_ in fields if not (key == 'pawn_opening' and opening_locked)})
        if request.method == 'POST' and active_tab == 'retail':
            actual.update({key: request.POST.get(key, '') for key, *_ in CARD_FIELDS if key in request.POST})
        book = {}
        errors = {}
        try:
            book.update(book_values(client, day))
        except Exception as exc:
            errors['retail'] = errors['gold'] = error_message(exc)
        try:
            book.update(bank_day_totals(day))
        except Exception as exc:
            ctx['bank_statistics_error'] = error_message(exc)
            errors['retail'] = error_message(exc)
        try:
            actual['bank'] = format(bank_actual(day), 'f')
        except Exception as exc:
            errors['retail'] = error_message(exc)
        try:
            book.update(pawn_book_values(day))
        except Exception as exc:
            errors['pawn'] = error_message(exc)
        try:
            transfers = transfer_rows(day, client.target, actual)
        except Exception as exc:
            errors['bank'] = error_message(exc)
        ctx.update(gold_error=errors.get('gold'), gold_ready='gold' not in errors,
                   bank_error=errors.get('bank'), bank_ready='bank' not in errors)
        ctx['retail_error'], ctx['pawn_error'] = errors.get('retail'), errors.get('pawn')
        ctx['retail_ready'], ctx['pawn_ready'] = 'retail' not in errors, 'pawn' not in errors
        sources_ready = active_tab not in errors
        if save_all:
            sources_ready = not any(key in errors for key in ('retail', 'gold', 'bank'))
            if not sources_ready:
                raise ValueError('Chưa tải đủ nguồn số liệu để lưu chung. ' + ' · '.join(errors[key] for key in ('retail', 'gold', 'bank') if key in errors))
        elif not sources_ready:
            raise ValueError(errors[active_tab])
        if request.method == 'POST':
            data = request.POST.copy()
            if save_all:
                parsed = parse_popup_actual(data, transfers, actual)
                for row in transfers:
                    for suffix, source in (('in', 'incoming'), ('out', 'outgoing'), ('net', 'net')):
                        book[row['prefix'] + '_' + suffix] = row[source]
            else:
                if active_tab == 'retail':
                    data['bank'] = actual['bank']
                if active_tab == 'pawn' and opening_locked:
                    data['pawn_opening'] = opening
                if active_tab == 'bank':
                    fields = tuple((r['prefix'] + '_opening', r['account'], '₫', 0) for r in transfers)
                parsed = parse_actual(data, fields)
                if active_tab == 'bank':
                    for r in transfers:
                        key = r['prefix'] + '_opening'
                        if parsed[key] is None:
                            raise ValueError('Nhập số dư kỳ trước cho từng tài khoản.')
                        r['opening'] = parsed[key]
                        r['closing'] = Decimal(parsed[key]) + r['net']
                        parsed[r['prefix'] + '_closing'] = format(r['closing'], 'f')
                        book[r['prefix'] + '_net'] = r['net']
                        book[r['prefix'] + '_in'] = r['incoming']
                        book[r['prefix'] + '_out'] = r['outgoing']
                if active_tab == 'pawn':
                    if any(parsed[k] is None for k in ('pawn_counted', 'pawn_opening')):
                        raise ValueError('Nhập Kỳ này TT và tiền mặt kỳ trước trước khi chốt.')
                    parsed['pawn_closing'] = parsed['pawn_counted']
                    book['pawn_period_ss'] = Decimal(parsed['pawn_opening']) + book['pawn_net']
                if active_tab == 'retail':
                    if cards_only or any(str(data.get(key) or '').strip() for key, *_ in CARD_FIELDS):
                        if not ctx.get('bank_ready'):
                            raise ValueError('Chưa tải được số dư kỳ này của các tài khoản ngân hàng.')
                        parsed.update(parse_cards(data, sum((r['closing'] for r in transfers), M.D0)))
                    if cards_only:
                        parsed['retail_opening'] = actual.get('retail_opening')
                    if parsed['retail_opening'] in (None, ''):
                        raise ValueError('Nhập tiền mặt kỳ trước trước khi lưu.')
                    parsed['retail_closing'] = parsed['retail_counted']
                    parsed['retail_opening_source'] = retail_previous(day, client.target)[0]
                    summary = statistics_context(book)
                    if summary is None or summary['cash_ss'] is None:
                        raise ValueError('Chưa tải đủ số liệu dòng tiền để chốt ngày.')
                    book['retail_period_ss'] = Decimal(parsed['retail_opening']) + summary['cash_ss']
            actual.update(parsed)
            try:
                revision = int(request.POST.get('revision', ''))
            except ValueError:
                raise ValueError('Phiên nhập liệu không hợp lệ. Đóng và mở lại popup.')
            def belongs(key):
                if save_all:
                    return True
                if active_tab == 'gold':
                    return key.startswith(('exchange_', 'purchase_'))
                if active_tab == 'bank':
                    return key.startswith('transfer_')
                if active_tab == 'pawn':
                    return key.startswith('pawn_')
                return key in ('cash', 'bank', 'retail_period_ss') or key.startswith('retail_stat_')
            record = save_inventory(day, client.target, parsed, {k: v for k, v in book.items() if belongs(k)}, revision, _nguoi(request))
            state = sync_gold_inventory(record.pk)
            record.refresh_from_db()
            actual = grouped_actual(record.actual)
            ctx.update(saved=True, revision=record.revision)
            if state.get('status') == 'pending':
                ctx['gold_sync_warning'] = state.get('error') or 'Đang chờ đồng bộ Sổ dẻ KHKT.'
            elif state.get('status') == 'synced':
                ctx['gold_sync_done'] = True
        ctx['record'] = record
        if record and not ctx.get('gold_sync_done'):
            state = record.actual.get('gold_sync') or {}
            if state.get('status') == 'pending':
                ctx['gold_sync_warning'] = state.get('error') or 'Đang chờ đồng bộ Sổ dẻ KHKT.'
            elif state.get('status') == 'synced':
                ctx['gold_sync_done'] = True
    except Exception as exc:
        ctx['error'] = error_message(exc)
    ctx['rows'] = [dict(key=key, label=label, unit=unit, places=places,
                        book=book.get(key) if book else None, actual=actual.get(key) or '',
                        section='VÀNG ĐỔI' if key == 'exchange_610' else 'VÀNG THÂU' if key == 'purchase_610' else '',
                        readonly=key == 'bank', step='1' if places == 0 else '0.001') for key, label, unit, places in FIELDS[1:2]]
    ctx['gold_rows'] = [dict(label=label + ' (gram)' if group == 'bk' else label, cells=[dict(key=f'{source}_{group}',
                         book=book.get(f'{source}_{group}') if book else None,
                         actual=actual.get(f'{source}_{group}') or '', source=source)
                         for source in ('exchange', 'purchase')]) for group, label, _ in GROUPS]
    ctx['totals'] = [dict(key=key, label=label, keys=' '.join(keys), note=note,
                          book=sum((book[k] for k in keys), M.D0) if book and all(k in book for k in keys) else None)
                     for key, label, keys, note in TOTALS]
    opening_value = actual.get('pawn_opening', '0')
    period_ss = None
    if book and 'pawn_net' in book and opening_value not in (None, ''):
        try:
            value = Decimal(opening_value)
            if value.is_finite():
                period_ss = value + book['pawn_net']
        except InvalidOperation:
            pass
    ctx['pawn_rows'] = [dict(key='pawn_counted', label='Kỳ này', unit='₫', places=0,
                             book=period_ss, actual=actual.get('pawn_counted') or '', signed=True)]
    ctx['pawn_net'] = book.get('pawn_net') if book else None
    ctx['pawn_period_ss'] = period_ss
    ctx['pawn_transactions'] = [dict(label=label, value=book.get(key) if book else None) for key, label in (('pawn_in', 'Tiền vào'), ('pawn_out', 'Tiền ra'), ('pawn_net', 'Tiền ròng'))]
    ctx['pawn_statistics'] = pawn_statistics_context(book)
    ctx['pawn_opening'] = actual.get('pawn_opening', '0')
    summary = statistics_context(book)
    daily_cash = summary['cash_ss'] if summary else None
    retail_period_ss = None
    retail_opening_value = actual.get('retail_opening', '0')
    if daily_cash is not None and retail_opening_value not in (None, ''):
        try:
            value = Decimal(retail_opening_value)
            if value.is_finite():
                retail_period_ss = value + daily_cash
        except InvalidOperation:
            pass
    ctx['retail_opening'] = retail_opening_value
    ctx['retail_daily_cash'] = daily_cash
    ctx['retail_period_ss'] = retail_period_ss
    ctx['retail_close_rows'] = [dict(key='retail_counted', label='Kỳ này', unit='₫', places=0,
                                     book=retail_period_ss, actual=actual.get('retail_counted') or '')]
    ctx['transfers'] = transfers
    ctx['transfer_totals'] = {key: sum((M.dec(r[key]) for r in transfers), M.D0) for key in ('opening', 'incoming', 'outgoing', 'net', 'closing')}
    ctx['retail_statistics'] = summary
    bank_opening = ctx['transfer_totals']['opening'] if ctx.get('bank_ready') else None
    bank_daily = summary['ck']['net'] if summary and summary['ck'] is not None else None
    ctx.update(retail_bank_opening=bank_opening, retail_bank_daily=bank_daily,
               retail_bank_period=bank_opening + bank_daily if bank_opening is not None and bank_daily is not None else None)
    try:
        if 'client' in locals():
            ctx.update(actual_cards_context(day, client.target, actual,
                                           ctx['transfer_totals']['closing'] if ctx.get('bank_ready') else None))
    except Exception as exc:
        ctx['cards_error'] = error_message(exc)
    ctx['can_save'] = all(ctx.get(key, False) for key in ('retail_ready', 'gold_ready', 'bank_ready'))
    return render(request, 'pos/_day_close.html', ctx)
