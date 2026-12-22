from decimal import Decimal
from types import SimpleNamespace
from django.test import SimpleTestCase
from apps.pos import thau_cart as T, bill as B


class ThauDirtyTests(SimpleTestCase):
    def test_weight_identity_manual_and_auto(self):
        for dirty in (Decimal('0'), Decimal('6'), Decimal('4.125')):
            row = T.dong('D18K', '', 'L', 210, 10, 1000, 'thau', 0, dirty=dirty)
            self.assertEqual(Decimal(row['tong_tl']), Decimal(row['tl_hot']) + Decimal(row['dirty']) + Decimal(row['tl_vang']))
        self.assertEqual(T.dong('D18K', '', 'L', 210, 10, 1000, 'thau', 0, dirty=6)['tl_vang'], '194')

    def test_invalid_dirty(self):
        for dirty in (-1, 200, 201):
            with self.assertRaises(ValueError): T.dong('D18K', '', 'L', 210, 10, 1000, 'thau', 0, dirty=dirty)

    def test_reopen_preserves_original_total_and_net_gold(self):
        class Session(dict):
            modified = False
        request = SimpleNamespace(session=Session())
        row = dict(TrnID='TBG1', GoldCode='D18K', GoldWeight=194, DiamondWeight=10, Dirty=6, TotalAmount=1940000, BuyRate=1000, Status='W')
        result = T.nap(request, [row])['lines'][0]
        self.assertEqual(Decimal(result['tong_tl']), 210)
        self.assertEqual(Decimal(result['tl_vang']), 194)
        self.assertEqual(Decimal(result['dirty']), 6)

    def test_vendor_parameters_keep_net_gold_and_dirty_separate(self):
        params = B._tham_so_thau(cust_id='', emp_id='E', till_id='T', shop_id='S', user_id='U', gold_code='D18K', gw=194, dw=10, dirty=6, rate=1000, pct=100, add_money=0, tien=1940000, notes='')
        self.assertEqual(Decimal(params['p_Dirty']), 6)
        self.assertEqual(Decimal(params['p_GoldWeight']), 194)
        self.assertEqual(Decimal(params['p_GoldWeightChange']), 194)
