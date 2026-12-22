"""CHECK BILL — phiếu cọc ĐÃ HỦY (GĐ chốt 22/12/2026): Hủy cọc (hoàn hoặc không hoàn) không cộng tổng, không đếm,
ẩn khỏi danh sách; quét tờ giấy → báo đã hủy, không ghi. KK không đổi trạng thái khi hủy cọc → đọc gold_bill."""
import datetime as dt
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import Client, TestCase

from apps.pos import check_bill as CB
from apps.pos.models import CheckBill, DepositOrderState

from .test_check_bill import GiaKK, dong

NGAY = dt.date(2026, 9, 21)
URL = '/banle/bao-cao/check-bill/'
QUET = URL + 'quet/'


def coc(trn, ma, tien, ck=0, thu=None, kk='P'):
    """Phiếu cọc như KK trả qua COT: PayAmount = TienCoc, Status 'C' (hằng của nhánh DEPOSIT), KkStatus = trạng thái thật."""
    return dict(TrnID=trn, BillCode=ma, PayAmount=tien, CashPay=tien - ck, CardPay=ck, ThuKhach=0, KkStatus=kk,
                CreatedDate=dt.datetime(2026, 9, 21), TrnTime='11:00:00', EmpName='Thu', CustName='Khách C',
                source_type='DEPOSIT', Description=json.dumps({'TienKhachTraThuc': thu if thu is not None else tien - ck}))


class KKDich(GiaKK):
    """Client giả có đích (target) như PmvClient thật."""
    def __init__(self, rows, target='kk'):
        super().__init__(rows)
        self.target = target


class KKHong(KKDich):
    """KK lỗi kết nối (sau khi đã từng đọc được)."""
    hong = False

    def query(self, sql, params=()):
        if self.hong:
            raise RuntimeError('ODBC: Communication link failure')
        return super().query(sql, params)


def huy(trn, ma, cs='refund', target='kk', status='P'):
    return DepositOrderState.objects.create(target=target, trn_id=trn, bill_code=ma, fulfilment='cancelled',
                                            cancellation_policy=cs, status=status)


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class CocDaHuyTests(TestCase):
    def setUp(self):
        CB.xoa_nho_kk()
        self.rows = [dong('T1', '26-09-21-000001', 1000, 0), dong('T2', '26-09-21-000002', 800, 500),
                     coc('TDC1', '26-09-21-000010', 500, thu=600),            # cọc HỦY hoàn — có lệch "thu khách"
                     coc('TDC2', '26-09-21-000011', 300, ck=300),             # cọc HỦY không hoàn, trả CK
                     coc('TDC3', '26-09-21-000012', 200)]                     # cọc còn hiệu lực
        self.kk = KKDich(self.rows)
        huy('TDC1', '26-09-21-000010', 'refund')
        huy('TDC2', '26-09-21-000011', 'keep')

    def test_bang_ngay_loai_moi_coc_huy_khoi_tong_dem_danh_sach(self, m_nhan, m_ck):
        b = CB.bang_ngay(self.kk, NGAY, do=True)
        # bảng CK VÀO vẫn nhận ĐỦ danh sách KK: khoản CK thật của phiếu cọc nay đã hủy vẫn tự khớp được
        self.assertIn('TDC1', [r['trn_id'] for r in m_ck.call_args.args[2]])
        k = b['kpi']
        self.assertEqual((k['so_kk'], k['so_thieu'], k['so_coc_huy']), (3, 3, 2))
        self.assertEqual((k['tong'], k['tm'], k['ck'], k['thieu_tien']), (Decimal(2000), Decimal(1500), Decimal(500), Decimal(2000)))
        self.assertEqual([r['trn_id'] for r in b['danh_sach']], ['T1', 'T2', 'TDC3'])            # ẨN HẲN
        self.assertNotIn('TDC1', [r['trn_id'] for r in b['thieu_tm']['dong']])                    # TDC1 lệch thu khách nhưng đã hủy
        self.assertEqual(b['thieu_tm'], CB.thieu_tien_mat(b['danh_sach']))                         # Thiếu TM chỉ trên HĐ hợp lệ

    def test_ma_hd_khac_la_phieu_khac_khong_loai(self, *_):
        # KK dùng lại TrnID cho phiếu khác: sổ hủy ghi mã HĐ khác → KHÔNG được loại phiếu đang có trên KK
        huy('TDC3', '26-09-14-000003')
        b = CB.bang_ngay(self.kk, NGAY)
        self.assertIn('TDC3', [r['trn_id'] for r in b['danh_sach']])

    def test_so_huy_khong_ghi_ma_hd_van_ap(self, *_):
        huy('TDC3', '')                                                   # phiếu hủy cũ không lưu mã HĐ
        self.assertNotIn('TDC3', [r['trn_id'] for r in CB.bang_ngay(self.kk, NGAY)['danh_sach']])
        with self.assertRaises(CB.LoiKiem) as e:
            CB.kiem(self.kk, 'TDC3', 'cb')
        self.assertEqual(e.exception.kieu, 'chu_y')

    def test_chi_doc_so_huy_cung_dich(self, *_):
        b = CB.bang_ngay(KKDich(self.rows, target='sandbox'), NGAY)       # sổ hủy ở đích 'kk' không áp cho 'sandbox'
        self.assertEqual(b['kpi']['so_kk'], 5)

    def test_phieu_ban_khong_bi_dung_toi(self, *_):
        DepositOrderState.objects.filter(trn_id='TDC1').update(trn_id='T1', bill_code='26-09-21-000001')
        b = CB.bang_ngay(self.kk, NGAY)
        self.assertIn('T1', [r['trn_id'] for r in b['danh_sach']])                   # chỉ xét dòng source_type DEPOSIT

    def test_quet_coc_da_huy_bao_va_khong_ghi(self, *_):
        for ma in ('260921000010', 'TDC2'):
            with self.assertRaisesRegex(CB.LoiKiem, 'đã HỦY') as e:
                CB.kiem(self.kk, ma, 'cb')
            self.assertEqual(e.exception.kieu, 'chu_y')
        self.assertIn('không hoàn cọc', str(e.exception))
        self.assertFalse(CheckBill.objects.exists())
        self.assertEqual(CB.kiem(self.kk, '260921000012', 'cb').trn_id, 'TDC3')       # cọc còn hiệu lực vẫn kiểm được

    def test_bo_huy_coc_co_hieu_luc_ngay(self, *_):
        CB.bang_ngay(self.kk, NGAY)                                                     # nạp bản nhớ KK
        DepositOrderState.objects.filter(trn_id='TDC1').update(fulfilment='ready')
        self.assertIn('TDC1', [r['trn_id'] for r in CB.hd_hop_le(self.kk, NGAY)[0]])
        self.assertEqual(CB.kiem(self.kk, 'TDC1', 'cb').trn_id, 'TDC1')

    def test_da_kiem_roi_moi_huy_ra_the_canh_bao_khong_cong_nhom(self, *_):
        DepositOrderState.objects.filter(trn_id='TDC1').update(fulfilment='new')
        CB.kiem(self.kk, '260921000001', 'cb')                                           # T1 → TM 1000
        CB.kiem(self.kk, 'TDC1', 'cb')                                                   # TDC1 → TM 500
        DepositOrderState.objects.filter(trn_id='TDC1').update(fulfilment='cancelled')
        b = CB.bang_ngay(self.kk, NGAY)
        tm = next(g for g in b['nhom'] if g['ma'] == CheckBill.TM)
        self.assertEqual((tm['so'], tm['tong'], [x.trn_id for x in tm['dong']]), (1, Decimal(1000), ['T1']))
        self.assertEqual([(x.trn_id, x.huy_coc) for x in b['huy']], [('TDC1', 'Hủy cọc · hoàn cọc')])
        self.assertEqual((b['kpi']['so_da'], b['kpi']['so_kk'], b['kpi']['so_so']), (1, 3, 2))   # Kiểm lại xóa cả tờ ⚠

    def test_huy_roi_kk_da_dung_coc_van_tinh(self, *_):
        # hủy trong KHBL lúc phiếu còn P, sau đó KK chuyển 'C' (đã dùng vào HĐ bán) → màn Đặt hàng coi là Hoàn thành
        self.rows[2]['KkStatus'] = 'C'
        b = CB.bang_ngay(self.kk, NGAY)
        self.assertIn('TDC1', [r['trn_id'] for r in b['danh_sach']])
        self.assertNotIn('TDC2', [r['trn_id'] for r in b['danh_sach']])
        self.assertEqual(CB.kiem(self.kk, 'TDC1', 'cb').trn_id, 'TDC1')

    def test_huy_khi_kk_da_la_c_van_la_huy(self, *_):
        DepositOrderState.objects.filter(trn_id='TDC2').update(status='C')
        self.rows[3]['KkStatus'] = 'C'
        self.assertNotIn('TDC2', [r['trn_id'] for r in CB.bang_ngay(self.kk, NGAY)['danh_sach']])

    def test_chua_ghi_chinh_sach_nhan_trung_tinh(self, *_):
        DepositOrderState.objects.filter(trn_id='TDC1').update(cancellation_policy='')
        with self.assertRaises(CB.LoiKiem) as e:
            CB.kiem(self.kk, 'TDC1', 'cb')
        self.assertIn('đã HỦY — không tính tiền', str(e.exception))
        self.assertNotIn('hoàn cọc', str(e.exception))
        self.assertEqual(CB.nhan_huy_coc(''), 'Hủy cọc')
        self.assertNotIn('TDC1', [r['trn_id'] for r in CB.bang_ngay(self.kk, NGAY)['danh_sach']])


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class CocDaHuyDuongQuetTests(TestCase):
    def setUp(self):
        CB.xoa_nho_kk()
        self.rows = [dong('T1', '26-09-21-000001', 1000, 0), dong('T5', '26-09-21-000005', 700, 0),
                     coc('TDC1', '26-09-21-000010', 500)]
        self.kk = KKHong(self.rows)
        self.c = Client(SERVER_NAME='localhost')

    def quet(self, ma):
        with patch('apps.pos.services.client', return_value=self.kk):
            return self.c.post(QUET, {'ma': ma, 'd': '2026-09-21', 'delta': '1'}, HTTP_HX_REQUEST='true')

    def test_quet_coc_huy_200_chu_y_khong_503(self, *_):
        huy('TDC1', '26-09-21-000010')
        r = self.quet('260921000010')
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.has_header('X-CB-Thu-Lai'))
        self.assertIn('data-cb-kq="chu_y"', html)
        self.assertIn('đã HỦY', html)

    def test_dau_nhom_phan_thay_doi_khong_cong_to_da_huy(self, *_):
        self.quet('260921000001')
        self.quet('260921000010')                       # TDC1 kiểm khi còn hiệu lực → nhóm TM 1500
        huy('TDC1', '26-09-21-000010')                  # rồi hủy cọc
        r = self.quet('260921000005')                   # quét tiếp 1 tờ TM: đầu nhóm chỉ còn T1 + T5
        html = r.content.decode()
        self.assertRegex(html, r'id="cb-nhom-tm-h"[^>]*>TIỀN MẶT <span class="cb-dem">2</span>\s*<small>1\.700 ₫')
        # tờ nay đã hủy (TDC1) bị gỡ khỏi thẻ bằng OOB delete — KHÔNG gửi lại cả thẻ (giữ vị trí cuộn, phản hồi nhỏ)
        pk = CheckBill.objects.get(trn_id='TDC1').pk
        self.assertIn(f"""<tr hx-swap-oob='delete:#cb-nhom-tm-rows tr[data-cb-pk="{pk}"]'></tr>""", html)
        self.assertNotIn('id="cb-nhom-tm" ', html)
        self.assertEqual(html.count('<tr data-cb-pk'), 1)                 # chỉ 1 dòng mới (T5)
        self.assertIn('Toàn bộ 3 tờ đã kiểm sẽ bị xóa', html)      # Kiểm lại xóa cả tờ cọc đã hủy
        self.assertIn('<b>2<small> / 2 HĐ</small></b>', html)  # ĐÃ KIỂM 2 / 2 HĐ (cọc hủy không tính vào mẫu số)

    def test_ve_nhom_bo_to_da_huy(self, *_):
        self.quet('260921000001')
        self.quet('260921000010')
        huy('TDC1', '26-09-21-000010')
        with patch('apps.pos.services.client', return_value=self.kk):
            r = self.c.get(URL + '?d=2026-09-21&nhom=tm&tat_ca=1', HTTP_HX_REQUEST='true')
        html = r.content.decode()
        self.assertIn('26-09-21-000001', html)
        self.assertNotIn('26-09-21-000010', html)
        self.assertRegex(html, r'TIỀN MẶT <span class="cb-dem">1</span>')

    def test_ve_nhom_kk_loi_dung_ban_nho_cu(self, *_):
        self.quet('260921000001')
        self.quet('260921000010')
        huy('TDC1', '26-09-21-000010')
        CheckBill.objects.create(trn_id='TX', bill_code='26-09-21-000009', ngay=NGAY, kieu='TM', tong=5, tien_mat=5,
                                 chuyen_khoan=0, nguoi_kiem='x')         # KK không còn: chỉ bản nhớ KK mới biết để gỡ
        self.kk.hong = True
        with patch.object(CB, 'KK_NHO_GIAY', 0), patch('apps.pos.services.client', return_value=self.kk):
            r = self.c.get(URL + '?d=2026-09-21&nhom=tm&tat_ca=1', HTTP_HX_REQUEST='true')
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('26-09-21-000010', html)
        self.assertNotIn('26-09-21-000009', html)
        self.assertRegex(html, r'TIỀN MẶT <span class="cb-dem">1</span>')

    def test_ve_nhom_kk_loi_so_huy_cung_loi_van_ve(self, *_):
        self.quet('260921000001')
        CB.xoa_nho_kk()
        self.kk.hong = True
        with patch('apps.pos.services.client', return_value=self.kk), \
             patch.object(CB, 'coc_da_huy', side_effect=RuntimeError('gold_bill lỗi')):
            r = self.c.get(URL + '?d=2026-09-21&nhom=tm&tat_ca=1', HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertIn('26-09-21-000001', r.content.decode())

    def test_ve_nhom_kk_loi_chua_co_ban_nho_van_bo_coc_huy(self, *_):
        self.quet('260921000001')
        self.quet('260921000010')
        huy('TDC1', '26-09-21-000010')
        CB.xoa_nho_kk()
        self.kk.hong = True
        with patch('apps.pos.services.client', return_value=self.kk):
            r = self.c.get(URL + '?d=2026-09-21&nhom=tm&tat_ca=1', HTTP_HX_REQUEST='true')
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('26-09-21-000010', html)
        self.assertRegex(html, r'TIỀN MẶT <span class="cb-dem">1</span>')
