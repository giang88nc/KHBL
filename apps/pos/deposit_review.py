"""Cảnh báo đọc tại thời điểm xem. Không suy ra liên kết HĐ hoặc ghi lại lịch sử."""
from collections import defaultdict
from decimal import Decimal
import datetime as dt


def stock_codes(items):
    return {str(i.get('ProductCode') or '').strip().casefold() for i in items
            if i.get('Mode') == 'stock'} - {'', 'khách đặt'}


def read_stock(c, codes, *, details=False):
    """Một lượt tra mỗi mã. Chỉ màn kho cần thông tin nhóm, Section và dấu kiểm."""
    codes = sorted(codes)
    actual = {}
    fields = 'p.ProductCode,p.Status'
    joins = ''
    if details:
        fields += ',p.ProductDesc,p.PCheck,p.GoldCode,g.GroupName,p.SectionID,s.SectionName'
        joins = (' LEFT JOIN I_PRODUCT_GROUP g WITH (NOLOCK) ON g.GroupID=p.GroupID'
                 ' LEFT JOIN T_SECTION s WITH (NOLOCK) ON s.SectionID=p.SectionID')
    for start in range(0, len(codes), 500):
        batch = codes[start:start+500]
        sql = (f'SELECT {fields} FROM T_PRODUCT p WITH (NOLOCK){joins} '
               f'WHERE p.ProductCode IN ({",".join("?" for _ in batch)})')
        for product in c.query(sql, tuple(batch)):
            actual[str(product['ProductCode']).strip().casefold()] = product
    return actual


def assert_available(c, items, *, products=None):
    """Kiểm ngay trước khi áp dụng. Hàng đặt không đối chiếu mã kho."""
    codes = stock_codes(items)
    actual = read_stock(c, codes) if products is None else products
    unavailable = sorted(key.upper() for key in codes if (actual.get(key, {}).get('Status') or '').strip() != 'I')
    if unavailable:
        raise ValueError('Cần xác minh mã không còn trong kho KK trước khi áp dụng cọc: ' + ', '.join(unavailable))


def unlinked_sales(c, codes):
    """Chỉ tìm chứng từ để nhân viên đối chiếu. Không dùng kết quả để cấn cọc."""
    result = defaultdict(list)
    codes = sorted(codes)
    for start in range(0, len(codes), 500):
        batch = codes[start:start+500]
        sql = f"""SELECT s.ProductCode,b.CustID,b.TrnDate,b.BillCode,b.TienCoc
            FROM TRN_RT_BUYSELL_SELL s WITH (NOLOCK)
            JOIN TRN_RT_BUYSELL b WITH (NOLOCK) ON b.TrnID=s.TrnID
            WHERE b.IsDel='0' AND b.Status='C' AND b.TienCoc>0
              AND s.ProductCode IN ({','.join('?' for _ in batch)})
              AND NOT EXISTS (SELECT 1 FROM TRN_RT_BUYSELL_DatCoc d WITH (NOLOCK) WHERE d.TrnID=b.TrnID)"""
        for sale in c.query(sql, tuple(batch)):
            result[str(sale['ProductCode']).strip().casefold()].append(sale)
    return result


def _day(value):
    return value.date() if isinstance(value, dt.datetime) else value


def _matched_invoice(row, sale):
    return (row.get('CustID') and row['CustID'] == sale.get('CustID')
            and row.get('TrnDate') and sale.get('TrnDate')
            and _day(row['TrnDate']) <= _day(sale['TrnDate'])
            and Decimal(row.get('TienCoc') or 0) == sale.get('TienCoc'))


def annotate(rows, c, *, products=None):
    """Gắn cờ trên bản hiển thị, lấy theo lô, không thay đổi trạng thái nghiệp vụ."""
    from .deposit_application import locked_status
    current = {r['TrnID']: stock_codes(r.get('items', [])) for r in rows
               if r.get('fulfilment') not in ('delivered', 'applied', 'cancelled') and not r.get('application_applied')}
    codes = {code for group in current.values() for code in group}
    if products is None:
        products = read_stock(c, codes)
    statuses = {key: str(products.get(key, {}).get('Status') or '?').strip() for key in codes}
    sold = {key for key, status in statuses.items() if status == 'S'}
    sales = unlinked_sales(c, sold) if c.target == 'kk' else {}
    for row in rows:
        pk = row['TrnID']
        links = row.get('application_links') or []
        linked = bool(links or row.get('application_changes') or row.get('application_applied'))
        row['locked'] = locked_status(row, row.get('fulfilment'), linked, plan=row.get('_lifecycle_plan'))
        history = (row.get('fulfilment') == 'applied' or
                   row.get('_lifecycle_plan', {}).get('application_status') == 'applied')
        warnings = []
        row['history_warning'] = ''
        if history and not linked:
            row['history_warning'] = 'Đã sử dụng · Đối chiếu lịch sử HĐ'
        elif links and not row.get('application_applied') and (
                len(links) != 1 or links[0].get('Status') != 'W'):
            row['history_warning'] = 'Cần đối chiếu liên kết HĐ'
        if row['history_warning']:
            warnings.append(row['history_warning'])
        unavailable = defaultdict(list)
        invoices = set()
        row['stock_statuses'] = {}
        for key in sorted(current.get(pk, ())):
            status = statuses[key]
            row['stock_statuses'][key] = status
            if status != 'I':
                unavailable[status].append(key.upper())
            for sale in sales.get(key, ()):
                if sale.get('BillCode') and _matched_invoice(row, sale):
                    invoices.add(sale['BillCode'])
        labels = {'S':'Đã bán', 'O':'Đã xuất'}
        stock = [labels.get(status, 'Cần kiểm tra kho') + ' ' + ', '.join(codes_in_state)
                 for status, codes_in_state in unavailable.items()]
        if invoices:
            stock.insert(0, 'Đối chiếu HĐ ' + ', '.join(sorted(invoices)) + ' cùng khách và tiền cọc, thiếu liên kết')
        row['stock_warning'] = ' · '.join(stock)
        if stock:
            warnings.append(row['stock_warning'])
        if row.get('contact_warning'):
            warnings.append(row['contact_warning'])
        if pk in current and row.get('items_changed'):
            warnings.append('Món đã thay đổi, xác nhận lại tiến độ')
        if pk in current and row.get('financial_warning'):
            warnings.append('Xác minh chứng từ CK trước khi thu thêm' if row.get('CardPay')
                            else 'Xác minh chứng từ cọc')
        row['review_warning'] = ' · '.join(warnings)
        row['reminder_blocked'] = bool(warnings or row['locked'])
        row['can_apply'] = bool(row.get('fulfilment') == 'ready' and not row['locked'] and not warnings
                                and row.get('Status') == 'P' and row.get('money_confirmed')
                                and row.get('money_status') == 'received')
    return rows
