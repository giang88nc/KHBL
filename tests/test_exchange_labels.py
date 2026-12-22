from decimal import Decimal
from django.test import SimpleTestCase
from apps.pos import bill as B, cart


class ExchangeReloadTests(SimpleTestCase):
    def test_reload_mixed_exchange_preserves_values_and_labels(self):
        ban=[(Decimal(110000), {'GoldCode':'18K','PriceUnit':'L','SellRate':1100,'GoldReal':100})]
        raw=[{'GoldCode':'D18K','PriceUnit':'L','BuyRate':1100,'GoldWeight':100,'BuyAmount':110000},
             {'GoldCode':'D18K','PriceUnit':'L','BuyRate':1000,'GoldWeight':30,'BuyAmount':30000}]
        doi=B.khoi_phuc_doi_ngang(ban,[B.dong_doi_tu_phieu(row) for row in raw])
        self.assertEqual([row['DoiNgang'] for _,row in doi], ['1','0'])
        self.assertEqual([row['BuyRate'] for _,row in doi], [1100,1000])
        self.assertEqual([amount for amount,_ in doi], [110000,30000])
        phieu=dict(trn_id='TEST',bill_code='TEST',status='C',ban=ban,doi=doi,
                   tong=dict(bot=0,cong_them=0,vang_them=0,coc=0))
        g=cart.tu_phieu(phieu)
        self.assertEqual([x['row']['DoiNgang'] for x in g['doi']], ['1','0'])

    def test_same_price_different_gold_unit_or_excess_is_not_exchange(self):
        ban=[(0,{'GoldCode':'18K','PriceUnit':'L','SellRate':1100,'GoldReal':100})]
        rows=[(0,{'GoldCode':'D24K','PriceUnit':'L','BuyRate':1100,'GoldWeight':10}),
              (0,{'GoldCode':'D18K','PriceUnit':'G','BuyRate':1100,'GoldWeight':10}),
              (0,{'GoldCode':'D18K','PriceUnit':'L','BuyRate':1100,'GoldWeight':100}),
              (0,{'GoldCode':'D18K','PriceUnit':'L','BuyRate':1100,'GoldWeight':10})]
        B.khoi_phuc_doi_ngang(ban,rows)
        self.assertEqual([r['DoiNgang'] for _,r in rows],['0','0','1','0'])

    def test_existing_explicit_thau_marker_is_preserved(self):
        amount,row=B.dong_doi_tu_phieu({'GoldCode':'D18K','PriceUnit':'L','BuyRate':1100,
                                      'GoldWeight':50,'BuyAmount':55000,'DoiNgang':'0'})
        B.khoi_phuc_doi_ngang([(0,{'GoldCode':'18K','SellRate':1100,'GoldReal':100})],[(amount,row)])
        self.assertEqual(row['DoiNgang'],'0')
