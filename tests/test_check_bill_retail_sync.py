"""CHECK BILL bán lẻ. Kiểm tra sổ thật trên SQLite, mô phỏng duy nhất nguồn PMV."""
import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import TestCase

from apps.pmv import gateway
from apps.pos import check_bill as CB, money_flow, money_in
from apps.pos.models import GoldBill, MoneyFlow, MoneyFlowBankReceipt, MoneyFlowPayment, MoneyFlowSourceWrite


class RetailCheckBillSyncTests(TestCase):
    day = dt.date(2026, 9, 23)
    code = '26-09-23-000096'
    reference = '260923000096'
    total = 1_000_000

    def setUp(self):
        if connection.vendor != 'sqlite':
            self.skipTest('Bộ kiểm này chỉ dùng SQLite.')
        with connection.cursor() as cur:
            cur.execute('''CREATE TABLE bank_notifications (
                id INTEGER PRIMARY KEY, direction TEXT, trans_amount DECIMAL, transaction_time TEXT,
                bank_name TEXT, bank_number TEXT, description TEXT, ref_code TEXT, is_check INTEGER DEFAULT 0,
                ma_chung_tu TEXT, loai_chung_tu TEXT, nhan_dien_luc TEXT, bill_code_raw TEXT
            )''')
        self.bill = GoldBill.objects.create(
            target='kk', trn_id='TRB260900000096', bill_code=self.code, trn_date=self.day,
            trn_time='10:00:00', status='C', tong=self.total, tien_mat=self.total, bank_id='KEEP',
        )
        money_flow.sync_gold_bills(trn_ids=[self.bill.trn_id], target='kk')
        self.flow = MoneyFlow.objects.get(source_id=self.bill.trn_id)
        self.qr = MoneyFlowPayment.objects.create(
            flow=self.flow, method='BANK', amount=self.total, bank_code='ACB', bank_account='123',
            transfer_content=self.reference, received_account_before=0, active_key='qr-test',
        )
        self.remote = dict(TrnID=self.bill.trn_id, BillCode=self.code, Status='C', IsDel='0',
                           TrnDate=str(self.day), TrnTime=self.bill.trn_time, TrnDateTime_Upd='2026-09-23 10:00:00',
                           PayAmount=str(self.total), CashPay=str(self.total), CardPay='0')
        self.kk = SimpleNamespace(target='kk', query=lambda sql, params: [dict(self.remote, source_type='RETAIL')])
        self.enterContext(patch.object(gateway, 'pmv_in_snapshot', side_effect=lambda *a, **kw: self.remote.copy()))
        self.allocate = self.enterContext(patch.object(gateway, 'pmv_in_allocate', side_effect=self.write_kk))

    def write_kk(self, service, expected, bank, *, bank_account='', target='kk'):
        self.assertEqual((target, service, expected['TrnID']), ('kk', 'RETAIL', self.bill.trn_id))
        self.assertEqual(bank_account, '')  # Gán tay không được ghi đè Desc4 trên KK.
        self.remote.update(CashPay=str(self.total - bank), CardPay=str(bank))

    def transfer(self, pk, amount, *, ref=None, code=None, time='10:15:00', description='CK KHACH'):
        with connection.cursor() as cur:
            cur.execute('''INSERT INTO bank_notifications
                (id,direction,trans_amount,transaction_time,bank_name,bank_number,description,ref_code,
                 ma_chung_tu,loai_chung_tu)
                VALUES (%s,'in',%s,%s,'ACB','123',%s,%s,%s,%s)''',
                [pk, amount, f'{self.day} {time}', description, ref or f'ACB-{pk}', code, 'HD' if code else None])

    def notification(self, pk):
        with connection.cursor() as cur:
            cur.execute('SELECT ma_chung_tu,is_check FROM bank_notifications WHERE id=%s', [pk])
            return cur.fetchone()

    def assign(self, pk):
        return CB.sua_ma_va_ghi_kk(self.kk, pk, self.code, 'thu-ngan')

    def assert_split(self, bank, method, status):
        self.bill.refresh_from_db()
        self.flow.refresh_from_db()
        self.qr.refresh_from_db()
        split = (self.total - bank, bank)
        self.assertEqual((Decimal(self.remote['CashPay']), Decimal(self.remote['CardPay'])), split)
        self.assertEqual((self.bill.tien_mat, self.bill.tien_ck), split)
        self.assertEqual((self.bill.tong, self.bill.tien_the, self.bill.pay_method, self.bill.bank_id),
                         (self.total, 0, method, 'KEEP'))
        self.assertEqual((self.flow.cash_amount, self.flow.bank_amount), split)
        self.assertEqual((self.flow.payment_status, self.flow.expected_amount), (status, self.total))
        self.assertEqual(self.qr.status, 'success' if bank == self.total else 'ready')

    def test_partial_then_full_with_multiple_transfers_and_replay(self):
        self.transfer(1, 300_000)
        self.assign(1)
        self.assert_split(300_000, 'mixed', MoneyFlow.PARTIAL)
        self.transfer(2, 200_000, code=self.reference)
        self.transfer(3, 500_000)
        self.assign(3)
        self.assert_split(self.total, 'bank', MoneyFlow.CONFIRMED)
        self.assertEqual([call.args[2] for call in self.allocate.call_args_list], [300_000, self.total])
        self.assertIsNone(self.qr.active_key)
        self.assign(3)
        self.assertEqual(self.allocate.call_count, 2)
        self.assertEqual(MoneyFlowSourceWrite.objects.filter(flow=self.flow, status='applied').count(), 2)
        self.assertCountEqual(self.flow.bank_receipts.filter(status='applied').values_list('notification_id', flat=True),
                              [1, 2, 3])
        for pk in (1, 2, 3):
            self.assertEqual(self.notification(pk), (self.reference, 1))
        money_flow.sync_gold_bills(trn_ids=[self.bill.trn_id], target='kk')
        self.assert_split(self.total, 'bank', MoneyFlow.CONFIRMED)

    def test_recheckout_preserves_manual_bank_without_replacing_account(self):
        self.transfer(1, 300_000)
        self.assign(1)
        self.remote.update(PayAmount='1300000', CashPay='1300000', CardPay='0')
        self.total = 1_300_000
        result = money_in.apply_verified_retail_on_checkout(self.bill.trn_id, self.code, self.total)
        self.assertEqual((result['cash'], result['bank']), (1_000_000, 300_000))
        self.assertEqual(self.allocate.call_args.kwargs['bank_account'], '')

    def test_overshoot_rolls_back_the_entire_group(self):
        self.transfer(1, 600_000, code=self.reference)
        self.transfer(2, 400_001)
        with self.assertRaises(CB.LoiKiem):
            self.assign(2)
        self.assertEqual(self.notification(1), (self.reference, 0))
        self.assertEqual(self.notification(2), (None, 0))
        self.assertFalse(MoneyFlowBankReceipt.objects.exists())
        self.assertFalse(MoneyFlowSourceWrite.objects.exists())
        self.allocate.assert_not_called()

    def test_incomplete_evidence_does_not_reduce_existing_cardpay(self):
        self.remote.update(CashPay='100000', CardPay='900000')
        self.transfer(1, 800_000)
        with self.assertRaises(CB.LoiKiem):
            self.assign(1)
        self.assertEqual(self.notification(1), (None, 0))
        self.assertFalse(self.flow.bank_receipts.exists())
        self.allocate.assert_not_called()

    def test_sandbox_client_cannot_allocate_kk(self):
        self.kk.target = 'sandbox'
        self.transfer(1, self.total)
        with self.assertRaises(CB.LoiKiem):
            self.assign(1)
        self.assertEqual(self.notification(1), (None, 0))
        self.allocate.assert_not_called()

    def test_duplicate_bank_reference_is_not_a_second_transfer(self):
        self.transfer(1, 300_000, ref='SAME')
        self.assign(1)
        self.transfer(2, 300_000, ref='SAME')
        with self.assertRaises(CB.LoiKiem):
            self.assign(2)
        self.assertEqual(self.notification(2), (None, 0))
        self.assertEqual(self.flow.bank_receipts.count(), 1)
        self.assertEqual(self.allocate.call_count, 1)
        self.assert_split(300_000, 'mixed', MoneyFlow.PARTIAL)

    def test_receipt_owned_by_another_bill_cannot_be_reassigned(self):
        other = MoneyFlow.objects.create(service='RETAIL', direction='IN', source_id='OTHER',
                                         source_type='gold_bill_retail', business_date=self.day,
                                         source_bill_code='26-09-23-000097', expected_amount=self.total)
        self.transfer(1, self.total, code='260923000097')
        MoneyFlowBankReceipt.objects.create(flow=other, notification_id=1, amount=self.total,
                                            bank_identity='other-identity', status='applied')
        with self.assertRaises(CB.LoiKiem):
            self.assign(1)
        self.assertEqual(self.notification(1), ('260923000097', 0))
        self.assertEqual(MoneyFlowBankReceipt.objects.get().flow_id, other.pk)
        self.allocate.assert_not_called()

    def test_pending_survives_gateway_failure_and_same_request_resumes_it(self):
        self.transfer(1, self.total)
        self.allocate.side_effect = TimeoutError('KK timeout')
        with self.assertRaises(CB.LoiKiem):
            self.assign(1)
        op = MoneyFlowSourceWrite.objects.get(flow=self.flow)
        receipt = self.flow.bank_receipts.get()
        self.assertEqual((op.status, receipt.status, op.bank), ('pending', 'pending', self.total))
        self.assertEqual(self.notification(1), (self.reference, 1))
        self.assert_split(0, 'cash', MoneyFlow.RECORDED)
        self.allocate.side_effect = self.write_kk
        self.assign(1)
        self.assert_split(self.total, 'bank', MoneyFlow.CONFIRMED)
        self.assertEqual(MoneyFlowSourceWrite.objects.get().pk, op.pk)
        self.assertEqual(self.flow.bank_receipts.get().pk, receipt.pk)
        op.refresh_from_db()
        receipt.refresh_from_db()
        self.assertEqual((op.status, op.active_key, receipt.status), ('applied', None, 'applied'))

    def test_timeout_after_remote_commit_does_not_add_the_same_amount_twice(self):
        def lost_response(*args, **kwargs):
            self.write_kk(*args, **kwargs)
            raise TimeoutError('KK lost response')

        self.transfer(1, 300_000)
        self.allocate.side_effect = lost_response
        with self.assertRaises(CB.LoiKiem):
            self.assign(1)
        self.assertEqual(Decimal(self.remote['CardPay']), 300_000)
        self.assertEqual(self.flow.bank_receipts.get().status, 'pending')
        self.allocate.side_effect = self.write_kk
        self.assign(1)
        self.assert_split(300_000, 'mixed', MoneyFlow.PARTIAL)
        self.assertEqual(self.flow.bank_receipts.get().status, 'applied')
        self.assertEqual(MoneyFlowSourceWrite.objects.get().status, 'applied')

    def test_manual_before_qr_window_does_not_widen_auto_search(self):
        self.transfer(1, 300_000, time='09:58:00')
        self.assign(1)
        self.transfer(2, 600_000, time='09:59:00', description=self.reference)
        self.transfer(3, 700_000, description=self.reference)
        start, end = dt.datetime(2026, 9, 23, 10), dt.datetime(2026, 9, 23, 12)
        old, new = money_in.collect(self.flow, start, end)
        self.assertEqual([receipt.notification_id for receipt in old], [1])
        self.assertEqual([row['id'] for row, key in new], [3])
        with connection.cursor() as cur:
            cur.execute('UPDATE bank_notifications SET trans_amount=1 WHERE id=1')
        with self.assertRaises(ValueError):
            money_in.collect(self.flow, start, end)
