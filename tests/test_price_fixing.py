from datetime import datetime,timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.test import TestCase
from django.core.cache import cache
from apps.pos import price_fixing as F,price_world as W
from apps.pos.models import GoldReferenceFixing,GoldReferenceSample

VN=ZoneInfo('Asia/Ho_Chi_Minh')


class FixingTests(TestCase):
    def setUp(self):
        self.now=datetime(2026,10,15,8,25,tzinfo=VN)
        clock=patch('apps.pos.price_world.timezone.now',return_value=self.now)
        clock.start();self.addCleanup(clock.stop)
        cache.clear()

    def board(self,now=None,ask='4142'):
        now=now or self.now
        q={'ok':True,'bid':str(Decimal(ask)-Decimal('.5')),'ask':ask,'published_at':now.isoformat()}
        fx={'ok':True,'stale':False,'rate':'26070'}
        return {'quote':q,'fx':fx,'stale':False,'points':[]}

    def seed(self,start,count=100,step=15,ask_step=Decimal('.001')):
        result=[]
        for i in range(count):
            at=start+timedelta(seconds=i*step);ask=Decimal('4142')+i*ask_step
            row=GoldReferenceSample.objects.create(day=at.date(),slot=f'{at.hour:02d}',bucket=at,quote_at=at,
                bid=ask-Decimal('.5'),ask=ask,fx=26070,coefficient=Decimal('.02'),
                sell=W.conversion(ask,26070,Decimal('1'))*10*Decimal('1.02'))
            result.append(row)
        return result

    def test_only_three_windows_and_exact_boundaries(self):
        for hour in [8,13,18]:
            self.assertIsNotNone(F.window(self.now.replace(hour=hour,minute=0)))
            self.assertIsNotNone(F.window(self.now.replace(hour=hour,minute=59)))
        for hour in [0,7,9,12,14,17,19,23]:
            with patch.object(W,'snapshot') as source:
                self.assertIsNone(F.collect_and_fix(self.now.replace(hour=hour)))
            source.assert_not_called()

    def test_stable_mix_saves_once_and_survives_later_quote_or_restart(self):
        self.seed(self.now.replace(minute=0))
        fixed=F.collect_and_fix(self.now,self.board())
        self.assertIsNotNone(fixed);self.assertEqual(fixed.day,self.now.date());self.assertEqual(fixed.slot,'08')
        self.assertEqual(fixed.usd,4143);self.assertGreaterEqual(fixed.sample_count,45)
        self.assertTrue(fixed.basis['algorithm'].startswith('mix-v1'))
        self.assertEqual(fixed.vnd_thousand,int((Decimal(fixed.basis['sell_vnd'])/1000).quantize(Decimal(1),rounding='ROUND_HALF_UP')))
        with patch.object(W,'snapshot') as source:
            again=F.collect_and_fix(self.now+timedelta(minutes=1))
        source.assert_not_called();self.assertEqual(again.pk,fixed.pk)
        self.assertEqual(GoldReferenceFixing.objects.count(),1)

    def test_collection_deduplicates_scheduler_bucket(self):
        F.collect_and_fix(self.now,self.board())
        F.collect_and_fix(self.now+timedelta(seconds=2),self.board())
        self.assertEqual(GoldReferenceSample.objects.count(),1)
        self.assertEqual(GoldReferenceFixing.objects.count(),0)

    def test_no_fix_before_twenty_minutes_or_with_too_few_samples(self):
        self.seed(self.now.replace(minute=0),count=50)
        self.assertIsNone(F.collect_and_fix(self.now.replace(minute=15),self.board(self.now.replace(minute=15))))
        self.assertIsNone(F.collect_and_fix(self.now,self.board()))
        self.assertEqual(GoldReferenceFixing.objects.count(),0)

    def test_no_stale_fx_quote_or_quote_from_other_window(self):
        for data in [{**self.board(),'stale':True},
                     {**self.board(),'fx':{'ok':False,'stale':True}},
                     self.board(self.now-timedelta(minutes=2)),self.board(self.now-timedelta(hours=1))]:
            self.assertIsNone(F.collect_and_fix(self.now,data))
        self.assertEqual(GoldReferenceSample.objects.count(),0)

    def test_final_minute_fallback_without_stability(self):
        now=self.now.replace(minute=59)
        rows=self.seed(self.now.replace(minute=55),count=16,ask_step=Decimal('2'))
        candidate=F.mix_candidate(rows,now,now.replace(minute=0),now.replace(hour=9,minute=0))
        self.assertIsNotNone(candidate);self.assertEqual(candidate[2],'window_end')
        with patch('apps.pos.price_world.timezone.now',return_value=now):
            fixed=F.collect_and_fix(now,self.board(now,'4174'))
        self.assertIsNotNone(fixed);self.assertEqual(fixed.reason,'window_end')

    def test_thin_or_unobserved_window_is_never_fabricated(self):
        now=self.now.replace(minute=59)
        self.assertIsNone(F.collect_and_fix(now,self.board(now)))
        self.assertIsNone(F.collect_and_fix(now.replace(hour=9,minute=0),self.board(now)))
        self.assertEqual(GoldReferenceFixing.objects.count(),0)

    def test_outlier_does_not_set_mix_target(self):
        rows=self.seed(self.now.replace(minute=0))
        outlier=rows[1];outlier.sell*=Decimal('1.5')
        candidate=F.mix_candidate(rows,self.now,self.now.replace(minute=0),self.now.replace(hour=9,minute=0))
        self.assertIsNotNone(candidate);self.assertNotEqual(candidate[0].id,outlier.id)
        self.assertLess(candidate[1],Decimal('140000000'))

    def test_quote_fetched_after_job_start_is_collected_with_fresh_clock(self):
        clock=[self.now]
        def fetch():
            clock[0]=self.now+timedelta(seconds=2)
            return self.board(self.now+timedelta(seconds=1))
        with patch('apps.pos.price_world.timezone.now',side_effect=lambda:clock[0]),patch.object(W,'snapshot',side_effect=fetch):
            F.collect_and_fix()
        self.assertEqual(GoldReferenceSample.objects.count(),1)

    def test_slow_fetch_crossing_window_end_cannot_close_outside_window(self):
        start=self.now.replace(minute=59,second=59);clock=[start]
        def fetch():
            clock[0]=start+timedelta(seconds=2)
            return self.board(start)
        with patch('apps.pos.price_world.timezone.now',side_effect=lambda:clock[0]),patch.object(W,'snapshot',side_effect=fetch):
            self.assertIsNone(F.collect_and_fix())
        self.assertEqual(GoldReferenceSample.objects.count(),0)

    def test_slots_and_days_can_each_store_their_own_fix(self):
        for slot in ['08','13','18']:
            GoldReferenceFixing.objects.create(day=self.now.date(),slot=slot,closed_at=self.now,quote_at=self.now,
                usd=4142,vnd_thousand=132793,reason='stable_mix',sample_count=80,basis={})
        self.assertEqual(GoldReferenceFixing.objects.count(),3)
