"""Reference board: genuine Bid/Ask, editable domestic coefficient, OANDA chp, pure troy conversion, cache and freshness."""
import json
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase,RequestFactory,override_settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from apps.pos import price_world as W,price_dashboard as D


def raw(ask='4161.41',bid='4160.94',stamp=None):
    at=stamp or timezone.now()
    try:
        last=(Decimal(ask)+Decimal(bid))/2
        if not last.is_finite():last=Decimal('4161')
        change=last-Decimal('4170.695')
        percent=change/Decimal('4170.695')*100
    except Exception:
        last=Decimal('4161');change=last-Decimal('4170.695');percent=Decimal('0')
    return json.dumps({'values':{'bid':bid,'ask':ask,'lp':str(last),'lp_time':int(at.timestamp()),
        'prev_close_price':'4170.695','open_price':'4170.220','high_price':'5000','low_price':'3000',
        'ch':str(change),'chp':str(percent),'update_mode':'streaming','currency_code':'USD'},
        'bid_ask_observed_at':at.isoformat()})



def fx():
    return {'rate':'26090.0000','ok':True,'stale':False,'basis':'Eximbank · Bán CK','rate_field':'TTSELLRT','variant':'USD (50-100)','source':'Eximbank',
            'published_at':timezone.now().isoformat(),'quote_number':11,'branch':'Hội sở (1000)'}


class WorldTests(SimpleTestCase):
    def setUp(self):
        state=patch('apps.pos.price_fixing.public_state',return_value={'latest':None,'slots':[],'market':None})
        state.start();self.addCleanup(state.stop)
        day=patch('apps.pos.price_intraday.public_state',return_value={'count':0,'minimum':None,'maximum':None,'average':None})
        day.start();self.addCleanup(day.stop)
        hourly=patch('apps.pos.price_hourly.public_state',return_value={'latest':None,'previous':None,'deltas':None,'status':'scheduled'})
        hourly.start();self.addCleanup(hourly.stop)
        W.close_transport();self.addCleanup(W.close_transport)
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        setting=override_settings(PRICE_WORLD_CACHE_DIR=tmp.name)
        setting.enable();self.addCleanup(setting.disable)

    def quote(self,ask='4161.41',bid='4160.94',stamp=None):
        return {**W.parse_quote(raw(ask,bid,stamp)),'ok':True,'error':''}

    def test_correct_platform_and_profile_with_true_bid_ask(self):
        q=W.parse_quote(raw('4161.413','4160.943'))
        self.assertEqual(q['ask'],'4161.413');self.assertEqual(q['bid'],'4160.943');self.assertEqual(q['spread'],'0.470')
        self.assertEqual(q['profile'],'spot');self.assertEqual(q['platform'],'OANDA')

    def test_either_stale_quote_clock_or_closed_session_stops_conversion(self):
        quote=self.quote()
        old=(timezone.now()-timedelta(seconds=31)).isoformat()
        for changed in ({'chart_at':old},{'published_at':old},{'market_closed':True}):
            board=W.make_board({**quote,**changed},fx())
            self.assertTrue(board['stale']);self.assertIsNone(board['rows'][0]['sell'])

    def test_quote_fields_survive_api_response_and_manual_coefficient_changes(self):
        quote=self.quote()
        for coefficient in ('0.02','0.05'):
            board=W.make_board(quote,fx(),coefficient=coefficient)
            self.assertEqual(board['source'],'OANDA')
            self.assertEqual(board['quote'],quote)
            self.assertEqual(board['quote']['previous_close'],'4170.695')
            self.assertEqual(board['quote']['change_basis'],'last')

    def test_exact_troy_units_and_rounding(self):
        self.assertEqual(W.conversion('311.034768','1000',Decimal('1')),Decimal('37500'))
        self.assertEqual(W.round_luong(Decimal('133235499')),133235000)
        self.assertEqual(W.round_luong(Decimal('133235500')),133236000)

    def test_rejects_nonfinite_inverted_spread_future_wrong_source(self):
        for value in [raw('NaN'),raw('-1'),raw('0'),raw('4100','4200'),raw(stamp=timezone.now()+timedelta(hours=1)),
                      '[[1,2,3]]',raw().replace('4170.695','0'),'{"ok":true}']:
            with self.subTest(value=value),self.assertRaises(ValueError):W.parse_quote(value)

    def test_reference_formula_uses_bid_for_buy_and_ask_for_sell(self):
        data=W.make_board(self.quote(),fx())
        a,b=data['rows']
        self.assertEqual(data['coefficient'],'0.02')
        self.assertEqual([a['code'],b['code']],['9999','999'])
        self.assertEqual((a['buy'],a['sell']),(133502081,133517160))
        self.assertEqual((b['buy'],b['sell']),(133381917,133396983))
        self.assertEqual((a['buy_display'],a['sell_display']),(133502,133517))
        self.assertEqual(data['world_sell'],130886087)
        self.assertEqual(a['purity'],'0.9999');self.assertEqual(b['purity'],'0.999')

    def test_confirmed_user_formula_x_times_one_plus_coefficient(self):
        data=W.make_board(self.quote('4142','4142'),{**fx(),'rate':'26070'})
        a,b=data['rows']
        self.assertEqual((a['buy'],a['sell']),(132792525,132792525))
        self.assertEqual(a['sell_display'],132793)
        self.assertEqual((data['base_buy'],data['base_sell']),(130188750,130188750))
        self.assertEqual(data['extra_sell'],2603775)
        self.assertEqual(data['coefficient'],'0.02')
        # 133.000 is a display example; x+y with y=USD*(1+k) was rejected.
        self.assertNotEqual(a['sell'],134413590)
        self.assertNotEqual(a['sell'],133000000)

    def test_pure_9999_retains_the_previous_unadjusted_example(self):
        data=W.make_board(self.quote('4143.52','4143.52'),{**fx(),'rate':'26100'})
        self.assertEqual(data['world_sell'],130373356)
        self.assertIn('31,1034768',data['formula']);self.assertIn('37,5',data['formula'])

    @override_settings(PRICE_WORLD_PREMIUM_PER_LUONG='25000000',PRICE_WORLD_999_OFFSET_DIFFERENCE='62190.74',PRICE_WORLD_COEFFICIENT='0.2297')
    def test_legacy_settings_cannot_override_requested_coefficient(self):
        data=W.make_board(self.quote(),fx(),coefficient='0.01')
        self.assertEqual(data['coefficient'],'0.01')
        self.assertEqual(data['coefficient_mode'],'manual')

    def test_999_ratio_uses_unrounded_reference_value(self):
        for ask,bid in [('4162.75','4162.33'),('4161.88','4161.49'),('4161.41','4160.94')]:
            for rate in ['26090','26100']:
                data=W.make_board(self.quote(ask,bid),{**fx(),'rate':rate})
                a,b=data['rows']
                for field,usd in [('buy',bid),('sell',ask)]:
                    expected=Decimal(usd)*Decimal(rate)/Decimal('31.1034768')*Decimal('37.50')*Decimal('1.02')*Decimal('.999')/Decimal('.9999')
                    expected=int(expected.quantize(Decimal('1'),rounding='ROUND_HALF_UP'))
                    self.assertEqual(b[field],expected)
                    self.assertNotEqual(a[field]-b[field],200000)
                    self.assertLessEqual(abs(Decimal(b[field+'_display'])*1000-b[field]),500)
                self.assertEqual(b['spread'],b['sell']-b['buy'])

    def test_zero_coefficient_matches_base_and_custom_coefficient_changes_both_sides(self):
        zero=W.make_board(self.quote(),fx(),coefficient='0')
        custom=W.make_board(self.quote(),fx(),coefficient='0.05')
        self.assertEqual(zero['rows'][0]['buy'],zero['base_buy'])
        self.assertEqual(zero['rows'][0]['sell'],zero['base_sell'])
        self.assertGreater(custom['rows'][0]['buy'],zero['rows'][0]['buy'])
        self.assertEqual(custom['base_buy'],zero['base_buy'])
        self.assertEqual(custom['spot'],zero['spot'])

    def test_bad_coefficients_are_rejected_before_upstream_fetch(self):
        factory=RequestFactory()
        for value in ['NaN','Infinity','-1.01','1.01','0.0200001','x','9'*100]:
            request=factory.get('/world-data/',{'coefficient':value})
            request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
            with patch.object(W,'snapshot') as read:
                response=D.world_data(request)
            self.assertEqual(response.status_code,400);read.assert_not_called()
        with self.assertRaises(ValueError):W.make_board(self.quote(),fx(),mode='bad')

    def test_per_request_parameters_do_not_pollute_shared_snapshot(self):
        original={**W.make_board(self.quote(),fx()),'points':[]}
        factory=RequestFactory()
        for coefficient in ['0.05','0','0.02']:
            request=factory.get('/world-data/',{'coefficient':coefficient})
            request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
            with patch.object(W,'snapshot',return_value=original):
                response=D.world_data(request)
            result=json.loads(response.content)
            self.assertEqual(result['coefficient'],coefficient)
            self.assertEqual(original['coefficient'],'0.02')
            self.assertEqual(original['rows'][0]['sell'],133517160)

    def test_domestic_difference_uses_real_local_sell_and_same_fineness_world(self):
        data=W.make_board(self.quote(),fx())
        request=RequestFactory().get('/world-data/')
        request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        state={'latest':{'usd':4142,'vnd_thousand':132793},'slots':[],
               'market':{'sell_luong':'135000000','source':'Kim Hạnh 2 · 9999','updated_at':'2026-10-15'}}
        with patch.object(W,'snapshot',return_value=data),patch('apps.pos.price_fixing.public_state',return_value=state):
            result=json.loads(D.world_data(request).content)
        self.assertEqual(result['differences']['reference_world']['thousand'],2618)
        self.assertEqual(result['differences']['local_reference']['thousand'],1483)
        with patch.object(W,'snapshot',return_value={**data,'stale':True}),patch('apps.pos.price_fixing.public_state',return_value=state):
            result=json.loads(D.world_data(request).content)
        self.assertIsNone(result['differences']['reference_world']);self.assertIsNone(result['differences']['local_reference'])

    def test_actual_premium_uses_raw_world_ask_without_trend_adjustment(self):
        quote = self.quote('4142', '4141.5'); bank = {**fx(), 'rate': '26070'}
        market = {'sell_luong': '150000000', 'updated_at': '2026-10-16 08:15:00'}
        board = W.make_board(quote, bank, coefficient='0.03')
        actual = D.actual_market_coefficient(board, market)
        raw_world = Decimal('4142') * Decimal('26070') / Decimal('31.1034768') * Decimal('37.5')
        from decimal import ROUND_HALF_UP
        expected = (Decimal('150000000') / raw_world - 1).quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
        self.assertEqual(Decimal(actual['value']), expected)
        self.assertEqual(Decimal(actual['percent']), expected * 100)
        self.assertEqual(Decimal(actual['world_sell']), raw_world)
        self.assertEqual(actual['local_sell_display'], 150000)
        self.assertEqual(actual['world_sell_display'], 130189)
        self.assertEqual(actual['local_at'], '2026-10-16T08:15:00+07:00')
        self.assertGreater(expected, Decimal('.03'))  # Measured premium must not be capped at trend limits.
        self.assertEqual(actual['status'], 'ready')

    def test_actual_premium_is_independent_of_manual_or_auto_trend_mode(self):
        request = RequestFactory().get('/world-data/')
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
        original = {**W.make_board(self.quote(), fx()), 'points': []}
        state = {'market': {'sell_luong': '150000000', 'updated_at': '2026-10-16'}}
        results = []
        for mode, coefficient in [('manual', '0'), ('manual', '0.20'), ('auto', '0.02')]:
            request.GET = request.GET.copy(); request.GET.update(mode=mode, coefficient=coefficient)
            with patch.object(W, 'snapshot', return_value=original), patch('apps.pos.price_fixing.public_state', return_value=state):
                results.append(json.loads(D.world_data(request).content))
        self.assertEqual(results[0]['actual_coefficient'], results[1]['actual_coefficient'])
        self.assertEqual(results[1]['actual_coefficient'], results[2]['actual_coefficient'])
        self.assertNotEqual(results[0]['rows'][0]['sell'], results[1]['rows'][0]['sell'])
        self.assertEqual(original['coefficient'], '0.02')

    def test_actual_premium_moves_with_local_sell_world_ask_and_fx(self):
        initial = W.make_board(self.quote(), fx())
        market = {'sell_luong': '150000000'}
        value = Decimal(D.actual_market_coefficient(initial, market)['value'])
        higher_local = D.actual_market_coefficient(initial, {'sell_luong': '151000000'})
        higher_ask = D.actual_market_coefficient(W.make_board(self.quote('4162.41', '4160.94'), fx()), market)
        higher_fx = D.actual_market_coefficient(W.make_board(self.quote(), {**fx(), 'rate': '26190'}), market)
        self.assertGreater(Decimal(higher_local['value']), value)
        self.assertLess(Decimal(higher_ask['value']), value)
        self.assertLess(Decimal(higher_fx['value']), value)

    def test_actual_premium_handles_negative_and_zero_without_clamping(self):
        board = W.make_board(self.quote(), fx())
        raw_world = W.conversion(board['quote']['ask'], board['fx']['rate'], Decimal('1')) * 10
        negative = D.actual_market_coefficient(board, {'sell_luong': str(raw_world * Decimal('.9'))})
        zero = D.actual_market_coefficient(board, {'sell_luong': str(raw_world)})
        self.assertEqual(negative['value'], '-0.100000')
        self.assertEqual(negative['percent'], '-10.0000')
        self.assertEqual(zero['value'], '0.000000')
        self.assertEqual(zero['percent'], '0.0000')

    def test_actual_premium_requires_current_usable_world_and_positive_local_sell(self):
        initial = W.make_board(self.quote(), fx())
        market = {'sell_luong': '150000000'}
        for state in [None, {'sell_luong': '0'}, {'sell_luong': '-10'}, {'sell_luong': 'NaN'}, {'sell_luong': None}]:
            result = D.actual_market_coefficient(initial, state)
            self.assertIsNone(result['value'])
            self.assertIn(result['status'], ('missing_local', 'invalid_local'))
        for board in [
            {**initial, 'stale': True},
            {**initial, 'quote': self.quote(stamp=timezone.now()-timedelta(seconds=31))},
            {**initial, 'fx': {**fx(), 'ok': False, 'usable': False}},
            {**initial, 'fx': {**fx(), 'rate': None}},
        ]:
            result = D.actual_market_coefficient(board, market)
            self.assertIsNone(result['value']); self.assertIsNone(result['world_sell_display'])
            self.assertEqual(result['status'], 'stale_world')
            self.assertEqual(result['local_sell_display'], 150000)

    def test_saved_local_price_invalidates_measured_premium_source_cache(self):
        from django.core.cache import cache
        from apps.pos import prices, price_fixing
        cache.set(price_fixing.STATE_KEY, {'market': {'sell_luong': 'old'}}, 30)
        prices.clear_price_cache()
        self.assertIsNone(cache.get(price_fixing.STATE_KEY))

    def test_auto_uses_direct_chp_value_without_percent_normalization_or_warmup(self):
        for chp,expected in [('12','-0.220000'),('-21','0.440000'),('0','0.020000'),
                             ('0.32','0.013600'),('-0.32','0.026400'),('0.43','0.011400'),('-0.43','0.028600'),
                             ('1','0.000000'),('1.5','-0.010000')]:
            with self.subTest(chp=chp):
                data=W.make_board({**self.quote(),'chp':chp},fx(),mode='auto',points=[])
                self.assertEqual(data['coefficient'],expected)
                self.assertEqual(data['auto_status'],'ready')
                self.assertEqual(data['coefficient_policy'],W.COEFFICIENT_POLICY)
                self.assertEqual(data['quote']['chp'],chp)

    def test_user_032_percent_uses_032_directly_before_applying_to_both_prices(self):
        quote={**self.quote('4183.85','4183.47'),'chp':'0.32'}
        board=W.make_board(quote,{**fx(),'rate':'26060'},mode='auto')
        # Business rule: displayed +0.32% supplies chp=0.32 directly.
        expected_h=Decimal('.02')*(1-Decimal('.32'))
        self.assertEqual(Decimal(board['coefficient']),expected_h)
        self.assertEqual(board['quote']['chp'],'0.32')
        self.assertEqual(expected_h,Decimal('.0136'))
        self.assertNotEqual(expected_h,Decimal('.02')*(1-Decimal('.0032')))
        self.assertNotEqual(expected_h,Decimal('.02')*(1-Decimal('.000032')))
        for field,side in [('buy','bid'),('sell','ask')]:
            expected=W.conversion(quote[side],'26060',Decimal('1'))*10*(1+expected_h)
            self.assertEqual(board['rows'][0][field],W.rounded(expected))
            self.assertEqual(board['rows'][0][field+'_display'],W.round_luong(expected)//1000)

    def test_auto_base_is_fixed_even_if_request_contains_another_coefficient(self):
        data=W.make_board({**self.quote(),'chp':'12'},fx(),mode='auto',coefficient='0.05')
        self.assertEqual(data['base_coefficient'],'0.02');self.assertEqual(data['coefficient'],'-0.220000')

    def test_auto_updates_both_sides_and_purity_from_unrounded_chp_formula(self):
        bank={**fx(),'rate':'26060'};quote={**self.quote(),'chp':'-21'}
        data=W.make_board(quote,bank,mode='auto')
        for row,ratio in [(data['rows'][0],Decimal('1')),(data['rows'][1],Decimal('.999')/Decimal('.9999'))]:
            for field,side in [('buy','bid'),('sell','ask')]:
                expected=Decimal(quote[side])*Decimal('26060')*Decimal('37.5')/Decimal('31.1034768')*Decimal('1.44')*ratio
                self.assertEqual(row[field],W.rounded(expected))
                self.assertEqual(row[field+'_display'],W.round_luong(expected)//1000)
        opposite=W.make_board({**quote,'chp':'12'},bank,mode='auto')
        self.assertLess(opposite['rows'][0]['buy'],data['rows'][0]['buy'])
        self.assertLess(opposite['rows'][0]['sell'],data['rows'][0]['sell'])
        self.assertEqual(opposite['base_sell'],data['base_sell'])
        self.assertEqual(opposite['spot'],data['spot'])

    def test_auto_no_longer_depends_on_tick_history(self):
        quote={**self.quote(),'chp':'12'}
        dirty=[{'bid':'NaN','ask':'0','quote_at':None}]
        for points in [None,[],dirty]:
            self.assertEqual(W.make_board(quote,fx(),mode='auto',points=points)['coefficient'],'-0.220000')

    def test_auto_reports_missing_or_invalid_chp_without_inventing_a_change(self):
        for value in [None,'NaN','Infinity','bad','-100','999999999']:
            data=W.make_board({**self.quote(),'chp':value},fx(),mode='auto')
            self.assertEqual(data['auto_status'],'missing_chp');self.assertEqual(data['coefficient'],'0.02')
        data=W.make_board({**self.quote(),'chp':'12'},{**fx(),'stale':True},mode='auto')
        self.assertEqual(data['auto_status'],'paused');self.assertIsNone(data['rows'][0]['sell'])

    def test_manual_coefficient_remains_independent_of_chp(self):
        for chp in ['12','-21']:
            data=W.make_board({**self.quote(),'chp':chp},fx(),mode='manual',coefficient='0.03')
            self.assertEqual(data['coefficient'],'0.03');self.assertEqual(data['coefficient_policy'],'manual')

    def test_only_changed_quote_side_changes_its_conversion(self):
        initial=W.make_board(self.quote(),fx())['rows'][0]
        bid_up=W.make_board(self.quote('4161.41','4161.04'),fx())['rows'][0]
        ask_up=W.make_board(self.quote('4161.51','4160.94'),fx())['rows'][0]
        self.assertGreater(bid_up['buy'],initial['buy']);self.assertEqual(bid_up['sell'],initial['sell'])
        self.assertGreater(ask_up['sell'],initial['sell']);self.assertEqual(ask_up['buy'],initial['buy'])

    def test_world_motion_pure_rows_use_troy_luong_and_fineness_without_any_coefficient(self):
        quote=self.quote('4183.85','4183.47');bank={**fx(),'rate':'26060'}
        baseline=None
        for mode,coefficient in [('auto','0.02'),('manual','0'),('manual','0.5')]:
            data=W.make_board(quote,bank,mode=mode,coefficient=coefficient)
            if baseline is None:baseline=data['pure_rows']
            else:self.assertEqual(data['pure_rows'],baseline)
            for row,purity in zip(data['pure_rows'],[Decimal('.9999'),Decimal('.999')]):
                for field,side in [('buy','bid'),('sell','ask')]:
                    expected=Decimal(quote[side])*Decimal('26060')*Decimal('37.5')/Decimal('31.1034768')*purity
                    self.assertEqual(row[field],W.rounded(expected))
                    self.assertEqual(row[field+'_display'],W.round_luong(expected)//1000)
                self.assertEqual(row['unit'],'1.000đ/lượng')
        self.assertNotEqual(baseline[0]['sell'],data['rows'][0]['sell'])
        stale=W.make_board(quote,{**bank,'stale':True})
        self.assertTrue(all(row['buy'] is None and row['sell'] is None for row in stale['pure_rows']))

    def test_world_tab_is_usd_times_bank_sell_only_in_vnd_per_oz(self):
        data=W.make_board(self.quote('4148.36','4147.67'),{**fx(),'rate':'26070'})
        self.assertEqual(data['spot']['buy'],108129757)
        self.assertEqual(data['spot']['sell'],108147745)
        self.assertEqual(data['spot']['buy_display'],108130)
        self.assertEqual(data['spot']['sell_display'],108148)
        self.assertEqual(data['spot']['unit'],'1.000đ/troy oz')
        self.assertEqual(data['rows'][0]['sell'],132996426)
        old=W.make_board(self.quote(stamp=timezone.now()-timedelta(minutes=2)),fx())
        self.assertIsNone(old['spot']['sell'])

    def test_missing_bid_pauses_conversion_even_with_a_fresh_ask(self):
        quote={**self.quote(),'bid':None}
        data=W.make_board(quote,fx())
        self.assertTrue(data['stale']);self.assertIsNone(data['world_sell'])
        self.assertTrue(all(r['buy'] is None and r['sell'] is None for r in data['rows']))

    def test_stale_quote_or_fx_pauses_conversion(self):
        old=timezone.now()-timedelta(minutes=2)
        for quote,f in [(self.quote(stamp=old),fx()),(self.quote(),{**fx(),'stale':True}),(self.quote(),{**fx(),'rate':None})]:
            data=W.make_board(quote,f)
            self.assertTrue(data['stale']);self.assertTrue(all(r['sell'] is None and r['buy'] is None for r in data['rows']))

    def test_cache_and_identical_quote_no_fake_point(self):
        q=self.quote();f=fx()
        with patch.object(W,'fetch_quote',return_value=q) as fetch,patch.object(W.price_exim,'snapshot',return_value=f):
            first=W.snapshot();second=W.snapshot();self.assertEqual(fetch.call_count,1)
            W.storage().delete(W.KEY);third=W.snapshot()
        self.assertEqual(len(third['points']),1);self.assertEqual(second['rows'],first['rows']);self.assertEqual(first['baseline'],third['baseline'])

    def test_source_failure_is_cached_to_avoid_repeated_upstream_calls(self):
        failed={'price':None,'ok':False,'error':'offline','published_at':None}
        with patch.object(W,'fetch_quote',return_value=failed) as fetch,patch.object(W.price_exim,'snapshot',return_value=fx()):
            first=W.snapshot();second=W.snapshot()
        self.assertEqual(fetch.call_count,1)
        self.assertTrue(first['stale']);self.assertTrue(second['stale'])
        self.assertTrue(all(r['sell'] is None for r in second['rows']))

    def test_changed_quote_appends_real_point(self):
        q=self.quote();new=self.quote('4171.41','4170.94',timezone.now()+timedelta(seconds=1))
        with patch.object(W,'fetch_quote',side_effect=[q,new]),patch.object(W.price_exim,'snapshot',return_value=fx()):
            first=W.snapshot();W.storage().delete(W.KEY);second=W.snapshot()
        self.assertEqual(len(second['points']),2);self.assertEqual(second['baseline'],first['baseline'])
        self.assertGreater(second['base_sell'],first['base_sell'])
        self.assertLess(Decimal(second['coefficient']),Decimal(first['coefficient']))
        # The direct-chp rule can offset an increase in the world quote.
        expected=W.conversion(new['ask'],fx()['rate'],Decimal('1'))*10*(1+Decimal(second['coefficient']))
        self.assertEqual(second['rows'][0]['sell'],W.rounded(expected))
        self.assertNotEqual(second['rows'][0]['sell'],first['rows'][0]['sell'])

    def test_fx_only_change_updates_conversion_not_xau_history(self):
        q=self.quote();f=fx()
        with patch.object(W,'fetch_quote',return_value=q),patch.object(W.price_exim,'snapshot',side_effect=[f,{**f,'rate':'26100'}]):
            first=W.snapshot();W.storage().delete(W.KEY);second=W.snapshot()
        self.assertEqual(len(second['points']),1);self.assertGreater(second['rows'][0]['sell'],first['rows'][0]['sell'])

    def test_bank_offline_keeps_recording_genuine_xau_chart(self):
        with patch.object(W,'fetch_quote',return_value=self.quote()),patch.object(W.price_exim,'snapshot',return_value={**fx(),'ok':False,'stale':True}):
            result=W.snapshot()
        self.assertTrue(result['stale']);self.assertEqual(len(result['points']),1)
        self.assertIsNone(result['rows'][0]['sell'])

    def test_failed_quote_keeps_last_values_without_fake_point(self):
        with patch.object(W,'fetch_quote',return_value=self.quote()),patch.object(W.price_exim,'snapshot',return_value=fx()):first=W.snapshot()
        W.storage().delete(W.KEY)
        with patch.object(W,'read_quote_body',side_effect=TimeoutError),patch.object(W.price_exim,'snapshot',return_value=fx()):failed=W.snapshot()
        self.assertFalse(failed['quote']['ok']);self.assertEqual(failed['points'],first['points']);self.assertEqual(failed['quote']['ask'],first['quote']['ask'])

    def test_backward_quote_time_is_rejected(self):
        last=self.quote()
        with patch.object(W,'read_quote_body') as fetch:
            fetch.return_value=raw(stamp=timezone.now()-timedelta(seconds=10)).encode()
            result=W.fetch_quote(last)
        self.assertFalse(result['ok']);self.assertEqual(result['ask'],last['ask'])

    def test_busy_worker_returns_prior_complete_board(self):
        @contextmanager
        def busy(directory):yield False
        previous={**W.make_board(self.quote(),fx()),'points':[]};W.storage().set(W.BOARD_KEY,previous,86400)
        with patch.object(W.price_fx,'fetch_lock',busy),patch.object(W,'read_quote_body') as fetch:result=W.snapshot()
        fetch.assert_not_called();self.assertEqual(result['rows'],previous['rows']);self.assertTrue(result['refreshing'])

    def test_transient_connection_reset_retries_without_inventing_quote(self):
        from urllib.error import URLError
        from unittest.mock import MagicMock
        response=raw().encode()
        with patch.object(W,'read_quote_body',side_effect=[URLError('reset'),response]) as read,patch.object(W.time,'sleep'):
            result=W.fetch_quote()
        self.assertEqual(read.call_count,2);self.assertTrue(result['ok']);self.assertEqual(result['ask'],'4161.41')

    def test_read_only_snapshot_never_waits_for_upstream(self):
        with patch.object(W,'fetch_quote') as quote,patch.object(W.price_exim,'snapshot') as bank:
            result=W.snapshot(refresh=False)
        quote.assert_not_called();bank.assert_not_called();self.assertTrue(result['stale'])

    def test_fresh_last_good_quote_survives_one_connection_failure(self):
        q={**self.quote(),'ok':False,'error':'reset'}
        data=W.make_board(q,fx())
        self.assertFalse(data['stale']);self.assertTrue(data['degraded']);self.assertIsNotNone(data['rows'][0]['sell'])
        q['published_at']=(timezone.now()-timedelta(seconds=31)).isoformat()
        self.assertTrue(W.make_board(q,fx())['stale'])

    def test_forced_collector_refresh_is_not_throttled_to_two_seconds_by_cache(self):
        with patch.object(W,'fetch_quote',return_value=self.quote()) as source,patch.object(W.price_exim,'snapshot',return_value=fx()):
            W.snapshot(force=True);W.snapshot(force=True)
        self.assertEqual(source.call_count,2)

    def test_stale_response_keeps_separate_last_good_board_for_reload(self):
        from datetime import datetime
        quote=self.quote()
        with patch.object(W,'fetch_quote',return_value=quote),patch.object(W.price_exim,'snapshot',return_value=fx()):
            first=W.snapshot(force=True)
        failed={**quote,'ok':False,'error':'reset'}
        future=datetime.fromisoformat(quote['published_at'])+timedelta(seconds=45)
        with patch.object(W.timezone,'now',return_value=future),patch.object(W,'fetch_quote',return_value=failed),patch.object(W.price_exim,'snapshot',return_value=fx()):
            paused=W.snapshot(force=True)
        self.assertTrue(paused['stale']);self.assertEqual(paused['last_good']['rows'],first['rows'])
        self.assertIsNone(paused['rows'][0]['sell'])

    def test_endpoint_permission_and_get_only(self):
        factory=RequestFactory();r=factory.get('/banle/bang-gia/world-data/');r.user=SimpleNamespace(is_authenticated=False,is_superuser=False)
        with patch.object(W,'snapshot') as source,self.assertRaises(PermissionDenied):D.world_data(r)
        source.assert_not_called();r.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        with patch.object(W,'snapshot',return_value={'rows':[]}):self.assertEqual(D.world_data(r).status_code,200)
        self.assertEqual(D.world_data(factory.post(r.path)).status_code,405)


    def test_corrupt_price_cache_recovers_without_reset_or_external_call_from_web(self):
        from pathlib import Path
        for key in (W.KEY,W.LAST_KEY,W.BOARD_KEY,W.GOOD_BOARD_KEY,
                    'xau:oanda:observed:v1:'+timezone.localdate().isoformat()):
            Path(W.storage()._key_to_file(key)).write_bytes(b'\x00'*128)
        with patch.object(W,'read_quote_body') as source:
            waiting=W.snapshot(refresh=False)
        source.assert_not_called();self.assertTrue(waiting['stale'])
        with patch.object(W,'read_quote_body',return_value=raw().encode()),patch.object(W.price_exim,'snapshot',return_value=fx()):
            recovered=W.snapshot(force=True)
        self.assertFalse(recovered['stale']);self.assertTrue(recovered['quote']['ok'])
        self.assertIsNotNone(W.snapshot(refresh=False)['rows'][0]['sell'])

    def test_confirmed_weekend_bank_rate_does_not_stop_live_oanda_conversion(self):
        bank={**fx(),'published_at':(timezone.now()-timedelta(days=3)).isoformat(),
              'carry_forward':True,'publication_old':True,'usable':True,'stale':False}
        board=W.make_board(self.quote(),bank,mode='auto')
        self.assertFalse(board['stale']);self.assertIsNotNone(board['rows'][0]['sell'])
        self.assertEqual(board['fx']['published_at'],bank['published_at'])
