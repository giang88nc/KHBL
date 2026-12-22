import datetime as dt
from unittest.mock import patch
from django.core.cache import cache
from django.test import TestCase, RequestFactory
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from apps.pos import mobile_orders as M

def header(pk='TRC1',status='W',shop=''):
    return dict(TrnID=pk,BillCode='26-09-18-000001',TrnDate=dt.date(2026,9,18),TrnTime='10:00',
        Status=status,ShopID=shop,Description='{"notes":[],"promise":"2026-09-19"}',UserID_Upd='',
        TienCoc=1000,CashPay=800,CardPay=200,EmpID='E1',CustID='C1',CustName='Khách thử',Phone='0901234567',EmpName='NV thử')

class MobileOrderTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_superuser('orders-test',password='test')
        cache.clear()
        self.addCleanup(cache.clear)
        self.client_kk=self.enterContext(patch('apps.pmv.client.PmvClient')).return_value
        self.client_kk.target='kk'
        self.client_kk.query.side_effect=[[header(status='R')],[],[],[]]
        self.read=self.enterContext(patch.object(M,'read',return_value=[]))
        self.enterContext(patch('apps.pos.deposit_editor.price_context',return_value=({'rates':{}},'')))
    def request(self,method='get',params=None):
        r=getattr(RequestFactory(),method)('/banle/mobile/orders/',params or {})
        r.user=self.user;r.session={}
        return r
    def test_source_status_not_confused_with_delivery(self):
        self.assertTrue(M.decorate(header(status='C'))['delivered'])
        vendor=M.decorate(header(status='C',shop='SHOP'))
        self.assertFalse(vendor['delivered']);self.assertEqual(vendor['state_label'],'Đã sử dụng cọc')
        self.assertTrue(M.decorate(header())['split_ok'])
    def test_index_shared_kk_snapshot_and_no_write_controls(self):
        response=M.index(self.request())
        self.assertContains(response,'Khách thử');self.assertContains(response,'Chi tiết')
        self.assertNotContains(response,'Chờ kết nối')
        self.assertEqual(self.client_kk.query.call_count,4)
        for call in self.client_kk.query.call_args_list:self.assertTrue(call.args[0].startswith('SELECT'))
        self.client_kk.call.assert_not_called()
        self.assertNotContains(response,'hx-post')
    def test_detail_read_only(self):
        self.client_kk.query.side_effect=[[header(status='R')],[],[],[],[header(status='R')],[]]
        response=M.detail(self.request(),'TRC1')
        self.assertContains(response,'Thông tin phiếu 26-09-18-000001')
        self.assertContains(response,'Khách thử')
        self.assertNotContains(response,'hx-post')
        self.assertNotContains(response,'Lưu thông tin')
        for call in self.read.call_args_list+self.client_kk.query.call_args_list:
            self.assertTrue(call.args[0].startswith('SELECT'))
        self.client_kk.call.assert_not_called()
    def test_reject_post_before_database_access(self):
        with patch.object(M,'read') as read:
            self.assertEqual(M.index(self.request('post')).status_code,405)
            self.assertEqual(M.detail(self.request('post'),'TRC1').status_code,405)
            read.assert_not_called()
            self.client_kk.query.assert_not_called()
    def test_unavailable_is_not_empty_success(self):
        self.client_kk.query.side_effect=RuntimeError('offline')
        response=M.index(self.request())
        self.assertContains(response,'Chưa đọc được dữ liệu đặt hàng')
        self.assertNotContains(response,'Không có phiếu phù hợp')
    def test_search_parameterized_and_filters(self):
        r=self.request(params={'q':"%' OR 1=1",'mine':'1'})
        r.session={'mobile_employee':{'employee_pmv':'E1'}}
        other=dict(header(pk='TRC2',status='R'),EmpID='E2',CustName='Người khác')
        self.client_kk.query.side_effect=[[header(status='R'),other],[],[],[]]
        response=M.index(r)
        self.assertContains(response,'Không có phiếu phù hợp')
        for call in self.client_kk.query.call_args_list:
            self.assertNotIn('OR 1=1',call.args[0])
        r.GET=r.GET.copy()
        r.GET['q']=''
        response=M.index(r)
        self.assertContains(response,'Khách thử')
        self.assertNotContains(response,'Người khác')
    def test_permission_checked_before_read(self):
        with patch('apps.pos.quyen.chan',side_effect=PermissionDenied),patch.object(M,'read') as read:
            with self.assertRaises(PermissionDenied):M.index(self.request())
            read.assert_not_called()
            self.client_kk.query.assert_not_called()
