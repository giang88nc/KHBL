import datetime as dt
from unittest.mock import MagicMock, patch
from django.test import SimpleTestCase
from django.utils import timezone
from apps.pos import deposit_stock as S, deposit_sms as SMS

class StockTests(SimpleTestCase):
    def row(self,pk,code='SP1',active=True):
        from tests.test_deposit_workspace import WorkspaceTests
        r=WorkspaceTests().appointment_row(dt.date(2026,10,20),state='ready' if active else 'delivered')
        r.update(TrnID=pk,items=[{'Mode':'stock','ProductCode':code,'ProductDesc':'Tên trong phiếu'}],stock_count=1)
        from apps.pos import deposit_workspace as W
        return W.classify([r])[0]
    def test_unique_codes_keep_all_receipts_and_live_status(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','ProductDesc':'Tên trên KK','Status':'S','GoldCode':'18K','PCheck':'X'}]
        rows=S.prepare([self.row('D1'),self.row('D2')],{},c)
        self.assertEqual(len(rows),1);self.assertEqual(len(rows[0]['receipts']),2)
        self.assertTrue(rows[0]['checked']);self.assertEqual(rows[0]['status'],'S');self.assertEqual(rows[0]['name'],'Tên trên KK')
        c.query.assert_called_once()
    def test_closed_receipt_keeps_held_sample_outside_sales_and_check_totals(self):
        row=self.row('D1',active=False)
        row.update(held_samples=[{'code':'M01','status':'held'}],sample_due=True,fulfilment='cancelled')
        c=MagicMock()
        c.query.return_value=[{'ProductCode':'M01','Status':'I'}]
        samples=S.sample_inventory([row],{'progress':'open','q':'m01'},c,{})
        self.assertEqual([(s['code'],s['status_kk'],s['due']) for s in samples],[('M01','I',True)])
        self.assertTrue(samples[0]['alert'])
        self.assertEqual(S.prepare([row],{},c),[])

    def test_held_samples_highlight_ready_and_cancelled_before_other_codes(self):
        from django.template.loader import render_to_string
        from django.core.paginator import Paginator
        rows=[]
        for stage,code in [('crafting','A'),('delivered','B'),('ready','C'),('cancelled','D')]:
            row=self.row('TDC'+code)
            row.update(held_samples=[{'code':code}],fulfilment=stage,sample_due=stage!='crafting')
            rows.append(row)
        c=MagicMock()
        samples=S.sample_inventory(rows,{'tab':'samples'},c,{})
        self.assertEqual([(s['code'],s['alert']) for s in samples],[('C',True),('D',True),('B',False),('A',False)])
        html=render_to_string('pos/_dat_coc_samples.html',{'tab':'samples','sample_inventory':samples,
                                                       'pager':Paginator(samples,50).get_page(1)})
        self.assertEqual(html.count('class="dc-held-alert"'),2)

    def test_inventory_filter_search_and_custom_exclusion(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','ProductDesc':'Nhẫn KK','Status':'O','GoldCode':'18K'}]
        r=self.row('D1');custom=self.row('D2','Khách đặt');custom['items'][0]['Mode']='new'
        self.assertEqual(len(S.prepare([r,custom],{'q':'SP1','inventory':'O'},c)),1)
        self.assertEqual(S.prepare([r],{'inventory':'I'},c),[])
        self.assertEqual(len(S.prepare([r],{'q':'Nhẫn KK'},c)),1)
    def test_promise_range_and_missing_kk_code(self):
        c=MagicMock();c.query.return_value=[]
        r=self.row('D1')
        self.assertEqual(S.prepare([r],{'end':dt.date(2026,10,19)},c),[])
        c.query.assert_not_called()
        self.assertEqual(S.prepare([r],{},c)[0]['status'],'?')
    def test_sent_summary_uses_sent_time_and_reminder_level(self):
        moment=timezone.make_aware(dt.datetime(2026,10,12,9,30))
        with patch('apps.oa.models.ZaloMessage.objects') as messages:
            messages.filter.return_value.order_by.return_value.values.return_value=[{'trn_id':'D1','source_status':'nhac3','sent_at':moment}]
            result=SMS.sent_summaries(['D1'])
            self.assertEqual(result['D1'],'12/10/2026 - Nhắc lần 3')
            self.assertEqual(messages.filter.call_args.kwargs['status__in'],('sent','delivered','seen'))
    def test_no_sent_message_does_not_invent_a_date(self):
        with patch('apps.oa.models.ZaloMessage.objects') as messages:
            messages.filter.return_value.order_by.return_value.values.return_value=[]
            self.assertEqual(SMS.sent_summaries(['D1']),{})

    def test_stock_fragment_empty_and_filter_render(self):
        from django.template.loader import render_to_string
        from django.core.paginator import Paginator
        from apps.pos.deposits import FilterForm
        from apps.pos.deposit_orders import TABS
        pager=Paginator([],30).get_page(1)
        html=render_to_string('pos/_dat_coc_stock.html',{'tab':'stock','tabs':TABS,'form':FilterForm(),'stock_rows':[],'stock_count':0,'pager':pager})
        self.assertIn('name="inventory"',html)
        self.assertIn('Không có mã hàng sẵn',html)
        self.assertIn('Mã có sẵn',html)

    def test_completed_inventory_i_is_released_but_s_is_not(self):
        c=MagicMock()
        for status,released in [('I',True),('S',False),('O',False)]:
            c.query.return_value=[{'ProductCode':'SP1','Status':status}]
            result=S.prepare([self.row('DONE',active=False)],{'progress':''},c)[0]
            self.assertEqual(result['released'],released)
            self.assertEqual(result['active_count'],0)

    def test_another_active_receipt_keeps_code_reserved(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','Status':'I'}]
        result=S.prepare([self.row('DONE',active=False),self.row('ACTIVE')],{'progress':''},c)[0]
        self.assertFalse(result['released'])
        self.assertEqual(result['active_count'],1)
        self.assertEqual(result['receipts'][0]['id'],'ACTIVE')
        self.assertTrue(result['receipts'][1]['released'])

    def test_filtered_out_active_receipt_still_keeps_code_reserved(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','Status':'I'}]
        result=S.prepare([self.row('DONE',active=False),self.row('ACTIVE')],{'progress':'delivered'},c)[0]
        self.assertEqual([r['id'] for r in result['receipts']],['DONE'])
        self.assertFalse(result['released'])
        self.assertEqual(result['active_count'],1)

    def test_released_code_rendered_red_struck_with_history(self):
        from django.template.loader import render_to_string
        from django.core.paginator import Paginator
        from apps.pos.deposits import FilterForm
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','Status':'I'}]
        rows=S.prepare([self.row('DONE',active=False)],{'progress':''},c)
        html=render_to_string('pos/_dat_coc_stock.html',{'tab':'stock','form':FilterForm({'tab':'stock','inventory':'I'}),'stock_rows':rows,'stock_count':1,'pager':Paginator(rows,30).get_page(1)})
        self.assertIn('dc-stock-code--released',html)
        self.assertIn('Chưa đặt · 1 phiếu lịch sử',html)
        self.assertIn('<th>Trạng thái</th>',html)
        self.assertIn('value="I" selected',html)

    def test_statistics_count_unique_codes_and_keep_released_separate(self):
        c=MagicMock();c.query.return_value=[
            {'ProductCode':'SP1','Status':'I','GoldCode':'18K','GroupName':'Cara'},
            {'ProductCode':'SP2','Status':'I','GoldCode':'24K','GroupName':'Dây'}]
        rows=S.prepare([self.row('A'),self.row('B'),self.row('C','SP2',active=False)],{'progress':''},c)
        stats=S.summarize(rows)
        self.assertEqual(stats['total'],{'count':2,'reserved':1,'released':1})
        self.assertEqual(stats['gold'][0],{'name':'18K','count':1,'reserved':1,'released':0})
        self.assertEqual(stats['groups'][1]['name'],'Dây')

    @patch.object(SMS, 'sent_summaries', return_value={})
    def test_listing_stats_cover_all_pages_and_page_has_50_codes(self, _sent):
        c=MagicMock();c.target='kk'
        rows=[self.row(str(n),'SP'+str(n)) for n in range(51)]
        c.query.return_value=[{'ProductCode':'SP'+str(n),'Status':'I','GoldCode':'18K','GroupName':'Cara'} for n in range(51)]
        with patch.object(S.W,'read_snapshot',return_value={'as_of':None}), patch.object(S.W,'prepare',return_value=rows), patch('apps.pos.deposit_operations.overlay',return_value=rows):
            result=S.listing(c,{},1)
        self.assertEqual(len(result['stock_rows']),50)
        self.assertEqual(result['stock_stats']['total']['count'],51)
        self.assertEqual(result['pager'].paginator.num_pages,2)

    def test_section_statistics_group_by_id_and_sort_by_gold_then_name(self):
        c=MagicMock();c.query.return_value=[
            {'ProductCode':'SP1','Status':'I','GoldCode':'18K','GroupName':'Bông','SectionID':'Z','SectionName':'CARA 18K'},
            {'ProductCode':'SP2','Status':'I','GoldCode':'24K','GroupName':'Bông','SectionID':'A','SectionName':'BÔNG 24K'},
            {'ProductCode':'SP3','Status':'I','GoldCode':'18K','GroupName':'Bông','SectionID':'Z','SectionName':'CARA 18K'}]
        rows=S.prepare([self.row('1'),self.row('2','SP2',active=False),self.row('3','SP3')],{'progress':''},c)
        stats=S.summarize(rows)
        self.assertEqual([(r['id'],r['name'],r['count']) for r in stats['sections']],[('Z','CARA 18K',2),('A','BÔNG 24K',1)])
        self.assertEqual(stats['sections'][1]['released'],1)
        self.assertEqual(sum(r['count'] for r in stats['sections']),stats['total']['count'])

    def test_sections_with_same_name_have_distinct_ids_and_unknown_bucket(self):
        rows=[{'gold':'18K','group':'Bông','active_count':1,'released':False,'section_id':sid,'section_name':name} for sid,name in [('2','BÔNG 18K'),('1','BÔNG 18K'),('','')]]
        sections=S.summarize(rows)['sections']
        self.assertEqual([r['id'] for r in sections],['1','2',''])
        self.assertEqual(sections[-1]['name'],'Chưa phân khu')

    def test_check_exact_code_excludes_partial_matches_and_keeps_other_holds(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','Status':'I'}]
        result=S.prepare([self.row('A'),self.row('B','SP10')],{'check_code':'sp1'},c)
        self.assertEqual([r['code'] for r in result],['SP1'])
        self.assertEqual(c.query.call_args.args[1],('SP1',))

    def test_check_popup_and_lookup_require_view_permission(self):
        from django.test import RequestFactory
        from django.core.exceptions import PermissionDenied
        from apps.pos import deposit_stock_check as C
        req=RequestFactory().get('/banle/dat-coc/kiem-hang/');req.user=MagicMock(is_authenticated=False,is_superuser=False)
        for view in (C.popup,C.lookup):
            with self.assertRaises(PermissionDenied):view(req)

    @patch.object(SMS, 'sent_summaries', return_value={})
    def test_default_progress_filters_list_and_statistics_to_four_open_stages(self, _sent):
        c=MagicMock();c.target='kk'
        rows=[]
        for n,stage in enumerate(('waiting','new','ordering','crafting','ready','shipping','partial','delivered','applied','cancelled')):
            r=self.row('D'+str(n),'SP'+str(n));r['fulfilment']=stage;r['active']=stage not in ('delivered','applied','cancelled');rows.append(r)
        c.query.return_value=[{'ProductCode':'SP'+str(n),'Status':'I','GoldCode':'18K'} for n in range(len(rows))]
        with patch.object(S.W,'read_snapshot',return_value={'as_of':None}),patch.object(S.W,'prepare',return_value=rows),patch('apps.pos.deposit_operations.overlay',return_value=rows):
            result=S.listing(c,{},1)
        self.assertEqual({r['code'] for r in result['stock_rows']},{'SP0','SP1','SP2','SP3','SP4'})
        self.assertEqual(result['stock_stats']['total']['count'],5)
        self.assertEqual(result['stock_count'],5)

    def test_default_omits_completed_reference_even_when_same_code_is_open(self):
        c=MagicMock();c.query.return_value=[{'ProductCode':'SP1','Status':'I'}]
        rows=S.prepare([self.row('DONE',active=False),self.row('OPEN')],{},c)
        self.assertEqual([r['id'] for r in rows[0]['receipts']],['OPEN'])

    @patch.object(SMS, 'sent_summaries', return_value={})
    def test_inventory_filter_controls_both_rows_and_stats(self, _sent):
        c=MagicMock();c.target='kk'
        rows=[self.row('D'+state,'SP'+state) for state in ('I','O','S')]
        c.query.return_value=[{'ProductCode':'SP'+state,'Status':state,'GoldCode':'18K'} for state in ('I','O','S')]
        with patch.object(S.W,'read_snapshot',return_value={'as_of':None}),patch.object(S.W,'prepare',return_value=rows),patch('apps.pos.deposit_operations.overlay',return_value=rows):
            all_rows=S.listing(c,{'progress':'open','inventory':''},1)
            only_s=S.listing(c,{'progress':'open','inventory':'S'},1)
        self.assertEqual({r['status'] for r in all_rows['stock_rows']},{'I','O','S'})
        self.assertEqual(all_rows['stock_stats']['total']['count'],3)
        self.assertEqual([r['status'] for r in only_s['stock_rows']],['S'])
        self.assertEqual(only_s['stock_stats']['total']['count'],1)
