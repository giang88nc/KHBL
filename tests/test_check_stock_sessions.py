"""Phiên kiểm kê dùng hai máy và PMV giả. Chạy với config.settings.test_customer_popup."""
import json
import unicodedata
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.pmv.models import UserModuleAccess
from apps.pos import check_stock as stock
from apps.pos.check_stock_models import StockCount
from .test_check_stock import product


class NamedStockSessionTests(TestCase):
    def setUp(self):
        self.sessions = reverse('pos:check_stock_sessions')
        self.status = reverse('pos:check_stock_status')
        self.scan = reverse('pos:check_stock_update')
        self.reset = reverse('pos:check_stock_reset')
        self.rows = [
            product('A100001', mark='X'),
            product('A100002', GroupName=unicodedata.normalize('NFD', 'NHẪN TRƠN'), SectionName='QUẦY 1'),
            product('A100003', gold='24K'),
            product('A100004', GroupName='Bông'),
            product('A100005', SectionName='Quầy 2'),
        ]
        self.enterContext(patch.dict(stock._inventories, sandbox=stock.Inventory('sandbox'),
                                     kk=stock.Inventory('kk')))
        self.target = self.enterContext(patch.object(stock.G, 'dich_hien_tai', return_value='sandbox'))
        self.read = self.enterContext(patch.object(stock.G, 'pmv_read', return_value=self.rows))
        self.write = self.enterContext(patch.object(stock.G, 'pmv_stock_pcheck', side_effect=self._pcheck))
        self.enterContext(patch.object(stock, 'invalidate_receipt_checks'))
        self.first = self._client('lan', can_delete=True)
        self.second = self._client('mai')

    def _client(self, username, *, can_delete=False):
        browser = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        user = get_user_model().objects.create(username=username)
        UserModuleAccess.objects.create(user=user, module='BAO_CAO', can_view=True,
                                        can_edit=True, can_delete=can_delete)
        browser.force_login(user)
        self.assertEqual(browser.get(reverse('pos:check_stock_scan')).status_code, 200)
        return browser

    def _pcheck(self, codes, value, *, target, tag, expected_ids):
        rows = [p for p in self.rows if p['ProductCode'] in codes]
        if (len(rows) != len(codes) or expected_ids != {p['ProductCode']: p['ProductID'] for p in rows}
                or (value is None and any(p['PCheck'] != 'X' for p in rows))):
            raise ValueError('Sản phẩm đã thay đổi.')
        changed = [p['ProductCode'] for p in rows if p['PCheck'] != value]
        for p in rows:
            p['PCheck'] = value
        return changed

    def _post(self, browser, url, **fields):
        return browser.post(url, dict(target='sandbox', **fields),
                            HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)

    def _create(self, name='Tủ nhẫn', **scope):
        response = self._post(self.first, self.sessions, action='create', name=name, **scope)
        self.assertIn(response.status_code, (200, 201), response.content)
        return response.json()['session']

    def _snapshot(self, session, browser=None):
        return (browser or self.first).get(self.status, {'target': 'sandbox', 'session': session}).json()

    def _list(self, **filters):
        return self.second.get(self.sessions, dict(target='sandbox', **filters)).json()

    def test_scope_is_intersection_and_unchecked_codes_are_absent_even_in_json(self):
        self.rows[1]['ProductDesc'] = 'Nhẫn a100002'
        quick = self.first.get(self.status, {'target': 'sandbox'})
        self.assertEqual(quick.json()['checked'], ['A100001'])
        self.assertNotContains(quick, 'A100002')
        self.assertNotContains(quick, 'a100002')
        session = self._create(group='Nhẫn trơn', gold='610', section='QUẦY 1')
        self.assertEqual((session['total'], session['done']), (2, 0))
        self.assertEqual(session['created_by'], 'lan')
        self.assertTrue(session['created_at'])
        self.assertFalse(session['closed_at'])
        sid = session['id']
        response = self.second.get(self.status, {'target': 'sandbox', 'session': sid})
        self.assertNotContains(response, 'A100001')
        self.assertNotContains(response, 'A100002')
        self.assertNotContains(response, 'a100002')
        initial = response.json()
        self.assertEqual(len(initial['products']), 2)
        self.assertEqual(initial['checked'], [])
        self.assertEqual(initial['session']['id'], sid)
        self.rows.append(product('A100006'))
        for code in ('A100003', 'A100004', 'A100005', 'A100006'):
            with self.subTest(code=code):
                rejected = self._post(self.first, self.scan, session=sid, epoch=initial['epoch'], code=code)
                self.assertEqual(rejected.status_code, 409)
        self.write.assert_not_called()
        self.assertEqual(self._snapshot(sid)['session']['total'], 2)

    def test_two_operators_resume_yesterday_and_count_previously_marked_item_once(self):
        yesterday = timezone.now() - timedelta(days=1)
        sid = self._create()['id']
        StockCount.objects.filter(pk=sid).update(created_at=yesterday)
        found = self._list(state='open', q='nhẫn')
        self.assertEqual((found['total'], found['pages']), (1, 1))
        self.assertEqual(found['items'][0]['id'], sid)
        self.assertIn(timezone.localtime(yesterday).strftime('%d/%m/%Y'), found['items'][0]['created_at'])
        self.assertEqual(self._list(q='Khác')['items'], [])
        initial = self._snapshot(sid, self.second)
        fields = dict(session=sid, epoch=initial['epoch'], code='a100001')
        self.assertFalse(self._post(self.first, self.scan, **fields).json()['duplicate'])
        self.assertEqual(self.write.call_args.args, (['A100001'], 'X'))
        self.assertEqual(self.write.call_args.kwargs['expected_ids'], {'A100001': 'ID-A100001'})
        self.assertTrue(self._post(self.second, self.scan, **fields).json()['duplicate'])
        current = self.second.get(self.status, dict(target='sandbox', session=sid, version=initial['version'],
                                                    catalog=initial['catalog'])).json()
        self.assertEqual(current['checked'], ['A100001'])
        self.assertEqual(current['revealed'], {'0': 'A100001'})
        self.assertNotIn('products', current)
        self.assertEqual(current['session']['done'], 1)
        self.assertNotIn('A100002', json.dumps(current))
        self.assertEqual(self.first.get(self.status, dict(target='sandbox', session=sid,
                                                          version=current['version'])).status_code, 204)
        with patch.dict(stock._inventories, sandbox=stock.Inventory('sandbox')):
            restored = self._snapshot(sid)
        self.assertEqual(restored['checked'], ['A100001'])
        self.assertEqual(restored['session']['done'], 1)
        events = self._list(code='A100001')['items']
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]['action'], events[0]['session']['id'], events[0]['by']), ('scan', sid, 'lan'))
        self.assertTrue(events[0]['at'])

    def test_close_checks_version_and_freezes_missing_items_for_both_pcs(self):
        sid = self._create(gold='610')['id']
        old = self._snapshot(sid)
        self.assertEqual(self._post(self.second, self.scan, session=sid, epoch=old['epoch'],
                                    code='A100002').status_code, 200)
        self.assertEqual(self._post(self.first, self.sessions, action='close', session=sid,
                                    version=old['version']).status_code, 409)
        latest = self._snapshot(sid)
        self.assertFalse(latest['session']['closed_at'])
        self.assertNotIn('A100001', json.dumps(latest))
        self.write.reset_mock()
        closed = self._post(self.first, self.sessions, action='close', session=sid,
                            version=latest['version']).json()['session']
        self.assertEqual((closed['done'], closed['total'] - closed['done']), (1, 3))
        self.assertEqual(closed['missing'], 3)
        self.assertTrue(closed['closed_at'])
        self.assertEqual(closed['closed_by'], 'lan')
        self.assertEqual(self._list(state='open')['total'], 0)
        self.assertEqual(self._list(state='closed')['items'][0]['id'], sid)
        self.rows.clear()
        other_pc = self.second.get(self.status, dict(target='sandbox', session=sid,
                                                     version=latest['version'], catalog=latest['catalog'])).json()
        self.assertTrue(other_pc['session']['closed_at'])
        self.assertNotIn('products', other_pc)
        self.assertEqual(other_pc['checked'], ['A100002'])
        codes = ['A100001', 'A100002', 'A100004', 'A100005']
        self.assertEqual(other_pc['revealed'], {str(i): c for i, c in enumerate(codes)})
        summary = self._snapshot(sid)
        self.assertEqual([p['code'] for p in summary['products']], codes)
        self.assertEqual(summary['checked'], ['A100002'])
        self.assertEqual(summary['session']['missing'], 3)
        for url, fields in (
            (self.scan, {'epoch': latest['epoch'], 'code': 'A100001'}),
            (self.reset, {'version': summary['version'], 'codes': '["A100002"]'}),
            (self.sessions, {'action': 'close', 'version': summary['version']}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self._post(self.first, url, session=sid, **fields).status_code, 409)
        self.write.assert_not_called()
        self.assertEqual(self._snapshot(sid)['session'], summary['session'])

    def test_code_history_and_recount_are_isolated_per_session(self):
        first = self._create(name='Nhẫn vàng 980', gold='980')['id']
        snapshot = self._snapshot(first)
        self._post(self.first, self.scan, session=first, code='A100003', epoch=snapshot['epoch'])
        complete = self._post(self.first, self.sessions, action='close', session=first,
                              version=self._snapshot(first)['version']).json()['session']
        self.assertEqual((complete['done'], complete['total']), (1, 1))
        self.assertEqual(complete['missing'], 0)
        second = self._create(name='Quầy sáng', section='QUẦY 1')['id']
        before = self._snapshot(second)
        self.assertEqual(before['checked'], [])
        scan = dict(code='A100003', session=second, epoch=before['epoch'])
        self.assertFalse(self._post(self.second, self.scan, **scan).json()['duplicate'])
        undo = dict(session=second, codes='["A100003"]', version=self._snapshot(second)['version'])
        self.assertEqual(self._post(self.second, self.reset, **undo).status_code, 403)
        self.assertEqual(self._post(self.first, self.reset, **undo).json()['cleared'], 1)
        self.assertEqual(self.write.call_args.args, (['A100003'], None))
        self.assertEqual(self._post(self.second, self.scan, **scan).status_code, 409)
        after = self._snapshot(second)
        self.assertEqual(after['checked'], [])
        self.assertNotIn('A100003', json.dumps(after))
        self.assertEqual(self._snapshot(first)['checked'], ['A100003'])
        events = self._list(code='A100003')['items']
        self.assertCountEqual([(e['session']['id'], e['action'], e['by']) for e in events],
                              [(first, 'scan', 'lan'), (second, 'scan', 'mai'), (second, 'reset', 'lan')])
        self.assertEqual(self._list(code='A100004')['total'], 0)
        self.assertEqual(self._list(code='A100')['items'], [])
        self.target.return_value = 'kk'
        self.assertEqual(self.second.get(self.sessions, {'target': 'kk', 'code': 'A100003'}).json()['items'], [])

    def test_reset_requires_fresh_version_and_only_clears_explicit_selection(self):
        sid = self._create()['id']
        epoch = self._snapshot(sid)['epoch']
        self._post(self.first, self.scan, session=sid, code='A100002', epoch=epoch)
        first = self._snapshot(sid)
        self._post(self.second, self.scan, session=sid, code='A100003', epoch=epoch)
        self.write.reset_mock()
        self.assertEqual(self._post(self.first, self.reset, session=sid, codes='["A100002"]',
                                    version=first['version']).status_code, 409)
        current = self._snapshot(sid)
        self.assertEqual(self._post(self.first, self.reset, session=sid, codes='["A100002","A100001"]',
                                    version=current['version']).status_code, 409)
        self.write.assert_not_called()
        self.assertEqual(self._post(self.first, self.reset, session=sid, codes='["A100002"]',
                                    version=current['version']).json()['cleared'], 1)
        self.assertEqual(self.write.call_args.args, (['A100002'], None))
        result = self._snapshot(sid, self.second)
        self.assertEqual((result['checked'], result['session']['done']), (['A100003'], 1))
        delta = self.second.get(self.status, dict(target='sandbox', session=sid, version=current['version'],
                                                  catalog=current['catalog'])).json()
        self.assertEqual(delta['revealed'], {'2': 'A100003'})
        self.assertNotIn('A100002', json.dumps(delta))

    def test_reused_code_cannot_be_recorded_against_a_replacement_product(self):
        sid = self._create()['id']
        initial = self._snapshot(sid)
        self.rows[1]['ProductID'] = 'REPLACEMENT'
        response = self._post(self.first, self.scan, session=sid, code='A100002', epoch=initial['epoch'])
        self.assertEqual(response.status_code, 409)
        after = self._snapshot(sid)
        self.assertEqual(after['checked'], [])
        self.assertEqual(after['session']['done'], 0)
        self.assertEqual(self._list(code='A100002')['items'], [])

    def test_quick_scan_history_is_searchable_without_a_named_session(self):
        initial = self.first.get(self.status, {'target': 'sandbox'}).json()
        self._post(self.second, self.scan, code='A100005', epoch=initial['epoch'])
        current = self.first.get(self.status, {'target': 'sandbox'}).json()
        self._post(self.first, self.reset, version=current['version'], codes='["A100005"]')
        events = self._list(code='A100005')['items']
        self.assertCountEqual([(e['session'], e['action'], e['by']) for e in events],
                              [(None, 'scan', 'mai'), (None, 'reset', 'lan')])
        self.assertNotContains(self.second.get(self.status, {'target': 'sandbox'}), 'A100005')

    def test_cannot_escape_session_or_target_or_skip_permissions(self):
        self.assertEqual(self.first.post(self.sessions, {'target': 'sandbox', 'action': 'create',
                                                         'name': 'Không CSRF'}).status_code, 403)
        for fields in ({'name': '   '}, {'name': 'Quầy', 'section': 'Không tồn tại'}):
            with self.subTest(fields=fields):
                self.assertIn(self._post(self.first, self.sessions, action='create', **fields).status_code,
                              (400, 409))
        self.assertEqual(self._list()['total'], 0)
        sid = self._create()['id']
        initial = self._snapshot(sid)
        UserModuleAccess.objects.filter(user__username='mai').update(can_edit=False)
        self.assertEqual(self._post(self.second, self.sessions, action='create', name='Khác').status_code, 403)
        self.assertEqual(self._post(self.second, self.sessions, session=sid, action='close',
                                    version=initial['version']).status_code, 403)
        self.assertEqual(self._list()['total'], 1)
        UserModuleAccess.objects.filter(user__username='mai').update(can_view=False)
        self.assertEqual(self.second.get(self.sessions, {'target': 'sandbox'}).status_code, 403)
        self.assertEqual(self.second.get(self.sessions, {'target': 'sandbox', 'code': 'A100001'}).status_code, 403)
        quick_epoch = self.first.get(self.status, {'target': 'sandbox'}).json()['epoch']
        for bad in ('-1', 'not-a-session', '999999999'):
            with self.subTest(session=bad):
                self.assertIn(self._post(self.first, self.scan, session=bad, code='A100002',
                                         epoch=quick_epoch).status_code, (400, 404, 409))
        self.target.return_value = 'kk'
        self.assertEqual(self.first.get(self.sessions, {'target': 'sandbox'}).status_code, 409)
        self.assertEqual(self.first.get(self.sessions, {'target': 'kk'}).json()['items'], [])
        self.assertIn(self.first.get(self.status, {'target': 'kk', 'session': sid}).status_code, (400, 404, 409))
        self.write.assert_not_called()
