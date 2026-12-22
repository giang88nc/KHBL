"""Kiểm kê kho nhiều máy. Không mở kết nối PMV hay cập nhật dữ liệu thật."""
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from apps.pos import check_stock as stock


def product(code, gold='18K', mark=None, **changes):
    return {
        'ProductID': 'ID-' + code, 'ProductCode': code, 'ProductDesc': ' Nhẫn ',
        'GoldCode': gold, 'WeightUnit': 'L', 'GroupName': ' Nhẫn trơn ',
        'SectionName': ' Quầy 1 ', 'TotalWeight': Decimal('123.45678901'),
        'DiamondWeight': Decimal('0.00000001'), 'PCheck': mark, **changes,
    }


class InventoryTests(SimpleTestCase):
    def setUp(self):
        self.inventory = stock.Inventory('sandbox')
        self.rows = [product('SP1'), product('SP2', '24K', 'X')]
        self.read = self.enterContext(patch.object(stock.G, 'pmv_read', return_value=self.rows))
        self.write = self.enterContext(patch.object(stock.G, 'pmv_stock_pcheck'))
        self.clock = self.enterContext(patch.object(stock, 'time'))
        self.clock.monotonic.return_value = 100

    def test_catalog_groups_and_exact_weights_without_mixing_units(self):
        self.rows.extend([
            product('9S1', 'N9999', GroupName='SJC'),
            product('9S2', 'SJC', GroupName='SJC'),
            product('BK1', 'BK', WeightUnit='G', TotalWeight=Decimal('3.12345678')),
            product('VT1', 'VT', WeightUnit=None),
            product('UN1', None, GroupName=None, SectionName=' ', TotalWeight=None, DiamondWeight=None),
        ])
        data = self.inventory.snapshot({})
        self.assertEqual(data['checked'], ['SP2'])
        items = data['products']
        self.assertEqual([p['gold'] for p in items], ['610', '980', '9999', '9999', 'BK', 'VT', 'Khác'])
        self.assertEqual([p['unit'] for p in items[:6]], ['chỉ'] * 4 + ['g'] * 2)
        self.assertEqual((items[0]['gross'], items[0]['stone']), (12_345_678_901, 1))
        self.assertEqual((items[4]['gross'], items[4]['stone']), (31_234_567_800, 100))
        self.assertEqual((items[0]['group'], items[0]['section']), ('Nhẫn trơn', 'Quầy 1'))
        self.assertEqual(items[2]['group'], 'SJC')
        self.assertEqual((items[6]['group'], items[6]['section']), ('Chưa xếp nhóm', 'Chưa xếp quầy'))
        self.assertEqual((items[6]['gross'], items[6]['stone']), (0, 0))

    def test_poll_shares_cached_catalog_then_returns_only_changed_marks(self):
        first = self.inventory.snapshot({})
        self.assertIsNone(self.inventory.snapshot(first))
        self.read.assert_called_once()
        self.clock.monotonic.return_value += 2
        self.read.return_value = [{'ProductID': 'ID-SP1', 'PCheck': 'X'},
                                  {'ProductID': 'ID-SP2', 'PCheck': None}]
        delta = self.inventory.snapshot(first)
        self.assertEqual(delta['checked'], ['SP1'])
        self.assertNotIn('products', delta)
        self.assertNotEqual(first['version'], delta['version'])
        self.assertEqual(first['catalog'], delta['catalog'])
        self.assertEqual(first['epoch'], delta['epoch'])
        self.assertIsNone(self.inventory.snapshot(delta))
        self.assertEqual(self.read.call_count, 2)
        for call in self.read.call_args_list:
            sql = ''.join(call.args[0].upper().split())
            self.assertIn('FROMT_PRODUCT', sql)
            self.assertIn("STATUS='I'", sql)
            self.assertEqual(call.kwargs['target'], 'sandbox')
            self.assertGreater(call.kwargs['query_timeout'], 0)
        self.write.assert_not_called()

    def test_replacement_even_with_same_count_requires_catalog_refresh(self):
        before = self.inventory.snapshot({})
        self.rows[0] = product('SP3', '24K')
        self.clock.monotonic.return_value += 2
        after = self.inventory.snapshot(before)
        self.assertNotEqual(before['catalog'], after['catalog'])
        self.assertEqual([p['code'] for p in after['products']], ['', 'SP2'])
        self.assertEqual(after['revealed'], {1: 'SP2'})
        with self.assertRaises(ValueError):
            self.inventory.scan('SP1', before['epoch'], 'test')
        self.write.assert_not_called()

    def test_duplicate_or_empty_catalog_codes_stop_inventory(self):
        for bad in ('sp1', '  '):
            with self.subTest(code=bad), self.assertRaises(RuntimeError):
                self.inventory.read = lambda sql: [product('SP1'), product(bad)]
                self.inventory.snapshot({})
        self.write.assert_not_called()

    def test_two_pcs_scan_same_code_once_and_both_receive_verified_result(self):
        first = self.inventory.snapshot({})
        start = Barrier(2, timeout=5)
        self.write.side_effect = [['SP1'], []]

        def scan(code):
            start.wait()
            return self.inventory.scan(code, first['epoch'], 'test')

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(scan, ['sp1', 'SP1']))
        self.assertCountEqual(results, [{'code': 'SP1', 'duplicate': False},
                                        {'code': 'SP1', 'duplicate': True}])
        self.assertEqual(self.inventory.snapshot(first)['checked'], ['SP1', 'SP2'])
        self.assertEqual(self.write.call_count, 2)
        for call in self.write.call_args_list:
            self.assertEqual(call.args, (['SP1'], 'X'))
            self.assertEqual(call.kwargs['expected_ids'], {'SP1': 'ID-SP1'})

    def test_reset_reloads_before_clearing_and_rejects_new_marks_or_reused_code(self):
        first = self.inventory.snapshot({})
        self.rows[0]['PCheck'] = 'X'
        with self.assertRaisesRegex(ValueError, stock.STALE):
            self.inventory.reset(['SP2'], first['version'], 'test')
        second = self.inventory.snapshot({})
        self.rows[1]['ProductID'] = 'NEW-ID'
        with self.assertRaisesRegex(ValueError, stock.STALE):
            self.inventory.reset(['SP2'], second['version'], 'test')
        self.write.assert_not_called()

    def test_reset_only_selected_checked_codes_rejects_queued_scans_from_old_round(self):
        self.rows[0]['PCheck'] = 'X'
        before = self.inventory.snapshot({})
        self.write.return_value = ['SP2']
        self.assertEqual(self.inventory.reset(['SP2'], before['version'], 'test'), ['SP2'])
        self.rows[1]['PCheck'] = None
        after = self.inventory.snapshot(before)
        self.assertEqual(after['checked'], ['SP1'])
        self.assertNotEqual(after['epoch'], before['epoch'])
        with self.assertRaisesRegex(ValueError, stock.NEW_ROUND):
            self.inventory.scan('SP2', before['epoch'], 'test')
        self.write.assert_called_once_with(['SP2'], None, target='sandbox', tag='test',
                                           expected_ids={'SP2': 'ID-SP2'})

    def test_failed_writes_do_not_change_version_or_epoch(self):
        first = self.inventory.snapshot({})
        self.write.side_effect = stock.G.PmvBlocked('Khóa ghi')
        with self.assertRaises(stock.G.PmvBlocked):
            self.inventory.scan('SP1', first['epoch'], 'test')
        with self.assertRaises(stock.G.PmvBlocked):
            self.inventory.reset(['SP2'], first['version'], 'test')
        self.assertEqual(self.inventory.snapshot({}), first)


class StockViewTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.inventory = stock.Inventory('kk')
        self.enterContext(patch.dict(stock._inventories, kk=self.inventory))
        self.target = self.enterContext(patch.object(stock.G, 'dich_hien_tai', return_value='kk'))
        self.read = self.enterContext(patch.object(
            stock.G, 'pmv_read', return_value=[product('SP1'), product('SP2', mark='X')]))
        self.write = self.enterContext(patch.object(stock.G, 'pmv_stock_pcheck'))
        self.invalidate = self.enterContext(patch.object(stock, 'invalidate_receipt_checks'))

    def request(self, method='post', **fields):
        req = getattr(self.factory, method)('/', {'target': 'kk', **fields})
        req.user = SimpleNamespace(username='nv', is_authenticated=True, is_superuser=True)
        return req

    def test_both_screens_and_report_links(self):
        from django.template.loader import render_to_string
        from django.urls import resolve
        req = self.request('get')
        self.assertIs(resolve('/banle/bao-cao/check-stock').func, stock.page)
        html = render_to_string('pos/bao_cao.html', {'request': req, 'd2': '2026-10-18', 'loi': 'test'})
        self.assertIn(reverse('pos:check_bill') + '?d=2026-10-18', html)
        self.assertIn(reverse('pos:check_gold'), html)
        self.assertIn(reverse('pos:check_stock'), html)
        overview = stock.page(req)
        self.assertContains(overview, reverse('pos:check_stock_scan'))
        self.assertNotContains(overview, 'id="stk-form"')
        scan = stock.page(req, scanning=True)
        self.assertContains(scan, reverse('pos:check_stock_update'))
        self.assertContains(scan, reverse('pos:check_stock_reset'))
        self.assertContains(scan, 'name="csrfmiddlewaretoken"')
        with patch.object(stock.Q, 'duoc', side_effect=[True, False, False]):
            readonly = stock.page(req, scanning=True)
            self.assertNotContains(readonly, 'id="stk-form"')
            self.assertNotContains(readonly, 'id="stk-reset"')

    def test_status_never_cached_and_204_when_unchanged(self):
        response = stock.status(self.request('get'))
        self.assertIn('no-store', response['Cache-Control'])
        version = json.loads(response.content)['version']
        self.assertEqual(stock.status(self.request('get', version=version)).status_code, 204)
        self.read.side_effect = TimeoutError()
        self.assertEqual(stock.status(self.request('get', fresh='1')).status_code, 503)

    def test_target_switch_blocks_reads_scans_and_resets(self):
        for fn, req, args in [
            (stock.status, self.request('get', target='sandbox'), {}),
            (stock.update, self.request(target='sandbox', code='SP1'), {}),
            (stock.update, self.request(target='sandbox', codes='["SP2"]'), {'reset': True}),
        ]:
            response = fn(req, **args)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(json.loads(response.content)['error'], stock.SWITCHED)
        self.read.assert_not_called()
        self.write.assert_not_called()

    def test_report_view_edit_and_delete_permissions_checked_before_pmv(self):
        with patch.object(stock.Q, 'duoc', return_value=False) as allowed:
            with self.assertRaises(PermissionDenied):
                stock.status(self.request('get'))
            self.assertEqual(allowed.call_args.args[1:], ('BAO_CAO', 'can_view'))
            for reset, permission in [(False, 'can_edit'), (True, 'can_delete')]:
                with self.assertRaises(PermissionDenied):
                    stock.update(self.request(), reset=reset)
                self.assertEqual(allowed.call_args.args[1:], ('BAO_CAO', permission))
        self.target.assert_not_called()
        self.write.assert_not_called()

    def test_scan_and_reset_require_post_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        for reset, route in [(False, 'pos:check_stock_update'), (True, 'pos:check_stock_reset')]:
            self.assertEqual(stock.update(self.request('get'), reset=reset).status_code, 405)
            self.assertEqual(client.post(reverse(route), {'target': 'kk'}).status_code, 403)
        self.write.assert_not_called()

    def test_bad_scans_and_malformed_or_unchecked_reset_codes_never_write(self):
        for code in ('', 'SP 1', 'SP\x001', 'X' * 101):
            self.assertEqual(stock.update(self.request(code=code)).status_code, 400)
        for codes in ('not-json', '{}', '[]', '[null]', '["SP2","SP2"]', '[""]'):
            self.assertEqual(stock.update(self.request(codes=codes), reset=True).status_code, 400)
        version = self.inventory.snapshot({})['version']
        for codes in ('["SP1"]', '["missing","SP2"]'):
            req = self.request(codes=codes, version=version)
            self.assertEqual(stock.update(req, reset=True).status_code, 409)
        self.assertEqual(stock.update(self.request(code='SP1')).status_code, 409)
        self.write.assert_not_called()
        self.invalidate.assert_not_called()

    def test_scan_canonical_code_and_do_not_accept_reset_via_scan_payload(self):
        self.write.return_value = ['SP1']
        req = self.request(code='  sp1\r\n', epoch=self.inventory.epoch, reset='1', codes='["SP2"]')
        result = stock.update(req)
        self.assertEqual(json.loads(result.content), {'code': 'SP1', 'duplicate': False})
        self.write.assert_called_once_with(['SP1'], 'X', target='kk', tag='check-stock:nv',
                                           expected_ids={'SP1': 'ID-SP1'})
        self.invalidate.assert_not_called()

    def test_reset_invalidates_receipt_checks_only_for_confirmed_kk_codes(self):
        self.write.return_value = ['SP2']
        for target in ('sandbox', 'kk'):
            self.target.return_value = target
            inventory = stock.Inventory(target)
            with patch.dict(stock._inventories, {target: inventory}):
                req = self.request(target=target, codes='["SP2"]', version=inventory.snapshot({})['version'])
                result = stock.update(req, reset=True)
                self.assertEqual(json.loads(result.content), {'cleared': 1})
                self.assertEqual(self.write.call_args.kwargs['target'], target)
                if target == 'sandbox':
                    self.invalidate.assert_not_called()
        self.invalidate.assert_called_once_with(set(), ['SP2'])

    def test_failed_receipt_sync_warns_after_confirmed_reset_without_second_write(self):
        self.write.return_value = ['SP2']
        self.invalidate.side_effect = RuntimeError('Lỗi đồng bộ')
        req = self.request(codes='["SP2"]', version=self.inventory.snapshot({})['version'])
        with self.assertLogs(stock.log, level='ERROR'):
            result = json.loads(stock.update(req, reset=True).content)
        self.assertEqual(result['cleared'], 1)
        self.assertTrue(result['warning'])
        self.write.assert_called_once()


class StockSessionTests(TestCase):
    def test_two_authenticated_browsers_share_one_round_and_reject_old_queue(self):
        from django.contrib.auth import get_user_model
        from apps.pmv.models import UserModuleAccess

        first, second = [Client(enforce_csrf_checks=True, HTTP_HOST='localhost') for _ in range(2)]
        page = reverse('pos:check_stock_scan')
        status = reverse('pos:check_stock_status')
        scan = reverse('pos:check_stock_update')
        reset = reverse('pos:check_stock_reset')
        self.assertEqual(first.get(page).status_code, 302)
        rows = [product('SP1'), product('SP2')]
        self.enterContext(patch.dict(stock._inventories, sandbox=stock.Inventory('sandbox')))
        self.enterContext(patch.object(stock.G, 'dich_hien_tai', return_value='sandbox'))
        self.enterContext(patch.object(stock.G, 'pmv_read', return_value=rows))

        def change(codes, value, **kwargs):
            changed = []
            for p in rows:
                if p['ProductCode'] in codes and p['PCheck'] != value:
                    p['PCheck'] = value
                    changed.append(p['ProductCode'])
            return changed

        self.enterContext(patch.object(stock.G, 'pmv_stock_pcheck', side_effect=change))
        for number, client in enumerate([first, second]):
            user = get_user_model().objects.create(username=f'stock{number}')
            UserModuleAccess.objects.create(user=user, module='BAO_CAO', can_view=True,
                                            can_edit=True, can_delete=client is first)
            client.force_login(user)
            self.assertContains(client.get(page), 'id="stk-form"')

        def post(client, url, **data):
            return client.post(url, dict(target='sandbox', **data),
                               HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value)

        start = second.get(status, {'target': 'sandbox'}).json()
        payload = dict(code='SP1', epoch=start['epoch'])
        self.assertFalse(post(first, scan, **payload).json()['duplicate'])
        self.assertTrue(post(second, scan, **payload).json()['duplicate'])
        current = second.get(status, dict(target='sandbox', catalog=start['catalog'],
                                          version=start['version'])).json()
        self.assertEqual(current['checked'], ['SP1'])
        self.assertNotIn('products', current)
        undo = dict(version=current['version'], codes='["SP1"]')
        self.assertEqual(post(second, reset, **undo).status_code, 403)
        self.assertEqual(post(first, reset, **undo).json()['cleared'], 1)
        self.assertEqual(post(second, scan, **payload).status_code, 409)
        self.assertEqual(second.get(status, {'target':'sandbox'}).json()['checked'], [])
