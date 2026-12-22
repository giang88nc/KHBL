from unittest.mock import MagicMock,patch
from django.test import SimpleTestCase
from django.core.cache import cache
from django.template.loader import render_to_string
from apps.pos import deposit_tab_badges as B,deposit_workspace as W


class TabBadgeTests(SimpleTestCase):
    def setUp(self):cache.clear()
    def test_message_page_cache_miss_never_waits_for_kk(self):
        c = MagicMock(target='kk')
        with patch.object(W, 'read_snapshot') as snapshot:
            self.assertIsNone(B.counts(c, cache_only=True))
            snapshot.assert_not_called()
        self.assertEqual(B.counts(c, []), B.counts(c, cache_only=True))
        c.query.assert_not_called()
    def row(self,state,codes=(),applied=False):
        return {'fulfilment':state,'application_applied':applied,'items':[{'Mode':'stock','ProductCode':code} for code in codes]}
    def test_counts_new_receipts_and_distinct_s_o_codes_only_in_open_orders(self):
        rows=[self.row('waiting',['SP1','SP2']),self.row('new',['sp1','SP3']),self.row('crafting',['SP4']),
              self.row('ready',['SP5']),self.row('delivered',['DONE']),self.row('cancelled',['CANCEL']),
              self.row('new',['APPLIED'],True)]
        c=MagicMock();c.query.return_value=[{'ProductCode':code,'Status':status} for code,status in [('SP1','S'),('sp1','S'),('SP2','O'),('SP3','I'),('SP4','S'),('SP5','?')]]
        self.assertEqual(B.calculate(rows,c),{'new':2,'stock':3,'samples':0,'sample_alerts':0})
        self.assertEqual(set(c.query.call_args.args[1]),{'sp1','sp2','sp3','sp4','sp5'})
    def test_empty_has_zero_without_inventory_query(self):
        c=MagicMock();self.assertEqual(B.calculate([],c),{'new':0,'stock':0,'samples':0,'sample_alerts':0});c.query.assert_not_called()
    def test_all_held_codes_count_once_and_only_ready_or_cancelled_alert(self):
        c=MagicMock(target='kk')
        rows=[dict(self.row(stage),held_samples=[{'code':code} for code in codes],stock_statuses={})
              for stage,codes in [('ready',['M01',' M02 ']),('cancelled',['m01','M03']),
                                  ('crafting',['M04']),('delivered',['M05']),('new',[])]]
        self.assertEqual(B.counts(c,rows),{'new':1,'stock':0,'samples':5,'sample_alerts':3})
        html=render_to_string('pos/_dat_coc_async_badges.html',{'tab_badges':B.counts(c,cache_only=True)})
        self.assertIn('dc-message-samples-badge',html)
        self.assertIn('dc-tab-count--samples is-alert',html)
        self.assertIn('3 mã chưa trả kho',html)
        self.assertIn('>5</span>',html)
        for row in rows[:2]:row['held_samples']=[]
        W.invalidate('kk')
        result=B.counts(c,rows)
        self.assertEqual((result['samples'],result['sample_alerts']),(2,0))
        self.assertNotIn('is-alert',render_to_string('pos/_dat_coc_tab_count.html',{'key':'samples','tab_badges':result}))
        c.query.assert_not_called()
    def test_cache_refresh_and_invalidation(self):
        c=MagicMock();c.target='kk'
        with patch.object(B,'calculate',return_value={'new':2,'stock':3}) as calc:
            self.assertEqual(B.counts(c,[]),{'new':2,'stock':3})
            B.counts(c,[]);self.assertEqual(calc.call_count,1)
            B.counts(c,[],refresh=True);self.assertEqual(calc.call_count,2)
            W.invalidate('kk');B.counts(c,[]);self.assertEqual(calc.call_count,3)
    def test_only_requested_tabs_render_badges_including_zero(self):
        for key,expected in [('new','>0</span>'),('stock','>3</span>'),('samples','>0</span>'),('ready','')]:
            html=render_to_string('pos/_dat_coc_tab_count.html',{'key':key,'tab_badges':{'new':0,'stock':3,'samples':0}})
            if expected:self.assertIn(expected,html)
            else:self.assertEqual(html.strip(),'')
