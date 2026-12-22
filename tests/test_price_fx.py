"""FX: decimal precision, missing rates, shared caching and authenticated read-only endpoint."""
from contextlib import contextmanager
from datetime import timedelta
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, RequestFactory, override_settings
from django.utils import timezone
from apps.pos import price_fx as F, price_dashboard as D


def xml(stamp=None):
    stamp = stamp or timezone.localtime().strftime('%m/%d/%Y %I:%M:%S %p')
    return ('<!--For reference only. Only one request every 5 minutes!--><ExrateList><DateTime>'+stamp+'</DateTime>'
            '<Exrate CurrencyCode="JPY" CurrencyName="YEN" Buy="157.83" Transfer="159.42" Sell="168.70" />'
            '<Exrate CurrencyCode="USD" CurrencyName="US DOLLAR" Buy="25,690.00" Transfer="25,720.00" Sell="26,100.00" />'
            '<Exrate CurrencyCode="DKK" CurrencyName="DANISH KRONE" Buy="-" Transfer="3,803.86" Sell="3,949.40" /></ExrateList>')


class FXTests(SimpleTestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        setting = override_settings(PRICE_FX_CACHE_DIR=self.directory.name)
        setting.enable()
        self.addCleanup(setting.disable)

    def test_exact_decimals_and_absent_cash_buy(self):
        parsed = F.parse_vcb(xml())
        self.assertEqual([r['code'] for r in parsed['rows']], ['USD', 'JPY', 'DKK'])
        self.assertEqual(parsed['rows'][0]['sell'], '26100.00')
        self.assertEqual(parsed['rows'][1]['sell'], '168.70')
        self.assertIsNone(parsed['rows'][2]['buy'])
        self.assertIsNotNone(parsed['published_at'])

    def test_bad_source_is_rejected(self):
        invalid = [xml().replace('168.70', 'NaN'), xml().replace('168.70', '1.00'),
                   xml().replace('CurrencyCode="DKK"', 'CurrencyCode="USD"'), '<html>offline</html>',
                   '<!DOCTYPE foo>'+xml(), xml().replace('26,100.00', '-')]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                F.parse_vcb(raw)

    def test_future_time_is_rejected(self):
        future = (timezone.localtime()+timedelta(hours=1)).strftime('%m/%d/%Y %I:%M:%S %p')
        with self.assertRaises(ValueError):
            F.parse_vcb(xml(future))

    def test_cache_survives_new_instances_and_manual_refresh(self):
        with patch.object(F, 'urlopen') as fetch:
            fetch.return_value.__enter__.return_value.read.return_value=xml().encode()
            first=F.snapshot()
            second=F.snapshot()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(first['rows'], second['rows'])
        self.assertTrue(first['ok'])
        self.assertFalse(first['stale'])
        self.assertEqual(first['refresh_seconds'], 300)
        self.assertEqual(F.reference_cache().get(F.CACHE_KEY)['rows'],first['rows'])

    def test_failure_retains_last_source_and_caches_failure(self):
        saved={**F.parse_vcb(xml()), 'ok':True, 'fetched_at':timezone.now().isoformat(), 'error':''}
        F.reference_cache().set(F.LAST_KEY,saved,86400)
        with patch.object(F, 'urlopen', side_effect=TimeoutError) as fetch:
            failed=F.snapshot()
            F.snapshot()
        self.assertEqual(fetch.call_count,1)
        self.assertFalse(failed['ok'])
        self.assertTrue(failed['stale'])
        self.assertEqual(failed['rows'],saved['rows'])
        self.assertEqual(failed['published_at'],saved['published_at'])

    def test_first_failure_has_no_invented_rates(self):
        with patch.object(F,'urlopen',side_effect=TimeoutError):
            result=F.snapshot()
        self.assertEqual(result['rows'],[])
        self.assertTrue(result['stale'])

    def test_old_source_marks_stale_even_after_recent_fetch(self):
        old=(timezone.localtime()-timedelta(hours=25)).strftime('%m/%d/%Y %I:%M:%S %p')
        with patch.object(F,'urlopen') as fetch:
            fetch.return_value.__enter__.return_value.read.return_value=xml(old).encode()
            result=F.snapshot()
        self.assertTrue(result['ok'])
        self.assertTrue(result['stale'])

    def test_busy_worker_does_not_fetch_again(self):
        @contextmanager
        def busy():
            yield False
        with patch.object(F,'fetch_lock',busy), patch.object(F,'urlopen') as fetch:
            result=F.snapshot()
        fetch.assert_not_called()
        self.assertFalse(result['ok'])
        self.assertIn('Đang lấy',result['error'])

    def test_oversized_payload_is_rejected(self):
        with patch.object(F,'urlopen') as fetch:
            fetch.return_value.__enter__.return_value.read.return_value=b'x'*256001
            result=F.snapshot()
        self.assertFalse(result['ok'])
        self.assertEqual(result['rows'],[])

    def test_endpoint_requires_price_permission_and_get(self):
        factory=RequestFactory()
        request=factory.get('/banle/bang-gia/fx-data/')
        request.user=SimpleNamespace(is_authenticated=False,is_superuser=False)
        with patch.object(F,'snapshot') as source, self.assertRaises(PermissionDenied):
            D.fx_data(request)
        source.assert_not_called()
        request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        with patch.object(F,'snapshot',return_value={'rows':[]}) as source:
            self.assertEqual(D.fx_data(request).status_code,200)
        source.assert_called_once()
        self.assertEqual(D.fx_data(factory.post('/banle/bang-gia/fx-data/')).status_code,405)
