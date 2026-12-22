import datetime as dt
import json
import subprocess
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase, SimpleTestCase
from apps.pos import day_close as D, day_close_gold_sync as G
from apps.pos.models import DayCloseInventory


class GoldSyncTests(TestCase):
    day = dt.date(2026, 10, 16)

    def create(self, actual, revision=0):
        return D.save_inventory(self.day, 'kk', actual, {}, revision, 'Người kiểm kê')

    def test_queue_maps_exact_day_and_types_blank_vs_zero(self):
        record = self.create(dict(exchange_18k='1.234', purchase_24k='0', exchange_bk=None))
        state = record.actual['gold_sync']
        self.assertEqual(state['values'], {'18K|DOI_THU': '1.234', '24K|THAU': '0'})
        with patch.object(G, 'send_gold', return_value=dict(ok=True, saved=state['values'])) as send:
            result = G.sync_gold_inventory(record.pk)
        self.assertEqual(result['status'], 'synced')
        self.assertEqual(send.call_args.args, (self.day, state['values'], 'Người kiểm kê', 1))
        record = self.create(dict(exchange_18k='1.234', purchase_24k='0'), 1)
        self.assertEqual(record.actual['gold_sync']['status'], 'synced')
        with patch.object(G, 'send_gold') as send:
            G.sync_gold_inventory(record.pk)
        send.assert_not_called()

    def test_explicit_clear_queued_without_erasing_unknown_destination_cells(self):
        record = self.create(dict(exchange_18k='1.234'))
        record = self.create(dict(exchange_18k=None, purchase_18k=None), record.revision)
        self.assertEqual(record.actual['gold_sync']['values'], {'18K|DOI_THU': None})

    def test_failure_is_durable_retry_and_latest_revision_wins(self):
        record = self.create(dict(exchange_18k='1.234'))
        with patch.object(G, 'send_gold', side_effect=TimeoutError('KHKT tạm ngắt')):
            state = G.sync_gold_inventory(record.pk)
        self.assertEqual(state['status'], 'pending')
        record.refresh_from_db()
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        self.assertIn('tạm ngắt', record.actual['gold_sync']['error'])
        record = self.create(dict(exchange_18k='2.345'), record.revision)
        with patch.object(G, 'send_gold', return_value=dict(ok=True, saved={'18K|DOI_THU': '2.345'})) as send:
            result = G.sync_gold_inventory(record.pk)
        self.assertEqual(send.call_args.args[1], {'18K|DOI_THU': '2.345'})
        self.assertEqual(result['status'], 'synced')
        self.assertEqual(result['attempts'], 1)

    def test_destination_limit_and_revision_conflict_never_queue(self):
        with self.assertRaises(ValueError):
            self.create(dict(exchange_18k='10000000000'))
        self.assertFalse(DayCloseInventory.objects.exists())
        record = self.create(dict(exchange_18k='1'))
        with self.assertRaises(ValueError):
            self.create(dict(exchange_18k='2'), 0)
        record.refresh_from_db()
        self.assertEqual(record.actual['gold_sync']['values'], {'18K|DOI_THU': '1'})

    def test_non_kk_and_unentered_gold_never_sync(self):
        record = D.save_inventory(self.day, 'sandbox', {'exchange_18k': '1'}, {}, 0, 'test')
        self.assertNotIn('gold_sync', record.actual)
        record = self.create(dict(exchange_18k=None, purchase_18k=None))
        self.assertNotIn('gold_sync', record.actual)

    def test_bk_legacy_units_normalize_once_gram_matches_destination(self):
        normalized = D.grouped_actual({'exchange_bk': '0.500'})
        self.assertEqual(Decimal(normalized['exchange_bk']), 50)
        self.assertEqual(D.grouped_actual(normalized), normalized)
        record = self.create(dict(exchange_bk='50.000'))
        self.assertEqual(record.actual['gold_sync']['values']['BK|DOI_THU'], '50.000')
        self.assertEqual(D.gold_breakdown([dict(ma='DBk', ly=50)])['bk'], 50)


class GoldBridgeCommandTests(SimpleTestCase):
    @patch.object(G.subprocess, 'run')
    @patch.object(G.Path, 'is_file', return_value=True)
    def test_isolated_runtime_json_no_shell_and_exact_date(self, exists, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='KHBL_GOLD_SYNC:' + json.dumps(dict(ok=True, day='2026-10-16', saved={})))
        G.send_gold(dt.date(2026, 10, 16), {'18K|THAU': '1.234'}, 'Kiểm kê', 3)
        args, kwargs = run.call_args
        self.assertNotIn('shell', kwargs)
        self.assertEqual(kwargs['env']['DJANGO_SETTINGS_MODULE'], 'config.settings.prod')
        self.assertNotIn('DB_NAME', kwargs['env'])
        self.assertNotIn('DB_PASSWORD', kwargs['env'])
        self.assertNotIn('PYTHONPATH', kwargs['env'])
        self.assertEqual(json.loads(kwargs['input'])['day'], '2026-10-16')
        self.assertEqual(kwargs['timeout'], 25)
        self.assertIn('manage.py', args[0][1])

    @patch.object(G.subprocess, 'run')
    @patch.object(G.Path, 'is_file', return_value=True)
    def test_closed_period_error_not_reported_as_success(self, exists, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='KHBL_GOLD_SYNC:' + json.dumps(dict(ok=False, error='Kỳ đã chốt')))
        with self.assertRaisesMessage(ValueError, 'Kỳ đã chốt'):
            G.send_gold(dt.date(2026, 10, 16), {}, 'test', 1)
