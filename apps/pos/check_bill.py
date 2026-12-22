# -*- coding: utf-8 -*-
"""CHECK BILL V2 — kiểm hóa đơn giấy cuối ngày (GĐ chốt 21/09/2026, nâng cấp từ BANLE_V5 /dashboard/check_bill).

Quy trình: quét mã vạch từng tờ hóa đơn/phiếu cọc → đối chiếu TRN_RT_BUYSELL/TRN_DATCOC trên KK → ghi sổ `check_bill`.
Trang tự tính: HĐ còn thiếu (có trên KK mà chưa quét), HĐ đã kiểm nhưng nay KK báo hủy.
Nút "Dò phiếu bán" (21/09/2026): 2 bảng — HĐ còn thiếu kèm PayAmount | CashPay | CardPay | C.Lệch, và CK TRONG NGÀY
lấy từ money_flow IN đã XÁC NHẬN nhận tiền thành công (cùng nguồn "đã nhận" của trang mobile — amounts_by_flow).
Nút "Dò cầm đồ" (29/09/2026): 2 bảng — GIAO DỊCH CẦM ĐỒ trong ngày (khj_cd.cd_loan_logs, dùng chung hàm của CHECK
GOLD) và CK CẦM ĐỒ (cd_payments phần chuyển khoản, đối chiếu báo có bank_notifications loại CD theo mã chứng từ).
Không hỏi máy KK nên vẫn chạy khi KK trục trặc.

Khác bản cũ, CÓ CHỦ Ý:
  · Sổ nằm ở khj_bl (bảng riêng KHBL), không ghi pmv_report @3306.
  · KHÔNG ghi cờ `is_scan` vào bank_notifications — bảng CK đọc money_flow, không đánh dấu nguồn.
  · Hóa đơn: ngày CreatedDate, IsDel='0' AND Status='C'. Cọc: ngày TrnDate, TienCoc>0, Status W/R/P/C.
  · Mỗi hóa đơn chỉ kiểm 1 lần (unique trn_id) — quét trùng báo rõ ai đã kiểm lúc nào.
Phân loại giữ đúng bản cũ: Tổng ≤ 0 → ĐỔI BÙ · CK = 0 → TIỀN MẶT · CK = Tổng → CHUYỂN KHOẢN · còn lại → TM + CK.
"""
import datetime as dt
import ipaddress
import json
import logging
import re
import threading
import time
from decimal import Decimal

from django.db import IntegrityError, InterfaceError, OperationalError, connection, transaction
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.utils import timezone

from apps.pmv import money as M
from .models import CheckBill

log = logging.getLogger(__name__)
NHOM = [(CheckBill.TM, 'TIỀN MẶT', 'tm'), (CheckBill.CK, 'CHUYỂN KHOẢN', 'ck'),
        (CheckBill.TMCK, 'TIỀN MẶT + CK', 'tmck'), (CheckBill.DB, 'ĐỔI BÙ', 'db')]
NHOM_CSS = {css: (ma, nhan) for ma, nhan, css in NHOM}
# 22/12/2026 (GĐ duyệt Đợt 2): mỗi nhóm đã kiểm chỉ vẽ N tờ mới nhất, nút "Xem tất cả" mở hết — trang không nặng dần theo số tờ.
SO_DONG_NHOM = 20
# Danh sách HĐ trong ngày từ KK được nhớ tạm cho đường QUÉT (đọc lại khi gặp HĐ lạ / hết hạn / mỗi lần vẽ cả khối).
KK_NHO_GIAY = 30.0
LAI_TOI_DA = dt.timedelta(minutes=15)  # gửi lại (lai=1) trong khoảng này, cùng người kiểm → coi là lần quét cũ đã lưu
KK_HAN_QUET = 8          # giây — đường QUÉT đọc KK: máy KK tắt / rút mạng thì báo lỗi trong 8 giây (mặc định gateway 30 giây
                         # dài hơn 20 giây máy quét chờ → máy quét tưởng mất mạng máy chủ)
KK_NGAT_GIAY = 10.0      # KK vừa không trả lời → trong 10 giây các lần quét / làm mới của máy quét báo ngay, không giữ luồng waitress
_kk_ngat = {'den': 0.0}   # mốc monotonic hết "ngắt KK" (dùng chung mọi máy quầy — cùng 1 máy KK)
_kk_nho = {}
_kk_khoa = threading.Lock()
COT = ("b.TrnID, b.BillCode, b.PayAmount, b.CashPay, b.CardPay, b.ThuKhach, b.CreatedDate, b.TrnTime, "
       "b.source_type,b.Description,b.KkStatus,e.EmpName,c.CustName FROM ("
       "SELECT TrnID,BillCode,PayAmount,CashPay,CardPay,ISNULL(TienKhachTraThuc,0) AS ThuKhach,"
       "CreatedDate,TrnTime,EmpID,CustID,IsDel,Status,'RETAIL' AS source_type,CAST(NULL AS nvarchar(max)) AS Description,"
       "Status AS KkStatus "
       "FROM TRN_RT_BUYSELL WITH (NOLOCK) UNION ALL "
       "SELECT TrnID,BillCode,TienCoc AS PayAmount,CashPay,CardPay,0 AS ThuKhach,"
       "TrnDate AS CreatedDate,TrnTime,EmpID,CustID,'0' AS IsDel,'C' AS Status,'DEPOSIT' AS source_type,Description,"
       "Status AS KkStatus "
       "FROM TRN_DATCOC WITH (NOLOCK) WHERE Status IN ('W','R','P','C') AND TienCoc>0) b "
       "LEFT JOIN T_EMPLOYEE e WITH (NOLOCK) ON e.EmpID=b.EmpID "
       "LEFT JOIN I_CUSTOMER c WITH (NOLOCK) ON c.CustID=b.CustID ")


class LoiKiem(Exception):
    """Lỗi nghiệp vụ hiện thẳng cho người quét (mã sai, không có trên KK, đã kiểm…).
    kieu='chu_y' cho tờ quét trùng — máy quét kêu khác tiếng lỗi thật. cu = tờ đã có trong sổ (khi trùng)."""

    def __init__(self, msg='', kieu='loi', cu=None):
        super().__init__(msg)
        self.kieu = kieu
        self.cu = cu


def chuan_ma(raw):
    """'260921123' / '260921000123' / '26-09-21-000123' → '26-09-21-000123'. Mã vạch máy quét = 12 chữ số."""
    so = re.sub(r'\D', '', str(raw or ''))
    if len(so) < 7 or len(so) > 12:
        raise LoiKiem('Mã hóa đơn không hợp lệ — cần dạng yymmdd + số thứ tự (vd 260921000123).')
    try:
        dt.date(2000 + int(so[:2]), int(so[2:4]), int(so[4:6]))
    except ValueError:
        raise LoiKiem('Mã hóa đơn sai ngày (6 số đầu phải là yymmdd).')
    return f'{so[:2]}-{so[2:4]}-{so[4:6]}-{so[6:].zfill(6)}'


def ma_gon(bill_code):
    return str(bill_code or '').replace('-', '').strip()


def phan_loai(tong, ck):
    if tong <= 0:
        return CheckBill.DB
    if ck == 0:
        return CheckBill.TM
    return CheckBill.CK if ck == tong else CheckBill.TMCK


def _gio(row):
    d = row.get('CreatedDate')
    if row.get('source_type')=='DEPOSIT' and isinstance(d,dt.datetime):
        try:d=dt.datetime.combine(d.date(),dt.time.fromisoformat(str(row.get('TrnTime') or '')))
        except ValueError:pass
    if isinstance(d,dt.datetime) and timezone.is_naive(d):d=timezone.make_aware(d,timezone.get_current_timezone())
    return d if isinstance(d, dt.datetime) else None


def _dong(row):
    tong, ck = M.dec(row.get('PayAmount')), M.dec(row.get('CardPay'))
    tm = M.dec(row.get('CashPay')) if row.get('CashPay') is not None else tong - ck
    cash = M.dec(row.get('CashPay'))
    thu=row.get('ThuKhach')
    if row.get('source_type')=='DEPOSIT':
        try:
            meta=json.loads(row.get('Description') or '{}')
            thu=meta.get('TienKhachTraThuc') if isinstance(meta,dict) else None
        except (ValueError,TypeError):thu=None
    return dict(pay=tong, cash=cash, card=ck, lech=tong - cash - ck, thu_khach=M.dec(thu),
                source_type=row.get('source_type') or 'RETAIL', kk_status=str(row.get('KkStatus') or '').strip(),
                trn_id=str(row['TrnID']).strip(), bill_code=str(row['BillCode']).strip(), tong=tong,
                tien_mat=tm, chuyen_khoan=ck, kieu=phan_loai(tong, ck), lap_luc=_gio(row),
                nhan_vien=str(row.get('EmpName') or '').strip(), khach=str(row.get('CustName') or '').strip())


def ck_nhan(ma_list):
    """{mã gọn: (tổng tiền CK VÀO, số lần)} từ khj_bl.bank_notifications — chỉ đọc.
    22/09/2026: khớp theo ma_chung_tu (skill nhan-dien-ma-chung-tu-ck), KHÔNG còn bill_code_raw của V1 — cột cũ chỉ
    bắt dạng "12 số + khoảng trắng + 6 số" nên bỏ sót phần lớn CK QR (ngân hàng báo 27 triệu thay vì ~568 triệu)."""
    ma_list = [m for m in {ma_gon(x) for x in ma_list} if m]
    if not ma_list:
        return {}
    with connection.cursor() as cur:
        cur.execute("SELECT ma_chung_tu, COALESCE(SUM(trans_amount),0), COUNT(*) FROM bank_notifications "
                    "WHERE direction='in' AND ma_chung_tu IN (" + ','.join(['%s'] * len(ma_list)) + ") "
                    "GROUP BY ma_chung_tu", ma_list)
        return {r[0]: (M.dec(r[1]), int(r[2])) for r in cur.fetchall()}


def hd_trong_ngay(c, ngay):
    dau = ngay.isoformat()
    cuoi = (ngay + dt.timedelta(days=1)).isoformat()
    rows = c.query("SELECT " + COT + "WHERE b.IsDel='0' AND b.Status='C' AND b.CreatedDate >= ? AND b.CreatedDate < ? "
                   "ORDER BY b.BillCode", (dau, cuoi))
    return [_dong(r) for r in rows]


class LoiKKNgat(Exception):
    """KK vừa lỗi trong KK_NGAT_GIAY giây trước — báo ngay, không đọc lại KK."""


def kk_trong_ngay(c, ngay, moi=False):
    """hd_trong_ngay có nhớ tạm KK_NHO_GIAY giây (theo đích sandbox/kk + ngày) — chỉ đường QUÉT dùng bản nhớ.
    moi=True: đọc lại KK rồi cập nhật bản nhớ. Luôn trả BẢN SAO từng dòng (người gọi được thêm khóa, không đụng bản nhớ)."""
    khoa = (getattr(c, 'target', None), ngay)
    if not moi:
        with _kk_khoa:
            nho = _kk_nho.get(khoa)
        if nho and time.monotonic() - nho[0] < KK_NHO_GIAY:
            return [dict(r) for r in nho[1]]
    bat_dau = time.monotonic()          # đóng dấu lúc BẮT ĐẦU đọc: lần đọc chậm xong sau không được đè bản mới hơn
    rows = hd_trong_ngay(c, ngay)
    with _kk_khoa:
        bay_gio = time.monotonic()
        for k in [k for k, v in _kk_nho.items() if bay_gio - v[0] > 600]:
            _kk_nho.pop(k, None)
        cu = _kk_nho.get(khoa)
        if cu is None or cu[0] <= bat_dau:
            _kk_nho[khoa] = (bat_dau, rows)
    return [dict(r) for r in rows]


def kk_nho_cu(c, ngay):
    """Bản nhớ KK gần nhất của ngày, BỎ QUA hạn KK_NHO_GIAY — chỉ dùng khi đọc KK lỗi. None nếu chưa có."""
    with _kk_khoa:
        nho = _kk_nho.get((getattr(c, 'target', None), ngay))
    return [dict(r) for r in nho[1]] if nho else None


def xoa_nho_kk():
    with _kk_khoa:
        _kk_nho.clear()


HUY_COC = {'refund': 'hoàn cọc', 'keep': 'không hoàn cọc'}


def nhan_huy_coc(cs):
    """'Hủy cọc · hoàn cọc' / 'Hủy cọc · không hoàn cọc' / 'Hủy cọc' (phiếu hủy trước khi có cột chính sách)."""
    return 'Hủy cọc · ' + HUY_COC[cs] if cs in HUY_COC else 'Hủy cọc'


def coc_da_huy(c, rows):
    """{TrnID: 'refund' | 'keep' | ''} — phiếu cọc đã HỦY trong KHBL (Đặt hàng → Hủy cọc, hoàn hoặc không hoàn cọc).
    KK KHÔNG đổi trạng thái phiếu cọc khi hủy (vẫn W/P, TienCoc giữ nguyên) nên phải đọc sổ gold_bill (fulfilment='cancelled').
    GĐ chốt 22/12/2026: mọi phiếu Hủy cọc KHÔNG cộng tổng / KHÔNG đếm / ẨN khỏi danh sách; quét tờ giấy → báo đã hủy, không ghi.
    (Phiếu BÁN hủy thì KK xóa hẳn / IsDel → hd_trong_ngay vốn đã loại.)
    Khớp cả TrnID LẪN mã HĐ: KK từng dùng lại TrnID cho phiếu khác (vd TRB2609000007xx, 09/2026).
    Ngoại lệ: hủy trong KHBL (lúc hủy KK còn W/R/P) nhưng SAU ĐÓ KK chuyển phiếu sang 'C' (đã dùng vào HĐ bán / đã giao —
    PMV desktop không biết KHBL đã hủy) → tiền cọc là tiền thật đã thu, HĐ dùng cọc đã trừ TienCoc → vẫn tính ở ngày cọc.
    Trường hợp thường màn Đặt hàng cũng chuyển sang Hoàn thành / Đã giao (deposit_operations.overlay); riêng dùng cọc qua
    phiếu ĐỔI hoặc phiếu cũ thiếu chứng từ quỹ thì Đặt hàng vẫn ghi "Đã hủy" mà CHECK BILL vẫn tính (cố ý, theo tiền)."""
    from .models import DepositOrderState
    coc = {r['trn_id']: r for r in rows if r.get('source_type') == 'DEPOSIT'}
    if not coc:
        return {}
    qs = DepositOrderState.objects.filter(fulfilment='cancelled', trn_id__in=list(coc))
    dich = getattr(c, 'target', None)
    if isinstance(dich, str) and dich:
        qs = qs.filter(target=dich)
    ra = {}
    for t, ma, cs, tt in qs.values_list('trn_id', 'bill_code', 'cancellation_policy', 'status'):
        r = coc.get(t)
        if r is None or (ma and ma_gon(ma) != ma_gon(r['bill_code'])):
            continue
        if r.get('kk_status') == 'C' and (tt or '') != 'C':
            continue
        ra[t] = cs if cs in HUY_COC else ''
    return ra


def _huy_an_toan(c, rows):
    """coc_da_huy cho đường dự phòng (KK đã lỗi): sổ hủy cũng lỗi thì thôi lọc, vẫn vẽ được thẻ."""
    try:
        return coc_da_huy(c, rows)
    except Exception:
        log.exception('CHECK BILL: không đọc được sổ hủy cọc (gold_bill)')
        return {}


def hd_hop_le(c, ngay, moi=False):
    """kk_trong_ngay đã bỏ phiếu cọc HỦY → (dòng hợp lệ, {TrnID: chính sách hủy}).
    Sổ hủy đọc lại MỖI lần (không nhớ tạm cùng KK): hủy / bỏ hủy cọc có hiệu lực ngay ở lần vẽ / quét kế tiếp."""
    rows = kk_trong_ngay(c, ngay, moi=moi)
    huy = coc_da_huy(c, rows)
    return ([r for r in rows if r['trn_id'] not in huy] if huy else rows), huy


def phan_tram(so_da, so_kk):
    """Làm tròn XUỐNG: còn thiếu 1 tờ thì không bao giờ hiện 100% (22/12/2026)."""
    return min(100, so_da * 100 // so_kk) if so_kk else 0


def kiem(c, raw, nguoi):
    """Quét 1 mã → ghi sổ. Trả CheckBill vừa ghi; lỗi nghiệp vụ ném LoiKiem."""
    scanned=str(raw or '').strip().upper()
    if scanned.startswith('TDC'):
        if not re.fullmatch(r'TDC[0-9]{1,17}',scanned):
            raise LoiKiem('Mã phiếu cọc không hợp lệ — cần TDC kèm số phiếu.')
        rows=c.query("SELECT "+COT+"WHERE b.TrnID=? AND b.source_type='DEPOSIT' AND b.IsDel='0' AND b.Status='C'",(scanned,))
        if not rows:
            raise LoiKiem(f'Không tìm thấy phiếu cọc {scanned} hợp lệ trên máy KK (đã hủy, không có tiền cọc hoặc sai mã).')
        if len(rows)!=1:
            raise LoiKiem(f'Mã phiếu cọc {scanned} không duy nhất trên KK — cần kiểm tra tay.')
        if str(rows[0].get('TrnID') or '').strip().upper()!=scanned or rows[0].get('source_type')!='DEPOSIT':
            raise LoiKiem('Nguồn phiếu cọc không khớp mã đã quét.')
        ma=chuan_ma(rows[0].get('BillCode'))
    else:
        ma = chuan_ma(raw)
        rows = c.query("SELECT " + COT + "WHERE b.BillCode=? AND b.IsDel='0' AND b.Status='C'", (ma,))
    if not rows:
        raise LoiKiem(f'Không tìm thấy hóa đơn / phiếu cọc {ma} trên máy KK (chưa hợp lệ, đã hủy hoặc sai mã).')
    if len(rows) > 1:
        raise LoiKiem(f'Mã {ma} trùng {len(rows)} hóa đơn trên KK — cần kiểm tra tay.')
    d = _dong(rows[0])
    if d['source_type'] == 'DEPOSIT':
        huy = coc_da_huy(c, [d])
        if d['trn_id'] in huy:
            cs = HUY_COC.get(huy[d['trn_id']])
            raise LoiKiem(f"Phiếu cọc {d['bill_code']} đã HỦY{f' ({cs})' if cs else ''} — không tính tiền, không cần kiểm.",
                          kieu='chu_y')
    cu = CheckBill.objects.filter(trn_id=d['trn_id']).first()
    if cu:
        raise LoiKiem(f'Hóa đơn {ma} ĐÃ KIỂM lúc {timezone.localtime(cu.kiem_luc):%H:%M %d/%m} bởi {cu.nguoi_kiem}.',
                      kieu='chu_y', cu=cu)
    nhan, lan = ck_nhan([d['bill_code']]).get(ma_gon(d['bill_code']), (Decimal(0), 0))
    ngay = (d['lap_luc'] or timezone.localtime()).date()
    try:
        so = {k: v for k, v in d.items() if k not in ('pay', 'cash', 'card', 'lech', 'thu_khach', 'kk_status')}   # cột chỉ để hiển thị, sổ không lưu
        return CheckBill.objects.create(ngay=ngay, ck_nhan=nhan, ck_so_lan=lan, nguoi_kiem=nguoi[:150], **so)
    except IntegrityError:
        raise LoiKiem(f'Hóa đơn {ma} vừa được người khác kiểm — tải lại trang.', kieu='chu_y',
                      cu=CheckBill.objects.filter(trn_id=d['trn_id']).first())


def thieu_tien_mat(rows):
    """Đối chiếu mọi HĐ trong ngày, không phụ thuộc đã/chưa kiểm; giữ dấu theo Thu khách − CashPay."""
    dong = [dict(r, thieu_tm=r['thu_khach'] - r['cash']) for r in rows
            if r['cash'] > 0 and r['thu_khach'] != r['cash']]
    def nhom(sign):
        ds = [r for r in dong if (r['thieu_tm'] < 0 if sign < 0 else r['thieu_tm'] > 0)]
        return dict(dong=ds, so=len(ds), tong=sum((r['thieu_tm'] for r in ds), Decimal(0)),
                    thu=sum((r['thu_khach'] for r in ds), Decimal(0)),
                    cash=sum((r['cash'] for r in ds), Decimal(0)))
    return dict(dong=dong, so=len(dong),
                am=nhom(-1), duong=nhom(1),
                tong=sum((r['thieu_tm'] for r in dong), Decimal(0)),
                thieu=sum((r['thieu_tm'] for r in dong if r['thieu_tm'] < 0), Decimal(0)),
                tra_khach=sum((r['thieu_tm'] for r in dong if r['thieu_tm'] > 0), Decimal(0)),
                thu=sum((r['thu_khach'] for r in dong), Decimal(0)),
                cash=sum((r['cash'] for r in dong), Decimal(0)))


def dom_id(trn_id):
    return 'cb-ds-' + re.sub(r'[^A-Za-z0-9_-]', '_', str(trn_id or ''))


def nhom_dict(ma, nhan, css, dong, tat_ca=False, so=None, tong=None, tm=None, ck=None):
    """1 nhóm đã kiểm. dong = các tờ (mới nhất trước); so/tong/tm/ck truyền sẵn khi chỉ có một phần dòng (đường quét)."""
    return dict(ma=ma, nhan=nhan, css=css, dong=dong, tat_ca=tat_ca,
                dong_hien=dong if tat_ca else dong[:SO_DONG_NHOM],
                so=len(dong) if so is None else so,
                tong=sum((x.tong for x in dong), Decimal(0)) if tong is None else tong,
                tm=sum((x.tien_mat for x in dong), Decimal(0)) if tm is None else tm,
                ck=sum((x.chuyen_khoan for x in dong), Decimal(0)) if ck is None else ck)


def bang_ngay(c, ngay, do=False, xem=()):
    """Toàn bộ số liệu 1 ngày cho trang: KPI · 4 nhóm đã kiểm · còn thiếu · CK chưa gắn HĐ · HĐ nay đã hủy.
    xem = các nhóm (css) đang mở "Xem tất cả" — nhóm khác chỉ vẽ SO_DONG_NHOM tờ mới nhất.
    22/12/2026 (GĐ chốt): phiếu cọc đã HỦY bị loại khỏi MỌI tổng / đếm / danh sách; tờ đã kiểm mà nay hủy → thẻ ⚠ hủy,
    không nằm trong nhóm, không cộng vào nhóm."""
    kk_tat_ca = kk_trong_ngay(c, ngay, moi=True)
    huy_coc = coc_da_huy(c, kk_tat_ca)
    kk = [r for r in kk_tat_ca if r['trn_id'] not in huy_coc]
    kk_theo_trn = {r['trn_id']: r for r in kk}
    da = list(CheckBill.objects.filter(ngay=ngay).order_by('-kiem_luc'))
    da_trn = {x.trn_id for x in da}
    nhan = ck_nhan([r['bill_code'] for r in kk] + [x.bill_code for x in da])
    for x in da:
        x.la_coc=x.source_type=='DEPOSIT'
        x.ck_nhan_moi, x.ck_so_lan_moi = nhan.get(ma_gon(x.bill_code), (Decimal(0), 0))
        x.ck_lech = x.chuyen_khoan > 0 and x.ck_nhan_moi != x.chuyen_khoan
        x.da_huy = x.trn_id not in kk_theo_trn
        x.huy_coc = nhan_huy_coc(huy_coc[x.trn_id]) if x.trn_id in huy_coc else ''
    thieu = [r for r in kk if r['trn_id'] not in da_trn]
    for r in kk:
        r['da_kiem']=r['trn_id'] in da_trn
        r['ck_nhan'] = nhan.get(ma_gon(r['bill_code']), (Decimal(0), 0))[0]
        r['dom_id'] = dom_id(r['trn_id'])
    for r in thieu:
        r['ck_nhan'] = nhan.get(ma_gon(r['bill_code']), (Decimal(0), 0))[0]
    nhom = []
    for ma, nhan_nhom, css in NHOM:
        dong = [x for x in da if x.kieu == ma and not x.da_huy]      # tờ nay đã hủy: chỉ ở thẻ ⚠, không cộng nhóm
        nhom.append(nhom_dict(ma, nhan_nhom, css, dong, tat_ca=css in xem))
    so_kk = len(kk)
    so_da = sum(1 for x in da if not x.da_huy)
    kpi = dict(so_kk=so_kk, so_da=so_da, so_thieu=len(thieu), phan_tram=phan_tram(so_da, so_kk), so_coc_huy=len(huy_coc),
               so_so=len(da),             # mọi tờ trong sổ ngày (kể cả thẻ ⚠) — nút "Kiểm lại cả ngày" xóa đúng số này
               # 22/09/2026 (GĐ chốt): 3 thẻ tổng = cộng THẲNG cột KK, chỉ phần > 0 (HĐ đổi dư âm không trừ vào)
               tong=sum((r['pay'] for r in kk if r['pay'] > 0), Decimal(0)),
               tm=sum((r['cash'] for r in kk if r['cash'] > 0), Decimal(0)),
               ck=sum((r['card'] for r in kk if r['card'] > 0), Decimal(0)),
               ck_nhan=sum((nhan.get(ma_gon(r['bill_code']), (Decimal(0), 0))[0] for r in kk), Decimal(0)),
               # 22/09/2026 (GĐ chốt): thêm Σ Đổi dư (HĐ tiệm trả khách, PayAmount < 0) · Σ Nhận của khách (TienKhachTraThuc)
               doi_du_so=sum(1 for r in kk if r['pay'] < 0),
               doi_du_tien=sum((-r['pay'] for r in kk if r['pay'] < 0), Decimal(0)),
               thu_khach=sum((r['thu_khach'] for r in kk if r['thu_khach'] > 0), Decimal(0)),
               thieu_tien=sum((r['tong'] for r in thieu), Decimal(0)))
    kpi['ck_lech'] = kpi['ck'] - kpi['ck_nhan']
    ra = dict(kpi=kpi, nhom=nhom, thieu=thieu, danh_sach=kk, huy=[x for x in da if x.da_huy], do=do,
              thieu_tm=thieu_tien_mat(kk))
    if do:
        kpi['thieu_lech'] = sum(1 for r in thieu if r['lech'])
        ra['ck'] = ck_trong_ngay(ngay, {x.bill_code for x in da}, kk_tat_ca)   # khớp khoản CK ngân hàng: giữ như cũ
        kpi['ck_tong'] = sum((r['tien_ck'] for r in ra['ck']), Decimal(0))
        kpi['ck_khong_ro'] = sum(1 for r in ra['ck'] if r['loai'] == 'khong_ro')
        kpi['ck_chua_xn'] = sum(1 for r in ra['ck'] if not r['checked'])
    return ra


def _ten_khach(snap):
    """Tên khách trong cd_loans.customer_snapshot (JSON) — cùng các khóa mà popup cầm đồ CHECK GOLD đọc."""
    import json
    if isinstance(snap, (str, bytes)):
        try:
            snap = json.loads(snap or '{}')
        except ValueError:
            snap = {}
    snap = snap if isinstance(snap, dict) else {}
    return snap.get('name') or snap.get('CustName') or snap.get('customer_name') or ''


def ma_ck_cam_do(payment):
    """Phiên OUT còn nhận mã báo nợ yymmdd + id phiên, khác payment_ref của phiên IN."""
    ma = str(payment.get('payment_ref') or '').strip()
    codes = {ma} if ma else set()
    stamp, log_id = payment.get('happened_at'), payment.get('log_id')
    if str(payment.get('direction') or '').upper() == 'OUT' and stamp and log_id:
        day = stamp.date() if isinstance(stamp, dt.datetime) else dt.date.fromisoformat(str(stamp)[:10])
        codes.add(day.strftime('%y%m%d') + str(int(log_id)).zfill(6))
    return codes


def ck_cam_do(ngay):
    """CK CẦM ĐỒ trong ngày (GĐ chốt 29/09/2026) — CHỈ ĐỌC khj_cd + bank_notifications.

    Mỗi phần CHUYỂN KHOẢN của một phiên (cd_payments.cardPay, bản cũ channel='BANK') là 1 dòng, đối chiếu với báo
    có/báo nợ ngân hàng có ma_chung_tu = payment_ref hoặc mã OUT yymmdd + id phiên (loại 'CD'):
        khop    — ngân hàng đã báo ĐÚNG số tiền, đúng chiều;
        lech    — có báo nhưng số tiền khác;
        cho     — chưa thấy báo nào.
        ghi_tm  — ngân hàng có chuyển khoản cho phiên nhưng KHCD ghi phiên là TIỀN MẶT (cardPay = 0);
        la      — báo có/báo nợ loại CD không dò ra phiên nào (khoản lạ cần dò tay).
    """
    from .check_gold import CD_NGHIEP_VU
    d1, d2 = ngay.isoformat(), (ngay + dt.timedelta(days=1)).isoformat()
    tien_ck = "COALESCE(p.cardPay, CASE WHEN p.channel='BANK' THEN p.amount ELSE 0 END)"
    with connection.cursor() as cur:
        cur.execute(
            "SELECT p.id, l.happened_at, l.operation_id, l.employee_name, n.sku, n.phone, n.customer_snapshot, "
            "p.direction, " + tien_ck + " AS ck, p.reconciliation_state, p.payment_ref, l.id AS log_id "
            "FROM khj_cd.cd_payments p JOIN khj_cd.cd_loan_logs l ON l.id = p.log_id "
            "JOIN khj_cd.cd_loans n ON n.id = l.loan_id "
            "WHERE l.happened_at >= %s AND l.happened_at < %s AND " + tien_ck + " > 0 "
            "ORDER BY l.happened_at DESC, p.id DESC", [d1, d2])
        cot = [c[0] for c in cur.description]
        phien = [dict(zip(cot, r)) for r in cur.fetchall()]
        cur.execute("SELECT id, direction, trans_amount, ma_chung_tu, transaction_time, description FROM bank_notifications "
                    "WHERE loai_chung_tu = 'CD' AND transaction_time >= %s AND transaction_time < %s", [d1, d2])
        cot = [c[0] for c in cur.description]
        bao = [dict(zip(cot, r)) for r in cur.fetchall()]
    ten = {r['id']: _ten_khach(r['customer_snapshot']) for r in phien}
    theo_ma = {}
    for b in bao:
        theo_ma.setdefault(str(b['ma_chung_tu'] or '').strip(), []).append(b)
    ra, da_gan = [], set()
    for r in phien:
        ma = str(r['payment_ref'] or '').strip()
        huong = 'in' if str(r['direction']).upper() == 'IN' else 'out'
        ung = [b for code in sorted(ma_ck_cam_do(r)) for b in theo_ma.get(code, [])
               if str(b['direction']).lower() == huong and b['id'] not in da_gan]
        da_gan.update(b['id'] for b in ung)
        ck = M.dec(r['ck'])
        nhan = sum((M.dec(b['trans_amount']) for b in ung), Decimal(0))
        trang_thai = 'cho' if not ung else ('khop' if nhan == ck else 'lech')
        luc = r['happened_at']
        ra.append(dict(gio=luc.strftime('%H:%M') if hasattr(luc, 'strftime') else str(luc)[11:16],
                       ma_ct=str(ung[0]['ma_chung_tu']) if ung else ma, sku=r['sku'] or '', nghiep_vu=CD_NGHIEP_VU.get(int(r['operation_id'] or 0), ''),
                       ra_tien=huong == 'out', khach=ten.get(r['id']) or 'Khách lẻ', nv=r['employee_name'] or '',
                       ck=ck, nhan=nhan, gio_bao=str(ung[0]['transaction_time'])[11:16] if ung else '',
                       khcd=str(r['reconciliation_state'] or ''), trang_thai=trang_thai))
    # Báo CD còn lại: dò ngược mã yymmdd + id phiên. Chỉ cảnh báo ghi TM khi phần CK thực bằng 0;
    # không suy ra hình thức thanh toán chỉ từ việc payment_ref không khớp mã ngân hàng.
    con = [b for b in bao if b['id'] not in da_gan]
    tien_to = ngay.strftime('%y%m%d')
    log_ids = {int(str(b['ma_chung_tu'])[-6:]) for b in con
               if str(b['ma_chung_tu'] or '').startswith(tien_to) and str(b['ma_chung_tu'])[-6:].isdigit()}
    phien_log = {}
    if log_ids:
        with connection.cursor() as cur:
            cur.execute("SELECT l.id, l.operation_id, l.employee_name, n.sku, n.customer_snapshot, "
                        "(SELECT COALESCE(SUM(COALESCE(p.cardPay,CASE WHEN p.channel='BANK' THEN p.amount ELSE 0 END)),0) "
                        "FROM khj_cd.cd_payments p WHERE p.log_id=l.id AND p.direction='IN') ck_in, "
                        "(SELECT COALESCE(SUM(COALESCE(p.cardPay,CASE WHEN p.channel='BANK' THEN p.amount ELSE 0 END)),0) "
                        "FROM khj_cd.cd_payments p WHERE p.log_id=l.id AND p.direction='OUT') ck_out "
                        "FROM khj_cd.cd_loan_logs l JOIN khj_cd.cd_loans n ON n.id = l.loan_id "
                        "WHERE l.id IN (" + ','.join(['%s'] * len(log_ids)) + ")", list(log_ids))
            phien_log = {r[0]: r for r in cur.fetchall()}
    la = []
    for b in con:
        ma = str(b['ma_chung_tu'] or '')
        pl = phien_log.get(int(ma[-6:])) if ma.startswith(tien_to) and ma[-6:].isdigit() else None
        ra_tien = str(b['direction']).lower() == 'out'
        ck = M.dec(pl[6 if ra_tien else 5]) if pl else Decimal(0)
        nhan = M.dec(b['trans_amount'])
        trang_thai = ('khop' if nhan == ck else 'lech') if ck > 0 else ('ghi_tm' if pl else 'la')
        la.append(dict(gio=str(b['transaction_time'])[11:16], ma_ct=ma,
                       sku=(pl[3] if pl else '') or '', nghiep_vu=CD_NGHIEP_VU.get(int(pl[1] or 0), '') if pl else '',
                       ra_tien=ra_tien, khach=_ten_khach(pl[4]) if pl else '',
                       nv=(pl[2] if pl else '') or '', ck=ck, nhan=nhan,
                       gio_bao=str(b['transaction_time'])[11:16], khcd='',
                       trang_thai=trang_thai, mo_ta=b['description'] or ''))
    return ra + la


def tien_mat_cam_do(gd):
    """Chỉ đối chiếu phiên thu tiền còn hiệu lực; phiên chi ra không có Thu khách."""
    return thieu_tien_mat([
        dict(bill_code=r['ma'], session_id=r['id'], nghiep_vu=r['nghiep_vu'], gio=r['gio'],
             nhan_vien=r.get('nv') or '', pay=M.dec(r['tong']), cash=M.dec(r['tien_mat']),
             card=M.dec(r['ck']), thu_khach=M.dec(r['thu_khach']))
        for r in gd if not r['huy'] and not r['ra_tien'] and r.get('thu_khach') is not None])


def thong_ke_cam_do(gd, ck):
    """KPI nghiệp vụ tách khỏi chiều của thanh toán; ngân hàng chỉ cộng báo tiền thực."""
    live = [r for r in gd if not r['huy']]
    chi = [r for r in live if r['nghiep_vu'] in ('Cầm mới', 'Cầm thêm')]
    thu = [r for r in live if r['nghiep_vu'] in ('Gia hạn', 'Trả bớt', 'Chuộc đồ')]
    nhan = [r for r in live if r['nghiep_vu'] not in ('Cầm mới', 'Cầm thêm')]
    vao = sum((M.dec(r['nhan']) for r in ck if not r['ra_tien']), Decimal(0))
    ra = sum((M.dec(r['nhan']) for r in ck if r['ra_tien']), Decimal(0))
    cash = tien_mat_cam_do(gd)
    return dict(chi=sum((M.dec(r['tong']) for r in chi), Decimal(0)),
                thu=sum((M.dec(r['tong']) for r in thu), Decimal(0)),
                tien_mat=sum((M.dec(r['tien_mat']) for r in nhan if M.dec(r['tien_mat']) > 0), Decimal(0)),
                ck=sum((M.dec(r['ck']) for r in nhan), Decimal(0)),
                thu_khach=sum((M.dec(r.get('thu_khach')) for r in nhan), Decimal(0)),
                thieu_tm=cash['thieu'], ck_vao=vao, ck_ra=ra, ck_rong=vao-ra)


def do_cam_do(ngay):
    """Khối DÒ CẦM ĐỒ: giao dịch trong ngày (hàm dùng chung với popup CHECK GOLD) + CK cầm đồ + số tổng.

    THU KHÁCH (29/09/2026) = tiền mặt khách đưa thực mà quầy đã xác nhận — cột money_flow.cus_cash của dòng chiếu
    phiên KHCD (source_type cd_loan_log, source_id = id phiên), cùng nguồn "Nhận …" của thẻ CHECK GOLD. Chỉ có
    nghĩa với phiên tiền VÀO; phiên tiệm chi ra để trống."""
    from collections import Counter
    from .check_gold import ds_cam_do
    from .models import MoneyFlow
    gd, tong = ds_cam_do(ngay)
    thu = dict(MoneyFlow.objects.filter(source_system='KHCD', source_type='cd_loan_log',
                                        source_id__in=[str(r['id']) for r in gd]).values_list('source_id', 'cus_cash'))
    for r in gd:
        r['thu_khach'] = None if r['ra_tien'] else M.dec(thu.get(str(r['id'])))
    tong['thu_khach'] = sum((r['thu_khach'] for r in gd if r['thu_khach'] and not r['huy']), Decimal(0))
    tong['theo_nv'] = Counter(r['nghiep_vu'] for r in gd if not r['huy']).most_common()
    ck = ck_cam_do(ngay)
    tong.update(thong_ke_cam_do(gd, ck))
    tong.update(ck_so=sum(1 for r in ck if r['trang_thai'] not in ('la', 'ghi_tm')),
                ck_tien=sum((r['ck'] for r in ck), Decimal(0)),
                ck_cho=sum(1 for r in ck if r['trang_thai'] in ('cho', 'lech')),
                ck_la=sum(1 for r in ck if r['trang_thai'] == 'la'),
                ck_ghi_tm=sum(1 for r in ck if r['trang_thai'] == 'ghi_tm'),
                ck_ngan_hang=sum((r['nhan'] for r in ck), Decimal(0)))
    return {'cd_gd': gd, 'cd_tong': tong, 'cd_ck': ck, 'cd_thieu_tm': tien_mat_cam_do(gd)}


def _ck_la_cam_do(row):
    if str(row.get('loai_chung_tu') or '').strip().upper() == 'CD':
        return True
    code = str(row.get('ma_chung_tu') or '').strip()
    # 14 số là khuôn YYMM + phiếu + phiên KHCD. Mã 12 số có thể là HĐ bán;
    # chỉ loại mã 12 số khi đã được phân loại CD, không đoán theo độ dài.
    return bool(re.fullmatch(r'\d{14}', code) and 1 <= int(code[2:4]) <= 12)


def _ck_ngan_hang(ngay, all_non_pawn=False):
    """Dò phiếu: mọi CK vào trừ KHCD; mặc định giữ nguồn HD/QR cho đối chiếu sổ sách."""
    condition = "COALESCE(loai_chung_tu,'') <> 'CD'" if all_non_pawn else "loai_chung_tu IN ('HD','QR')"
    with connection.cursor() as cur:
        cur.execute("SELECT id, transaction_time, trans_amount, bank_name, bank_number, acc_name, description, ma_chung_tu, loai_chung_tu "
                    "FROM bank_notifications WHERE direction='in' AND " + condition + " "
                    "AND transaction_time >= %s AND transaction_time < %s "
                    "ORDER BY transaction_time, id", [ngay, ngay + dt.timedelta(days=1)])
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    return [r for r in rows if not _ck_la_cam_do(r)] if all_non_pawn else rows


DICH_VU = {'RETAIL': 'Bán hàng', 'GOLD_BUY': 'Thâu vàng', 'DEPOSIT': 'Cọc', 'PAWN': 'Cầm đồ', 'REDEEM': 'Chuộc đồ'}


def ck_trong_ngay(ngay, ma_da_kiem=(), kk=()):
    """CK VÀO TRONG NGÀY (GĐ chốt 22/09/2026) — DS lấy THẲNG bank_notifications direction='in' trong ngày, chỉ MySQL.

    Mỗi khoản 1 dòng, hiển thị đơn giản: giờ · Mã HĐ (= ma_chung_tu do skill tách, kèm loại) · người CK · số tiền · checked.
    checked = khoản đã được XÁC NHẬN vào một phiếu money_flow IN trong ngày (cùng nguồn "đã nhận" của trang mobile
    receipts_by_flow: khóa id bank_notifications; phiếu KHCD so theo mã chứng từ) — còn lại là uncheck."""
    from .models import MoneyFlow, MoneyFlowBankReceipt
    from .mobile_receipts import receipts_by_flow
    flows = list(MoneyFlow.objects.filter(direction=MoneyFlow.IN, is_void=False, business_date=ngay).order_by('id'))
    rec = receipts_by_flow(flows) if flows else {}
    da_dung, ma_xac_nhan = set(), set()
    for f in flows:
        tien = {k: v for k, v in (rec.get(f.pk) or {}).items() if v > 0}
        if tien:
            da_dung.update(int(k) for k in tien if not str(k).startswith('cd:'))
            if any(str(k).startswith('cd:') for k in tien):
                ma_xac_nhan.add(ma_gon(f.source_bill_code or f.source_id))
    # Một phiếu có thể nhận nhiều lần. CardPay của lần trước không xác nhận
    # khoản mới cùng mã, và không được thay trạng thái của biên nhận đang chờ.
    bao_co = _ck_ngan_hang(ngay, all_non_pawn=True)
    bien_nhan = {
        pk: (huong, trang_thai) for pk, huong, trang_thai in MoneyFlowBankReceipt.objects.filter(
            notification_id__in=[n['id'] for n in bao_co]
        ).values_list('notification_id', 'direction', 'status')
    }
    ma_co_bien_nhan = {n['ma_chung_tu'] for n in bao_co if n['id'] in bien_nhan}
    tong_theo_ma = {}
    for n in bao_co:
        ma = n['ma_chung_tu']
        if ma and ma not in ma_co_bien_nhan:
            tong_theo_ma[ma] = tong_theo_ma.get(ma, M.D0) + M.dec(n['trans_amount'])
    # Giữ đối chiếu PMV cũ khi chưa có sổ biên nhận và khớp đủ tổng theo mã.
    co_ck_kk = {ma_gon(r['bill_code']) for r in kk if r.get('card') and r['card'] > 0
                and r['card'] == tong_theo_ma.get(ma_gon(r['bill_code']))}
    ra = []
    for n in bao_co:
        t = n['transaction_time']      # cột này là CHUỖI 'YYYY-MM-DD HH:MM:SS' trong bank_notifications (có nơi là datetime)
        ma = n.get('ma_chung_tu') or ''
        receipt = bien_nhan.get(n['id'])
        checked = n['id'] in da_dung
        if receipt:
            checked = checked and receipt == ('IN', 'applied')
        elif ma and ma not in ma_co_bien_nhan:
            checked = checked or ma in ma_xac_nhan or ma in co_ck_kk
        ra.append(dict(id=n['id'], gio=t.strftime('%H:%M') if hasattr(t, 'strftime') else str(t or '')[11:16],
                       ma=ma, loai_ma=n.get('loai_chung_tu') or '', tien_ck=M.dec(n['trans_amount']),
                       khach=(n.get('acc_name') or '').strip(), mo_ta=n['description'] or '',
                       tk_nhan=' '.join(x for x in ((n.get('bank_name') or '').strip(), str(n.get('bank_number') or '').strip()) if x),
                       checked=checked, pending=receipt == ('IN', 'pending'),
                       loai='xac_nhan' if checked else ('chua_xac_nhan' if ma else 'khong_ro')))
    return ra


# ─────────────────────────── views ───────────────────────────
# TRANG ĐỨNG RIÊNG (GĐ chốt 21/09/2026): KHÔNG đăng nhập, KHÔNG menu — @login_not_required vượt LoginRequiredMiddleware.
# Không kiểm quyền; "người kiểm" = tài khoản nếu máy đang đăng nhập KHBL, không thì IP máy quét
# (22/12/2026: Caddy gửi X-KHBL-Client-IP — waitress xóa X-Forwarded-For nên trước đây mọi máy đều thành 127.0.0.1).
from django.contrib.auth.decorators import login_not_required
from django.views.decorators.http import require_GET, require_POST, require_http_methods


def _ngay(request, key='d'):
    try:
        return dt.date.fromisoformat(str(request.GET.get(key) or request.POST.get(key) or '')[:10])
    except ValueError:
        return timezone.localdate()


def _ip_may(request):
    """IP máy gửi request. Chỉ tin X-KHBL-Client-IP khi request đến từ chính Caddy (127.0.0.1) — Caddy GHI ĐÈ header
    này bằng {remote_host}, máy LAN không tự đặt được."""
    ip = request.META.get('REMOTE_ADDR') or ''
    if ip in ('127.0.0.1', '::1'):
        hop = (request.META.get('HTTP_X_KHBL_CLIENT_IP') or '').strip()
        try:
            ip = str(ipaddress.ip_address(hop)) if hop else ip
        except ValueError:
            pass
    return ip


def _nguoi(request):
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return user.username
    return 'máy ' + (_ip_may(request) or '?')


def _xem(request):
    """Nhóm đang mở "Xem tất cả" (css, cách nhau dấu phẩy) — máy khách gửi kèm để vẽ lại vẫn giữ."""
    raw = str(request.GET.get('xem') or request.POST.get('xem') or '')
    return {x for x in raw.split(',') if x in NHOM_CSS}


class _Do:
    """Đo thời gian từng phần 1 request → header Server-Timing (xem ở DevTools máy quầy) + nhật ký quét (22/12/2026)."""

    def __init__(self):
        self.t0 = time.perf_counter()
        self.kk = self.db = self.ve = 0.0
        self.so_kk = self.so_db = 0
        self.kk_loi = False

    def tong(self):
        return (time.perf_counter() - self.t0) * 1000

    def db_wrapper(self, execute, sql, params, many, context):
        t = time.perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.db += (time.perf_counter() - t) * 1000
            self.so_db += 1

    def gan(self, ra, request=None):
        if request is not None:                   # máy quét luôn giữ mã CSRF đúng với cookie hiện tại (22/12/2026)
            co_cookie = 'CSRF_COOKIE' in request.META
            can_cap = request.META.get('CSRF_COOKIE_NEEDS_UPDATE', False)
            ra['X-CB-CSRF'] = get_token(request)
            if co_cookie:                         # chỉ ĐỌC mã — không gửi lại cookie cũ (đè mã vừa đổi khi đăng nhập ở thẻ khác)
                request.META['CSRF_COOKIE_NEEDS_UPDATE'] = can_cap
        ra['Server-Timing'] = (f'kk;dur={self.kk:.1f};desc="KK x{self.so_kk}", db;dur={self.db:.1f};desc="MySQL x{self.so_db}", '
                               f'render;dur={self.ve:.1f}, total;dur={self.tong():.1f}')
        return ra


class _DoKK:
    """Bọc client KK để cộng dồn thời gian các lần query; thuộc tính khác (target…) chuyển thẳng về client gốc.
    han (giây): hạn kết nối + hạn câu lệnh cho đường QUÉT (chỉ áp với client KK thật). Lỗi đọc KK → do_t.kk_loi = True."""

    def __init__(self, c, do_t, han=None):
        self._c, self._do, self._han = c, do_t, han

    def query(self, sql, params=()):
        from apps.pmv.client import PmvClient
        t = time.perf_counter()
        try:
            if self._han and isinstance(self._c, PmvClient):
                from apps.pmv import gateway
                return gateway.pmv_read(sql, params, tag=self._c.tag, audit=False, target=self._c.target,
                                        timeout=self._han, query_timeout=self._han)
            return self._c.query(sql, params)
        except Exception:
            self._do.kk_loi = True
            raise
        finally:
            self._do.kk += (time.perf_counter() - t) * 1000
            self._do.so_kk += 1

    def __getattr__(self, ten):
        return getattr(self._c, ten)


def _danh_dau(x, nhan, kk_trn):
    """Gắn cờ hiển thị cho 1 tờ đã kiểm (giống bang_ngay): cọc · CK nhận mới nhất · lệch · KK nay đã hủy."""
    x.la_coc = x.source_type == 'DEPOSIT'
    x.ck_nhan_moi, x.ck_so_lan_moi = nhan.get(ma_gon(x.bill_code), (Decimal(0), 0))
    x.ck_lech = x.chuyen_khoan > 0 and x.ck_nhan_moi != x.chuyen_khoan
    x.da_huy = kk_trn is not None and x.trn_id not in kk_trn
    return x


def _do(request):
    return (request.GET.get('do') or request.POST.get('do')) == '1'


def _cd(request):
    """Cờ DÒ CẦM ĐỒ — cùng cách giữ trạng thái với cờ dò phiếu bán."""
    return (request.GET.get('cd') or request.POST.get('cd')) == '1'


def _render(request, ngay, tin=None, loi=None, full=False, kieu=None, do_t=None, han=None):
    """han (giây): khối do máy quét xin (làm mới / xin mã CSRF / vẽ lại sau quét) — đọc KK có hạn + tôn trọng ngắt KK.
    Đọc KK lỗi → header X-CB-KK-Loi: 1 (máy quét không đè bảng đang có bằng trang lỗi khi tự làm mới nền)."""
    from django.shortcuts import render
    from . import services as S
    do_t = do_t or _Do()
    ctx = {'ngay': ngay, 'hom_nay': timezone.localdate(), 'tin': tin, 'loi_quet': loi, 'do': _do(request),
           'cd': _cd(request), 'kq_kieu': kieu or ('loi' if loi else 'ok'), 'xem': _xem(request), 'so_dong': SO_DONG_NHOM}
    if ctx['do'] and ctx['cd']:                   # hai chế độ dò loại trừ nhau (GĐ chốt 29/09/2026) — ưu tiên cầm đồ
        ctx['do'] = False
    with connection.execute_wrapper(do_t.db_wrapper):
        try:
            if han and time.monotonic() < _kk_ngat['den']:
                raise LoiKKNgat('máy KK vừa không trả lời')
            ctx.update(bang_ngay(_DoKK(S.client('check_bill'), do_t, han=han), ngay, do=ctx['do'], xem=ctx['xem']))
        except LoiKKNgat as exc:
            ctx['loi'] = str(exc)
        except Exception as exc:                  # KK trục trặc: báo rõ, sổ đã kiểm vẫn còn nguyên
            log.exception('CHECK BILL: không đọc được KK ngày %s', ngay)
            if han and do_t.kk_loi:
                _kk_ngat['den'] = time.monotonic() + KK_NGAT_GIAY
            ctx['loi'] = _loi_kk(exc)
        if ctx['cd']:                             # dò cầm đồ đọc khj_cd + MySQL, KHÔNG phụ thuộc máy KK
            try:
                ctx.update(do_cam_do(ngay))
            except Exception as exc:
                log.exception('CHECK BILL: dò cầm đồ lỗi ngày %s', ngay)
                ctx['cd_loi'] = str(exc)
        t = time.perf_counter()
        if full:
            ra = render(request, 'pos/check_bill.html', ctx)
        else:                                     # khối HTMX không dùng request/csrf → bỏ qua context processor
            ra = HttpResponse(render_to_string('pos/_check_bill_so_lieu.html', ctx))
        do_t.ve = (time.perf_counter() - t) * 1000
    if ctx.get('loi'):
        ra['X-CB-KK-Loi'] = '1'
    return do_t.gan(ra, request)


def _ve_nhom(request, ngay, css, tat_ca):
    """Nút "Xem tất cả / Thu gọn" của 1 nhóm: chỉ vẽ lại thẻ nhóm đó (22/12/2026)."""
    from . import services as S
    do_t = _Do()
    ma, nhan_nhom = NHOM_CSS[css]
    with connection.execute_wrapper(do_t.db_wrapper):
        dong = list(CheckBill.objects.filter(ngay=ngay, kieu=ma).order_by('-kiem_luc'))
        c = _DoKK(S.client('check_bill'), do_t)
        try:
            kk_trn = {r['trn_id'] for r in hd_hop_le(c, ngay)[0]}
        except Exception:
            log.exception('CHECK BILL: không đọc được KK / sổ hủy cọc ngày %s (vẽ nhóm %s)', ngay, css)
            cu = kk_nho_cu(c, ngay)                         # KK lỗi: lấy bản nhớ gần nhất để vẫn bỏ được tờ đã hủy
            kk_trn = None if cu is None else {r['trn_id'] for r in cu if r['trn_id'] not in _huy_an_toan(c, cu)}
        nhan = ck_nhan([x.bill_code for x in dong])
        for x in dong:
            _danh_dau(x, nhan, kk_trn)
        if kk_trn is None:
            # chưa từng đọc được KK (vd vừa RESET): tối thiểu bỏ phiếu cọc đã hủy theo sổ MySQL. Tờ đã kiểm không lưu
            # trạng thái KK nên ngoại lệ "KK đã dùng cọc" không xét được ở đây — chấp nhận (chỉ khi KK lỗi).
            huy = _huy_an_toan(c, [dict(trn_id=x.trn_id, bill_code=x.bill_code, source_type=x.source_type) for x in dong])
            for x in dong:
                x.da_huy = x.trn_id in huy
        dong = [x for x in dong if not x.da_huy]           # giống bang_ngay: tờ nay đã hủy không nằm trong nhóm
        t = time.perf_counter()
        ra = HttpResponse(render_to_string('pos/_check_bill_nhom.html', {
            'g': nhom_dict(ma, nhan_nhom, css, dong, tat_ca=tat_ca), 'ngay': ngay, 'so_dong': SO_DONG_NHOM}))
        do_t.ve = (time.perf_counter() - t) * 1000
    return do_t.gan(ra, request)


@login_not_required
@require_GET
def trang(request):
    ngay = _ngay(request)
    if request.headers.get('HX-Request') and request.GET.get('nhom') in NHOM_CSS:
        return _ve_nhom(request, ngay, request.GET['nhom'], request.GET.get('tat_ca') == '1')
    hx = bool(request.headers.get('HX-Request'))      # khối HTMX = máy quét xin / bật tắt dò → đọc KK có hạn 8 giây
    return _render(request, ngay, full=not hx, han=KK_HAN_QUET if hx else None)


def _tra_delta(request, c, do_t, ngay, cb, tin, loi, kieu):
    """ĐỢT 2 (GĐ duyệt 22/12/2026): quét xong chỉ trả PHẦN THAY ĐỔI (HTMX OOB) thay vì cả khối số liệu —
    thông báo · thẻ ĐÃ KIỂM/CÒN THIẾU · đầu nhóm + 1 dòng mới · nút Kiểm lại · dòng danh sách (khi Dò phiếu bán).
    Kích thước + thời gian KHÔNG tăng theo số tờ đã quét. cb=None (lỗi / trùng / HĐ ngày khác / Dò cầm đồ) → chỉ thông báo.
    Số liệu còn lại (Σ tiền KK, CK ngân hàng, HĐ bị hủy) làm mới khi vẽ cả khối: máy khách tự xin sau 12 giây ngừng quét."""
    ctx = {'ngay': ngay, 'tin': tin, 'loi_quet': loi, 'kq_kieu': kieu, 'so_dong': SO_DONG_NHOM}
    if cb is not None and not _cd(request):
        kk = hd_hop_le(c, ngay)[0]                # đã bỏ phiếu cọc HỦY — cùng cách tính với bang_ngay
        theo_trn = {r['trn_id']: r for r in kk}
        if cb.trn_id not in theo_trn:             # HĐ lập sau lần đọc trước → đọc lại KK, cập nhật bản nhớ
            kk = hd_hop_le(c, ngay, moi=True)[0]
            theo_trn = {r['trn_id']: r for r in kk}
        da_trn = set(CheckBill.objects.filter(ngay=ngay).values_list('trn_id', flat=True))
        thieu = [r for r in kk if r['trn_id'] not in da_trn]
        so_da = sum(1 for t in da_trn if t in theo_trn)
        kpi = dict(so_kk=len(kk), so_da=so_da, so_thieu=len(thieu), phan_tram=phan_tram(so_da, len(kk)), so_so=len(da_trn),
                   thieu_tien=sum((r['tong'] for r in thieu), Decimal(0)), thieu_lech=sum(1 for r in thieu if r['lech']))
        css = next(css for m, _, css in NHOM if m == cb.kieu)
        # đầu nhóm: chỉ cộng tờ còn hợp lệ trên KK (giống bang_ngay — tờ nay đã hủy không cộng)
        hop_le = set(theo_trn)
        hang = list(CheckBill.objects.filter(ngay=ngay, kieu=cb.kieu).values_list('pk', 'trn_id', 'tong', 'tien_mat', 'chuyen_khoan'))
        hop = [h for h in hang if h[1] in hop_le]
        ctx['bo_pk'] = [h[0] for h in hang if h[1] not in hop_le]   # tờ nay đã hủy / KK không còn: gỡ khỏi thẻ (OOB delete)
        _danh_dau(cb, {ma_gon(cb.bill_code): (cb.ck_nhan, cb.ck_so_lan)}, hop_le)
        g = nhom_dict(cb.kieu, NHOM_CSS[css][1], css, [cb], tat_ca=css in _xem(request), so=len(hop),
                      tong=sum((h[2] for h in hop), Decimal(0)), tm=sum((h[3] for h in hop), Decimal(0)),
                      ck=sum((h[4] for h in hop), Decimal(0)))
        ctx.update(kpi=kpi, g=g, x=cb, do=_do(request))
        if ctx['do'] and cb.trn_id in theo_trn:
            r = theo_trn[cb.trn_id]
            r.update(da_kiem=True, ck_nhan=cb.ck_nhan, dom_id=dom_id(cb.trn_id))
            ctx['r'] = r
    t = time.perf_counter()
    ra = HttpResponse(render_to_string('pos/_check_bill_quet_delta.html', ctx))
    do_t.ve = (time.perf_counter() - t) * 1000
    ra['X-CB-Delta'] = '1'
    return do_t.gan(ra, request)


_T_MAY = re.compile(r'^\d{1,6},\d{1,6},\d{1,7}$')


def _nhat_ky_quet(request, do_t, ma, kieu, ra):
    """1 dòng/lần quét để đo độ trễ thật ở máy quầy: phần máy chủ + (gửi, vẽ, chờ hàng đợi) của lần quét TRƯỚC do máy quét đo."""
    t_may = str(request.POST.get('_t') or '')
    log.info('CHECK BILL quét %s %s · %s · kk %.0fms/%d · db %.0fms/%d · vẽ %.0fms · tổng %.0fms · %s %dB%s',
             kieu, re.sub(r'[^0-9A-Za-z-]', '', ma)[:20], _ip_may(request), do_t.kk, do_t.so_kk, do_t.db, do_t.so_db,
             do_t.ve, do_t.tong(), 'delta' if ra.has_header('X-CB-Delta') else 'full', len(ra.content),
             f' · máy quét lần trước gửi,vẽ,chờ = {t_may} ms' if _T_MAY.match(t_may) else '')


def _tin_ok(cb, ngay, them=''):
    tin = f'✓ {cb.bill_code} · {cb.get_kieu_display()} · {M.money_vn(cb.tong)}{them}'
    if cb.ngay != ngay:
        return tin + f' — hóa đơn của ngày {cb.ngay:%d/%m/%Y}, đã ghi vào đúng ngày đó', 'chu_y'
    return tin, 'ok'


@login_not_required
@require_POST
def quet(request):
    """Quét 1 mã. Máy quét (js/check_bill_quet.js) gửi delta=1 → trả phần thay đổi; lai=1 = gửi lại mã đã gửi mà mất câu trả lời.
    Lỗi KK / máy chủ (không phải lỗi nghiệp vụ) → HTTP 503 + X-CB-Thu-Lai: máy quét GIỮ mã trong hàng và tự gửi lại.
    X-CB-Thu-Lai = 'kk' (máy KK không trả lời) | 'he-thong' (mất kết nối CSDL MySQL / khóa chờ) → gửi lại mãi tới khi lên;
    'may-chu' (lỗi riêng mã này) → máy quét thử 3 lần rồi đưa mã sang danh sách "chưa kiểm được", quét tiếp các mã sau.
    Ngắt KK chỉ áp cho máy quét (delta) — trang cũ chưa F5 không tự gửi lại nên vẫn đọc KK như trước."""
    from . import services as S
    do_t = _Do()
    ngay = _ngay(request)
    ma_quet = str(request.POST.get('ma', ''))[:60]
    delta = request.POST.get('delta') == '1' and bool(request.headers.get('HX-Request'))   # trang cũ chưa F5 → vẽ cả khối
    nguoi = ''
    cb, tin, loi, kieu, ra, thu_lai = None, None, None, 'ok', None, ''
    with connection.execute_wrapper(do_t.db_wrapper):
        c = _DoKK(S.client('check_bill'), do_t, han=KK_HAN_QUET)
        try:
            nguoi = _nguoi(request)               # đọc phiên đăng nhập (MySQL) — trong try để mất CSDL cũng báo 'he-thong'
            if delta and time.monotonic() < _kk_ngat['den']:
                do_t.kk_loi = True
                raise LoiKKNgat('máy KK vừa không trả lời — máy quét tự gửi lại sau vài giây.')
            cb = kiem(c, ma_quet, nguoi)
            tin, kieu = _tin_ok(cb, ngay)
        except LoiKiem as exc:
            cu = exc.cu
            if (request.POST.get('lai') == '1' and cu is not None and cu.nguoi_kiem == nguoi[:150]
                    and timezone.now() - cu.kiem_luc < LAI_TOI_DA):
                # lần gửi trước ĐÃ lưu, chỉ mất câu trả lời (mạng chập / quá 20 giây) → báo thành công, không kêu "trùng"
                cb = cu
                tin, kieu = _tin_ok(cb, ngay, ' (đã lưu ở lần gửi trước)')
            else:
                loi, kieu = str(exc), exc.kieu
        except LoiKKNgat as exc:
            loi, kieu, thu_lai = f'Chưa kiểm được mã {ma_quet}: {exc}', 'loi', 'kk'
        except Exception as exc:
            log.exception('CHECK BILL: quét lỗi')
            if do_t.kk_loi:
                _kk_ngat['den'] = time.monotonic() + KK_NGAT_GIAY
            thu_lai = 'kk' if do_t.kk_loi else 'he-thong' if isinstance(exc, (OperationalError, InterfaceError)) else 'may-chu'
            loi, kieu = f'Chưa kiểm được mã {ma_quet}: {_loi_kk(exc)}', 'loi'
        if delta:
            try:
                ra = _tra_delta(request, c, do_t, ngay, cb if cb is not None and cb.ngay == ngay else None, tin, loi, kieu)
                if thu_lai:
                    ra.status_code = 503
                    ra['X-CB-Thu-Lai'] = thu_lai
            except Exception:
                log.exception('CHECK BILL: vẽ phần thay đổi lỗi — vẽ lại cả khối')
    if ra is None:
        ra = _render(request, ngay, tin=tin, loi=loi, kieu=kieu, do_t=do_t, han=KK_HAN_QUET if delta else None)
    _nhat_ky_quet(request, do_t, ma_quet, kieu, ra)
    return ra


@login_not_required
@require_POST
def xoa(request, pk):
    cb = CheckBill.objects.filter(pk=pk).first()
    ngay = cb.ngay if cb else _ngay(request)
    if cb:
        log.info('CHECK BILL: %s bỏ kiểm %s (kiểm bởi %s)', _nguoi(request), cb.bill_code, cb.nguoi_kiem)
        cb.delete()
    return _render(request, ngay, tin=f'Đã bỏ kiểm {cb.bill_code} — quét lại khi cần.' if cb else None)


@login_not_required
@require_POST
def kiem_lai(request):
    ngay = _ngay(request)
    n, _ = CheckBill.objects.filter(ngay=ngay).delete()
    log.warning('CHECK BILL: %s KIỂM LẠI ngày %s — xóa %s dòng', _nguoi(request), ngay, n)
    return _render(request, ngay, tin=f'Đã xóa {n} hóa đơn đã kiểm của ngày {ngay:%d/%m/%Y} — bắt đầu quét lại.')


def _loi_kk(exc):
    from .customer import error_message
    return error_message(exc)


# ─────── SỬA MÃ CHỨNG TỪ CỦA 1 KHOẢN CK + GHI TIỀN LÊN KK (GĐ chốt 23/09/2026) ───────
def ck_mot_dong(pk):
    """1 dòng bank_notifications tiền VÀO — cho popup sửa mã."""
    with connection.cursor() as cur:
        cur.execute("SELECT id, transaction_time, trans_amount, bank_name, bank_number, description, ma_chung_tu "
                    "FROM bank_notifications WHERE id=%s AND direction='in'", [pk])
        row = cur.fetchone()
    return dict(zip(('id', 'gio', 'tien', 'bank_name', 'bank_number', 'mo_ta', 'ma'), row)) if row else None


def sua_ma_va_ghi_kk(c, pk, ma_nhap, nguoi):
    """Ghi mã chứng từ cho khoản CK rồi phân bổ CardPay / CashPay của ĐÚNG hóa đơn đó trên KK.

    Mã nhận mọi kiểu gõ: '26-09-23-000096' / '260923000096'. CardPay ghi = TỔNG mọi khoản CK VÀO mang cùng mã
    (một HĐ có thể nhận nhiều lần chuyển), CashPay = PayAmount − CardPay. Ghi qua gateway pmv_in_allocate —
    cùng đường ghi với màn Mobile: có khóa ghi, kiểm trigger, đọc lại đối chiếu, audit."""
    from .models import GoldBill, MoneyFlow
    if getattr(c, 'target', 'kk') != 'kk':
        raise LoiKiem('CHECK BILL chỉ phân bổ tiền cho hóa đơn trên KK.')
    ma = ma_gon(ma_nhap)
    if len(ma) != 12 or not ma.isdigit():
        raise LoiKiem('Mã chứng từ phải là 12 chữ số, ví dụ 26-09-23-000096.')
    dong = ck_mot_dong(pk)
    if not dong:
        raise LoiKiem('Không tìm thấy khoản chuyển khoản này.')
    bill_code = f'{ma[:2]}-{ma[2:4]}-{ma[4:6]}-{ma[6:]}'
    rows = c.query("SELECT "+COT+"WHERE b.BillCode=? AND b.IsDel='0' AND b.Status='C'", (bill_code,))
    if len(rows) != 1:
        raise LoiKiem(f'Không tìm thấy duy nhất hóa đơn {bill_code} đã chốt trên KK.')
    trn_id, tong = str(rows[0]['TrnID']).strip(), M.dec(rows[0]['PayAmount'])
    service=rows[0].get('source_type') or 'RETAIL'
    local = service == 'RETAIL' and GoldBill.objects.filter(target='kk', trn_id=trn_id).exists()
    if local:
        from .money_in import assign_retail_receipts
        try:
            ck = assign_retail_receipts(trn_id, bill_code, tong, pk, nguoi)
        except (ValueError, IntegrityError) as exc:
            if isinstance(exc, IntegrityError):
                raise LoiKiem('Chứng từ đang được tác vụ khác ghi nhận, vui lòng kiểm tra lại.') from exc
            raise LoiKiem(str(exc)) from exc
    else:
        if service == 'RETAIL' and MoneyFlow.objects.filter(
                source_system='KHBL', source_type='gold_bill_retail', source_id=trn_id).exists():
            raise LoiKiem('Có dòng tiền nhưng thiếu bản lưu hóa đơn. Cần đối chiếu trước khi ghi.')
        ck = _ghi_kk_khong_qua_so_ban(service, trn_id, bill_code, ma, tong, pk)
    log.info('CHECK BILL: %s gán CK #%s → %s, ghi KK CardPay=%s CashPay=%s', nguoi, pk, bill_code, ck, tong - ck)
    return f'✓ {bill_code} · CardPay {M.money_vn(ck)} · CashPay {M.money_vn(tong - ck)}'


@transaction.atomic
def _ghi_kk_khong_qua_so_ban(service, trn_id, bill_code, ma, tong, pk):
    """Giữ cách phân bổ của phiếu cọc và hóa đơn chỉ có trên PMV."""
    from apps.pmv import gateway
    from .models import MoneyFlowBankReceipt
    with connection.cursor() as cur:
        cur.execute("SELECT id FROM bank_notifications WHERE id=%s AND direction='in'" +
                    (" FOR UPDATE" if connection.features.has_select_for_update else ""), [pk])
        if not cur.fetchone() or MoneyFlowBankReceipt.objects.filter(notification_id=pk).exclude(
                flow__source_id=trn_id, flow__source_system='KHBL').exists():
            raise LoiKiem('Khoản chuyển đã được dùng cho chứng từ khác hoặc không còn hiệu lực.')
        cur.execute("UPDATE bank_notifications SET ma_chung_tu=%s, loai_chung_tu='HD', nhan_dien_luc=%s WHERE id=%s",
                    [ma, timezone.localtime().replace(tzinfo=None, microsecond=0), pk])
        cur.execute("SELECT COALESCE(SUM(trans_amount),0) FROM bank_notifications WHERE direction='in' AND ma_chung_tu=%s", [ma])
        ck = M.dec(cur.fetchone()[0])
    if ck <= 0 or ck > tong:
        raise LoiKiem(f'Tiền CK {M.money_vn(ck)} không hợp lệ với hóa đơn {bill_code} ({M.money_vn(tong)}) — kiểm tra lại mã.')
    snap = gateway.pmv_in_snapshot(service, bill_code, trn_id)
    gateway.pmv_in_allocate(service, snap, ck)
    return ck


@login_not_required
@require_http_methods(['GET', 'POST'])
def ck_sua(request, pk):
    from django.shortcuts import render
    from . import services as S
    ngay = _ngay(request)
    if request.method == 'GET':
        dong = ck_mot_dong(pk)
        if not dong:
            return HttpResponse('')
        return render(request, 'pos/_check_bill_ck_modal.html', {'ck': dong, 'ngay': ngay})
    try:
        tin = sua_ma_va_ghi_kk(S.client('check_bill'), pk, request.POST.get('ma', ''), _nguoi(request))
    except LoiKiem as exc:
        dong = ck_mot_dong(pk)
        return render(request, 'pos/_check_bill_ck_modal.html', {'ck': dong, 'ngay': ngay, 'loi': str(exc),
                                                                 'ma_nhap': request.POST.get('ma', '')})
    except Exception as exc:
        log.exception('CHECK BILL: ghi KK từ popup sửa mã lỗi')
        return render(request, 'pos/_check_bill_ck_modal.html', {'ck': ck_mot_dong(pk), 'ngay': ngay, 'loi': _loi_kk(exc),
                                                                 'ma_nhap': request.POST.get('ma', '')})
    # 22/12/2026: trước đây OOB outerHTML xóa luôn #cb-modal (đích của request) nên bảng không làm mới, không thấy thông báo
    # → người dùng tưởng chưa lưu, gán lại lần 2. Nay: đổi đích sang khối số liệu + OOB chỉ làm rỗng popup.
    ra = _render(request, ngay, tin=tin)
    ra.content = b'<div id="cb-modal" hx-swap-oob="innerHTML"></div>' + ra.content
    ra['HX-Retarget'] = '#cb-so-lieu'
    ra['HX-Reswap'] = 'innerHTML'
    return ra
