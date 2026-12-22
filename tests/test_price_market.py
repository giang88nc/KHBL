"""Giá tham khảo: parser, thời gian nguồn, cache và mất kết nối."""
import json
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from django.core.cache import cache
from django.utils import timezone
from apps.pos import price_market as M


class MarketPriceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_mihong_units_and_requested_999_reference(self):
        stamp = timezone.localtime().strftime('%d/%m/%Y %H:%M')
        raw = json.dumps([
            {'code': 'SJC', 'buyingPrice': 14000000, 'sellingPrice': 14500000, 'dateTime': stamp},
            {'code': '999', 'buyingPrice': 14000000, 'sellingPrice': 14500000, 'dateTime': stamp},
            {'code': '610', 'buyingPrice': 8000000, 'sellingPrice': 8500000, 'dateTime': stamp},
            {'code': '980', 'buyingPrice': 9000000, 'sellingPrice': 0, 'dateTime': stamp},
        ])
        rows = M.parse_mihong(raw)
        self.assertEqual([r['code'] for r in rows], ['SJC', '999', '610'])
        self.assertEqual(rows[0]['buy'], 14000000)
        self.assertEqual(rows[1]['local_type'], '9999')
        self.assertEqual(rows[1]['product'], 'Vàng 999')
        self.assertEqual(rows[1]['sell'], 14500000)
        self.assertTrue(rows[1]['comparison_note'])

    def test_mihong_prefers_exact_9999_if_source_adds_it(self):
        stamp = timezone.localtime().strftime('%d/%m/%Y %H:%M')
        rows = M.parse_mihong(json.dumps([
            {'code': '999', 'buyingPrice': 14000000, 'sellingPrice': 14500000, 'dateTime': stamp},
            {'code': '9999', 'buyingPrice': 14100000, 'sellingPrice': 14600000, 'dateTime': stamp},
        ]))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['code'], '9999')
        self.assertEqual(rows[0]['sell'], 14600000)
        self.assertFalse(rows[0]['comparison_note'])

    def sjc_payload(self):
        return {'success':True,'latestDate':timezone.localtime().strftime('%H:%M %d/%m/%Y'),'data':[
            {'TypeName':'Vàng SJC 1L, 10L, 1KG','BranchName':'Hồ Chí Minh','Buy':'140,900,000','Sell':'143,900,000'},
            {'TypeName':'Vàng SJC 5 chỉ','BranchName':'Hồ Chí Minh','Buy':'140,900,000','Sell':'143,920,000'},
            {'TypeName':'Vàng nhẫn SJC 99,99% 1 chỉ, 2 chỉ, 5 chỉ','BranchName':'Hồ Chí Minh','Buy':'140,400,000','Sell':'143,400,000'},
            {'TypeName':'Nữ trang 99,99%','BranchName':'Hồ Chí Minh','Buy':'137,900,000','Sell':'142,400,000'},
            {'TypeName':'Nữ trang 99%','BranchName':'Hồ Chí Minh','Buy':'133,990,000','Sell':'140,990,000'},
            {'TypeName':'Nữ trang 61%','BranchName':'Hồ Chí Minh','Buy':'77,223,000','Sell':'87,023,000',
             'BuyValue':77222687.2687,'SellValue':87022687.2687}]}

    def test_sjc_exact_products_and_luong_to_chi_keep_published_rounded_prices(self):
        rows=M.parse_sjc(json.dumps(self.sjc_payload()))
        self.assertEqual([row['code'] for row in rows],['SJC','9999','610'])
        self.assertEqual((rows[0]['buy'],rows[0]['sell']),(14090000,14390000))
        self.assertEqual((rows[0]['buy_luong'],rows[0]['sell_luong']),(140900000,143900000))
        self.assertEqual(rows[1]['product'],'Nữ trang 99,99%')
        self.assertEqual((rows[2]['buy'],rows[2]['sell']),(7722300,8702300))
        self.assertNotIn('980',[row['local_type'] for row in rows])
        self.assertTrue(all(row['published_at']==rows[0]['published_at'] for row in rows))

    def test_sjc_does_not_replace_bar_with_small_bars_or_ring_or_other_branch(self):
        payload=self.sjc_payload();payload['data']=[payload['data'][1],payload['data'][2],
            {**payload['data'][0],'BranchName':'Hà Nội'}]
        with self.assertRaises(ValueError):M.parse_sjc(json.dumps(payload))

    def test_sjc_rejects_unconfirmed_success_bad_time_inverted_or_conflicting_prices(self):
        for field,value in [('success',False),('success','true'),('latestDate','bad'),('latestDate',(timezone.localtime()+timedelta(days=1)).strftime('%H:%M %d/%m/%Y'))]:
            payload=self.sjc_payload();payload[field]=value
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):M.parse_sjc(json.dumps(payload))
        for field,value in [('Buy','0'),('Sell','NaN'),('Buy','150,000,000'),('Buy','140,900,001')]:
            payload=self.sjc_payload();payload['data'][0][field]=value
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):M.parse_sjc(json.dumps(payload))
        payload=self.sjc_payload();payload['data'].append({**payload['data'][0],'Sell':'143,910,000'})
        with self.assertRaises(ValueError):M.parse_sjc(json.dumps(payload))

    def test_sjc_fetch_uses_official_read_method_and_persists_last_good(self):
        from io import BytesIO
        body=json.dumps(self.sjc_payload()).encode()
        with patch.object(M,'urlopen',return_value=BytesIO(body)) as fetch:
            source=M.fetch_source('sjc')
        request=fetch.call_args.args[0]
        self.assertEqual(request.get_method(),'POST')
        self.assertIn(b'method=GetCurrentGoldPricesByBranch',request.data)
        self.assertEqual(request.full_url,'https://sjc.com.vn/GoldPrice/Services/PriceService.ashx')
        self.assertTrue(source['ok']);self.assertEqual(len(source['rows']),3)
        with patch.object(M,'urlopen',side_effect=TimeoutError):held=M.fetch_source('sjc')
        self.assertFalse(held['ok']);self.assertEqual(held['rows'],source['rows'])

    def test_btmc_scales_thousand_dong_and_excludes_coins(self):
        stamp = timezone.localtime().strftime('%d/%m/%Y %H:%M')
        raw = '<table class="bd_price_home"><tr><td>NHẪN TRÒN TRƠN BẢO TÍN MINH CHÂU</td><td>999.9</td><td>13930</td><td>14330</td></tr><tr><td>ĐỒNG XU VRTL 0.1</td><td>999.9</td><td>1393</td><td>1433</td></tr></table>Cập nhật lúc '+stamp+' ĐVT 1 = 1.000 VNĐ'
        rows = M.parse_btmc(raw)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['local_type'], '9999')
        self.assertEqual(rows[0]['sell'], 14330000)
        with self.assertRaises(ValueError):
            M.parse_btmc(raw.replace('1.000 VNĐ', '10.000 USD'))

    def test_incomplete_page_does_not_invent_prices(self):
        with self.assertRaises(ValueError):
            M.parse_btmc('<table><td>14330</td></table>')
        with self.assertRaises(ValueError):
            M.parse_mihong('{"ok":true}')

    def test_snapshot_caches_and_marks_old_publication(self):
        old = (timezone.now() - timedelta(hours=3)).isoformat()
        def source(key):
            return {'key':key,'name':M.SOURCES[key][0],'region':'test','url':M.SOURCES[key][2],
                    'ok':True,'rows':[{'local_type':'SJC','buy':14000000,'sell':14500000,'published_at':old}]}
        with patch.object(M, 'fetch_source', side_effect=source) as fetch:
            result = M.market_snapshot()
            self.assertTrue(all(s['rows'][0]['stale'] for s in result['sources']))
            M.market_snapshot()
            self.assertEqual(fetch.call_count, 2)

    def test_disconnected_source_retains_snapshot_but_never_marks_fresh(self):
        row = {'local_type':'SJC','buy':14000000,'sell':14500000,'published_at':timezone.now().isoformat()}
        cache.set('khbl:market:last:mihong', {'key':'mihong','name':'Mi Hồng','url':M.SOURCES['mihong'][2],
                   'region':'TP.HCM','rows':[row],'ok':True})
        with patch.object(M, 'urlopen', side_effect=TimeoutError):
            source = M.fetch_source('mihong')
        self.assertFalse(source['ok'])
        self.assertEqual(source['rows'][0]['sell'], 14500000)
        cache.set('khbl:market:snapshot:v3-sjc', [source], 120)
        self.assertTrue(M.market_snapshot()['sources'][0]['rows'][0]['stale'])
