from datetime import datetime,timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from unittest.mock import patch
from django.test import TestCase
from django.core.cache import cache
from apps.pos import price_intraday as DAY,price_world as W
from apps.pos.models import GoldReferenceDay, GoldActualCoefficientDay

VN=ZoneInfo('Asia/Ho_Chi_Minh')


class IntradayTests(TestCase):
    def setUp(self):
        self.now=datetime(2026,10,16,10,tzinfo=VN)
        timer=patch('apps.pos.price_world.timezone.now',side_effect=lambda:self.now)
        timer.start();self.addCleanup(timer.stop);cache.clear()

    def board(self,ask='4142',at=None,ok=True):
        return {'stale':False,'quote':{'ok':ok,'ask':ask,'bid':str(Decimal(ask)-Decimal('.5')),'published_at':(at or self.now).isoformat()},
                'fx':{'rate':'26070','ok':True,'stale':False},'points':[]}

    def test_min_max_times_and_mean_update_on_real_ticks(self):
        for ask in ['4142','4140','4145']:
            DAY.record(self.board(ask));self.now+=timedelta(seconds=1)
        row=GoldReferenceDay.objects.get(day=self.now.date())
        self.assertEqual(row.count,3)
        self.assertEqual(row.minimum_basis['ask'],'4140');self.assertEqual(row.maximum_basis['ask'],'4145')
        self.assertEqual(row.minimum_at.astimezone(VN).second,1);self.assertEqual(row.maximum_at.astimezone(VN).second,2)
        expected=sum(W.conversion(v,'26070',Decimal('1'))*10*Decimal('1.02') for v in ['4142','4140','4145'])/3
        state=DAY.public_state(self.now)
        self.assertEqual(state['average']['thousand'],W.round_luong(expected)//1000)
        self.assertEqual(state['minimum']['thousand'],W.round_luong(row.minimum)//1000)
        cache.clear();self.assertEqual(DAY.public_state(self.now),state)

    def test_background_reference_uses_chp_sell_rate_and_saves_policy_at_extremes(self):
        board=self.board();board['quote'].update(chp='0.32',source='OANDA')
        board['fx'].update(rate='26060',basis='Eximbank · Bán CK',rate_field='TTSELLRT',variant='USD (50-100)')
        self.assertTrue(DAY.record(board))
        self.assertTrue(DAY.record_actual(board,{'sell_luong':'150000000'}))
        row=GoldReferenceDay.objects.get()
        expected=W.conversion('4142','26060',Decimal('1'))*10*Decimal('1.0136')
        self.assertEqual(row.minimum,expected.quantize(Decimal('.000001')))
        for basis in [row.minimum_basis,row.maximum_basis]:
            self.assertEqual(basis['coefficient'],'0.013600');self.assertEqual(basis['chp'],'0.32')
            self.assertEqual(basis['coefficient_policy'],W.COEFFICIENT_POLICY)
            self.assertEqual(basis['fx_field'],'TTSELLRT');self.assertEqual(basis['fx_variant'],'USD (50-100)')
        actual=GoldActualCoefficientDay.objects.get()
        self.assertEqual(actual.minimum_basis['fx_field'],'TTSELLRT')
        self.assertEqual(actual.minimum_basis['fx'],'26060')

    def test_duplicate_and_late_quote_do_not_inflate_count(self):
        board=self.board();self.assertTrue(DAY.record(board));self.assertFalse(DAY.record(board))
        self.assertFalse(DAY.record(self.board(at=self.now-timedelta(seconds=1))))
        self.assertEqual(GoldReferenceDay.objects.get().count,1)

    def test_equal_price_retains_first_extreme_time(self):
        first=self.now;DAY.record(self.board());self.now+=timedelta(seconds=1);DAY.record(self.board())
        row=GoldReferenceDay.objects.get();self.assertEqual(row.count,2)
        self.assertEqual(row.minimum_at,first);self.assertEqual(row.maximum_at,first)

    def test_failed_stale_future_or_missing_fx_never_enters_statistics(self):
        cases=[self.board(ok=False),self.board(at=self.now-timedelta(seconds=31)),self.board(at=self.now+timedelta(seconds=1)),
               {**self.board(),'fx':{'ok':False,'stale':True}}]
        for value in cases:self.assertFalse(DAY.record(value))
        self.assertFalse(GoldReferenceDay.objects.exists())

    def test_midnight_uses_source_vietnam_day_and_keeps_previous_day(self):
        self.now=self.now.replace(hour=23,minute=59,second=59);DAY.record(self.board())
        self.now+=timedelta(seconds=2);DAY.record(self.board('4143'))
        self.assertEqual(GoldReferenceDay.objects.count(),2)
        self.assertEqual(DAY.public_state(self.now)['count'],1)

    def test_cutover_preserves_existing_samples_and_attributes_both_sources(self):
        DAY.record(self.board())
        row=GoldReferenceDay.objects.get(); row.source_counts={}; row.save()
        self.now+=timedelta(seconds=1)
        board=self.board('4143'); board['quote']['source']='Kitco'
        DAY.record(board); self.assertFalse(DAY.record(board))
        row.refresh_from_db()
        self.assertEqual(row.source_counts,{'Swissquote':1,'Kitco':1})
        self.assertEqual(row.minimum_basis['source'],'Swissquote')
        self.assertEqual(row.maximum_basis['source'],'Kitco')
        result=DAY.history(self.now.date(),self.now.date())['rows'][0]
        self.assertEqual(result['source_counts'],row.source_counts)
        self.assertEqual(result['maximum']['source'],'Swissquote' if row.maximum_basis['source']=='Swissquote' else 'Kitco')
        self.assertEqual(DAY.public_state(self.now)['source_counts'],row.source_counts)

    def test_oanda_cutover_retains_prior_source_samples_for_both_statistics(self):
        market={'sell_luong':'150000000'}
        first=self.board();first['quote']['source']='Kitco'
        DAY.record(first);DAY.record_actual(first,market)
        self.now+=timedelta(seconds=1)
        second=self.board('4143');second['quote'].update(source='OANDA',timestamp_basis='bid_ask_observed',chart_at=self.now.isoformat())
        DAY.record(second);DAY.record_actual(second,market)
        for model in (GoldReferenceDay,GoldActualCoefficientDay):
            row=model.objects.get()
            self.assertEqual(row.source_counts,{'Kitco':1,'OANDA':1})
            basis=row.maximum_basis if model is GoldReferenceDay else row.minimum_basis
            self.assertEqual(basis['source'],'OANDA')
            self.assertEqual(basis['timestamp_basis'],'bid_ask_observed')
            self.assertEqual(basis['chart_at'],self.now.isoformat())

    def test_empty_day_is_not_backfilled_with_yesterday(self):
        DAY.record(self.board());self.now+=timedelta(days=1)
        state=DAY.public_state(self.now)
        self.assertEqual(state['count'],0);self.assertIsNone(state['minimum'])


class IntradayHistoryTests(TestCase):
    def setUp(self):
        from django.test import RequestFactory
        from types import SimpleNamespace
        self.factory = RequestFactory()
        self.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
        self.now = datetime(2026, 10, 16, 0, 30, tzinfo=VN)
        timer = patch('apps.pos.price_dashboard.timezone.now', return_value=self.now)
        timer.start(); self.addCleanup(timer.stop)

    def stored(self, day):
        at = datetime.combine(day, datetime.min.time(), tzinfo=VN) + timedelta(hours=8)
        return GoldReferenceDay.objects.create(
            day=day, count=4, total=Decimal('528000003'),
            minimum=Decimal('130000499.250000'), maximum=Decimal('133250500.500000'),
            average=Decimal('132000000.750000'), minimum_basis={'ask': '4140.12'}, maximum_basis={'ask': '4145.34'}, minimum_at=at+timedelta(minutes=10),
            maximum_at=at+timedelta(minutes=20), first_at=at, last_at=at+timedelta(minutes=50))

    def get(self, query=None, method='get', user=None):
        from apps.pos.price_dashboard import intraday_history_data
        request = getattr(self.factory, method)('/banle/bang-gia/intraday-history-data/', query or {})
        request.user = user or self.user
        return intraday_history_data(request)

    def data(self, query=None):
        import json
        response = self.get(query)
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def test_inclusive_range_newest_first_stored_values_and_vietnam_times(self):
        for offset in (0, 1, 2, 3): self.stored(self.now.date()-timedelta(days=offset))
        with patch.object(W, 'snapshot', side_effect=AssertionError('History must not fetch quotes')):
            with self.assertNumQueries(2):
                data = self.data({'d1': '2026-10-14', 'd2': '2026-10-16'})
        self.assertEqual([r['day'] for r in data['rows']], ['2026-10-16', '2026-10-15', '2026-10-14'])
        self.assertEqual(data['total_days'], 3)
        row = data['rows'][0]
        self.assertEqual(row['minimum'], {'thousand': 130000, 'at': '2026-10-16T08:10:00+07:00', 'usd': '4140.12', 'source': 'Swissquote'})
        self.assertEqual(row['maximum'], {'thousand': 133251, 'at': '2026-10-16T08:20:00+07:00', 'usd': '4145.34', 'source': 'Swissquote'})
        self.assertEqual(row['average'], {'thousand': 132000})
        self.assertEqual(row['count'], 4)
        self.assertEqual(row['first_at'], '2026-10-16T08:00:00+07:00')
        self.assertEqual(row['last_at'], '2026-10-16T08:50:00+07:00')
        self.assertEqual(data['timezone'], 'Asia/Ho_Chi_Minh')
        self.assertEqual(GoldReferenceDay.objects.get(day=self.now.date()).count, 4)

    def test_default_30_days_uses_vietnam_calendar_even_before_utc_midnight(self):
        for offset in (0, 29, 30): self.stored(self.now.date()-timedelta(days=offset))
        data = self.data()
        self.assertEqual((data['start'], data['end']), ('2026-09-17', '2026-10-16'))
        self.assertEqual(data['total_days'], 2)

    def test_same_day_filter_and_missing_days_are_not_fabricated(self):
        self.stored(self.now.date())
        GoldReferenceDay.objects.create(day=self.now.date()-timedelta(days=1), count=0)
        data = self.data({'d1': '2026-10-16', 'd2': '2026-10-16'})
        self.assertEqual(len(data['rows']), 1)
        empty = self.data({'d1': '2026-10-01', 'd2': '2026-10-15'})
        self.assertEqual(empty['rows'], [])
        self.assertEqual(empty['total_days'], 0)
        self.assertEqual(empty['pages'], 1)
        self.assertFalse(empty['has_more'])

    def test_pagination_does_not_skip_or_repeat_days(self):
        for offset in range(31): self.stored(self.now.date()-timedelta(days=offset))
        query = {'d1': '2026-09-01', 'd2': '2026-10-16'}
        first = self.data(query); second = self.data({**query, 'page': '2'})
        self.assertEqual((len(first['rows']), first['pages'], first['has_more']), (30, 2, True))
        self.assertEqual((len(second['rows']), second['page'], second['has_more']), (1, 2, False))
        self.assertEqual(second['rows'][0]['day'], '2026-09-16')
        self.assertFalse(set(r['day'] for r in first['rows']) & set(r['day'] for r in second['rows']))

    def test_invalid_dates_range_or_page_are_rejected_before_database_read(self):
        queries = [
            {'d1': ''}, {'d2': ''}, {'d1': '2026-02-30'}, {'d1': '20261016'},
            {'d1': '2026-10-17', 'd2': '2026-10-16'}, {'d2': 'garbage'},
            {'page': '0'}, {'page': '-1'}, {'page': '10001'}, {'page': 'bad'}, {'metric': 'bad'},
        ]
        for query in queries:
            with self.subTest(query=query), self.assertNumQueries(0):
                response = self.get(query)
                self.assertEqual(response.status_code, 400)
                self.assertIn(b'error', response.content)

    def test_permissions_and_read_only_method(self):
        from django.core.exceptions import PermissionDenied
        from types import SimpleNamespace
        with self.assertNumQueries(0), self.assertRaises(PermissionDenied):
            self.get(user=SimpleNamespace(is_authenticated=False))
        with patch('apps.pos.quyen.duoc', return_value=False), self.assertRaises(PermissionDenied):
            self.get(user=SimpleNamespace(is_authenticated=True, is_superuser=False))
        self.assertEqual(self.get(method='post').status_code, 405)


    def stored_actual(self, day):
        at = datetime.combine(day, datetime.min.time(), tzinfo=VN) + timedelta(hours=8)
        return GoldActualCoefficientDay.objects.create(
            day=day, count=3, total=Decimal('.45'), minimum=Decimal('.10'), maximum=Decimal('.20'),
            average=Decimal('.15'), minimum_at=at, maximum_at=at+timedelta(minutes=10),
            minimum_basis={'ask': '4145.123', 'local_sell_luong': '150000000', 'fx': '26070', 'quote_at': at.isoformat()},
            maximum_basis={'ask': '4140.456'}, first_at=at, last_at=at+timedelta(minutes=30))

    def test_actual_history_filter_and_saved_usd_at_extrema(self):
        self.stored_actual(self.now.date())
        self.stored_actual(self.now.date()-timedelta(days=1))
        self.stored(self.now.date())
        with self.assertNumQueries(2):
            data = self.data({'d1': '2026-10-16', 'd2': '2026-10-16', 'metric': 'actual'})
        self.assertEqual(data['metric'], 'actual')
        self.assertEqual(data['unit'], 'hệ số · %')
        self.assertEqual(data['total_days'], 1)
        row = data['rows'][0]
        self.assertEqual(row['count'], 3)
        self.assertEqual(row['minimum']['value'], '0.100000')
        self.assertEqual(row['maximum']['percent'], '20.0000')
        self.assertEqual(row['average'], {'value': '0.150000', 'percent': '15.0000'})
        self.assertEqual(row['minimum']['usd'], '4145.123')
        self.assertEqual(row['maximum']['usd'], '4140.456')
        self.assertEqual(row['minimum']['at'], '2026-10-16T08:00:00+07:00')
        self.assertEqual(row['maximum']['at'], '2026-10-16T08:10:00+07:00')
        self.assertEqual(row['minimum']['basis']['fx'], '26070')
        self.assertEqual(GoldActualCoefficientDay.objects.get(day=self.now.date()).count, 3)

    def test_actual_history_pages_and_empty_dates_do_not_use_reference_stats(self):
        self.stored(self.now.date())
        self.assertEqual(self.data({'metric': 'actual'})['rows'], [])
        for offset in range(31): self.stored_actual(self.now.date()-timedelta(days=offset))
        query = {'metric': 'actual', 'd1': '2026-09-01', 'd2': '2026-10-16'}
        first, second = self.data(query), self.data({**query, 'page': '2'})
        self.assertEqual((len(first['rows']), first['has_more']), (30, True))
        self.assertEqual((len(second['rows']), second['has_more']), (1, False))
        self.assertEqual(second['rows'][0]['day'], '2026-09-16')


class ActualCoefficientDayTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 16, 10, tzinfo=VN)
        timer = patch('apps.pos.price_world.timezone.now', side_effect=lambda: self.now)
        timer.start(); self.addCleanup(timer.stop); cache.clear()
        self.market = {'sell_luong': '150000000', 'updated_at': '2026-10-16T08:00:00+07:00'}

    def board(self, ask='4142', at=None):
        return {'stale': False, 'quote': {'ok': True, 'ask': ask, 'bid': str(Decimal(ask)-Decimal('.5')),
                'published_at': (at or self.now).isoformat()},
                'fx': {'rate': '26070', 'ok': True, 'stale': False}, 'points': []}

    def test_cutover_attributes_actual_history_without_replaying_old_samples(self):
        DAY.record_actual(self.board(),self.market)
        row=GoldActualCoefficientDay.objects.get(); row.source_counts={}; row.save()
        self.now+=timedelta(seconds=1)
        board=self.board('4143'); board['quote']['source']='Kitco'
        self.assertTrue(DAY.record_actual(board,self.market))
        self.assertFalse(DAY.record_actual(board,self.market))
        row.refresh_from_db()
        self.assertEqual(row.source_counts,{'Swissquote':1,'Kitco':1})
        self.assertEqual(row.minimum_basis['source'],'Kitco')
        self.assertEqual(row.maximum_basis['source'],'Swissquote')
        result=DAY.history(self.now.date(),self.now.date(),metric='actual')['rows'][0]
        self.assertEqual(result['source_counts'],row.source_counts)
        self.assertEqual(result['maximum']['source'],'Swissquote' if row.maximum_basis['source']=='Swissquote' else 'Kitco')

    def test_daily_min_max_mean_and_matching_usd_are_durable_and_independent(self):
        from decimal import ROUND_HALF_UP
        values = []
        for ask in ['4142', '4140', '4145']:
            board = self.board(ask)
            DAY.record(board); self.assertTrue(DAY.record_actual(board, self.market))
            values.append((Decimal('150000000')/(W.conversion(ask, '26070', Decimal('1'))*10)-1).quantize(Decimal('.000000000001'), rounding=ROUND_HALF_UP))
            self.now += timedelta(seconds=1)
        row = GoldActualCoefficientDay.objects.get()
        self.assertEqual(row.count, 3)
        self.assertEqual(row.minimum, min(values)); self.assertEqual(row.maximum, max(values))
        self.assertEqual(row.average, (sum(values)/3).quantize(Decimal('.000000000001'), rounding=ROUND_HALF_UP))
        self.assertEqual(row.minimum_basis['ask'], '4145')
        self.assertEqual(row.maximum_basis['ask'], '4140')
        self.assertEqual(row.minimum_at.astimezone(VN).second, 2)
        self.assertEqual(row.maximum_at.astimezone(VN).second, 1)
        self.assertEqual(row.minimum_basis['local_sell_luong'], '150000000')
        self.assertEqual(row.minimum_basis['fx'], '26070')
        # A price minimum and a premium minimum need not occur at the same quote.
        self.assertEqual(GoldReferenceDay.objects.get().minimum_basis['ask'], '4140')
        cache.clear(); self.assertEqual(GoldActualCoefficientDay.objects.get().average, row.average)

    def test_repeat_skipped_but_local_and_fx_change_on_same_fresh_quote_recorded(self):
        board = self.board(); self.assertTrue(DAY.record_actual(board, self.market))
        self.now += timedelta(seconds=1)
        self.assertFalse(DAY.record_actual(board, self.market))
        changed = {**board, 'fx': {**board['fx'], 'rate': '26080'}}
        self.assertTrue(DAY.record_actual(changed, self.market))
        self.now += timedelta(seconds=1)
        self.assertTrue(DAY.record_actual(changed, {**self.market, 'sell_luong': '151000000'}))
        self.assertEqual(GoldActualCoefficientDay.objects.get().count, 3)
        self.now += timedelta(seconds=1)
        equivalent = {**changed, 'fx': {**changed['fx'], 'rate': '26080.0000'}}
        self.assertFalse(DAY.record_actual(equivalent, {**self.market, 'sell_luong': '151000000.00'}))

    def test_failed_stale_future_fx_or_missing_local_cannot_create_actual_day(self):
        initial = self.board()
        boards = [{**initial, 'stale': True}, {**initial, 'quote': {**initial['quote'], 'ok': False}},
                  self.board(at=self.now-timedelta(seconds=31)), self.board(at=self.now+timedelta(seconds=1)),
                  {**initial, 'fx': {**initial['fx'], 'stale': True, 'ok': False}}]
        for board in boards: self.assertFalse(DAY.record_actual(board, self.market))
        for market in [None, {'sell_luong': '0'}, {'sell_luong': 'NaN'}]:
            self.assertFalse(DAY.record_actual(initial, market))
        self.assertFalse(GoldActualCoefficientDay.objects.exists())

    def test_late_quote_or_observation_cannot_overwrite_newer_statistics(self):
        DAY.record_actual(self.board(), self.market)
        self.now += timedelta(seconds=2)
        DAY.record_actual(self.board('4143'), self.market)
        self.assertFalse(DAY.record_actual(self.board('4144', self.now-timedelta(seconds=1)), self.market))
        current = self.board('4144')
        self.now -= timedelta(seconds=1)
        self.assertFalse(DAY.record_actual(current, self.market))
        self.assertEqual(GoldActualCoefficientDay.objects.get().count, 2)

    def test_equal_values_keep_first_min_max_times_and_usd(self):
        first = self.now
        DAY.record_actual(self.board(), self.market)
        self.now += timedelta(seconds=1)
        DAY.record_actual(self.board(), self.market)
        row = GoldActualCoefficientDay.objects.get()
        self.assertEqual(row.count, 2)
        self.assertEqual(row.minimum_at, first); self.assertEqual(row.maximum_at, first)
        self.assertEqual(row.minimum_basis['ask'], '4142')

    def test_midnight_uses_vietnam_observation_day_and_retains_previous_day(self):
        self.now = self.now.replace(hour=23, minute=59, second=59)
        quote = self.board(); DAY.record_actual(quote, self.market)
        self.now += timedelta(seconds=2)
        self.assertTrue(DAY.record_actual(quote, self.market))
        self.assertEqual(GoldActualCoefficientDay.objects.count(), 2)
        self.assertEqual(GoldActualCoefficientDay.objects.get(day=self.now.date()).count, 1)

    def test_negative_and_zero_premiums_are_recorded(self):
        board = self.board(); base = W.conversion('4142', '26070', Decimal('1'))*10
        DAY.record_actual(board, {'sell_luong': str(base*Decimal('.9'))})
        self.now += timedelta(seconds=1)
        DAY.record_actual(self.board(), {'sell_luong': str(base)})
        row = GoldActualCoefficientDay.objects.get()
        self.assertEqual(row.minimum, Decimal('-.1')); self.assertEqual(row.maximum, 0)
        self.assertEqual(row.average, Decimal('-.05'))

    def test_scheduler_records_both_metrics_without_browser_requests(self):
        from apps.pos import price_stream as stream
        class StopAfterOne:
            done = False
            def is_set(self): return self.done
            def wait(self, _): self.done = True
        with patch.object(W, 'snapshot', return_value=self.board()), patch.object(stream, 'close_old_connections'), patch('apps.pos.price_fixing.public_state', return_value={'market': self.market}):
            stream.day_loop(StopAfterOne())
        self.assertEqual(GoldReferenceDay.objects.get().count, 1)
        self.assertEqual(GoldActualCoefficientDay.objects.get().count, 1)
