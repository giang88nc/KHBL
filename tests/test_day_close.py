import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase, SimpleTestCase
from django.urls import reverse
from apps.pos import day_close as D
from apps.pos.models import DayCloseInventory


class DayCloseTests(TestCase):
    def setUp(self):
        self.day = dt.date(2026, 10, 16)
        self.url = reverse("pos:check_bill_chot_ngay")
        self.book = {key: Decimal(0) for key, *_ in D.FIELDS}
        self.book.update(cash=Decimal(100000), bank=Decimal(500), exchange_18k=Decimal("2.125"), purchase_18k=Decimal(3))
        self.book.update(D.retail_statistics([dict(source_type='RETAIL', cash=100000, card=300)], []))
        sync_patch = patch.object(D, 'sync_gold_inventory', return_value={})
        sync_patch.start(); self.addCleanup(sync_patch.stop)
        self.client_patch = patch.object(D.S, "client", return_value=SimpleNamespace(target="kk"))
        self.book_patch = patch.object(D, "book_values", return_value=self.book)
        self.client_patch.start(); self.book_patch.start()
        self.addCleanup(self.client_patch.stop); self.addCleanup(self.book_patch.stop)
        self.bank_patch = patch.object(D, "bank_actual", return_value=Decimal(480))
        self.bank_patch.start(); self.addCleanup(self.bank_patch.stop)
        ck_patch = patch.object(D, 'bank_day_totals', return_value=dict(retail_stat_ck_count=Decimal(10), retail_stat_ck_in=Decimal(400), retail_stat_ck_out=Decimal(100)))
        ck_patch.start(); self.addCleanup(ck_patch.stop)
        transfers_patch = patch.object(D, 'transfer_rows', return_value=[])
        transfers_patch.start(); self.addCleanup(transfers_patch.stop)
        pawn_patch = patch.object(D, 'pawn_book_values', return_value=dict(pawn_out=Decimal(100), pawn_in=Decimal(80), pawn_net=Decimal(-20), pawn_cash=Decimal(-10)))
        pawn_patch.start(); self.addCleanup(pawn_patch.stop)

    def test_save_reopen_and_isolate_by_day(self):
        r = self.client.post(self.url, {"d": str(self.day), "revision": 0, "bank": "999999", "retail_counted": "95000", "retail_opening": "1000", "exchange_18k": "2.100", "purchase_18k": ""})
        self.assertContains(r, "Đã lưu kiểm kê")
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual["retail_counted"], "95000")
        self.assertEqual(record.actual["bank"], "480")
        self.assertNotIn('exchange_18k', record.actual)
        gold = self.client.post(self.url, {'d': str(self.day), 'tab': 'gold', 'revision': 1,
                                          'exchange_18k': '2.100', 'purchase_18k': ''})
        self.assertContains(gold, 'Đã lưu kiểm kê')
        record.refresh_from_db()
        self.assertEqual(record.actual['exchange_18k'], '2.100')
        self.assertIsNone(record.actual['purchase_18k'])
        self.assertEqual(record.book_snapshot["cash"], "100000")
        self.assertEqual(record.revision, 2)
        self.assertEqual(self.client.get(self.url, {"d": str(self.day)}).context['card_total'], 95000)
        other = self.client.get(self.url, {"d": "2026-10-15"})
        self.assertNotContains(other, 'value="95000"')
        self.assertEqual(DayCloseInventory.objects.count(), 1)

    def test_retail_carry_forward_and_period_reconciliation(self):
        previous_day = self.day - dt.timedelta(days=1)
        # Kỳ trước chỉ lấy TT bán lẻ; không lấy số chốt Cầm đồ.
        D.save_inventory(previous_day, 'kk', {'retail_opening': '1000', 'retail_counted': '2000',
                                            'retail_closing': '2000', 'pawn_closing': '999999'}, {}, 0, 'test')
        response = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(response.context['retail_opening'], '2000')
        self.assertEqual(response.context['retail_period_ss'], 102000)
        response = self.client.post(self.url, {'d': str(self.day), 'revision': 0,
                                              'retail_counted': '101500', 'retail_opening': '2000',
                                              'retail_closing': '999999'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        record = DayCloseInventory.objects.get(business_date=self.day, target='kk')
        self.assertEqual(record.actual['retail_opening'], '2000')
        self.assertEqual(record.actual['retail_closing'], '101500')
        self.assertEqual(record.book_snapshot['retail_period_ss'], '102000')
        reopened = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(reopened.context['retail_close_rows'][0]['actual'], '101500')
        tomorrow = self.client.get(self.url, {'d': str(self.day + dt.timedelta(days=1))})
        self.assertEqual(tomorrow.context['retail_opening'], '101500')
        self.client.post(self.url, {'d': str(self.day), 'revision': 1, 'retail_counted': '101600', 'retail_opening': '2000'})
        record.refresh_from_db()
        self.assertEqual(record.actual['retail_closing'], '101600')
        self.assertEqual(record.actual['retail_opening'], '2000')

    def test_retail_legacy_cash_does_not_become_closing_automatically(self):
        D.save_inventory(self.day - dt.timedelta(days=1), 'kk', {'cash': '900000'}, {}, 0, 'test')
        response = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(response.context['retail_opening'], '0')
        self.client.post(self.url, {'d': str(self.day), 'revision': 0, 'retail_opening': '0'})
        self.assertEqual(DayCloseInventory.objects.count(), 2)

    def test_tabs_keep_gold_separate_and_gold_can_save_without_cash(self):
        response = self.client.get(self.url, {'d': str(self.day)})
        html = response.content.decode()
        retail = html.split('<div id="dc-retail"')[1].split('<div id="dc-pawn"')[0]
        gold = html.split('<div id="dc-gold"')[1].split('<div id="dc-bank-panel"')[0]
        self.assertNotIn('dc-gold-table', retail)
        self.assertIn('dc-gold-table', gold)
        self.assertIn('TỔNG ĐỔI + THÂU', gold)
        self.assertContains(response, 'CHUYỂN KHOẢN')
        from html.parser import HTMLParser
        ids = []
        class IDs(HTMLParser):
            def handle_starttag(self, tag, attrs):
                ids.extend(value for key, value in attrs if key == 'id')
        IDs().feed(html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('aria-controls="dc-bank-panel"', html)
        response = self.client.post(self.url, {'d': str(self.day), 'tab': 'gold', 'revision': 0,
                                              'exchange_18k': '1.234', 'purchase_24k': '5.678'})
        self.assertEqual(response.context['active_tab'], 'gold')
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        self.assertNotIn('retail_counted', record.actual)
        self.assertNotIn('cash', record.book_snapshot)

    def test_transfer_save_carries_closing_and_protects_other_tabs(self):
        from copy import deepcopy
        rows = [dict(prefix='transfer_1', account='001', name='ACB', opening='1000',
                     incoming=Decimal(200), outgoing=Decimal(50), net=Decimal(150), closing=Decimal(1150), locked=False)]
        D.save_inventory(self.day, 'kk', {'exchange_18k': '1.234', 'retail_counted': '999'}, {}, 0, 'test')
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            response = self.client.post(self.url, {'d': str(self.day), 'tab': 'bank', 'revision': 1,
                                                  'transfer_1_opening': '2000', 'transfer_1_closing': '999999'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        self.assertEqual(response.context['transfer_totals']['closing'], 2150)
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['transfer_1_closing'], '2150')
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        self.assertEqual(record.actual['retail_counted'], '999')
        self.assertEqual(D.cash_opening(self.day + dt.timedelta(days=1), 'kk', {}, 'transfer_1'),
                         ('2150', self.day, True))
        rows[0].update(opening='2000', locked=True)
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            html = self.client.get(self.url, {'d': str(self.day), 'tab': 'bank'}).content.decode()
            bank_html = html.split('<div id="dc-bank-panel"')[1]
            self.assertNotIn('readonly', bank_html)
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            self.client.post(self.url, {'d': str(self.day), 'tab': 'bank', 'revision': 2,
                                       'transfer_1_opening': '3000'})
        record.refresh_from_db()
        self.assertEqual(record.actual['transfer_1_opening'], '3000')
        self.assertEqual(record.actual['transfer_1_closing'], '3150')
        self.assertEqual(D.cash_opening(self.day + dt.timedelta(days=1), 'kk', {}, 'transfer_1'),
                         ('3150', self.day, True))

    def test_retail_statistics_render_and_save_snapshot(self):
        self.book.update(D.retail_statistics([dict(source_type='RETAIL', cash=100, card=50)],
                                             [dict(TotalAmount=20, CardPay=-10)]))
        response = self.client.get(self.url, {'d': str(self.day)})
        self.assertContains(response, 'SỔ SÁCH TRONG NGÀY')
        self.assertContains(response, 'GIAO DỊCH · Dòng tiền sổ sách')
        self.assertContains(response, 'KỲ TRƯỚC TT')
        self.assertContains(response, 'KỲ NÀY TT')
        self.assertContains(response, 'Tiền vào')
        self.assertEqual(response.context['retail_statistics']['cash_ss'], -170)
        self.assertEqual(response.context['retail_statistics']['totals']['count'], 2)
        self.assertEqual(response.context['retail_statistics']['totals']['net'], 130)
        self.client.post(self.url, {'d': str(self.day), 'revision': 0,
                                   'retail_counted': '95000', 'retail_opening': '0'})
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.book_snapshot['retail_stat_purchase_bank_out'], '10')

    def test_retail_balance_rows_use_cash_total_and_all_bank_net(self):
        self.book.update(D.retail_statistics([dict(source_type='RETAIL', cash=2000, card=1000)], []))
        transfers = [dict(prefix='transfer_1', account='001', name='ACB', opening='5000', incoming=400,
                          outgoing=100, net=300, closing=5300, locked=False)]
        with patch.object(D, 'transfer_rows', return_value=transfers):
            response = self.client.post(self.url, {'d': str(self.day), 'revision': 0,
                                                  'retail_opening': '10000', 'retail_counted': '12600'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        self.assertEqual(response.context['retail_daily_cash'], 2700)
        self.assertEqual(response.context['retail_period_ss'], 12700)
        self.assertEqual(response.context['retail_bank_opening'], 5000)
        self.assertEqual(response.context['retail_bank_daily'], 300)
        self.assertEqual(response.context['retail_bank_period'], 5300)
        self.assertNotContains(response, 'TIỀN MẶT SS')
        self.assertNotContains(response, 'Tiền CK SS')
        self.assertEqual(DayCloseInventory.objects.get().book_snapshot['retail_period_ss'], '12700')

    def test_retail_opening_editable_after_carry_and_can_save_before_counting(self):
        D.save_inventory(self.day - dt.timedelta(days=1), 'kk',
                         {'retail_opening': '0', 'retail_closing': '5000'}, {}, 0, 'test')
        response = self.client.post(self.url, {'d': str(self.day), 'revision': 0, 'retail_opening': '8000'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        record = DayCloseInventory.objects.get(business_date=self.day, target='kk')
        self.assertEqual(record.actual['retail_opening'], '8000')
        self.assertIsNone(record.actual['retail_closing'])
        reopened = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(reopened.context['retail_opening'], '8000')
        html = reopened.content.decode()
        from html.parser import HTMLParser
        attrs_by_id = {}
        class Inputs(HTMLParser):
            def handle_starttag(self, tag, attrs):
                data = dict(attrs)
                if tag == 'input' and 'id' in data:
                    attrs_by_id[data['id']] = data
        Inputs().feed(html)
        self.assertNotIn('dc-retail_opening', attrs_by_id)
        self.assertNotIn('dc-retail_counted', attrs_by_id)
        response = self.client.post(self.url, {'d': str(self.day), 'revision': 1,
                                              'retail_opening': '9000', 'retail_counted': '108500'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        record.refresh_from_db()
        self.assertEqual(record.actual['retail_closing'], '108500')
        self.assertEqual(record.book_snapshot['retail_period_ss'], '109000')
        self.assertEqual(D.cash_opening(self.day + dt.timedelta(days=1), 'kk', {}, 'retail')[0], '108500')

    def test_retail_prior_actual_replaces_stale_opening_and_tracks_prior_edits(self):
        previous_day = self.day - dt.timedelta(days=1)
        previous = D.save_inventory(previous_day, 'kk', {'retail_counted': '8743062000',
                                                        'retail_closing': '8743062000'}, {}, 0, 'test')
        D.save_inventory(self.day, 'kk', {'retail_opening': '0', 'retail_counted': '1033420000',
                                        'retail_closing': '1033420000'}, {}, 0, 'test')
        response = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(response.context['retail_opening'], '8743062000')
        self.assertEqual(response.context['retail_period_ss'], 8743162000)
        self.assertEqual(response.context['retail_close_rows'][0]['actual'], '1033420000')
        self.client.post(self.url, {'d': str(self.day), 'revision': 1, 'retail_opening': '8743062000',
                                   'retail_counted': '8743161000'})
        current = DayCloseInventory.objects.get(business_date=self.day, target='kk')
        self.assertEqual(current.actual['retail_opening_source'], '8743062000')
        D.save_inventory(previous_day, 'kk', {'retail_counted': '8744062000', 'retail_closing': '8744062000'},
                         {}, previous.revision, 'test')
        response = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(response.context['retail_opening'], '8744062000')
        self.assertEqual(response.context['retail_close_rows'][0]['actual'], '8743161000')

    def test_actual_cards_save_server_bank_and_carry_cash_components(self):
        response = self.client.post(self.url, {'d': str(self.day), 'revision': 0, 'tab': 'retail',
                                              'section': 'actual_cards', 'retail_till': '1000',
                                              'retail_sales': '2000', 'retail_change': '300',
                                              'retail_actual_bank': '999999', 'retail_actual_total': '999999'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['retail_counted'], '3300')
        self.assertEqual(record.actual['retail_closing'], '3300')
        self.assertEqual(record.actual['retail_actual_bank'], '0')
        self.assertEqual(record.actual['retail_actual_total'], '3300')
        self.assertEqual(record.actual['retail_till'], '1000')
        reopened = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(reopened.context['card_total'], 3300)
        tomorrow = self.client.get(self.url, {'d': str(self.day + dt.timedelta(days=1))})
        self.assertEqual([c['value'] for c in tomorrow.context['previous_actual_cards']],
                         ['1000', '2000', '300', Decimal(0), Decimal(3300)])
        self.assertEqual(tomorrow.context['retail_opening'], '3300')

    def test_actual_card_bank_uses_transfer_closing_not_daily_net(self):
        rows = [dict(prefix='transfer_1', account='001', name='ACB', opening=Decimal('2338505418'),
                     incoming=Decimal('2559147000'), outgoing=Decimal('1437881000'),
                     net=Decimal('1121266000'), closing=Decimal('3459771418'), locked=True)]
        with patch.object(D, 'transfer_rows', return_value=rows):
            response = self.client.get(self.url, {'d': str(self.day)})
            self.assertEqual(response.context['card_bank'], 3459771418)
            self.assertEqual(response.context['card_bank'], response.context['transfer_totals']['closing'])
            self.client.post(self.url, {'d': str(self.day), 'revision': 0, 'section': 'actual_cards',
                                       'retail_till': '1000', 'retail_sales': '2000', 'retail_change': '300',
                                       'retail_actual_bank': '999999'})
            record = DayCloseInventory.objects.get()
            self.assertEqual(record.actual['retail_actual_bank'], '3459771418')
            self.assertEqual(record.actual['retail_actual_total'], '3459774718')
            tomorrow = self.client.get(self.url, {'d': str(self.day + dt.timedelta(days=1))})
            self.assertEqual(tomorrow.context['previous_actual_cards'][3]['value'], 3459771418)
            self.assertEqual(tomorrow.context['previous_actual_cards'][4]['value'], 3459774718)

    def test_actual_cards_require_three_amounts_and_preserve_other_tabs(self):
        D.save_inventory(self.day, 'kk', {'exchange_18k': '1.234'}, {}, 0, 'test')
        response = self.client.post(self.url, {'d': str(self.day), 'revision': 1, 'section': 'actual_cards',
                                              'retail_till': '1000', 'retail_sales': '', 'retail_change': '0'})
        self.assertContains(response, 'Nhập đủ Tiền tủ')
        self.assertEqual(DayCloseInventory.objects.get().revision, 1)
        self.client.post(self.url, {'d': str(self.day), 'revision': 1, 'section': 'actual_cards',
                                   'retail_till': '1000', 'retail_sales': '0', 'retail_change': '0'})
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        self.assertEqual(record.actual['retail_actual_total'], '1000')

    def test_legacy_prior_cards_do_not_invent_cash_breakdown(self):
        previous_day = self.day - dt.timedelta(days=1)
        D.save_inventory(previous_day, 'kk', {'retail_counted': '8743062000', 'retail_closing': '8743062000'}, {}, 0, 'test')
        response = self.client.get(self.url, {'d': str(self.day)})
        cards = response.context['previous_actual_cards']
        self.assertEqual([c['value'] for c in cards[:3]], [None, None, None])
        self.assertEqual(cards[4]['value'], 8743062000)

    def test_tabs_remove_cash_sections_and_render_pawn_payment_table(self):
        values = dict(pawn_out=Decimal(100), pawn_in=Decimal(70), pawn_net=Decimal(-30), pawn_cash=Decimal(-10))
        values.update(D.pawn_payment_statistics([dict(huy=False, ra_tien=True, tien_mat=60, ck=40),
                                                dict(huy=False, ra_tien=False, tien_mat=50, ck=20)]))
        with patch.object(D, 'pawn_book_values', return_value=values):
            response = self.client.get(self.url, {'d': str(self.day)})
        self.assertNotContains(response, 'TIỀN MẶT SS')
        self.assertNotContains(response, 'dc-pawn_opening')
        self.assertNotContains(response, 'dc-retail_opening')
        html = response.content.decode()
        pawn_html = html.split('<div id="dc-pawn"')[1].split('<div id="dc-gold"')[0]
        self.assertIn('GIAO DỊCH · Dòng tiền sổ sách', pawn_html)
        self.assertIn('Tiền mặt', pawn_html)
        self.assertIn('Tiền CK', pawn_html)
        self.assertNotIn('<form', pawn_html)
        stats = response.context['pawn_statistics']
        self.assertEqual((stats['incoming'], stats['outgoing'], stats['net'], stats['count']), (70, 100, -30, 2))

    def test_common_form_and_tab_order(self):
        response = self.client.get(self.url, {'d': str(self.day)})
        html = response.content.decode()
        self.assertEqual(html.count('<form '), 1)
        self.assertEqual(html.count('type="submit"'), 1)
        self.assertIn('LƯU KIỂM KÊ', html)
        self.assertLess(html.index('data-dc-tab="retail"'), html.index('data-dc-tab="gold"'))
        self.assertLess(html.index('data-dc-tab="gold"'), html.index('data-dc-tab="pawn"'))
        self.assertLess(html.index('data-dc-tab="pawn"'), html.index('data-dc-tab="bank"'))
        self.assertIn('name="section" value="all"', html)
        payment_rows = response.context['retail_statistics']['payment_rows']
        self.assertEqual([row['label'] for row in payment_rows], ['Tiền mặt', 'Tiền CK'])
        self.assertEqual(payment_rows[0]['incoming'], 100000)
        self.assertEqual(payment_rows[1]['incoming'], 400)
        self.assertEqual(response.context['retail_statistics']['payment_totals']['net'], 100300)

    def test_common_save_is_atomic_and_uses_new_bank_opening_for_cards(self):
        from copy import deepcopy
        rows = [dict(prefix='transfer_1', account='001', name='ACB', opening='1000',
                     incoming=Decimal(200), outgoing=Decimal(50), net=Decimal(150), closing=Decimal(1150), locked=False)]
        payload = dict(d=str(self.day), revision=0, tab='bank', section='all', transfer_1_opening='2000',
                       retail_till='1000', retail_sales='2000', retail_change='300', exchange_18k='1.234', purchase_24k='2.345')
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            response = self.client.post(self.url, payload)
        self.assertContains(response, 'Đã lưu kiểm kê')
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.revision, 1)
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        self.assertEqual(record.actual['purchase_24k'], '2.345')
        self.assertEqual(record.actual['transfer_1_closing'], '2150')
        self.assertEqual(record.actual['retail_actual_bank'], '2150')
        self.assertEqual(record.actual['retail_counted'], '3300')
        self.assertEqual(record.actual['retail_actual_total'], '5450')
        self.assertEqual(response.context['active_tab'], 'bank')
        payload.update(revision=1, exchange_18k='9.999', retail_change='NaN')
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            self.client.post(self.url, payload)
        record.refresh_from_db()
        self.assertEqual(record.revision, 1)
        self.assertEqual(record.actual['exchange_18k'], '1.234')
        payload.update(retail_change='300', revision=0)
        with patch.object(D, 'transfer_rows', side_effect=lambda *a: deepcopy(rows)):
            response = self.client.post(self.url, payload)
        self.assertContains(response, 'cửa sổ khác')
        record.refresh_from_db()
        self.assertEqual(record.revision, 1)

    def test_pawn_save_preserves_retail_and_accepts_negative_net(self):
        D.save_inventory(self.day, 'kk', {'cash': '95000'}, self.book, 0, 'test')
        r = self.client.post(self.url, {'d': str(self.day), 'tab': 'pawn', 'revision': 1,
                                      'pawn_counted': '970', 'pawn_opening': '1000'})
        self.assertContains(r, 'Đã lưu kiểm kê')
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['cash'], '95000')
        self.assertEqual(record.actual['pawn_counted'], '970')
        self.assertEqual(record.actual['pawn_closing'], '970')
        self.assertEqual(record.book_snapshot['pawn_period_ss'], '980')
        self.assertEqual(record.book_snapshot['pawn_net'], '-20')
        self.assertEqual(record.book_snapshot['cash'], '100000')
        self.assertEqual(r.context['active_tab'], 'pawn')
        self.client.post(self.url, {'d': str(self.day), 'revision': 2, 'retail_counted': '96000', 'retail_opening': '0'})
        record.refresh_from_db()
        self.assertEqual(record.actual['pawn_counted'], '970')
        self.assertEqual(record.actual['retail_counted'], '96000')

    def test_pawn_carries_latest_closing_and_rejects_tampered_opening(self):
        D.save_inventory(self.day - dt.timedelta(days=3), 'kk', {'pawn_opening': '100', 'pawn_cash': '400', 'pawn_closing': '500'}, {}, 0, 'test')
        # Một ngày chỉ lưu bán lẻ không được làm mất kỳ chốt cầm đồ gần nhất.
        D.save_inventory(self.day - dt.timedelta(days=1), 'kk', {'cash': '999'}, {}, 0, 'test')
        D.save_inventory(self.day - dt.timedelta(days=1), 'other', {'pawn_closing': '9999'}, {}, 0, 'test')
        r = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(r.context['pawn_opening'], '500')
        self.assertTrue(r.context['pawn_opening_locked'])
        self.client.post(self.url, {'d': str(self.day), 'tab': 'pawn', 'revision': 0,
                                   'pawn_counted': '450', 'pawn_opening': '999999', 'pawn_closing': '999999'})
        current = DayCloseInventory.objects.get(business_date=self.day, target='kk')
        self.assertEqual(current.actual['pawn_opening'], '500')
        self.assertEqual(current.actual['pawn_closing'], '450')
        # Lưu lại cùng ngày giữ đầu kỳ; không cộng dồn lại số đã chốt.
        self.client.post(self.url, {'d': str(self.day), 'tab': 'pawn', 'revision': 1,
                                   'pawn_counted': '440'})
        current.refresh_from_db()
        self.assertEqual(current.actual['pawn_closing'], '440')

    def test_pawn_reconciliation_uses_opening_plus_transaction_net(self):
        response = self.client.post(self.url, {'d': str(self.day), 'tab': 'pawn', 'revision': 0,
                                              'pawn_opening': '1000', 'pawn_counted': '975'})
        self.assertContains(response, 'Đã lưu kiểm kê')
        self.assertEqual(response.context['pawn_period_ss'], 980)
        self.assertEqual(response.context['pawn_rows'][0]['actual'], '975')
        record = DayCloseInventory.objects.get()
        self.assertEqual(record.actual['pawn_closing'], '975')
        reopened = self.client.get(self.url, {'d': str(self.day)})
        self.assertEqual(reopened.context['pawn_rows'][0]['book'], 980)
        self.assertEqual(reopened.context['pawn_rows'][0]['actual'], '975')

    def test_pawn_requires_actual_before_closing(self):
        self.client.post(self.url, {'d': str(self.day), 'tab': 'pawn', 'revision': 0, 'pawn_opening': '0'})
        self.assertFalse(DayCloseInventory.objects.exists())

    def test_conflicting_revision_does_not_overwrite(self):
        D.save_inventory(self.day, "kk", {"cash": "100"}, self.book, 0, "test")
        r = self.client.post(self.url, {"d": str(self.day), "revision": 0, "retail_counted": "999", "retail_opening": "0"})
        self.assertContains(r, "cửa sổ khác")
        self.assertEqual(DayCloseInventory.objects.get().actual["cash"], "100")

    def test_invalid_actual_never_saves(self):
        for value in ("-1", "NaN", "Infinity", "1.5", "1e99"):
            self.client.post(self.url, {"d": str(self.day), "revision": 0, "retail_counted": value, "retail_opening": "0"})
        self.assertFalse(DayCloseInventory.objects.exists())

    def test_bad_date_and_failed_source(self):
        self.assertEqual(self.client.get(self.url, {"d": "wrong"}).status_code, 400)
        with patch.object(D, "book_values", side_effect=RuntimeError("Nguồn tạm ngắt")):
            r = self.client.post(self.url, {"d": str(self.day), "revision": 0, "cash": "100"})
        self.assertContains(r, "Nguồn tạm ngắt")
        self.assertFalse(DayCloseInventory.objects.exists())

    def test_get_has_two_tabs_and_three_inputs(self):
        r = self.client.get(self.url, {"d": str(self.day)})
        for text in ("BÁN LẺ", "CẦM ĐỒ", "Tiền tủ", "Dẻ 18K", "Dẻ 24K", "BK", "Tiền CK", "LƯU KIỂM KÊ"):
            self.assertContains(r, text)
        self.assertFalse(DayCloseInventory.objects.exists())


class DayCloseSourceTests(SimpleTestCase):
    def setUp(self):
        # Nguồn sổ KK thuần — Hoàn cọc theo ngày hủy (đọc sổ hủy MySQL) có bộ test riêng DayCloseHuyCocTests.
        hoan = patch('apps.pos.day_close.hoan_coc_trong_ngay', return_value=[])
        hoan.start()
        self.addCleanup(hoan.stop)

    def test_scrap_book_queries_sum_gold_stones_and_loss_for_both_sources(self):
        day = dt.date(2026, 10, 18)
        calls = []
        def query(sql, args):
            calls.append(sql)
            self.assertEqual(args, ('2026-10-18', '2026-10-19'))
            if 'SELECT TotalAmount' in sql:
                return []
            prefix = 's.' if 'TRN_RT_BUYSELL_BUYGOLD' in sql else ''
            self.assertIn(f'SUM(ISNULL({prefix}GoldWeight,0)+ISNULL({prefix}DiamondWeight,0)+ISNULL({prefix}Dirty,0)) ly', sql)
            self.assertIn("IsDel='0'", sql)
            self.assertIn("Status='C'", sql)
            # SUM already evaluated by KK: gold + stones + loss, including SJC and BK.
            return [dict(ma='D18K', ly=Decimal('100') + Decimal('12') + Decimal('3')),
                    dict(ma='D24K', ly=Decimal('200') + Decimal('10')),
                    dict(ma='D9999', ly=Decimal('300') + Decimal('5')),
                    dict(ma='DSJC', ly=Decimal('400')),
                    dict(ma='DBk', ly=Decimal('50') + Decimal('2') + Decimal('1'))]
        with patch('apps.pos.check_bill.hd_trong_ngay', return_value=[]):
            book = D.book_values(SimpleNamespace(query=query), day)
        self.assertEqual(len(calls), 3)
        for source in ('exchange', 'purchase'):
            self.assertEqual(book[f'{source}_18k'], Decimal('1.15'))
            self.assertEqual(book[f'{source}_24k'], Decimal('9.15'))
            self.assertEqual(book[f'{source}_bk'], Decimal('53'))

    def test_cash_includes_only_positive_cash_and_customer_return_and_card_stays_separate(self):
        client = SimpleNamespace(query=lambda *a: [{"ma": "D18K", "ly": Decimal(100)}])
        rows = [{"cash": Decimal(100), "card": Decimal(20), "thu_khach": Decimal(40)},
                {"cash": Decimal(100), "card": Decimal(30), "thu_khach": Decimal(110)},
                {"cash": Decimal(-50), "card": Decimal(-20), "thu_khach": Decimal(0)}]
        with patch("apps.pos.check_bill.hd_trong_ngay", return_value=rows):
            values = D.book_values(client, dt.date(2026, 10, 16))
        self.assertEqual(values["cash"], 210)
        self.assertEqual(values["bank"], 50)
        self.assertEqual(values["exchange_610"], 1)

    def test_pawn_totals_exclude_cancelled_transactions(self):
        rows = [dict(huy=False, nghiep_vu=op, tong=value) for op, value in
                [('Cầm mới', 100), ('Cầm thêm', 50), ('Gia hạn', 10), ('Trả bớt', 20), ('Chuộc đồ', 30)]]
        for row in rows:
            row.update(ra_tien=row['nghiep_vu'] in ('Cầm mới', 'Cầm thêm'), tien_mat=Decimal(row['tong']) / 2)
        rows.append(dict(huy=True, nghiep_vu='Cầm mới', tong=999))
        with patch('apps.pos.check_gold.ds_cam_do', return_value=(rows, {})):
            values = D.pawn_book_values(dt.date(2026, 10, 16))
            self.assertEqual({k: values[k] for k in ('pawn_out', 'pawn_in', 'pawn_net', 'pawn_cash')},
                             dict(pawn_out=150, pawn_in=60, pawn_net=-90, pawn_cash=-45))

    def test_transfer_accounts_and_direction_totals(self):
        banks = [dict(id=1, bank_number='001', bank_name='ACB', bank_bin='ACB'),
                 dict(id=2, bank_number='002', bank_name='ACB', bank_bin='ACB')]
        notes = [dict(bank_number='001', bank_name='ACB', direction='in', amount=200),
                 dict(bank_number='001', bank_name='ACB', direction='out', amount=50),
                 dict(bank_number='001', bank_name='VCB', direction='in', amount=999),
                 dict(bank_number='003', bank_name='ACB', direction='in', amount=999)]
        with patch('apps.pos.vietqr.active_banks', return_value=banks), \
             patch('apps.pos.transfers.query', return_value=notes) as query, \
             patch.object(D, 'cash_opening', return_value=('1000', None, False)):
            rows = D.transfer_rows(dt.date(2026, 10, 16), 'kk', {})
        self.assertEqual([r['account'] for r in rows], ['001', '002'])
        self.assertEqual((rows[0]['incoming'], rows[0]['outgoing'], rows[0]['net'], rows[0]['closing']), (200, 50, 150, 1150))
        self.assertEqual(rows[1]['closing'], 1000)
        self.assertEqual(query.call_args.args[1][:2], ['2026-10-16', '2026-10-17'])

    def test_retail_statistics_channels_purchase_signs_and_deposit_not_double_counted(self):
        bills = [dict(source_type='RETAIL', cash=60, card=30, pay=90, TienCoc=1000),
                 dict(source_type='RETAIL', cash=-10, card=-5, pay=-15),
                 dict(source_type='DEPOSIT', cash=20, card=10, pay=30)]
        purchases = [dict(TotalAmount=50, CardPay=-30), dict(TotalAmount=15, CardPay=5)]
        stats = D.retail_statistics(bills, purchases)
        context = D.statistics_context(stats)
        sale, purchase, deposit = context['rows']
        self.assertEqual((sale['count'], sale['cash'], sale['bank'], sale['net']), (2, 50, 25, 75))
        self.assertEqual((purchase['count'], purchase['cash'], purchase['bank'], purchase['net']), (2, -30, -35, -65))
        self.assertEqual((deposit['count'], deposit['net']), (1, 30))
        self.assertEqual(context['totals']['count'], 5)
        self.assertEqual((context['incoming'], context['outgoing'], context['totals']['net']), (120, 80, 40))
        self.assertEqual((sale['incoming'], sale['outgoing']), (90, 15))
        self.assertIsNone(context['cash_ss'])
        stats.update(retail_stat_ck_in=Decimal(1000), retail_stat_ck_out=Decimal(750), retail_stat_ck_count=Decimal(99))
        context = D.statistics_context(stats)
        self.assertEqual(context['ck']['net'], 250)
        self.assertEqual(context['cash_ss'], -210)
        self.assertEqual(context['totals']['net'], 40)
        self.assertEqual(context['totals']['count'], 5)
        self.assertEqual(context['incoming'], 120)
        self.assertEqual(context['outgoing'], 80)

    def test_retail_statistics_empty_day_and_purchase_source_filters(self):
        summary = D.statistics_context(D.retail_statistics([], []))
        self.assertEqual(summary['incoming'], 0)
        self.assertEqual(summary['totals']['count'], 0)
        calls = []
        def query(sql, args):
            calls.append(sql)
            return []
        with patch('apps.pos.check_bill.hd_trong_ngay', return_value=[]):
            result = D.book_values(SimpleNamespace(query=query), dt.date(2026, 10, 16))
        purchase_query = next(sql for sql in calls if 'SELECT TotalAmount' in sql)
        self.assertIn("IsDel='0' AND Status='C'", purchase_query)
        self.assertEqual(D.statistics_context(result)['totals']['net'], 0)

    def test_bank_day_totals_include_all_accounts_and_operation_types(self):
        rows = [dict(direction='in', count=12, amount=1000), dict(direction='out', count=3, amount=250)]
        with patch('apps.pos.transfers.query', return_value=rows) as query:
            result = D.bank_day_totals(dt.date(2026, 10, 16))
        self.assertEqual(result, dict(retail_stat_ck_count=15, retail_stat_ck_in=1000, retail_stat_ck_out=250))
        sql, args = query.call_args.args
        self.assertNotIn('loai_chung_tu', sql)
        self.assertNotIn('gold_bank', sql)
        self.assertNotIn('bank_number', sql)
        self.assertEqual(args, ['2026-10-16', '2026-10-17'])

    def test_retail_two_payment_rows_cash_only_and_footer_sums(self):
        book = D.retail_statistics([dict(cash=50, card=500, source_type='RETAIL'),
                                    dict(cash=-10, card=-100, source_type='RETAIL')],
                                   [dict(TotalAmount=60, CardPay=-40)])
        book.update(D.pawn_payment_statistics([dict(huy=False, ra_tien=False, tien_mat=30, ck=900),
                                               dict(huy=False, ra_tien=True, tien_mat=5, ck=700)]))
        book.update(retail_stat_ck_count=Decimal(4), retail_stat_ck_in=Decimal(1400), retail_stat_ck_out=Decimal(840))
        ctx = D.statistics_context(book)
        cash, bank = ctx['payment_rows']
        self.assertEqual((cash['incoming'], cash['outgoing'], cash['net']), (80, 35, 45))
        self.assertEqual((bank['incoming'], bank['outgoing'], bank['net']), (1400, 840, 560))
        self.assertEqual(ctx['payment_totals']['net'], 605)
        self.assertEqual(ctx['payment_totals']['incoming'], 1480)
        self.assertEqual(ctx['payment_totals']['outgoing'], 875)

    def test_bank_actual_sums_notification_amounts(self):
        with patch("apps.pos.check_bill._ck_ngan_hang", return_value=[{"trans_amount": Decimal(500)}, {"trans_amount": Decimal(50)}]):
            self.assertEqual(D.bank_actual(dt.date(2026, 10, 16)), 550)


class DayCloseGoldTests(TestCase):
    def test_gross_books_are_saved_and_combined_without_changing_actual_weights(self):
        day = dt.date(2026, 10, 18)
        book = dict(exchange_18k=Decimal('1.15'), purchase_18k=Decimal('2.35'),
                    exchange_24k=Decimal('9.15'), purchase_24k=Decimal('3.45'),
                    exchange_bk=Decimal(53), purchase_bk=Decimal(2))
        record = D.save_inventory(day, 'kk', dict(exchange_18k='1.100', purchase_24k='3.400'), book, 0, 'test')
        actual = dict(record.actual)
        record = D.save_inventory(day, 'kk', {}, book, record.revision, 'test')
        self.assertEqual({k:v for k,v in record.actual.items() if k != 'gold_sync'},
                         {k:v for k,v in actual.items() if k != 'gold_sync'})
        self.assertEqual(Decimal(record.book_snapshot['exchange_18k']), Decimal('1.15'))
        self.assertEqual(Decimal(record.book_snapshot['purchase_bk']), Decimal('2'))
        with patch.object(D.S, 'client', return_value=SimpleNamespace(target='kk')), \
             patch.object(D, 'book_values', return_value=book), patch.object(D, 'bank_actual', return_value=0), \
             patch.object(D, 'pawn_book_values', return_value={}), patch.object(D, 'transfer_rows', return_value=[]):
            response = self.client.get(reverse('pos:check_bill_chot_ngay'), {'d': str(day), 'tab':'gold'})
        self.assertEqual([t['book'] for t in response.context['totals']], [Decimal('3.50'), Decimal('12.60')])
        self.assertContains(response, 'SỔ SÁCH · TL TỔNG')
        self.assertContains(response, 'TỔNG ĐỔI + THÂU · TL TỔNG')

    def test_sjc_and_bk_breakdown(self):
        values = D.gold_breakdown([{"ma": "D18K", "ly": 100}, {"ma": "D24K", "ly": 200},
                                   {"ma": "D9999", "ly": 300}, {"ma": "DSJC", "ly": 400},
                                   {"ma": "DBk", "ly": 50}])
        self.assertEqual(values, {"610": 1, "980": 2, "9999": 7, "bk": Decimal("50"), "other": 0})

    def test_totals_bk_visibility_and_legacy_values(self):
        day = dt.date(2026, 10, 16)
        book = {key: Decimal(0) for key, *_ in D.FIELDS}
        book.update(exchange_18k=Decimal(1), purchase_18k=Decimal(2), exchange_24k=Decimal(8), purchase_24k=Decimal(10))
        record = D.save_inventory(day, "kk", {"exchange": "21.000", "purchase": "22.000"}, book, 0, "test")
        with patch.object(D.S, "client", return_value=SimpleNamespace(target="kk")), \
             patch.object(D, "book_values", return_value=book), patch.object(D, "bank_actual", return_value=0), patch.object(D, "pawn_book_values", return_value={}), patch.object(D, "transfer_rows", return_value=[]):
            r = self.client.get(reverse("pos:check_bill_chot_ngay"), {"d": str(day)})
            self.assertEqual([t["book"] for t in r.context["totals"]], [3, 18])
            self.assertContains(r, 'id="dc-exchange_bk"')
            self.assertNotContains(r, "TT đã lưu theo tổng trước đây")
            book['exchange_bk'] = Decimal("0.5")
            r = self.client.get(reverse("pos:check_bill_chot_ngay"), {"d": str(day)})
            self.assertContains(r, 'id="dc-exchange_bk"')
        D.save_inventory(day, "kk", {"exchange_610": "1.000"}, book, record.revision, "test")
        record.refresh_from_db()
        self.assertEqual(record.actual["exchange"], "21.000")

    def test_grouped_actual_merges_980_and_9999_without_losing_prior_values(self):
        old = {"exchange_610": "1.100", "exchange_980": "2.200", "exchange_9999": "3.300", "exchange_bk": "0.500"}
        actual = D.grouped_actual(old)
        self.assertEqual(Decimal(actual["exchange_18k"]), Decimal("1.100"))
        self.assertEqual(Decimal(actual["exchange_24k"]), Decimal("5.500"))
        self.assertEqual(actual["exchange_980"], "2.200")
        self.assertNotIn("purchase_24k", actual)
        self.assertEqual(D.grouped_actual(dict(old, exchange_24k="9.000"))["exchange_24k"], "9.000")


class DayCloseHuyCocTests(TestCase):
    """GĐ chốt 22/12/2026: Chốt ngày tính Hủy cọc THEO NGÀY HỦY — ngày lập cọc giữ nguyên tiền vào;
    'hoàn cọc' → ngày hủy ghi tiền RA ở dòng Cọc (đúng TM/CK lúc thu); 'không hoàn cọc' → không ghi gì."""
    NGAY_COC = dt.date(2026, 10, 16)
    NGAY_HUY = dt.date(2026, 10, 18)

    def setUp(self):
        from apps.pos.models import DepositOrderState
        from apps.pos.deposit_models import DepositEvent
        self.State, self.Event = DepositOrderState, DepositEvent
        self.rows = [dict(trn_id='T1', bill_code='26-10-16-000001', source_type='RETAIL', cash=Decimal(1000),
                          card=Decimal(0), thu_khach=Decimal(1000), kk_status='C'),
                     dict(trn_id='TDC1', bill_code='26-10-16-000010', source_type='DEPOSIT', cash=Decimal(500),
                          card=Decimal(0), thu_khach=Decimal(0), kk_status='P'),
                     dict(trn_id='TDC2', bill_code='26-10-16-000011', source_type='DEPOSIT', cash=Decimal(0),
                          card=Decimal(300), thu_khach=Decimal(0), kk_status='P')]
        self.kk = {'TDC1': dict(TrnID='TDC1', BillCode='26-10-16-000010', PayAmount=Decimal(500), CashPay=Decimal(500),
                                CardPay=Decimal(0), ThuKhach=0, source_type='DEPOSIT', KkStatus='P', Description='',
                                CreatedDate=dt.datetime(2026, 10, 16), TrnTime='09:00:00'),
                   'TDC2': dict(TrnID='TDC2', BillCode='26-10-16-000011', PayAmount=Decimal(300), CashPay=Decimal(0),
                                CardPay=Decimal(300), ThuKhach=0, source_type='DEPOSIT', KkStatus='P', Description='',
                                CreatedDate=dt.datetime(2026, 10, 16), TrnTime='09:30:00')}
        self.sql = []

        def query(sql, args=()):
            self.sql.append(sql)
            if 'b.TrnID IN (' in sql:
                return [dict(self.kk[t]) for t in args if t in self.kk]
            return []
        self.client_kk = SimpleNamespace(query=query, target='kk')
        self.n = 0

    def book(self, day, rows=()):
        with patch('apps.pos.check_bill.hd_trong_ngay', return_value=[dict(r) for r in rows]):
            return D.book_values(self.client_kk, day)

    def su_kien(self, trn, progress, luc, target='kk', action='edit_info', truoc=None, data=None):
        from django.utils import timezone
        self.n += 1
        if data is not None:
            pass
        elif action == 'cancel':
            data = {'before': {'state': truoc or ''}, 'after': {'policy': progress.removeprefix('cancel_'), 'reason': 'khách đổi ý'}}
        elif action == 'update_requested':
            data = {'sync': progress[1], 'passcode_confirmed': True, 'progress': progress[0]}
        else:
            data = {'before': {'progress': truoc} if truoc else {}, 'after': {'progress': progress}}
        e = self.Event.objects.create(target=target, trn_id=trn, action=action, username='t', data=data, token=f'tk{self.n}')
        self.Event.objects.filter(pk=e.pk).update(created_at=timezone.make_aware(luc))

    def huy(self, trn, bill, policy, luc, target='kk', action='edit_info'):
        self.State.objects.update_or_create(target=target, trn_id=trn, defaults=dict(
            bill_code=bill, fulfilment='cancelled', cancellation_policy=policy, status='P'))
        self.su_kien(trn, 'cancel_' + policy, luc, target, action)

    def coc(self, b):
        return tuple(b[f'retail_stat_deposit_{k}'] for k in ('count', 'cash_in', 'cash_out', 'bank_in', 'bank_out'))

    def test_ngay_coc_giu_nguyen_ngay_huy_ghi_tien_ra(self):
        self.huy('TDC1', '26-10-16-000010', 'keep', dt.datetime(2026, 10, 18, 10, 0))
        self.huy('TDC2', '26-10-16-000011', 'refund', dt.datetime(2026, 10, 18, 11, 0))
        ngay_coc = self.book(self.NGAY_COC, self.rows)
        self.assertEqual((ngay_coc['cash'], ngay_coc['bank']), (1500, 300))
        self.assertEqual(self.coc(ngay_coc), (2, 500, 0, 300, 0))
        self.assertEqual(self.coc(self.book(dt.date(2026, 10, 17))), (0, 0, 0, 0, 0))
        ngay_huy = self.book(self.NGAY_HUY)
        self.assertEqual(self.coc(ngay_huy), (1, 0, 0, 0, 300))          # CK hoàn đúng 300 lúc thu, không đụng TM
        self.assertEqual((ngay_huy['cash'], ngay_huy['bank'], ngay_huy['retail_stat_deposit_cash_count']), (0, 0, 0))
        tom = D.statistics_context(dict(ngay_huy, retail_stat_ck_count=Decimal(1), retail_stat_ck_in=Decimal(0),
                                        retail_stat_ck_out=Decimal(300)))
        self.assertEqual(tom['cash_ss'], 0)                                 # NH báo CK ra 300 → két không lệch

    def test_huy_cung_ngay_vao_ra_bu_nhau(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 16, 15, 0))
        b = self.book(self.NGAY_COC, self.rows)
        self.assertEqual(self.coc(b), (3, 500, 500, 300, 0))
        self.assertEqual(b['retail_stat_deposit_cash_count'], 2)
        self.assertEqual(b['cash'], 1500)                                   # Tiền mặt vào (gộp) giữ nguyên

    def test_khong_hoan_coc_khong_ghi_gi_khong_doc_kk(self):
        self.huy('TDC1', '26-10-16-000010', 'keep', dt.datetime(2026, 10, 18, 10, 0))
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))
        self.assertFalse(any('b.TrnID IN (' in s for s in self.sql))

    def test_ngay_hoan_la_lan_cuoi_chuyen_sang_hoan_coc(self):
        self.su_kien('TDC1', 'cancel_keep', dt.datetime(2026, 10, 17, 9, 0))
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 18, 9, 0), action='cancel')
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 19, 9, 0))           # sửa lại, vẫn hoàn → giữ ngày 18
        self.su_kien('TDC2', ('cancel_refund', 71), dt.datetime(2026, 10, 18, 9, 0), action='update_requested')
        self.su_kien('TDC2', None, dt.datetime(2026, 10, 18, 9, 1), action='update_synced', data={'sync': 71, 'kind': 'full'})
        self.su_kien('TDC2', 'cancel_keep', dt.datetime(2026, 10, 19, 9, 0))
        self.su_kien('TDC2', 'cancel_refund', dt.datetime(2026, 10, 20, 9, 0))           # đổi qua lại → lần cuối
        self.su_kien('TDC3', 'cancel_refund', dt.datetime(2026, 10, 18, 9, 0))
        self.su_kien('TDC3', 'ready', dt.datetime(2026, 10, 19, 9, 0))                    # bỏ hủy → không hoàn
        self.Event.objects.create(target='kk', trn_id='TDC1', action='contact', username='t', data={'before': {}, 'after': {}},
                                  token='lien-he')                                         # sự kiện không đổi tình trạng
        self.assertEqual(D.ngay_hoan_coc('kk', ['TDC1', 'TDC2', 'TDC3']),
                         {'TDC1': dt.date(2026, 10, 18), 'TDC2': dt.date(2026, 10, 20)})
        self.assertEqual(D._tien_do_su_kien('cancel', {'after': {'policy': ''}}), (None, 'cancel_keep'))

    def test_cung_quy_tac_voi_check_bill_ma_hd_dich_va_kk_da_dung(self):
        self.huy('TDC1', '26-09-14-000003', 'refund', dt.datetime(2026, 10, 18, 9, 0))    # TrnID trùng, mã HĐ khác
        self.huy('TDC2', '26-10-16-000011', 'refund', dt.datetime(2026, 10, 18, 9, 0), target='sandbox')  # đích khác
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))
        self.State.objects.filter(trn_id='TDC1').update(bill_code='26-10-16-000010')
        self.kk['TDC1']['KkStatus'] = 'C'                                                  # KK đã dùng cọc sau khi hủy
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))
        self.kk['TDC1']['KkStatus'] = 'P'
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (1, 0, 500, 0, 0))

    def test_ngay_theo_gio_viet_nam(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 18, 23, 59))
        self.assertEqual(self.coc(self.book(self.NGAY_HUY))[0], 1)
        self.assertEqual(self.coc(self.book(dt.date(2026, 10, 19)))[0], 0)

    def test_bo_huy_bang_tien_do_mon_xoa_can_coc_roi_huy_lai_lay_ngay_moi(self):
        thoat = {'TDC1': ('progress', {'before': {'state': 'cancelled'}, 'after': {'ready_0': 1, 'delivered_0': 0, 'note': ''}}),
                 'TDC2': ('delete', {'TienCoc': '500', 'CashPay': '0', 'CardPay': '0', 'Status': 'W', 'CustID': 'K1'}),
                 'TDC3': ('money_apply', {'hoa_don': 'TBS1', 'so_phieu': '26-10-06-000001'})}
        for trn, (action, data) in thoat.items():
            self.su_kien(trn, 'cancel_refund', dt.datetime(2026, 10, 5, 9, 0), action='cancel', truoc='ready')
            self.su_kien(trn, None, dt.datetime(2026, 10, 6, 9, 0), action=action, data=data)
            self.su_kien(trn, 'cancel_refund', dt.datetime(2026, 10, 20, 9, 0))
        self.assertEqual(D.ngay_hoan_coc('kk', list(thoat)), {t: dt.date(2026, 10, 20) for t in thoat})

    def test_su_kien_khong_doi_tinh_trang_giu_ngay_hoan(self):
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 5, 9, 0), action='cancel', truoc='ready')
        self.su_kien('TDC1', None, dt.datetime(2026, 10, 6, 9, 0), action='money_apply',          # đổi trạng thái thao tác cấn
                     data={'operation': 7, 'amount': '500', 'cash': '500', 'bank': '0', 'status': 'uncertain'})
        self.su_kien('TDC1', ('new', 91), dt.datetime(2026, 10, 7, 9, 0), action='update_requested')
        self.su_kien('TDC1', None, dt.datetime(2026, 10, 7, 9, 1), action='update_synced',        # 'new' trên phiếu hủy không áp
                     data={'sync': 91, 'kind': 'full'})
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 8, 9, 0), action='cancel', truoc='cancelled')  # ghi lý do lại
        self.assertEqual(D.ngay_hoan_coc('kk', ['TDC1']), {'TDC1': dt.date(2026, 10, 5)})
        self.su_kien('TDC2', 'cancel_refund', dt.datetime(2026, 10, 5, 9, 0), action='cancel', truoc='ready')
        self.su_kien('TDC2', None, dt.datetime(2026, 10, 5, 15, 0), action='update_synced',       # bộ ghi có trước/sau thật
                     data={'sync': 92, 'kind': 'full', 'before': {'progress': 'cancel_refund'}, 'after': {'progress': 'new'}})
        self.su_kien('TDC2', None, dt.datetime(2026, 10, 9, 9, 0), action='update_synced',
                     data={'sync': 93, 'kind': 'full', 'before': {'progress': 'new'}, 'after': {'progress': 'cancel_refund'}})
        self.assertEqual(D.ngay_hoan_coc('kk', ['TDC2']), {'TDC2': dt.date(2026, 10, 9)})

    def test_truoc_ghi_trong_su_kien_uu_tien_hon_dien_tien_da_doc(self):
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 5, 9, 0))
        # bỏ hủy bằng đường không ghi sự kiện tình trạng → lần hủy sau tự ghi trước là 'ready'
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 20, 9, 0), truoc='ready')
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 21, 9, 0), truoc='cancel_refund')   # sửa lại, vẫn hoàn
        self.su_kien('TDC2', 'cancel_keep', dt.datetime(2026, 10, 5, 9, 0))
        self.su_kien('TDC2', 'cancel_refund', dt.datetime(2026, 10, 7, 9, 0), action='cancel', truoc='cancelled')
        self.assertEqual(D.ngay_hoan_coc('kk', ['TDC1', 'TDC2']),
                         {'TDC1': dt.date(2026, 10, 20), 'TDC2': dt.date(2026, 10, 7)})

    def test_yeu_cau_update_chi_tinh_khi_dong_bo_xong(self):
        self.su_kien('TDC1', 'cancel_refund', dt.datetime(2026, 10, 5, 9, 0))
        self.su_kien('TDC1', ('new', 81), dt.datetime(2026, 10, 6, 9, 0), action='update_requested')      # UPDATE hỏng, không đồng bộ
        self.su_kien('TDC2', ('cancel_refund', 82), dt.datetime(2026, 10, 6, 9, 0), action='update_requested')
        self.su_kien('TDC2', None, dt.datetime(2026, 10, 6, 9, 5), action='update_synced', data={'sync': 82, 'kind': 'metadata'})
        self.su_kien('TDC3', ('cancel_refund', 83), dt.datetime(2026, 10, 6, 9, 0), action='update_requested')
        self.su_kien('TDC3', None, dt.datetime(2026, 10, 8, 9, 0), action='update_synced', data={'sync': 83, 'kind': 'full'})
        self.assertEqual(D.ngay_hoan_coc('kk', ['TDC1', 'TDC2', 'TDC3']),
                         {'TDC1': dt.date(2026, 10, 5), 'TDC3': dt.date(2026, 10, 8)})

    def hoan_chinh_thuc(self, trn, luc, cash=Decimal(500), bank=Decimal(0), status='done'):
        from django.utils import timezone
        from apps.pos.deposit_models import DepositMoneyOperation
        self.n += 1
        op = DepositMoneyOperation.objects.create(target='kk', trn_id=trn, kind='refund', amount=cash + bank, cash=cash, bank=bank,
                                                  status=status, token=f'hoan{self.n}', user_id='u', till_id='k', username='t')
        DepositMoneyOperation.objects.filter(pk=op.pk).update(created_at=timezone.make_aware(luc),
                                                               completed_at=timezone.make_aware(luc + dt.timedelta(minutes=1)))

    def ve_0(self):
        from django.utils import timezone
        self.kk['TDC1'].update(KkStatus='W', CashPay=Decimal(0), CardPay=Decimal(0))         # KK đã xóa tiền phiếu
        self.rows[1].update(kk_status='W', cash=Decimal(0),
                            lap_luc=timezone.make_aware(dt.datetime(2026, 10, 16, 9, 0)))

    def test_hoan_coc_chinh_thuc_sau_ngay_lap_hai_phia_lay_so_da_hoan(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 18, 9, 0))
        self.ve_0()
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))                # chưa có chứng từ → không đoán
        self.assertEqual(self.coc(self.book(self.NGAY_COC, self.rows))[1], 0)
        self.hoan_chinh_thuc('TDC1', dt.datetime(2026, 10, 17, 15, 0), status='uncertain')    # chưa xong → bỏ qua
        self.hoan_chinh_thuc('TDC1', dt.datetime(2026, 10, 16, 8, 0))                         # trước giờ lập (phiếu cũ cùng TrnID)
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))
        self.hoan_chinh_thuc('TDC1', dt.datetime(2026, 10, 17, 15, 0))
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (1, 0, 500, 0, 0))
        ngay_coc = self.book(self.NGAY_COC, self.rows)
        self.assertEqual(self.coc(ngay_coc), (2, 500, 0, 300, 0))                              # ngày lập giữ tiền vào như cũ
        self.assertEqual(ngay_coc['cash'], 1500)

    def test_hoan_coc_chinh_thuc_trong_ngay_lap_vao_ra_deu_0(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 18, 9, 0))
        self.ve_0()
        self.hoan_chinh_thuc('TDC1', dt.datetime(2026, 10, 16, 15, 0))
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))
        self.assertEqual(self.coc(self.book(self.NGAY_COC, self.rows)), (2, 0, 0, 300, 0))

    def test_khong_hoan_coc_thi_ngay_lap_khong_phuc_hoi(self):
        self.huy('TDC1', '26-10-16-000010', 'keep', dt.datetime(2026, 10, 18, 9, 0))
        self.ve_0()
        self.hoan_chinh_thuc('TDC1', dt.datetime(2026, 10, 17, 15, 0))
        self.assertEqual(self.coc(self.book(self.NGAY_COC, self.rows))[1], 0)

    def test_trnid_cap_lai_ngay_hoan_truoc_ngay_lap_phieu_bi_bo(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 18, 9, 0))
        self.kk['TDC1']['CreatedDate'] = dt.datetime(2026, 10, 25)
        self.assertEqual(self.coc(self.book(self.NGAY_HUY)), (0, 0, 0, 0, 0))

    def test_ngay_tinh_theo_gio_viet_nam_luc_sang_som(self):
        self.huy('TDC1', '26-10-16-000010', 'refund', dt.datetime(2026, 10, 19, 0, 30))
        self.assertEqual(self.coc(self.book(self.NGAY_HUY))[0], 0)
        self.assertEqual(self.coc(self.book(dt.date(2026, 10, 19)))[0], 1)
