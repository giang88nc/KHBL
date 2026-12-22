"""Formatted XLSX snapshots for the mobile order statistics popup."""
from decimal import Decimal
from io import BytesIO
from math import ceil

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

XLSX_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
NUMBER = '#,##0'
WEIGHT = '#,##0.000'
BODY = Font(name='Arial', size=10, color='302538')
BOLD = Font(name='Arial', size=10, bold=True, color='503268')
HEADER = Font(name='Arial', size=10, bold=True, color='FFFFFF')
TITLE = Font(name='Arial', size=14, bold=True, color='503268')
HEADER_FILL = PatternFill('solid', fgColor='70419B')
ALT_FILL = PatternFill('solid', fgColor='F8F4FA')
TOTAL_FILL = PatternFill('solid', fgColor='EEE5F7')
RULE = Border(bottom=Side(style='thin', color='DFD3E9'))


def _cell(ws, row, column, value, number_format=None):
    cell = ws.cell(row, column)
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub('', value)[:32767]
        # Names, addresses and search input are text, even when beginning with '='.
        cell.data_type = 's'
    else:
        cell.value = value
    cell.font = BODY
    cell.alignment = Alignment(horizontal='right' if isinstance(value, (int, float, Decimal)) else 'left',
                               vertical='center', wrap_text=isinstance(value, str))
    if number_format:
        cell.number_format = number_format
    return cell


def _sheet(wb, name, widths, title, period):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    for col, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = width
        _cell(ws, 2, col, None).border = RULE
    heading = _cell(ws, 2, 1, title)
    heading.font = TITLE
    heading.alignment = Alignment(horizontal='left', vertical='center')
    _cell(ws, 3, 1, period).alignment = Alignment(horizontal='left', vertical='center')
    ws.row_dimensions[2].height = 25
    ws.row_dimensions[3].height = 20
    return ws


def _heading(ws, columns):
    for column, value in enumerate(columns, 1):
        cell = _cell(ws, 5, column, value)
        cell.font = HEADER
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[5].height = 30


def _matrix(wb, name, widths, title, period, columns, rows, numeric, weights=()):
    ws = _sheet(wb, name, widths, title, period)
    _heading(ws, columns)
    totals = {col: Decimal(0) for col in numeric}
    for row_number, values in enumerate(rows, 6):
        lines = 1
        for col, value in enumerate(values, 1):
            cell = _cell(ws, row_number, col, value, WEIGHT if col in weights else NUMBER if col in numeric else None)
            if row_number % 2 == 0:
                cell.fill = ALT_FILL
            if col in numeric:
                totals[col] += Decimal(str(value or 0))
            elif value:
                lines = max(lines, ceil(len(str(value)) / max(10, widths[col-1] - 2)))
        ws.row_dimensions[row_number].height = min(409, 16 * lines + 4)
    last_data = 5 + len(rows)
    ws.auto_filter.ref = f'A5:{get_column_letter(len(columns))}{last_data}'
    if not rows:
        _cell(ws, 6, 1, 'Chưa có dữ liệu.')
    total_row = max(6, last_data) + 1
    for col in range(1, len(columns) + 1):
        value = 'TỔNG' if col == 1 else totals.get(col)
        cell = _cell(ws, total_row, col, value, WEIGHT if col in weights else NUMBER if col in numeric else None)
        cell.font = BOLD
        cell.fill = TOTAL_FILL
        cell.border = RULE
    ws.row_dimensions[total_row].height = 24
    ws.freeze_panes = 'A6'
    ws.print_title_rows = '5:5'
    ws.print_options.horizontalCentered = True
    ws.print_area = f'A1:{get_column_letter(len(columns))}{total_row}'


def statistics_xlsx(report, generated_at):
    """Use the same matrices and numeric values as the popup; no source-system calls."""
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.creator = 'Kim Hạnh 2'
    wb.properties.title = f"Thống kê {report['tab_name']}"
    start, end = report['period_start'], report['period_end']
    period = f'Ngày giao dịch {start:%d/%m/%Y} – {end:%d/%m/%Y}'
    summary = _sheet(wb, 'Tổng quan', [28, 68], wb.properties.title, period)
    summary.sheet_properties.tabColor = '70419B'
    _heading(summary, ['Chỉ tiêu', 'Giá trị'])
    for row, (label, value) in enumerate((('Số lượng HĐ', report['bill_count']),
                                        ('Số lượng SP', report['product_count']),
                                        ('Tổng tiền (đ)', report['bill_total'])), 6):
        _cell(summary, row, 1, label)
        _cell(summary, row, 2, value, NUMBER).font = BOLD
        summary.row_dimensions[row].height = 24
    tab = report['tab']
    if tab == 'hold':
        selected = {'hold': 'Đang gửi', 'delivered': 'Đã giao', 'all': 'Tất cả'}.get(report['hold_state'], 'Đang gửi')
        kind = 'Trạng thái giao nhận'
    elif tab == 'wedding':
        selected = {'photo': 'Đã xin hình', 'not_photo': 'Chưa xin hình', 'all': 'Tất cả'}.get(report['wedding_filter'], 'Tất cả')
        kind = 'Trạng thái hình cưới'
    else:
        selected = report['selected_social'] or 'Tất cả kênh'
        kind = 'Kênh social'
    details = [('Từ ngày', start, 'dd/mm/yyyy'), ('Đến ngày', end, 'dd/mm/yyyy'),
               (kind, selected, None)]
    if tab != 'hold':
        details.append(('Khu vực', report['selected_region'] or 'Tất cả', None))
    details += [('Từ khóa', report['q'] or '-', None),
                ('Xuất lúc', generated_at.replace(tzinfo=None), 'dd/mm/yyyy hh:mm:ss'),
                ('Nguồn dữ liệu', 'Thông tin đơn hàng đã lưu trên hệ thống', None)]
    if tab == 'wedding':
        details.append(('Chưa có ngày cưới', report['wedding_missing_date_count'], NUMBER))
    for row, (label, value, fmt) in enumerate(details, 11):
        _cell(summary, row, 1, label)
        _cell(summary, row, 2, value, fmt)
        summary.row_dimensions[row].height = max(22, 16 * ceil(len(str(value)) / 65) + 4)
    summary.print_area = f'A1:B{10 + len(details)}'
    gold_rows = [[r['name'], r['quantity'], r['weight_chi'], r['weight_g'], r['amount']] for r in report['by_gold']]
    _matrix(wb, 'Loại vàng', [16, 12, 18, 18, 24], 'Loại vàng', period,
            ['Loại vàng', 'SL món', 'TL (chỉ)', 'TL (g)', 'TT bán (đ)'], gold_rows, (2, 3, 4, 5), (3, 4))
    group_rows = [[r['gold_name'], r['name'], r['quantity'], r['weight_chi'], r['weight_g'], r['amount']]
                  for r in report['by_section']]
    _matrix(wb, 'Nhóm hàng', [14, 38, 12, 18, 18, 24], 'Nhóm hàng', period,
            ['Loại vàng', 'Tên nhóm', 'SL món', 'TL (chỉ)', 'TL (g)', 'TT bán (đ)'], group_rows, (3, 4, 5, 6), (4, 5))
    area_rows = [[r['region'], r['address2'], r['bills'], r['quantity'], r['amount']] for r in report['by_area']]
    _matrix(wb, 'Khu vực - địa chỉ', [18, 54, 12, 12, 24], 'Khu vực và địa chỉ', period,
            ['Khu vực', 'Địa chỉ', 'SL HĐ', 'SL SP', 'Tổng tiền (đ)'], area_rows, (3, 4, 5))
    social_rows = [[r['name'], r['bills'], r['quantity'], r['amount']] for r in report['by_social']]
    _matrix(wb, 'Social', [26, 12, 12, 24], 'Social', period,
            ['Kênh', 'SL HĐ', 'SL SP', 'Tổng tiền (đ)'], social_rows, (2, 3, 4))
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    tag = {'online': 'Online', 'wedding': 'Cuoi', 'hold': 'KhachGui'}[tab]
    filename = f'KH2_ThongKe_{tag}_{start:%Y%m%d}-{end:%Y%m%d}_{generated_at:%Y%m%d-%H%M%S}.xlsx'
    return output, filename
