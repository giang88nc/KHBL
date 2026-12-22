"""CHECK BILL V2 (21/09/2026) — chuẩn mã, phân loại, quét/trùng/không có, số liệu ngày, quyền, render trang."""
import datetime as dt
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace
from django.db import connection

from django.contrib.auth import get_user_model
from django.test import TestCase, RequestFactory

from apps.pos import check_bill as CB
from apps.pos.models import CheckBill

NGAY = dt.date(2026, 9, 21)


def dong(trn, ma, tong, ck, gio=10):
    return dict(TrnID=trn, BillCode=ma, PayAmount=tong, CashPay=tong - ck,   # HĐ tiệm trả khách: CashPay/CardPay ÂM như KK
                CardPay=ck,
                CreatedDate=dt.datetime(2026, 9, 21, gio, 5), TrnTime='10:05:00', EmpName='Thu', CustName='Khách A')


class GiaKK:
    def __init__(self, rows): self.rows = rows
    def query(self, sql, params=()):
        if 'b.TrnID=?' in sql:
            return [r for r in self.rows if r['TrnID'] == params[0] and r.get('source_type')=='DEPOSIT']
        if 'b.BillCode=?' in sql:
            return [r for r in self.rows if r['BillCode'] == params[0]]
        return list(self.rows)


@patch('apps.pos.check_bill.ck_trong_ngay', return_value=[])
@patch('apps.pos.check_bill.ck_nhan', return_value={'260921000002': (Decimal(500), 1)})
class CheckBillTests(TestCase):
    def setUp(self):
        self.u = get_user_model().objects.create_superuser('cb-admin', password='x')
        self.kk = GiaKK([dong('T1', '26-09-21-000001', 1000, 0), dong('T2', '26-09-21-000002', 800, 500),
                         dong('T3', '26-09-21-000003', 700, 700), dong('T4', '26-09-21-000004', -200, 0)])

    def test_chuan_ma_va_phan_loai(self, *_):
        self.assertEqual(CB.chuan_ma('260921000123'), '26-09-21-000123')
        self.assertEqual(CB.chuan_ma('2609211'), '26-09-21-000001')
        self.assertEqual(CB.chuan_ma('26-09-21-000123'), '26-09-21-000123')
        for sai in ('123', '261321000001', 'abc'):
            with self.assertRaises(CB.LoiKiem): CB.chuan_ma(sai)
        self.assertEqual([CB.phan_loai(Decimal(a), Decimal(b)) for a, b in ((1000, 0), (800, 500), (700, 700), (-200, 0))],
                         ['TM', 'TMCK', 'CK', 'DB'])

    def test_quet_ghi_so_va_chan_trung(self, *_):
        cb = CB.kiem(self.kk, '260921000002', 'cb-admin')
        self.assertEqual((cb.kieu, cb.tong, cb.chuyen_khoan, cb.ck_nhan, cb.ngay), ('TMCK', 800, 500, 500, NGAY))
        with self.assertRaisesRegex(CB.LoiKiem, 'ĐÃ KIỂM'):
            CB.kiem(self.kk, '26-09-21-000002', 'cb-admin')
        with self.assertRaisesRegex(CB.LoiKiem, 'Không tìm thấy'):
            CB.kiem(self.kk, '260921000099', 'cb-admin')

    def test_bang_ngay_thieu_nhom_va_huy(self, *_):
        CB.kiem(self.kk, '260921000001', 'cb-admin')
        CB.kiem(self.kk, '260921000004', 'cb-admin')
        CheckBill.objects.create(trn_id='TX', bill_code='26-09-21-000009', ngay=NGAY, kieu='TM', tong=5, tien_mat=5,
                                 chuyen_khoan=0, nguoi_kiem='x')           # đã kiểm nhưng KK không còn
        b = CB.bang_ngay(self.kk, NGAY)
        self.assertEqual((b['kpi']['so_kk'], b['kpi']['so_da'], b['kpi']['so_thieu']), (4, 2, 2))
        self.assertEqual([r['trn_id'] for r in b['thieu']], ['T2', 'T3'])
        # 22/12/2026 (GĐ chốt): tờ đã kiểm mà KK nay không còn (phiếu bán đã hủy) KHÔNG cộng vào nhóm — chỉ ở thẻ ⚠
        self.assertEqual({g['ma']: g['so'] for g in b['nhom']}, {'TM': 1, 'CK': 0, 'TMCK': 0, 'DB': 1})
        self.assertEqual([x.trn_id for x in b['huy']], ['TX'])

    def test_do_phieu_cot_lech_va_bang_ck(self, *_):
        # HĐ T2: Pay 800 = Cash 300 + Card 500 → lệch 0; thêm HĐ lệch: Pay 900, Cash 100, Card 500 → lệch 300
        self.kk.rows.append(dict(dong('T5', '26-09-21-000005', 900, 500), CashPay=100))
        b = CB.bang_ngay(self.kk, NGAY)
        self.assertNotIn('ck', b)                                          # chưa bấm Dò phiếu → không dựng bảng CK
        b = CB.bang_ngay(self.kk, NGAY, do=True)
        lech = {r['trn_id']: r['lech'] for r in b['thieu']}
        self.assertEqual((lech['T2'], lech['T5']), (0, 300))
        self.assertEqual(b['kpi']['thieu_lech'], 1)
        from django.test import Client
        with patch('apps.pos.services.client', return_value=self.kk):
            html = Client().get('/banle/bao-cao/check-bill/?d=2026-09-21&do=1').content.decode()
        self.assertIn('C.LỆCH', html); self.assertIn('CK VÀO TRONG NGÀY', html); self.assertIn('⚠ 300', html)

    def test_khong_can_dang_nhap_qua_middleware_that(self, *_):
        # GĐ chốt 21/09/2026: trang đứng riêng, KHÔNG đăng nhập, KHÔNG menu — đi qua LoginRequiredMiddleware thật.
        from django.test import Client
        c = Client()
        with patch('apps.pos.services.client', return_value=self.kk):
            r = c.get('/banle/bao-cao/check-bill/?d=2026-09-21')
            self.assertEqual(r.status_code, 200)
            html = r.content.decode()
            self.assertIn('CHECK BILL', html); self.assertIn('CÒN THIẾU', html)
            self.assertNotIn('khbl-topbar', html); self.assertNotIn('dang-xuat', html)     # không menu / topbar
            r = c.post('/banle/bao-cao/check-bill/quet/', {'ma': '260921000003', 'd': '2026-09-21'}, HTTP_HX_REQUEST='true')
            self.assertEqual(r.status_code, 200); self.assertIn('Chuyển khoản', r.content.decode())
            cb = CheckBill.objects.get(trn_id='T3')
            self.assertTrue(cb.nguoi_kiem.startswith('máy '))                               # không tài khoản → ghi IP
            c.post(f'/banle/bao-cao/check-bill/{cb.pk}/xoa/', HTTP_HX_REQUEST='true')
            self.assertFalse(CheckBill.objects.filter(trn_id='T3').exists())
            CB.kiem(self.kk, '260921000001', 'x')
            c.post('/banle/bao-cao/check-bill/kiem-lai/', {'d': '2026-09-21'}, HTTP_HX_REQUEST='true')
            self.assertFalse(CheckBill.objects.filter(ngay=NGAY).exists())
            self.assertEqual(c.get('/banle/bao-cao/check-bill/quet/').status_code, 405)   # quét chỉ nhận POST


class CkTrongNgayTests(TestCase):
    """CK VÀO (22/09/2026) = mọi dòng bank_notifications IN trong ngày · Mã HĐ = ma_chung_tu · checked = đã xác nhận vào phiếu."""

    def test_ds_tu_bank_notifications_va_checked(self):
        from apps.pos.models import MoneyFlow
        a = MoneyFlow.objects.create(direction='IN', service='RETAIL', source_type='gold_bill_retail', source_id='T1',
                                     source_bill_code='26-09-21-000001', business_date=NGAY, expected_amount=700)
        cot = ('id', 'transaction_time', 'trans_amount', 'bank_name', 'acc_name', 'description', 'ma_chung_tu', 'loai_chung_tu')
        bn = [(11, '2026-09-21 10:06:00', 700, 'VCB', 'NGUYEN A', 'CK HD', '260921000001', 'HD'),     # đã xác nhận T1
              (12, '2026-09-21 11:00:00', 300, 'ACB', 'TRAN B', 'COC 260921000002', '260921000002', 'HD'),  # có mã, chưa xác nhận
              (13, '2026-09-21 12:00:00', 999, 'TCB', 'LE C', 'chuyen tien', None, None)]              # không mã
        with patch('apps.pos.mobile_receipts.receipts_by_flow', return_value={a.pk: {'11': Decimal(700)}}),                 patch('apps.pos.check_bill._ck_ngan_hang', return_value=[dict(zip(cot, r)) for r in bn]):
            ra = CB.ck_trong_ngay(NGAY)
        self.assertEqual([(r['gio'], r['ma'], r['loai_ma'], r['tien_ck'], r['checked']) for r in ra],
                         [('10:06', '260921000001', 'HD', 700, True), ('11:00', '260921000002', 'HD', 300, False),
                          ('12:00', '', '', 999, False)])


class CkReceiptTests(TestCase):
    """Cờ giữ chỗ của webhook không phải xác nhận đã thu trên KK."""

    def setUp(self):
        from apps.pos.models import MoneyFlow
        self.flow = MoneyFlow.objects.create(
            direction='IN', service='RETAIL', source_type='gold_bill_retail', source_id='T1',
            source_bill_code='26-09-21-000001', business_date=NGAY, expected_amount=1000)

    def receipt(self, pk, status, *, amount=100, direction='IN', flow=None):
        from apps.pos.models import MoneyFlowBankReceipt
        return MoneyFlowBankReceipt.objects.create(
            flow=flow or self.flow, notification_id=pk, status=status, amount=amount,
            direction=direction, bank_identity=f'bank-{pk}')

    def checked(self, amounts, card, *, field='checked'):
        notifications = [
            dict(id=pk, transaction_time='2026-09-21 10:00:00', trans_amount=amount, bank_name='ACB',
                 acc_name='', description='', ma_chung_tu='260921000001', loai_chung_tu='HD')
            for pk, amount in amounts.items()]
        kk = [dict(bill_code=self.flow.source_bill_code, card=Decimal(card))]
        with patch.object(CB, '_ck_ngan_hang', return_value=notifications):
            rows = CB.ck_trong_ngay(NGAY, {self.flow.source_bill_code}, kk)
        return {r['id']: r[field] for r in rows}

    def test_only_applied_in_checked_even_if_kk_already_shows_full_amount(self):
        self.receipt(1, 'applied')
        self.receipt(2, 'pending')
        self.receipt(3, 'cancelled')
        self.receipt(4, 'applied', direction='OUT')
        self.assertEqual(self.checked({1: 100, 2: 100, 3: 100, 4: 100}, 400),
                         {1: True, 2: False, 3: False, 4: False})
        self.assertEqual(self.checked({1: 100, 2: 100, 3: 100, 4: 100}, 400, field='pending'),
                         {1: False, 2: True, 3: False, 4: False})

    def test_partial_cardpay_does_not_confirm_another_transfer_to_same_bill(self):
        self.receipt(1, 'applied', amount=600)
        self.assertEqual(self.checked({1: 600, 2: 400}, 600), {1: True, 2: False})
        self.assertEqual(self.checked({1: 600, 2: 400}, 1000), {1: True, 2: False})

    def test_legacy_kk_only_matches_full_transfer_total_without_ledger(self):
        self.assertEqual(self.checked({1: 600}, 600), {1: True})
        self.assertEqual(self.checked({1: 600, 2: 400}, 1000), {1: True, 2: True})
        self.assertEqual(self.checked({1: 600, 2: 400}, 600), {1: False, 2: False})

    def test_deposit_evidence_only_fills_notifications_missing_from_ledger(self):
        from apps.pos.deposit_models import DepositMoneyOperation
        from apps.pos.mobile_receipts import receipts_by_flow
        from apps.pos.models import MoneyFlow
        deposit = MoneyFlow.objects.create(
            direction='IN', service='DEPOSIT', source_type='gold_bill_deposit', source_id='TDC2',
            source_bill_code='26-09-21-000002', business_date=NGAY, expected_amount=1000)
        for pk in range(1, 6):
            DepositMoneyOperation.objects.create(
                target='kk', trn_id=deposit.source_id, kind='bank_reconcile', status='done',
                token=f'old-{pk}', amount=300,
                evidence={'bank': {'id': str(pk), 'trans_amount': 300, 'direction': 'in'}})
        self.receipt(1, 'pending', flow=deposit)
        self.receipt(2, 'cancelled', flow=deposit)
        self.receipt(3, 'applied', amount=200, flow=deposit)
        self.receipt(4, 'applied')  # Khoản đã được xác nhận cho phiếu khác.
        self.assertEqual(receipts_by_flow([deposit])[deposit.pk], {'3': 200, '5': 300})

    def test_is_check_fallback_does_not_override_receipts(self):
        from apps.pos import mobile_receipts
        if connection.vendor != 'sqlite':
            self.skipTest('Chỉ mô phỏng bảng thông báo trên SQLite.')
        with connection.cursor() as cur:
            cur.execute('CREATE TABLE bank_notifications (id integer primary key, direction text, '
                        'trans_amount decimal, is_check integer, bill_code_raw text, transaction_time text)')
            cur.executemany("INSERT INTO bank_notifications VALUES (%s,'in',300,1,'T1','2026-09-21 10:00:00')",
                            [(1,), (2,), (3,), (4,)])
        self.receipt(1, 'pending')
        self.receipt(2, 'cancelled')
        self.receipt(3, 'applied', amount=200)
        mysql = SimpleNamespace(vendor='mysql', cursor=connection.cursor)
        with patch.object(mobile_receipts, 'connection', mysql):
            self.assertEqual(mobile_receipts.receipts_by_flow([self.flow])[self.flow.pk], {'3': 200, '4': 300})


class CkSuaMaTests(TestCase):
    """Popup ✎ (23/09/2026): sửa ma_chung_tu của 1 khoản CK → ghi CardPay/CashPay đúng HĐ đó trên KK."""

    def setUp(self):
        with connection.cursor() as c:
            c.execute('CREATE TABLE bank_notifications (id integer primary key, direction text, trans_amount decimal, '
                      'transaction_time text, bank_name text, bank_number text, acc_name text, description text, '
                      'ma_chung_tu text, loai_chung_tu text, nhan_dien_luc text)')
            c.execute("INSERT INTO bank_notifications VALUES (5,'in',2090000,'2026-09-23 08:44','ACB','666141168','',"
                      "'TRAN THI BAO VI chuyen tien',NULL,NULL,NULL)")

    def tearDown(self):
        with connection.cursor() as c:
            c.execute('DROP TABLE bank_notifications')

    def kk(self, pay=2090000):
        return SimpleNamespace(query=lambda sql, p=(): [{'TrnID': 'TRB1', 'PayAmount': Decimal(pay)}])

    def test_ck_phieu_ban_chi_hd_coc_qr(self):
        with connection.cursor() as c:
            for pk,kind,direction,day in ((10,'HD','in','2026-09-23'),(11,'QR','in','2026-09-23'),
                    (12,'CD','in','2026-09-23'),(13,'TV','in','2026-09-23'),
                    (14,'HD','out','2026-09-23'),(15,'HD','in','2026-09-22'),(16,'NHIEU','in','2026-09-23')):
                c.execute('INSERT INTO bank_notifications (id,direction,trans_amount,transaction_time,loai_chung_tu) VALUES (%s,%s,100,%s,%s)',
                          [pk,direction,day+' 10:00:00',kind])
        rows=CB._ck_ngan_hang(dt.date(2026,9,23))
        self.assertEqual([r['id'] for r in rows],[10,11])

    def test_do_phieu_shows_all_including_unknown_except_pawn(self):
        with connection.cursor() as c:
            for pk, kind, direction, day, code in (
                (10, 'HD', 'in', '2026-09-23', '260923008129'),
                (11, 'QR', 'in', '2026-09-23', 'KHBL1790054215'),
                (12, 'CD', 'in', '2026-09-23', '26090226708136'),
                (13, 'TV', 'in', '2026-09-23', ''),
                (14, 'HD', 'out', '2026-09-23', '260923000001'),
                (15, 'HD', 'in', '2026-09-22', '260922000001'),
                (16, 'NHIEU', 'in', '2026-09-23', ''),
                (17, '', 'in', '2026-09-23', ''),
                (18, None, 'in', '2026-09-23', '26090226708136'),
                (19, 'CD', 'in', '2026-09-23', '260923008129')):
                c.execute('INSERT INTO bank_notifications (id,direction,trans_amount,transaction_time,loai_chung_tu,ma_chung_tu) VALUES (%s,%s,100,%s,%s,%s)',
                          [pk, direction, day + ' 10:00:00', kind, code])
        rows = CB._ck_ngan_hang(dt.date(2026, 9, 23), all_non_pawn=True)
        self.assertEqual([r['id'] for r in rows], [5, 10, 11, 13, 16, 17])
        self.assertEqual(sum(r['trans_amount'] for r in rows), 2090500)
        self.assertTrue(CB._ck_la_cam_do(dict(ma_chung_tu='26100226708136', loai_chung_tu='')))
        self.assertTrue(CB._ck_la_cam_do(dict(ma_chung_tu='261017008129', loai_chung_tu='CD')))
        self.assertFalse(CB._ck_la_cam_do(dict(ma_chung_tu='261017008129', loai_chung_tu='HD')))

    def test_ghi_dung_hoa_don_va_so_tien(self):
        with patch('apps.pmv.gateway.pmv_in_snapshot', return_value={'BillCode': '26-09-23-000096'}) as snap, \
                patch('apps.pmv.gateway.pmv_in_allocate') as alloc:
            tin = CB.sua_ma_va_ghi_kk(self.kk(), 5, '26-09-23-000096', 'test')
        self.assertIn('26-09-23-000096', tin)
        self.assertEqual(snap.call_args[0][:3], ('RETAIL', '26-09-23-000096', 'TRB1'))
        self.assertEqual(alloc.call_args[0][2], Decimal(2090000))          # CardPay = tổng CK mang mã này
        with connection.cursor() as c:
            c.execute('SELECT ma_chung_tu, loai_chung_tu FROM bank_notifications WHERE id=5')
            self.assertEqual(c.fetchone(), ('260923000096', 'HD'))

    def test_chan_ma_sai_va_tien_vuot_hoa_don(self):
        with self.assertRaises(CB.LoiKiem):
            CB.sua_ma_va_ghi_kk(self.kk(), 5, '123', 'test')                # không đủ 12 số
        with patch('apps.pmv.gateway.pmv_in_allocate') as alloc, self.assertRaises(CB.LoiKiem):
            CB.sua_ma_va_ghi_kk(self.kk(pay=1000000), 5, '26-09-23-000096', 'test')   # CK > PayAmount
        alloc.assert_not_called()
        with connection.cursor() as c:
            c.execute('SELECT ma_chung_tu FROM bank_notifications WHERE id=5')
            self.assertIsNone(c.fetchone()[0])

    def test_ghi_phieu_coc_dung_nguon(self):
        client=SimpleNamespace(query=lambda sql,p=(): [{'TrnID':'TDC1','PayAmount':Decimal(3000000),'source_type':'DEPOSIT'}])
        with patch('apps.pmv.gateway.pmv_in_snapshot',return_value={}) as snap,patch('apps.pmv.gateway.pmv_in_allocate') as alloc:
            CB.sua_ma_va_ghi_kk(client,5,'26-09-23-000096','test')
        self.assertEqual(snap.call_args.args[:3],('DEPOSIT','26-09-23-000096','TDC1'))
        self.assertEqual(alloc.call_args.args,('DEPOSIT',{},Decimal(2090000)))

    def test_ma_trung_hai_nguon_khong_ghi(self):
        client=SimpleNamespace(query=lambda sql,p=(): [{'TrnID':'A','PayAmount':3000000},{'TrnID':'B','PayAmount':3000000}])
        with patch('apps.pmv.gateway.pmv_in_allocate') as alloc,self.assertRaises(CB.LoiKiem):
            CB.sua_ma_va_ghi_kk(client,5,'26-09-23-000096','test')
        alloc.assert_not_called()


@patch('apps.pos.check_bill.ck_nhan',return_value={})
class DepositCheckTests(TestCase):
    def test_quet_tdc_tra_bill_code_va_chan_trung(self,*_):
        row={**dong('TDC261000000064','26-09-21-000075',3000,1000),'source_type':'DEPOSIT'}
        client=GiaKK([row])
        cb=CB.kiem(client,' tdc261000000064\r\n','test')
        self.assertEqual((cb.bill_code,cb.trn_id,cb.source_type),('26-09-21-000075','TDC261000000064','DEPOSIT'))
        with self.assertRaisesRegex(CB.LoiKiem,'ĐÃ KIỂM'):CB.kiem(client,'260921000075','test')
        with self.assertRaisesRegex(CB.LoiKiem,'ĐÃ KIỂM'):CB.kiem(client,'TDC261000000064','test')
        self.assertEqual(CheckBill.objects.count(),1)

    def test_tdc_khong_co_huy_hoac_sai_khong_ghi(self,*_):
        for raw in ('TDC261000000099','TDC261000000064abc','TDC'):
            with self.subTest(raw=raw),self.assertRaises(CB.LoiKiem):CB.kiem(GiaKK([]),raw,'test')
        row={**dong('TDC261000000064','',100,0),'source_type':'DEPOSIT'}
        with self.assertRaises(CB.LoiKiem):CB.kiem(GiaKK([row]),'TDC261000000064','test')
        self.assertFalse(CheckBill.objects.exists())

    def test_coc_chung_danh_sach_quet_nhom_va_huy(self,*_):
        row={**dong('TDC1','26-09-21-000075',3000,1000,14),'source_type':'DEPOSIT',
             'CreatedDate':dt.datetime(2026,9,21),'TrnTime':'14:39:25',
             'Description':'{"TienKhachTraThuc":"2500","notes":[]}'}
        client=GiaKK([dong('TRB1','26-09-21-000001',1000,0),row])
        report=CB.bang_ngay(client,NGAY)
        self.assertEqual(report['kpi']['so_kk'],2)
        self.assertEqual(report['kpi']['tong'],4000)
        self.assertEqual(report['thieu'][1]['thu_khach'],2500)
        self.assertEqual(report['thieu'][1]['lap_luc'].strftime('%H:%M'),'14:39')
        checked=CB.kiem(client,'260921000075','test')
        self.assertEqual((checked.source_type,checked.kieu,checked.ngay),('DEPOSIT','TMCK',NGAY))
        with self.assertRaisesRegex(CB.LoiKiem,'ĐÃ KIỂM'):CB.kiem(client,'260921000075','test')
        report=CB.bang_ngay(client,NGAY)
        self.assertEqual(report['kpi']['so_da'],1)
        self.assertEqual(report['nhom'][2]['dong'][0].la_coc,True)
        from django.test import Client
        with patch('apps.pos.services.client',return_value=client),patch('apps.pos.check_bill.ck_trong_ngay',return_value=[]):
            html=Client().get('/banle/bao-cao/check-bill/?d=2026-09-21&do=1').content.decode()
        self.assertIn('Cọc',html)
        client.rows=client.rows[:1]
        self.assertEqual([x.trn_id for x in CB.bang_ngay(client,NGAY)['huy']],['TDC1'])


class DoCamDoTests(TestCase):
    """DÒ CẦM ĐỒ (29/09/2026): nút mới cạnh "Dò phiếu bán", khối riêng đọc khj_cd, không phụ thuộc máy KK."""

    def test_hai_nut_va_khoi_cam_do(self):
        from django.test import Client
        gd = [{'gio': '14:39', 'ma': 'KH1', 'nghiep_vu': 'Cầm mới', 'ra_tien': True, 'nv': 'Liên', 'khach': 'Chị A',
               'tong': Decimal(200), 'tien_mat': Decimal(200), 'ck': Decimal(0), 'lai': Decimal(0),
               'doi_soat': 'Tiền mặt', 'doi_soat_lop': 'I', 'huy': False, 'thu_khach': None},
              {'gio': '15:00', 'ma': 'KH2', 'nghiep_vu': 'Chuộc đồ', 'ra_tien': False, 'nv': 'Liên', 'khach': 'Anh B',
               'tong': Decimal(300), 'tien_mat': Decimal(280), 'ck': Decimal(20), 'lai': Decimal(0),
               'doi_soat': 'Tiền mặt', 'doi_soat_lop': 'I', 'huy': False, 'thu_khach': Decimal(290)}]
        ck = [{'gio': '14:39', 'ma_ct': '260929007147', 'sku': 'KH1', 'nghiep_vu': 'Cầm mới', 'ra_tien': True,
               'khach': 'Chị A', 'nv': 'Liên', 'ck': Decimal(0), 'nhan': Decimal(200), 'gio_bao': '14:39',
               'khcd': '', 'trang_thai': 'ghi_tm', 'mo_ta': 'THANH TOAN TIEN VANG 007147'}]
        tong = {'so': 1, 'chi': Decimal(200), 'thu': Decimal(0), 'tien_mat': Decimal(200), 'ck': Decimal(0),
                'lai': Decimal(0), 'ck_so': 0, 'ck_tien': Decimal(0), 'ck_cho': 0, 'ck_la': 0, 'ck_ghi_tm': 1,
                'thu_khach': Decimal(290), 'theo_nv': [('Cầm mới', 1), ('Chuộc đồ', 1)], 'ck_ngan_hang': Decimal(200)}
        c = Client()
        with patch('apps.pos.services.client', return_value=GiaKK([])),                 patch('apps.pos.check_bill.do_cam_do', return_value={'cd_gd': gd, 'cd_tong': tong, 'cd_ck': ck}):
            h = c.get('/banle/bao-cao/check-bill/?d=2026-09-29').content.decode()
            self.assertIn('Dò phiếu bán', h)                     # đổi tên nút cũ
            self.assertIn('Dò cầm đồ', h)                        # nút mới
            self.assertNotIn('GIAO DỊCH CẦM ĐỒ', h)              # tắt mặc định
            h = c.get('/banle/bao-cao/check-bill/?d=2026-09-29&cd=1').content.decode()
            self.assertIn('GIAO DỊCH CẦM ĐỒ', h)
            self.assertIn('CK CẦM ĐỒ TRONG NGÀY', h)
            self.assertIn('KHCD ghi tiền mặt', h)                # phiên CK thật nhưng KHCD ghi tiền mặt
            self.assertIn('✕ Ẩn dò cầm đồ', h)
            self.assertIn('THU KHÁCH', h)
            self.assertIn('PHIÊN CẦM ĐỒ', h)                     # thẻ số liệu đổi sang sổ cầm đồ
            self.assertNotIn('ĐÃ KIỂM', h)                       # thẻ phiếu bán ẩn khi đang dò cầm đồ
            self.assertNotIn('CK PHIÊN', h)                      # cột đã bỏ
            self.assertIn('cb-tien--ra', h)                      # ngân hàng chi ra tô đỏ
            # hai chế độ loại trừ nhau: gửi cả hai cờ thì chỉ còn cầm đồ
            h = c.get('/banle/bao-cao/check-bill/?d=2026-09-29&cd=1&do=1').content.decode()
            self.assertIn('🔍 Dò phiếu bán', h)
            self.assertIn('✕ Ẩn dò cầm đồ', h)

    def test_so_cam_do_hong_khong_no_500(self):
        """Máy kiểm dùng SQLite, không có khj_cd → khối báo lỗi tử tế, trang vẫn 200."""
        from django.test import Client
        with patch('apps.pos.services.client', return_value=GiaKK([])):
            r = Client().get('/banle/bao-cao/check-bill/?d=2026-09-29&cd=1')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Không đọc được sổ cầm đồ', r.content.decode())
