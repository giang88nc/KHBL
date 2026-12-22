"""Hourly fixes: actual boundary ticks, durable immutability and read-only UI state."""
import json
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase, RequestFactory

from apps.pos import price_hourly as H, price_world as W, price_stream, price_dashboard
from apps.pos.models import GoldReferenceHourlyFixing

VN = ZoneInfo('Asia/Ho_Chi_Minh')


class HourlyFixingTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 16, 16, 0, 2, tzinfo=VN)
        timer = patch('apps.pos.price_hourly.timezone.now', side_effect=lambda: self.now)
        timer.start(); self.addCleanup(timer.stop)
        cache.clear()

    def board(self, ask='4183.85', rate='26060', at=None):
        at = at or self.now
        return {'stale': False, 'quote': {'ok': True, 'source': 'OANDA', 'bid': str(Decimal(ask)-Decimal('.4')),
            'ask': ask, 'chp': '0.32', 'published_at': at.isoformat(), 'chart_at': at.isoformat(),
            'timestamp_basis': 'bid_ask_observed'}, 'fx': {'ok': True, 'stale': False, 'rate': rate,
            'basis': 'Eximbank · Bán CK', 'rate_field': 'TTSELLRT', 'published_at': self.now.isoformat()},
            'coefficient': '0.0136', 'points': []}

    def test_records_domestic_price_with_frozen_coefficient_and_actual_observation_times(self):
        at = self.now-timedelta(seconds=1)
        self.assertTrue(H.record(self.board(at=at)))
        fix = GoldReferenceHourlyFixing.objects.get()
        base = W.conversion('4183.85', '26060', Decimal('1'))*10
        expected = base*Decimal('1.0136')
        self.assertEqual(fix.slot_at.astimezone(VN), self.now.replace(second=0))
        self.assertEqual(fix.quote_at, at); self.assertEqual(fix.recorded_at, self.now)
        self.assertEqual(fix.usd, Decimal('4183.85'))
        self.assertEqual(fix.vnd_luong, expected.quantize(Decimal('.000001')))
        self.assertNotEqual(fix.vnd_luong, base.quantize(Decimal('.000001')))
        self.assertEqual(fix.basis['chp'],'0.32');self.assertEqual(fix.basis['coefficient'],'0.013600')
        self.assertEqual(Decimal(fix.basis['base_vnd_luong']),base)
        self.assertEqual(fix.basis['coefficient_policy'],W.COEFFICIENT_POLICY)
        self.assertEqual(fix.basis['side'], 'ask'); self.assertEqual(fix.basis['fx_field'], 'TTSELLRT')
        self.assertEqual(fix.basis['source'], 'OANDA')
        self.assertEqual(fix.basis['conversion_policy'], H.POLICY)
        state = H.public_state()
        self.assertEqual(state['latest']['vnd_display'], W.round_luong(expected))
        reference=W.make_board(self.board(at=at)['quote'],self.board(at=at)['fx'],mode='auto')
        self.assertEqual(state['latest']['vnd_display'],reference['rows'][0]['sell_display']*1000)
        self.assertEqual(state['status'], 'recorded'); self.assertIsNone(state['deltas'])

    def test_freezes_source_coefficient_and_ignores_later_live_or_manual_values(self):
        board=self.board();board['coefficient']='0.5';H.record(board)
        first=H.public_state()['latest'];self.assertEqual(first['coefficient'],'0.013600')
        self.now+=timedelta(seconds=1);cache.clear()
        changed=self.board('4190');changed['quote']['chp']='-0.32'
        self.assertFalse(H.record(changed))
        after=H.public_state()['latest']
        self.assertEqual(after,first)

    def test_missing_or_invalid_chp_does_not_save_fallback_base_as_real_coefficient(self):
        for value in [None,'NaN','bad','999999999']:
            board=self.board();board['quote']['chp']=value
            with self.subTest(chp=value):self.assertFalse(H.record(board))
        self.assertFalse(GoldReferenceHourlyFixing.objects.exists())

    def test_legacy_pure_fix_is_not_recomputed_or_compared_to_domestic_vnd(self):
        slot=self.now.replace(second=0)
        base=W.conversion('4183.85','26060',Decimal('1'))*10
        old=GoldReferenceHourlyFixing.objects.create(slot_at=slot,quote_at=self.now,recorded_at=self.now,
            usd='4183.85',fx='26060',vnd_luong=base,basis={'conversion_policy':'pure-luong:v1'})
        initial=H.public_state()['latest']
        self.assertEqual(initial['price_kind'],'pure');self.assertIsNone(initial['coefficient'])
        self.now+=timedelta(hours=1);H.record(self.board('4184.85'))
        state=H.public_state()
        self.assertEqual(state['latest']['price_kind'],'domestic')
        self.assertEqual(state['deltas']['usd']['direction'],'up')
        self.assertIsNone(state['deltas']['vnd_luong'])
        old.refresh_from_db()
        self.assertEqual(old.basis,{'conversion_policy':'pure-luong:v1'})
        self.assertEqual(old.vnd_luong,base.quantize(Decimal('.000001')))

    def test_repeated_tick_other_process_and_fx_changes_never_replace_a_fix(self):
        H.record(self.board()); first = GoldReferenceHourlyFixing.objects.get()
        with self.assertNumQueries(0): self.assertFalse(H.record(self.board()))
        self.now += timedelta(seconds=1); cache.clear()
        changed = self.board('4190', '26100'); changed['coefficient'] = '.4'
        self.assertFalse(H.record(changed))
        latest = GoldReferenceHourlyFixing.objects.get()
        self.assertEqual(latest.usd, first.usd); self.assertEqual(latest.fx, first.fx)
        self.assertEqual(latest.quote_at, first.quote_at); self.assertEqual(latest.vnd_luong, first.vnd_luong)

    def test_no_late_backfill_and_no_queries_outside_boundary_minute(self):
        for minute, second in [(1,0), (30,0), (59,59)]:
            self.now = self.now.replace(minute=minute, second=second)
            with self.assertNumQueries(0): self.assertFalse(H.record(self.board()))
        self.assertFalse(GoldReferenceHourlyFixing.objects.exists())

    def test_previous_hour_tick_cannot_be_saved_as_this_hour(self):
        at = self.now.replace(second=0)-timedelta(microseconds=1)
        self.assertFalse(H.record(self.board(at=at)))
        self.assertTrue(H.record(self.board()))

    def test_first_valid_tick_can_arrive_later_in_the_boundary_minute(self):
        self.now = self.now.replace(second=45)
        self.assertTrue(H.record(self.board()))
        fix = GoldReferenceHourlyFixing.objects.get()
        self.assertEqual(fix.slot_at.astimezone(VN).minute, 0)
        self.assertEqual(fix.recorded_at.astimezone(VN).second, 45)

    def test_stale_closed_failed_future_or_unusable_source_never_creates_fix(self):
        cases=[]
        for key,value in [('ok',False),('market_closed',True),('ask','NaN'),('ask','0'),('bid',None),
                          ('chart_at',(self.now-timedelta(seconds=31)).isoformat())]:
            board=self.board();board['quote'][key]=value;cases.append(board)
        for key,value in [('usable',False),('stale',True),('rate',None),('rate','0'),('rate','NaN')]:
            board=self.board();board['fx'][key]=value;cases.append(board)
        cases += [self.board(at=self.now+timedelta(seconds=1)),
                  self.board(at=self.now-timedelta(seconds=31)),{**self.board(),'stale':True}]
        for board in cases:
            with self.subTest(board=board): self.assertFalse(H.record(board))
        self.assertFalse(GoldReferenceHourlyFixing.objects.exists())

    def test_saved_sessions_have_independent_usd_and_vnd_directions(self):
        H.record(self.board('4000','26060'))
        self.now += timedelta(hours=1);H.record(self.board('4001','25000'))
        state=H.public_state()
        self.assertEqual(state['deltas']['usd']['direction'],'up')
        self.assertEqual(state['deltas']['usd']['value'],'1.000000')
        self.assertEqual(state['deltas']['vnd_luong']['direction'],'down')
        self.assertEqual(datetime.fromisoformat(state['previous']['slot_at']).astimezone(VN).hour,16)
        self.now += timedelta(hours=1);H.record(self.board('4001','25000'))
        state=H.public_state()
        self.assertEqual(state['deltas']['usd']['direction'],'flat')
        self.assertEqual(state['deltas']['vnd_luong']['direction'],'flat')

    def test_latest_two_hours_survive_cache_clear_and_midnight(self):
        self.now=self.now.replace(hour=23);H.record(self.board('4183'))
        self.now+=timedelta(hours=1);H.record(self.board('4182'))
        cache.clear();state=H.public_state()
        self.assertEqual(state['latest']['slot_at'], self.now.replace(second=0).astimezone(ZoneInfo('UTC')).isoformat())
        self.assertEqual(state['deltas']['usd']['direction'],'down')
        self.assertEqual(GoldReferenceHourlyFixing.objects.count(),2)

    def test_missing_hour_is_not_fabricated_and_previous_means_previous_saved_session(self):
        H.record(self.board())
        self.now+=timedelta(hours=2);H.record(self.board('4184'))
        state=H.public_state()
        self.assertEqual(GoldReferenceHourlyFixing.objects.count(),2)
        prior=datetime.fromisoformat(state['previous']['slot_at'])
        latest=datetime.fromisoformat(state['latest']['slot_at'])
        self.assertEqual(latest-prior,timedelta(hours=2))
        self.assertEqual(state['deltas']['usd']['direction'],'up')

    def test_empty_state_schedules_next_hour_without_writing_prices(self):
        self.now=self.now.replace(minute=33)
        state=H.public_state()
        self.assertIsNone(state['latest']);self.assertEqual(state['status'],'scheduled')
        self.assertEqual(datetime.fromisoformat(state['next_slot_at']).hour,17)
        self.assertFalse(GoldReferenceHourlyFixing.objects.exists())
        self.now=self.now.replace(hour=17,minute=0,second=0)
        self.assertEqual(H.public_state()['status'],'waiting')

    def test_old_saved_fix_is_retained_but_marks_a_missed_hour(self):
        H.record(self.board());self.now+=timedelta(hours=1,minutes=3)
        state=H.public_state()
        self.assertEqual(state['status'],'missing')
        self.assertEqual(datetime.fromisoformat(state['latest']['slot_at']).astimezone(VN).hour,16)
        self.assertEqual(GoldReferenceHourlyFixing.objects.count(),1)

    def test_background_collector_records_hourly_without_any_browser(self):
        class StopAfterOne:
            done=False
            def is_set(self):return self.done
            def wait(self,_):self.done=True
        with patch.object(W,'snapshot',return_value=self.board()),patch.object(price_stream,'close_old_connections'), \
             patch.object(price_stream.DAY,'record'),patch.object(price_stream.DAY,'record_actual'):
            price_stream.day_loop(StopAfterOne())
        self.assertEqual(GoldReferenceHourlyFixing.objects.count(),1)

    def test_world_api_returns_saved_fix_unchanged_for_manual_coefficients(self):
        H.record(self.board());self.now+=timedelta(seconds=1)
        original=self.board('4190')
        saved=[]
        for coefficient in ['0','0.5']:
            request=RequestFactory().get('/banle/bang-gia/world-data/',{'mode':'manual','coefficient':coefficient})
            request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
            with patch.object(W,'snapshot',return_value=original), \
                 patch('apps.pos.price_fixing.public_state',return_value={'market':None}):
                response=price_dashboard.world_data(request)
            self.assertEqual(response.status_code,200)
            saved.append(json.loads(response.content)['hourly'])
        self.assertEqual(saved[0],saved[1]);self.assertEqual(saved[0]['latest']['usd'],'4183.850000')
        self.assertEqual(GoldReferenceHourlyFixing.objects.count(),1)
