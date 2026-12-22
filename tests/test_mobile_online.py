import datetime as dt
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, RequestFactory

from apps.pos import mobile_online as O
from apps.pos.models import MobileOrderMetadata


class OnlineLogicTests(SimpleTestCase):
    def test_dates_default_and_selected_days(self):
        self.assertEqual(O.dates({},dt.date(2026,10,4)),(dt.date(2026,10,1),dt.date(2026,10,4)))
        self.assertEqual(O.dates({'d1':'2026-10-02','d2':'2026-10-03'},dt.date(2026,10,4)),
                         (dt.date(2026,10,2),dt.date(2026,10,3)))

    def test_projection_upsert_preserves_mysql_operational_edits(self):
        from types import SimpleNamespace
        existing=MobileOrderMetadata(trn_id='T1',channel='online',social='Zalo',customer_hold=True,
            customer_hold_note='gọi sau',wedding=True,wedding_date=dt.date(2026,12,1),wedding_note='note',
            wedding_photo_requested=True,wedding_photo_reason='đã nhận')
        src={'TrnID':'T1','BillCode':'B1','TrnDate':dt.date(2026,10,2),'PayAmount':1200,'CustID':'C1','EmpID':'E1',
             'Status':'C','IsDel':'0','Desc3':'{}'}
        with patch.object(O.MobileOrderMetadata.objects,'filter',return_value=[existing]),patch.object(O.gateway,'pmv_read',return_value=[]),\
             patch.object(O.MobileOrderMetadata.objects,'bulk_create') as upsert:
            O._upsert_source([src])
        saved=upsert.call_args.args[0][0]
        self.assertEqual((saved.channel,saved.social,saved.customer_hold,saved.customer_hold_note),('online','Zalo',True,'gọi sau'))
        self.assertEqual((saved.wedding_date,saved.wedding_photo_requested,saved.wedding_photo_reason),
                         (dt.date(2026,12,1),True,'đã nhận'))


class OnlineViewTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_superuser('mobile-online-test',password='x')
        self.client.force_login(self.user)
        for tid,channel,wedding,wdate,photo,hold,pickup in [
            ('T1','online',False,None,None,True,False),
            ('T2','store',True,dt.date(2026,11,10),False,False,False),
            ('T3','store',True,None,None,False,False),
            ('T4','online',False,None,None,False,True),
        ]:
            MobileOrderMetadata.objects.create(trn_id=tid,bill_code=tid, trn_date=dt.date(2026,10,2),
                customer_name='Khách '+tid,phone='0901234567',employee_name='NV A',total=1000,channel=channel,
                wedding=wedding,wedding_date=wdate,wedding_photo_requested=photo,customer_hold=hold,pickup_confirmed=pickup)

    def test_wedding_photo_filter_skips_missing_wedding_date_but_counts(self):
        from apps.pmv.models import UserModuleAccess
        UserModuleAccess.objects.create(user=self.user,module='CHUYEN_KHOAN',can_view=True,can_edit=True)
        request=RequestFactory().get('/banle/mobile/online/',{'tab':'wedding','wedding_filter':'not_photo'});request.user=self.user;request.session={}
        with patch.object(O,'_sync_projection'):
            response=O.index(request)
        self.assertContains(response,'T2');self.assertNotContains(response,'T3')
        self.assertContains(response,'1 đơn cưới chưa có ngày cưới')

    def test_hold_default_and_delivered_state(self):
        from apps.pmv.models import UserModuleAccess
        UserModuleAccess.objects.create(user=self.user,module='CHUYEN_KHOAN',can_view=True,can_edit=True)
        request=RequestFactory().get('/banle/mobile/online/',{'tab':'hold'});request.user=self.user;request.session={}
        with patch.object(O,'_sync_projection'):
            response=O.index(request)
        self.assertContains(response,'T1');self.assertNotContains(response,'T4')
        request=RequestFactory().get('/banle/mobile/online/',{'tab':'hold','hold_state':'delivered'});request.user=self.user;request.session={}
        with patch.object(O,'_sync_projection'):
            response=O.index(request)
        self.assertContains(response,'T4');self.assertNotContains(response,'T1')

    def test_pickup_confirmation_persists_only_mysql(self):
        from apps.pmv.models import UserModuleAccess
        UserModuleAccess.objects.create(user=self.user,module='CHUYEN_KHOAN',can_view=True,can_edit=True)
        request=RequestFactory().post('/banle/mobile/online/T1/update/',{'mode':'pickup','confirmed':'1','reason':'khách đã nhận'});request.user=self.user;request.session={}
        with patch.object(O.gateway,'pmv_invoice_update') as pmv_write:
            response=O.update(request,'T1')
        self.assertContains(response,'Đã lưu thông tin')
        row=MobileOrderMetadata.objects.get(pk='T1')
        self.assertTrue(row.pickup_confirmed);self.assertEqual(row.pickup_reason,'khách đã nhận')
        pmv_write.assert_not_called()

    def test_wedding_without_date_cannot_set_photo(self):
        from apps.pmv.models import UserModuleAccess
        UserModuleAccess.objects.create(user=self.user,module='CHUYEN_KHOAN',can_view=True,can_edit=True)
        request=RequestFactory().post('/banle/mobile/online/T3/update/',{'mode':'wedding-photo','requested':'1'});request.user=self.user;request.session={}
        response=O.update(request,'T3')
        self.assertContains(response,'chưa có ngày cưới')
        self.assertIsNone(MobileOrderMetadata.objects.get(pk='T3').wedding_photo_requested)
