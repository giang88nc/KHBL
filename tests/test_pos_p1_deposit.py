"""Danh sách cọc trên màn Bán hàng. Mọi lệnh PMV trong bộ kiểm dùng khách giả."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import RequestFactory, SimpleTestCase

from apps.pos import ban_coc as BC, deposit_money


class DepositDisplayTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().post('/banle/ban-hang/coc/', {'mo': '1'})
        self.c = Mock(target='sandbox')
        self.c.query.side_effect = self.read
        self.headers = {
            pk: dict(TrnID=pk, Status='P', CustID='C1', TienCoc=100000, CashPay=100000, CardPay=0, SoMon=1)
            for pk in ('D2', 'D1')
        }
        self.enterContext(patch.object(BC, '_da_huy', return_value=set()))
        ready = [SimpleNamespace(trn_id=pk, fulfilment='ready',item_signature='') for pk in self.headers]
        self.enterContext(patch.object(BC.DepositOrderState.objects, 'filter', return_value=ready))
        ops = self.enterContext(patch.object(BC.Operation.objects, 'filter'))
        ops.return_value.exists.return_value = False
        self.enterContext(patch.object(deposit_money, 'direct_settlement_valid', return_value=False))

    def read(self, sql, args):
        if 'AS SoMon' in sql:
            return list(self.headers.values())
        if 'FROM TRN_DATCOC d ' in sql:
            return [self.headers[args[0]]]
        if 'FROM T_TILL_TXN ' in sql:
            return [dict(TillTxnID='T'+args[0], TillID='K1', Status='P', TrnTotalAmount=100000)]
        if 'FROM T_TILL_TXN_DETAIL ' in sql:
            return [dict(Amount=100000, CrDr='+', GoldCcy='VND')]
        if 'FROM TRN_RT_BUYSELL_DatCoc ' in sql or 'FROM TRN_RT_CHANGE_DatCoc ' in sql:
            return []
        if 'FROM TRN_DATCOC_DT ' in sql:
            return [dict(TrnID=pk, ProductDesc='Nhẫn', Notes='SP: SP1 |') for pk in args]
        if 'FROM T_PRODUCT ' in sql:
            return [dict(ProductCode='SP1',Status='I')]
        self.fail(sql)

    def test_two_renders_share_only_display_rows_and_recompute_cart_matches(self):
        before = [BC.phieu_cho(self.c, 'C1', 'INV') for _ in range(2)]
        self.assertEqual(self.c.query.call_count, 22)
        self.c.query.reset_mock()
        after = [BC.phieu_cho_trong_yeu_cau(self.request, self.c, 'C1', 'INV') for _ in range(2)]
        self.assertEqual(self.c.query.call_count, 11)
        self.assertEqual(after, before)
        self.assertEqual([p['id'] for p in after[0]], ['D2', 'D1'])
        sql, params = self.c.query.call_args_list[0].args
        self.assertIn(f'SELECT TOP {BC.TOI_DA} ', sql)
        self.assertIn('ORDER BY d.TrnDate DESC, d.TrnID DESC', sql)
        self.assertEqual(params, ('C1', 'W', 'R', 'P', 'INV'))
        self.assertTrue(BC.doi_soat_title(after[0], [])[0]['khong_duoc_dung'])
        self.assertFalse(BC.doi_soat_title(after[1], [{'row': {'ProductCode': 'SP1'}}])[0]['khong_duoc_dung'])
        self.c.call.assert_not_called()

    def test_new_request_customer_invoice_or_target_reads_again_even_when_empty(self):
        with patch.object(BC, 'phieu_cho', return_value=[]) as load:
            for req, cust, invoice, target in [
                (self.request, 'C1', 'INV', 'sandbox'), (self.request, 'C1', 'INV', 'sandbox'),
                (self.request, 'C1', 'INV', 'kk'), (self.request, 'C2', 'INV', 'kk'),
                (self.request, 'C2', 'INV2', 'kk'), (RequestFactory().get('/'), 'C2', 'INV2', 'kk'),
            ]:
                self.c.target = target
                self.assertEqual(BC.phieu_cho_trong_yeu_cau(req, self.c, cust, invoice), [])
        self.assertEqual(load.call_count, 5)

    def test_recheck_ignores_display_snapshot(self):
        rows = BC.phieu_cho_trong_yeu_cau(self.request, self.c, 'C1', 'INV')
        self.assertEqual(rows[0]['money_error'], '')
        self.headers['D2']['Status'] = 'W'
        self.c.query.reset_mock()
        self.assertIn('SP1', BC.kiem_san_pham(self.c, ['D2'], []))
        header, error = BC.kiem_truoc_khi_gan(self.c, 'D2', 'C1', 'INV')
        self.assertIsNone(header)
        self.assertIn('đối soát', error)
        self.assertEqual(self.c.query.call_count, 6)
        self.c.call.assert_not_called()

    def test_read_failure_incomplete_items_or_money_error_cannot_hide_recovery(self):
        failed = dict(money_error='Chờ đối soát', so_mon=1, san_pham=[{}])
        incomplete = dict(money_error='', so_mon=1, san_pham=[])
        with patch.object(BC, 'phieu_cho', side_effect=[ValueError('KK'), [failed], [incomplete], []]):
            with self.assertRaisesMessage(ValueError, 'KK'):
                BC.phieu_cho_trong_yeu_cau(self.request, self.c, 'C1')
            for expected in ([failed], [incomplete], []):
                self.assertEqual(BC.phieu_cho_trong_yeu_cau(self.request, self.c, 'C1'), expected)
