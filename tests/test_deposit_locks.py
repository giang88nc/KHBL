"""Không cập nhật phiếu đã khóa, kể cả khi nhân viên còn giữ popup cũ."""
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.pos import deposit_operations as ops, deposit_photos, deposit_money
from apps.pos.deposit_models import DepositOrderState, DepositEvent
from tests import test_deposit_editing


class ReceiptLockTests(TestCase):
    def setUp(self):
        test_deposit_editing.RestrictedEditorTests.setUp(self)
        client = patch.object(ops,'PmvClient',return_value=self.c)
        client.start()
        self.addCleanup(client.stop)
        self.state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',fulfilment='ready')
        self.view=reverse('pos:dat_coc_popup',args=['TDC001','view'])
        self.photos=reverse('pos:dat_coc_photos_edit',args=['TDC001'])

    def test_view_and_preview_show_verified_application_without_writing(self):
        self.h.update(Status='C',CashPay=self.h['TienCoc'])
        money={'h':self.h,'links':[{'TrnID':'INV','Status':'C','invoice_bill_code':'26-10-11-000001'}],
               'changes':[],'confirmed':True,'settlement_valid':True,'applied':True}
        with patch.object(deposit_money,'financial',return_value=money):
            for query in ({},{'print':'1'}):
                response=self.client.get(self.view,query)
                work=response.context['work']
                self.assertEqual(work['fulfilment'],'applied')
                self.assertTrue(work['locked'])
                self.assertTrue(work['money_confirmed'])
                self.assertFalse(work['can_apply'])
        self.state.refresh_from_db()
        self.assertEqual(self.state.fulfilment,'ready')
        self.assertFalse(DepositEvent.objects.exists())
        self.c.call.assert_not_called()

    def test_terminal_state_cannot_be_reopened_by_any_popup(self):
        urls=[self.url,self.photos,reverse('pos:dat_coc_xoa',args=['TDC001']),
              reverse('pos:dat_coc_popup',args=['TDC001','delete'])]
        urls.extend(reverse('pos:dat_coc_operation',args=['TDC001',kind])
                    for kind in ('contact','progress','cancel','hold','release','quote'))
        self.state.item_signature='old-version'
        for progress in ('delivered','applied'):
            self.state.fulfilment=progress
            self.state.save()
            work=self.client.get(self.view).context['work']
            self.assertTrue(work['locked'])
            self.assertEqual(work['fulfilment'],progress)
            self.assertEqual(bool(work['history_warning']),progress=='applied')
            for url in urls:
                with self.subTest(progress=progress,url=url):
                    self.assertContains(self.client.get(url),'chỉ xem, không cập nhật thêm')
                    self.assertContains(self.client.post(url,{}),'chỉ xem, không cập nhật thêm')
            with patch('apps.pos.views._passcode_dung',return_value=True) as verify:
                response=self.client.post(reverse('pos:dat_coc_unlock',args=['TDC001']),{'passcode':'correct'})
                self.assertEqual(response.status_code,400)
                self.assertIn('đã hoàn thành',response.json()['error'])
                verify.assert_not_called()
        self.assertFalse(DepositEvent.objects.exists())
        self.c.call.assert_not_called()

    def test_draft_link_added_during_update_stops_photos_and_contact(self):
        contact=reverse('pos:dat_coc_operation',args=['TDC001','contact'])
        data={'employee':'NV1','result':'notified','promise':'2026-09-21','note':'Đã báo'}
        for url,fields in ((self.photos,{}),(contact,data)):
            self.c.query.side_effect=None
            token=self.client.get(url).context['token']
            self.c.query.side_effect=[[],[{'TrnID':'INV'}]]
            with patch.object(deposit_photos,'save') as save:
                response=self.client.post(url,{'token':token,**fields})
                self.assertContains(response,'liên kết HĐ PMV')
                save.assert_not_called()
        self.assertFalse(DepositEvent.objects.exists())
        self.c.call.assert_not_called()
