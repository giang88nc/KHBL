import inspect
from decimal import Decimal
from unittest.mock import patch
from django.test import SimpleTestCase, RequestFactory
from apps.pos import bill as B, cart, views as V


class Session(dict):
    modified = False


class BanDirtyTests(SimpleTestCase):
    def test_manual_dirty_reduces_money_and_preserves_total(self):
        amount, row = B.dong_doi('D18K', '', 210, 10, 1000, dirty=6)
        self.assertEqual(row['GoldWeight'], 194)
        self.assertEqual(amount, 1940000)
        self.assertEqual(row['TotalGoldWeight'], row['DiamondWeight'] + row['Dirty'] + row['GoldWeight'])

    def test_exchange_split_and_reprice_preserve_dirty(self):
        request = RequestFactory().post('/', dict(gold='D18K',tong_tl='210',tl_hot='10',dirty_auto='1',doi_ngang='1'))
        request.session = Session()
        prices = [dict(GoldCode='D18K',GoldDesc='18K',PriceUnit='L',BuyRate=1000,SellRate=1100,base='18K')]
        g=cart.get(request)
        g['ban']=[dict(tien='1100000',row=dict(GoldCode='18K',GoldReal='100'))]
        cart.save(request,g)
        with patch.object(V,'_dang_khoa',return_value=False), patch.object(V,'_thieu_phien',return_value=''), patch.object(V,'_phien',return_value={}), patch.object(V.S,'loai_de',return_value=prices), patch.object(V,'_pos_oob',return_value=None):
            inspect.unwrap(V.ban_doi_them)(request)
            rows=cart.get(request)['doi']
            self.assertEqual(len(rows),2)
            self.assertEqual(sum(Decimal(str(x['row']['GoldWeight'])) for x in rows),194)
            self.assertEqual(sum(Decimal(str(x['row']['Dirty'])) for x in rows),6)
            self.assertEqual(sum(Decimal(str(x['row']['TotalGoldWeight'])) for x in rows),210)
            request.POST=RequestFactory().post('/',dict(doi_ngang='1')).POST
            inspect.unwrap(V.ban_doi_tinh_lai)(request)
            rows=cart.get(request)['doi']
            self.assertEqual(sum(Decimal(str(x['row']['Dirty'])) for x in rows),6)
            self.assertEqual(sum(Decimal(str(x['row']['TotalGoldWeight'])) for x in rows),210)
