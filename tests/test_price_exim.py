"""Eximbank: phiên mới nhất, đúng Bán CK, mâu thuẫn và cache chung."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.test import SimpleTestCase,override_settings
from django.utils import timezone
from apps.pos import price_exim as E


def rate_data(day=None,quote=11):
    now=timezone.localtime();day=day or now.strftime('%Y%m%d')
    return [{'CCYCD':'USD','Cur_Type':'USD (50-100)','BRCD':'1000','NOTICEDAY':day,
             'QUOTECNT':str(quote),'TTSELLRT':'26060.0000','TTBUYRT':'25730.0000','CSHBUYRT':'25670.0000','QUOTETM':now.isoformat()}]


class EximTests(SimpleTestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        setting=override_settings(PRICE_EXIM_CACHE_DIR=tmp.name)
        setting.enable();self.addCleanup(setting.disable)

    def test_selects_highest_quote_not_first_or_lexical(self):
        self.assertEqual(E.latest_quote([{'QUOTECNT':'9'},{'QUOTECNT':'11'},{'QUOTECNT':'10'}]),11)
        self.assertIsNone(E.latest_quote([]))
        for bad in [[{'QUOTECNT':'nan'}],{'ok':True}]:
            with self.assertRaises(ValueError):E.latest_quote(bad)

    def test_uses_transfer_sell_exactly(self):
        today=timezone.localdate().strftime('%Y%m%d')
        result=E.parse_usd(rate_data(),today,11)
        self.assertEqual(result['rate'],'26060.0000')
        self.assertEqual(result['quote_number'],11)
        self.assertEqual(result['rate_field'],'TTSELLRT');self.assertEqual(result['variant'],'USD (50-100)')

    def test_wrong_branch_day_or_quote_rejected(self):
        today=timezone.localdate().strftime('%Y%m%d')
        for field,value in [('BRCD','2000'),('NOTICEDAY','20200101'),('QUOTECNT','1'),('TTSELLRT','NaN')]:
            row=rate_data()[0];row[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):E.parse_usd([row],today,11)

    def test_conflicting_usd_variants_rejected(self):
        today=timezone.localdate().strftime('%Y%m%d');rows=rate_data();rows.append({**rows[0],'TTSELLRT':'26061'})
        with self.assertRaises(ValueError):E.parse_usd(rows,today,11)

    def test_reference_uses_sell_and_ignores_cash_buy_rates(self):
        today=timezone.localdate().strftime('%Y%m%d');base=rate_data()[0]
        rows=[{**base,'Cur_Type':'USD (1-2)','CSHBUYRT':'24375'},
              {**base,'Cur_Type':'USD (5-20)','CSHBUYRT':'25520'},base]
        result=E.parse_usd(rows,today,11)
        self.assertEqual(result['rate'],'26060.0000')
        self.assertNotEqual(result['rate'],base['TTBUYRT'])
        self.assertEqual(result['rate'],base['TTSELLRT'])
        self.assertNotEqual(result['rate'],base['CSHBUYRT'])

    def test_missing_target_denomination_or_sell_never_falls_back_to_buy(self):
        today=timezone.localdate().strftime('%Y%m%d');base=rate_data()[0]
        for row in [{**base,'Cur_Type':'USD (5-20)'},{**base,'TTSELLRT':None},{**base,'TTSELLRT':'-'}]:
            with self.subTest(row=row),self.assertRaises(ValueError):E.parse_usd([row],today,11)

    def test_fetch_uses_latest_session_from_list(self):
        with patch.object(E,'read_json',side_effect=[[{'QUOTECNT':'9'},{'QUOTECNT':'11'}],rate_data()]) as read:
            result=E.fetch_rate()
        self.assertTrue(result['ok'])
        self.assertEqual(read.call_args_list[1].args[1]['strQuoteCNT'],11)

    def test_empty_today_checks_prior_date(self):
        prior=timezone.localdate()-timedelta(days=1);now=timezone.localtime()-timedelta(days=1)
        rows=rate_data(prior.strftime('%Y%m%d'));rows[0]['QUOTETM']=now.isoformat()
        with patch.object(E,'read_json',side_effect=[[],[{'QUOTECNT':'11'}],rows]):result=E.fetch_rate()
        self.assertTrue(result['ok'])
        self.assertEqual(result['published_at'],now.isoformat())

    def test_cache_across_instances_manual_refresh(self):
        data={**E.parse_usd(rate_data(),timezone.localdate().strftime('%Y%m%d'),11),'ok':True,'error':'','fetched_at':timezone.now().isoformat()}
        with patch.object(E,'fetch_rate',return_value=data) as fetch:
            first=E.snapshot();second=E.snapshot()
        fetch.assert_called_once();self.assertEqual(first['rate'],second['rate']);self.assertEqual(first['refresh_seconds'],120)
        self.assertEqual(first['basis'],E.USD_BASIS);self.assertEqual(first['rate_field'],'TTSELLRT')

    def test_failed_source_retains_valid_rate_and_marks_degraded(self):
        data={**E.parse_usd(rate_data(),timezone.localdate().strftime('%Y%m%d'),11),'ok':True,'error':'','fetched_at':timezone.now().isoformat()}
        E.storage().set(E.LAST,data,86400)
        with patch.object(E,'read_json',side_effect=TimeoutError):result=E.snapshot()
        self.assertEqual(result['rate'],data['rate']);self.assertFalse(result['ok']);self.assertFalse(result['stale']);self.assertTrue(result['usable']);self.assertTrue(result['degraded'])

    def test_first_failure_never_invents_rate(self):
        with patch.object(E,'read_json',side_effect=TimeoutError):result=E.snapshot()
        self.assertIsNone(result['rate']);self.assertTrue(result['stale'])


    def test_full_fx_preserves_usd_variants_and_all_bank_columns(self):
        today=timezone.localdate().strftime('%Y%m%d');base=rate_data()[0]
        rows=[{**base,'Cur_Type':'USD (50-100)','CSHBUYRT':'25690','CSHSELLRT':'26095'},
              {**base,'Cur_Type':'USD (1-2)','CSHBUYRT':'25100','CSHSELLRT':'26095'},
              {**base,'CCYCD':'JPY','Cur_Type':'JPY','TTSELLRT':'174.1234','TTBUYRT':'171.0099','CSHBUYRT':'0','CSHSELLRT':'0'}]
        parsed=E.parse_fx(rows,today,11)
        self.assertEqual(len(parsed),3)
        self.assertEqual(parsed[0]['buy'],'25690');self.assertEqual(parsed[1]['buy'],'25100')
        self.assertEqual(parsed[0]['cash_sell'],'26095');self.assertEqual(parsed[0]['sell'],'26060.0000')
        self.assertEqual(parsed[2]['sell'],'174.1234');self.assertEqual(parsed[2]['transfer'],'171.0099')
        self.assertIsNone(parsed[2]['buy']);self.assertIsNone(parsed[2]['cash_sell'])

    def test_full_fx_rejects_bad_currency_rate_and_wrong_quote(self):
        today=timezone.localdate().strftime('%Y%m%d')
        for key,value in [('CCYCD','USD<script>'),('TTSELLRT','NaN'),('CSHSELLRT','abc'),('TTBUYRT','-1'),('QUOTECNT','10')]:
            row={**rate_data()[0],key:value}
            with self.subTest(key=key),self.assertRaises(ValueError):E.parse_fx([row],today,11)

    def test_full_fx_reuses_usd_snapshot_without_extra_fetch(self):
        from django.test import RequestFactory
        from types import SimpleNamespace
        from apps.pos import price_dashboard as D
        request=RequestFactory().get('/banle/bang-gia/exim-data/');request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        with patch.object(E,'read_json',side_effect=[[{'QUOTECNT':'11'}],rate_data()]) as read:
            first=E.snapshot();response=D.exim_fx_data(request)
        self.assertEqual(read.call_count,2);self.assertEqual(len(first['rows']),1);self.assertEqual(response.status_code,200)
        self.assertEqual(D.exim_fx_data(RequestFactory().post(request.path)).status_code,405)

    def test_full_fx_endpoint_requires_price_permission(self):
        from django.test import RequestFactory
        from django.core.exceptions import PermissionDenied
        from types import SimpleNamespace
        from apps.pos import price_dashboard as D
        request=RequestFactory().get('/banle/bang-gia/exim-data/');request.user=SimpleNamespace(is_authenticated=False,is_superuser=False)
        with patch.object(E,'snapshot') as fetch,self.assertRaises(PermissionDenied):D.exim_fx_data(request)
        fetch.assert_not_called()


    def test_friday_latest_session_is_usable_on_monday_only_with_recent_verification(self):
        now=datetime(2026,10,19,7,45,tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
        published=now.replace(day=16,hour=16,minute=10)
        data={'rate':'26060','published_at':published.isoformat(),'fetched_at':now.isoformat(),
              'ok':True,'error':'','quote_number':27}
        E.storage().set(E.KEY,data,120)
        with patch.object(E.timezone,'now',return_value=now):
            result=E.snapshot(refresh=False)
        self.assertTrue(result['usable']);self.assertFalse(result['stale'])
        self.assertTrue(result['carry_forward']);self.assertTrue(result['verified_recently'])
        self.assertEqual(result['published_at'],published.isoformat())
        self.assertEqual(result['fetched_at'],now.isoformat())
        # A disconnected collector cannot perpetually claim an old bank rate is verified.
        with patch.object(E.timezone,'now',return_value=now+timedelta(seconds=E.VERIFY_SECONDS+1)):
            result=E.snapshot(refresh=False)
        self.assertTrue(result['stale']);self.assertFalse(result['usable'])

    def test_outage_after_weekend_does_not_renew_verification_clock(self):
        now=datetime(2026,10,19,7,45,tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
        data={'rate':'26060','published_at':now.replace(day=16).isoformat(),
              'fetched_at':(now-timedelta(hours=1)).isoformat(),'ok':True,'quote_number':27}
        E.storage().set(E.LAST,data,604800)
        with patch.object(E.timezone,'now',return_value=now),patch.object(E,'read_json',side_effect=TimeoutError):
            result=E.snapshot()
        self.assertTrue(result['stale']);self.assertFalse(result['usable']);self.assertTrue(result['degraded'])
        self.assertEqual(result['fetched_at'],data['fetched_at'])

    def test_week_old_rate_remains_unusable_even_if_rechecked(self):
        now=timezone.now()
        data={'rate':'26060','published_at':(now-timedelta(days=8)).isoformat(),
              'fetched_at':now.isoformat(),'ok':True}
        E.storage().set(E.KEY,data,120)
        result=E.snapshot(refresh=False)
        self.assertTrue(result['stale']);self.assertFalse(result['carry_forward'])

    def test_new_bank_session_replaces_carried_session_and_recovers_corrupt_cache(self):
        from pathlib import Path
        store=E.storage()
        for key in (E.KEY,E.LAST):Path(store._key_to_file(key)).write_bytes(b'\x00'*128)
        with patch.object(E,'read_json',side_effect=[[{'QUOTECNT':'11'}],rate_data()]):
            result=E.snapshot()
        self.assertEqual(result['quote_number'],11);self.assertTrue(result['usable'])
        self.assertFalse(result['carry_forward']);self.assertTrue(result['ok'])
        self.assertEqual(E.snapshot(refresh=False)['rate'],result['rate'])
