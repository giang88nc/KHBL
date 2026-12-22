"""CHECK BILL — tối ưu Đợt 1 + 2 (GĐ duyệt 22/12/2026): quét trả phần thay đổi, nhóm vẽ 20 tờ, % làm tròn xuống,
IP máy thật qua Caddy, popup ✎ làm mới bảng, nhớ tạm danh sách KK, Server-Timing."""
import datetime as dt
import re
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import Client, RequestFactory, TestCase

from apps.pos import check_bill as CB
from apps.pos.models import CheckBill

from .test_check_bill import GiaKK, dong

NGAY = dt.date(2026, 9, 21)
URL = '/banle/bao-cao/check-bill/'
QUET = URL + 'quet/'


class DemKK(GiaKK):
    """GiaKK có đếm số lần đọc danh sách cả ngày."""
    def __init__(self, rows):
        super().__init__(rows)
        self.so_lan_ca_ngay = 0

    def query(self, sql, params=()):
        if 'b.CreatedDate >=' in sql:
            self.so_lan_ca_ngay += 1
        return super().query(sql, params)


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class QuetPhanThayDoiTests(TestCase):
    def setUp(self):
        CB.xoa_nho_kk()
        self.kk = DemKK([dong('T1', '26-09-21-000001', 1000, 0), dong('T2', '26-09-21-000002', 800, 500),
                         dong('T3', '26-09-21-000003', 700, 700), dong('T4', '26-09-21-000004', -200, 0)])
        self.c = Client()

    def quet(self, ma, **them):
        with patch('apps.pos.services.client', return_value=self.kk):
            return self.c.post(QUET, {'ma': ma, 'd': '2026-09-21', 'delta': '1', **them}, HTTP_HX_REQUEST='true')

    def test_quet_dau_tien_cua_nhom_tra_ca_the_nhom(self, *_):
        r = self.quet('260921000003')
        html = r.content.decode()
        self.assertEqual(r['X-CB-Delta'], '1')
        self.assertIn('Server-Timing', r)
        self.assertIn('id="cb-kq" hx-swap-oob="innerHTML"', html)
        self.assertIn('data-cb-kq="ok"', html)
        self.assertIn('✓ 26-09-21-000003 · Chuyển khoản', html)
        self.assertRegex(html, r'id="cb-kpi-da" hx-swap-oob="true"')
        self.assertIn('1<small> / 4 HĐ</small>', html)
        self.assertIn('25% · còn 3 tờ', html)
        self.assertRegex(html, r'id="cb-nhom-ck" data-cb-nhom="ck" data-cb-tat-ca="0" hx-swap-oob="true"')
        self.assertRegex(html, r'id="cb-chan" hx-swap-oob="true"')
        self.assertNotIn('CÒN THIẾU</span><b>4', html)
        self.assertLess(len(html), 6000)

    def test_quet_tiep_chi_them_1_dong_va_dau_nhom(self, *_):
        self.quet('260921000001')
        self.kk.rows.append(dong('T6', '26-09-21-000006', 5, 0))
        CheckBill.objects.create(trn_id='T6', bill_code='26-09-21-000006', ngay=NGAY, kieu='TM', tong=5, tien_mat=5,
                                 chuyen_khoan=0, nguoi_kiem='x')                 # tờ thứ 2 nhóm TM (máy khác vừa quét)
        self.kk.rows.append(dong('T5', '26-09-21-000005', 300, 0))
        html = self.quet('260921000005').content.decode()
        self.assertRegex(html, r'<h2 id="cb-nhom-tm-h" hx-swap-oob="true">TIỀN MẶT <span class="cb-dem">3</span>\s*<small>1\.305 ₫')
        self.assertIn('<template><tbody id="cb-nhom-tm-rows" hx-swap-oob="afterbegin">', html)
        self.assertEqual(html.count('<tr'), 1)                                      # đúng 1 dòng mới
        self.assertIn('26-09-21-000005', html)
        self.assertNotIn('id="cb-nhom-tm" ', html)                                  # không vẽ lại cả thẻ
        self.assertIn('3<small> / 6 HĐ</small>', html)                              # T5 mới lập → đọc lại KK
        self.assertEqual(self.kk.so_lan_ca_ngay, 2)

    def test_nho_tam_kk_chi_doc_1_lan_khi_khong_co_hd_moi(self, *_):
        self.quet('260921000001')
        self.quet('260921000002')
        self.quet('260921000003')
        self.assertEqual(self.kk.so_lan_ca_ngay, 1)

    def test_quet_trung_va_loi_chi_tra_thong_bao(self, *_):
        self.quet('260921000001')
        html = self.quet('260921000001').content.decode()
        self.assertIn('data-cb-kq="chu_y"', html)
        self.assertIn('ĐÃ KIỂM', html)
        self.assertNotIn('cb-kpi-da', html)
        html = self.quet('123').content.decode()
        self.assertIn('data-cb-kq="loi"', html)
        self.assertNotIn('cb-nhom', html)

    def test_do_phieu_ban_doi_dong_danh_sach(self, *_):
        html = self.quet('260921000002', do='1').content.decode()
        self.assertIn('<template><tr id="cb-ds-T2" hx-swap-oob="true" data-cb-da="1"', html)
        self.assertIn('id="cb-ds-lech" hx-swap-oob="innerHTML"', html)

    def test_do_cam_do_chi_tra_thong_bao(self, *_):
        html = self.quet('260921000002', cd='1').content.decode()
        self.assertIn('data-cb-kq="ok"', html)
        self.assertNotIn('cb-kpi-da', html)
        self.assertTrue(CheckBill.objects.filter(trn_id='T2').exists())

    def test_hd_ngay_khac_chi_bao_chu_y(self, *_):
        self.kk.rows.append(dict(dong('T9', '26-09-20-000009', 500, 0), CreatedDate=dt.datetime(2026, 9, 20, 9, 0)))
        html = self.quet('260920000009').content.decode()
        self.assertIn('data-cb-kq="chu_y"', html)
        self.assertIn('đã ghi vào đúng ngày đó', html)
        self.assertNotIn('cb-kpi-da', html)

    def test_trang_cu_chua_f5_van_nhan_ca_khoi(self, *_):
        with patch('apps.pos.services.client', return_value=self.kk):
            r = self.c.post(QUET, {'ma': '260921000003', 'd': '2026-09-21'}, HTTP_HX_REQUEST='true')
        self.assertFalse(r.has_header('X-CB-Delta'))
        html = r.content.decode()
        self.assertIn('cb-the--tm', html)
        self.assertIn('data-cb-kq="ok"', html)

    def test_loi_khi_ve_phan_thay_doi_thi_ve_ca_khoi(self, *_):
        with patch.object(CB, '_tra_delta', side_effect=RuntimeError('x')):
            r = self.quet('260921000003')
        self.assertFalse(r.has_header('X-CB-Delta'))
        self.assertTrue(CheckBill.objects.filter(trn_id='T3').exists())
        self.assertIn('cb-nhom-ck', r.content.decode())


class KKLoi(DemKK):
    """KK đọc danh sách được nhưng tra 1 mã thì lỗi kết nối (SQL Server chập)."""
    def query(self, sql, params=()):
        if 'b.BillCode=?' in sql:
            raise RuntimeError('ODBC: Communication link failure')
        return super().query(sql, params)


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class GuiLaiVaLoiKKTests(TestCase):
    """Rà soát chéo 22/12/2026: lỗi KK không được làm rơi mã khỏi hàng đợi; gửi lại mã đã lưu không kêu "trùng"."""
    def setUp(self):
        CB.xoa_nho_kk()
        self.rows = [dong('T1', '26-09-21-000001', 1000, 0), dong('T2', '26-09-21-000002', 800, 500)]
        self.c = Client()

    def quet(self, ma, kk=None, **them):
        with patch('apps.pos.services.client', return_value=kk or DemKK(self.rows)):
            return self.c.post(QUET, {'ma': ma, 'd': '2026-09-21', 'delta': '1', **them}, HTTP_HX_REQUEST='true')

    def tearDown(self):
        CB._kk_ngat['den'] = 0.0

    def test_loi_kk_tra_503_giu_ma_va_neu_ro_ma(self, *_):
        r = self.quet('260921000001', kk=KKLoi(self.rows))
        html = r.content.decode()
        self.assertEqual((r.status_code, r['X-CB-Thu-Lai']), (503, 'kk'))
        self.assertIn('Chưa kiểm được mã 260921000001', html)
        self.assertIn('data-cb-kq="loi"', html)
        self.assertFalse(CheckBill.objects.exists())

    def test_kk_vua_loi_thi_bao_ngay_khong_doc_lai(self, *_):
        self.quet('260921000001', kk=KKLoi(self.rows))
        kk = DemKK(self.rows)
        r = self.quet('260921000002', kk=kk)
        self.assertEqual((r.status_code, r['X-CB-Thu-Lai']), (503, 'kk'))
        self.assertIn('máy KK vừa không trả lời', r.content.decode())
        self.assertEqual(kk.so_lan_ca_ngay, 0)
        CB._kk_ngat['den'] = 0.0                                   # hết 10 giây → đọc KK bình thường
        self.assertEqual(self.quet('260921000002', kk=kk).status_code, 200)

    def test_loi_rieng_ma_khong_phai_kk_la_may_chu(self, *_):
        with patch.object(CB.CheckBill.objects, 'create', side_effect=RuntimeError('Data too long for column khach')):
            r = self.quet('260921000001')
        self.assertEqual((r.status_code, r['X-CB-Thu-Lai']), (503, 'may-chu'))
        self.assertEqual(CB._kk_ngat['den'], 0.0)                  # lỗi riêng mã: không chặn các lần quét khác

    def test_x_cb_csrf_khong_gui_lai_cookie_cu(self, *_):
        self.c.get(URL + '?d=2026-09-21')                           # trang đầy đủ đặt cookie csrftoken
        self.assertIn('csrftoken', self.c.cookies)
        with patch('apps.pos.services.client', return_value=DemKK(self.rows)):
            r = self.c.post(QUET, {'ma': '260921000001', 'd': '2026-09-21', 'delta': '1'}, HTTP_HX_REQUEST='true')
        self.assertTrue(r['X-CB-CSRF'])
        self.assertNotIn('csrftoken', r.cookies)

    def test_duong_quet_dat_han_8_giay_cho_kk_that(self, *_):
        from apps.pmv.client import PmvClient
        with patch('apps.pmv.gateway.pmv_read', return_value=[]) as doc:
            CB._DoKK(PmvClient(tag='check_bill'), CB._Do(), han=CB.KK_HAN_QUET).query('SELECT 1', ())
        self.assertEqual((doc.call_args.kwargs['timeout'], doc.call_args.kwargs['query_timeout']), (8, 8))

    def test_mat_csdl_la_he_thong_gui_lai_mai(self, *_):
        from django.db import OperationalError
        with patch.object(CB.CheckBill.objects, 'create', side_effect=OperationalError(2013, 'Lost connection to MySQL')):
            r = self.quet('260921000001')
        self.assertEqual((r.status_code, r['X-CB-Thu-Lai']), (503, 'he-thong'))
        self.assertEqual(CB._kk_ngat['den'], 0.0)

    def test_trang_cu_khong_bi_ngat_kk_chan(self, *_):
        CB._kk_ngat['den'] = CB.time.monotonic() + 60               # máy quét khác vừa gặp KK lỗi
        kk = DemKK(self.rows)
        with patch('apps.pos.services.client', return_value=kk):
            r = self.c.post(QUET, {'ma': '260921000001', 'd': '2026-09-21'}, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('máy quét tự gửi lại', r.content.decode())   # trang cũ không tự gửi lại → không hứa
        self.assertTrue(CB.CheckBill.objects.filter(bill_code='26-09-21-000001').exists())

    def test_lam_moi_khoi_khi_kk_ngat_bao_ngay_kem_header(self, *_):
        CB._kk_ngat['den'] = CB.time.monotonic() + 60
        kk = DemKK(self.rows)
        with patch('apps.pos.services.client', return_value=kk):
            r = self.c.get(URL + '?d=2026-09-21', HTTP_HX_REQUEST='true')
        self.assertEqual((r.status_code, r['X-CB-KK-Loi']), (200, '1'))
        self.assertTrue(r['X-CB-CSRF'])                              # máy quét vẫn xin được mã CSRF khi KK lỗi
        self.assertEqual(kk.so_lan_ca_ngay, 0)

    def test_lam_moi_khoi_kk_loi_mo_ngat(self, *_):
        class KKChet(DemKK):
            def query(self, sql, params=()):
                raise RuntimeError('ODBC: Login timeout expired')
        with patch('apps.pos.services.client', return_value=KKChet(self.rows)):
            r = self.c.get(URL + '?d=2026-09-21', HTTP_HX_REQUEST='true')
        self.assertEqual(r['X-CB-KK-Loi'], '1')
        self.assertGreater(CB._kk_ngat['den'], CB.time.monotonic())

    def test_trang_day_du_khong_dung_han_va_ngat(self, *_):
        CB._kk_ngat['den'] = CB.time.monotonic() + 60               # mở trang (F5) luôn đọc KK như trước
        kk = DemKK(self.rows)
        with patch('apps.pos.services.client', return_value=kk):
            r = self.c.get(URL + '?d=2026-09-21')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.has_header('X-CB-KK-Loi'))
        self.assertEqual(kk.so_lan_ca_ngay, 1)

    def test_trang_cu_loi_kk_van_200_ca_khoi(self, *_):
        with patch('apps.pos.services.client', return_value=KKLoi(self.rows)):
            r = self.c.post(QUET, {'ma': '260921000001', 'd': '2026-09-21'}, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.has_header('X-CB-Thu-Lai'))

    def test_loi_nghiep_vu_khong_503(self, *_):
        r = self.quet('260921000099')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Không tìm thấy', r.content.decode())

    def test_gui_lai_ma_da_luu_cung_may_bao_thanh_cong(self, *_):
        self.quet('260921000002')
        r = self.quet('260921000002', lai='1')
        html = r.content.decode()
        self.assertRegex(html, r'<tr data-cb-pk="\d+"')             # dòng mang pk → máy quét bỏ dòng trùng
        self.assertEqual(r.status_code, 200)
        self.assertIn('data-cb-kq="ok"', html)
        self.assertIn('(đã lưu ở lần gửi trước)', html)
        self.assertIn('id="cb-kpi-da" hx-swap-oob="true"', html)
        self.assertEqual(CheckBill.objects.count(), 1)

    def test_gui_lai_nhung_may_khac_da_kiem_van_bao_trung(self, *_):
        self.quet('260921000002')
        CheckBill.objects.update(nguoi_kiem='máy 192.168.1.99')
        html = self.quet('260921000002', lai='1').content.decode()
        self.assertIn('data-cb-kq="chu_y"', html)
        self.assertIn('ĐÃ KIỂM', html)

    def test_quet_trung_khong_lai_van_bao_trung(self, *_):
        self.quet('260921000002')
        self.assertIn('data-cb-kq="chu_y"', self.quet('260921000002').content.decode())

    def test_moi_cau_tra_loi_mang_ma_csrf_moi(self, *_):
        self.assertTrue(self.quet('260921000001')['X-CB-CSRF'])
        with patch('apps.pos.services.client', return_value=DemKK(self.rows)):
            self.assertTrue(self.c.get(URL + '?d=2026-09-21', HTTP_HX_REQUEST='true')['X-CB-CSRF'])


class NhoTamKKTests(TestCase):
    def setUp(self):
        CB.xoa_nho_kk()

    def test_lan_doc_cham_khong_de_ban_moi_hon(self):
        cu, moi = [dong('T1', 'A', 1, 0)], [dong('T1', 'A', 1, 0), dong('T2', 'B', 2, 0)]
        khoa = (None, NGAY)

        def doc_cham(c, ngay):              # trong lúc lần đọc này chạy, luồng khác đọc xong bản MỚI hơn và ghi vào
            with CB._kk_khoa:
                CB._kk_nho[khoa] = (CB.time.monotonic(), moi)
            return cu
        with patch.object(CB, 'hd_trong_ngay', side_effect=doc_cham):
            CB.kk_trong_ngay(SimpleNamespace(), NGAY, moi=True)
        self.assertEqual(len(CB._kk_nho[khoa][1]), 2)
        self.assertEqual(len(CB.kk_trong_ngay(SimpleNamespace(), NGAY)), 2)


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class NhomVeGonTests(TestCase):
    def setUp(self):
        CB.xoa_nho_kk()
        self.rows = [dong(f'T{i}', f'26-09-21-{i:06d}', 100 + i, 0) for i in range(1, 26)]
        self.kk = GiaKK(self.rows)
        for i, r in enumerate(self.rows):
            CheckBill.objects.create(trn_id=r['TrnID'], bill_code=r['BillCode'], ngay=NGAY, kieu='TM', tong=r['PayAmount'],
                                     tien_mat=r['PayAmount'], chuyen_khoan=0, nguoi_kiem='x')

    def get(self, qs, hx=True):
        with patch('apps.pos.services.client', return_value=self.kk):
            return Client().get(URL + '?d=2026-09-21' + qs, **({'HTTP_HX_REQUEST': 'true'} if hx else {}))

    def so_dong_nhom(self, html, css):
        m = re.search(rf'<tbody id="cb-nhom-{css}-rows">(.*?)</tbody>', html, re.S)
        return m.group(1).count('<tr') if m else 0

    def test_mac_dinh_20_to_va_nut_xem_tat_ca(self, *_):
        html = self.get('').content.decode()
        self.assertEqual(self.so_dong_nhom(html, 'tm'), 20)
        self.assertIn('Xem tất cả 25 tờ', html)
        self.assertIn('100% · đã đủ', html)

    def test_mo_xem_tat_ca(self, *_):
        html = self.get('&xem=tm').content.decode()
        self.assertEqual(self.so_dong_nhom(html, 'tm'), 25)
        self.assertIn('Thu gọn', html)
        html = self.get('&nhom=tm&tat_ca=1').content.decode()
        self.assertTrue(html.lstrip().startswith('<div class="cb-the cb-the--tm" id="cb-nhom-tm"'))
        self.assertEqual(self.so_dong_nhom(html, 'tm'), 25)
        html = self.get('&nhom=tm&tat_ca=0').content.decode()
        self.assertEqual(self.so_dong_nhom(html, 'tm'), 20)

    def test_trang_day_du_khong_bi_cat_nhom_khi_khong_phai_htmx(self, *_):
        r = self.get('&nhom=tm&tat_ca=1', hx=False)
        self.assertIn('<!DOCTYPE html>', r.content.decode())
        self.assertIn('check_bill_quet.js', r.content.decode())

    def test_do_cam_do_khong_ve_4_nhom(self, *_):
        with patch('apps.pos.check_bill.do_cam_do', return_value={'cd_gd': [], 'cd_tong': {}, 'cd_ck': [],
                                                                  'cd_thieu_tm': {}}):
            html = self.get('&cd=1').content.decode()
        self.assertNotIn('cb-nhom-tm', html)
        self.assertNotIn('cb-kiem-lai', html)


class PhanTramVaNguoiKiemTests(TestCase):
    def test_phan_tram_lam_tron_xuong(self):
        self.assertEqual((CB.phan_tram(325, 326), CB.phan_tram(326, 326), CB.phan_tram(0, 0), CB.phan_tram(1, 3)),
                         (99, 100, 0, 33))

    def test_ip_may_chi_tin_header_tu_caddy(self):
        rf = RequestFactory()
        def nguoi(addr, hop=None):
            req = rf.post('/', REMOTE_ADDR=addr, **({'HTTP_X_KHBL_CLIENT_IP': hop} if hop is not None else {}))
            req.user = SimpleNamespace(is_authenticated=False)
            return CB._nguoi(req)
        self.assertEqual(nguoi('127.0.0.1', '192.168.1.50'), 'máy 192.168.1.50')
        self.assertEqual(nguoi('192.168.1.9', '10.0.0.1'), 'máy 192.168.1.9')      # máy LAN tự đặt header → bỏ qua
        self.assertEqual(nguoi('127.0.0.1', 'x<script>'), 'máy 127.0.0.1')
        self.assertEqual(nguoi('127.0.0.1'), 'máy 127.0.0.1')


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={})
class PopupCkLamMoiBangTests(TestCase):
    def test_luu_xong_doi_dich_sang_khoi_so_lieu(self, *_):
        kk = GiaKK([dong('T1', '26-09-21-000001', 1000, 0)])
        with patch('apps.pos.services.client', return_value=kk), \
                patch('apps.pos.check_bill.sua_ma_va_ghi_kk', return_value='✓ 26-09-21-000001 · CardPay 1.000'):
            r = Client().post(URL + 'ck/5/sua/', {'ma': '260921000001', 'd': '2026-09-21', 'do': '1'},
                              HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertEqual((r['HX-Retarget'], r['HX-Reswap']), ('#cb-so-lieu', 'innerHTML'))
        self.assertTrue(html.startswith('<div id="cb-modal" hx-swap-oob="innerHTML"></div>'))
        self.assertIn('✓ 26-09-21-000001 · CardPay', html)
