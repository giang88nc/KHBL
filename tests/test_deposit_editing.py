import datetime as dt
import json
from decimal import Decimal as Q
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from apps.pos import deposits as D, deposit_editing as X, deposit_editor as E, deposit_operations as OP
from apps.pos.deposit_models import DepositOrderState, DepositEvent, DepositStockHold, DepositMoneyOperation
from tests import test_deposits


class RestrictedEditorTests(TestCase):
    def setUp(self):
        test_deposits.DepositViewTests.setUp(self)
        self.h.update(ShopID='S1',CashPay=Q(0),CardPay=Q(0),Description=D.O.pack_description(dt.date(2026,9,20),[{'date':'2026-09-10','text':'Ghi chú đã lưu'}],Q('8000000')))
        self.items=[dict(ProductDesc='Nhẫn',ProductCode='',GoldCode='18K',SL=1,TotalWeight=Q('80.012345'),GoldWeight=Q('80.012345'),DiamondWeight=Q(0),TaskPrice=Q('100000'),Size='12',Notes='MA_DAT:Khách đặt | ')]
        self.c.query.side_effect=lambda sql,*args: [{'EmpID':'NV1','EmpName':'NV 1'},{'EmpID':'NV2','EmpName':'NV 2'}] if 'T_EMPLOYEE' in sql else [{'GoldCode':'18K','WeightUnit':'L','PriceUnit':'L'}] if 'I_GOLD' in sql else [{'factor':1}] if 'fun_GetHS' in sql else [{'GoldCcy':'18K','SellRate':8000}] if 'I_XRATE' in sql else []
        for p in [patch.object(D,'header',side_effect=lambda *a:dict(self.h)),patch.object(D,'lines',side_effect=lambda *a:[dict(i) for i in self.items]),
                  patch('apps.pmv.client.PmvClient',return_value=self.c),patch('apps.pmv.models.pmv_user_for_web_user',return_value=SimpleNamespace(user_id='U1',shop_id='S1'))]:
            p.start();self.addCleanup(p.stop)
        staff=patch('apps.pos.services.nhan_vien_ban',return_value=[{'EmpID':'NV1','EmpName':'NV 1'},{'EmpID':'NV2','EmpName':'NV 2'}]);staff.start();self.addCleanup(staff.stop)
        metadata=patch('apps.pmv.gateway.pmv_deposit_metadata',side_effect=lambda pk,expected,desired,**kw: self.h.update(Description=desired['Description'],EmpID=desired['EmpID']) or desired['Description']);metadata.start();self.addCleanup(metadata.stop)
        pc=patch('apps.pos.views._passcode_cua',return_value='own-passcode-hash');pc.start();self.addCleanup(pc.stop)
        self.url=reverse('pos:dat_coc_popup',args=['TDC001','edit'])

    def payload(self):
        response=self.client.get(self.url)
        self.assertEqual(response.status_code,200)
        self.assertIsNotNone(response.context['form'],response.content.decode())
        return {'token':response.context['token'],'editor_version':'2','description_format':'json','row_version':'3','money_format':'vi',
                'EmpID':'NV1','PromiseDate':'2026-09-20','NoteEntries':json.dumps(response.context['form'].initial['NoteEntries']),
                'Progress':response.context['form'].initial['Progress']},response

    def test_view_only_staff_can_unlock_with_own_passcode(self):
        from apps.pmv.models import UserModuleAccess
        self.user.is_superuser=False;self.user.save(update_fields=['is_superuser'])
        UserModuleAccess.objects.update_or_create(user=self.user,module='DAT_COC',defaults={'can_view':True,'can_edit':False})
        self.client.force_login(self.user)
        data,opened=self.payload()
        self.assertTrue(opened.context['can_unlock'])
        with patch('apps.pos.views._passcode_dung',return_value=True):
            response=self.client.post(reverse('pos:dat_coc_unlock',args=['TDC001']),{'token':data['token'],'passcode':'own'})
        self.assertEqual(response.status_code,200,response.content)
        lookup=reverse('pos:dat_coc_products')+'?sample=1&q=MAU1'
        grant={'receipt':'TDC001','token':data['token'],'edit_grant':response.json()['grant']}
        with patch('apps.pos.deposit_editor.sample_product',return_value={'code':'MAU1'}) as sample:
            self.assertEqual(self.client.get(lookup).status_code,403)
            self.assertEqual(self.client.post(lookup,{**grant,'receipt':'OTHER'}).status_code,403)
            self.assertEqual(self.client.post(lookup,grant).json()['sample']['code'],'MAU1')
            sample.assert_called_once()

    def test_sample_visible_in_locked_edit_and_read_only_view(self):
        from apps.pos.models import DepositOrderState
        sample={'code':'MAU1','name':'Nhẫn hoa','gold':'18K','weight':'0,790','unit':'chỉ'}
        DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',
            pricing={'lines':[{'ordered_name':'Nhẫn','code':'18K','sample':sample}]})
        _,opened=self.payload()
        self.assertContains(opened,'value="MAU1"')
        self.assertContains(opened,'Nhẫn hoa')
        view=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']))
        self.assertContains(view,'[MAU1] Nhẫn hoa')
        self.assertContains(view,'0,790 chỉ')

    def test_return_one_sample_preserves_other_sample_and_rejects_replay(self):
        samples=[{'code':code,'uid':uid*32,'status':'held'} for code,uid in [('M01','a'),('M02','b')]]
        state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',
            pricing={'lines':[{'ordered_name':'Nhẫn','code':'18K','samples':samples}]})
        with self.assertRaisesRegex(ValueError,'M01'):
            E.sample_changes(state,[],{}, {})
        view=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']))
        token=view.context['sample_token']
        url=reverse('pos:dat_coc_return_sample',args=['TDC001'])
        with patch.object(OP,'PmvClient',return_value=self.c):
            for sample in samples:
                self.client.post(url,{'uid':sample['uid'],'token':token})
        state.refresh_from_db()
        self.assertEqual([s['status'] for s in state.pricing['lines'][0]['samples']],['returned','held'])
        self.assertEqual(DepositEvent.objects.filter(action='sample_return').count(),1)
        self.c.call.assert_not_called()

    def test_held_tab_opens_receipt_and_returns_only_the_selected_sample(self):
        from apps.pos import deposit_stock as stock
        from tests.test_deposit_stock import StockTests
        samples=[{'code':code,'uid':uid*32,'name':'Mẫu nhẫn','status':'held'} for code,uid in [('M01','a'),('M02','b')]]
        state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',
            pricing=E.index_samples({'lines':[{'samples':samples}]}))
        row=StockTests().row('TDC001')
        row.update(held_samples=samples,sample_version=state.version,sample_due=True)
        products={'m01':{'Status':'I'},'m02':{'Status':'O'}}
        with patch.object(stock.W,'read_snapshot',return_value={'as_of':timezone.now()}), \
                patch.object(stock.W,'workspace_rows',return_value=([row],products)), \
                patch.object(D,'pmv_user_for_web_user',return_value=None),patch('apps.pos.deposit_tab_badges.counts',return_value={}):
            response=self.client.get(reverse('pos:dat_coc'),{'tab':'samples','inventory':'I'},HTTP_HX_REQUEST='true')
        self.assertContains(response,reverse('pos:dat_coc_popup',args=['TDC001','view']))
        self.assertContains(response,'Trả kho M01')
        self.assertNotContains(response,'Trả kho M02')
        item=response.context['sample_inventory'][0]
        with patch.object(OP,'PmvClient',return_value=self.c):
            result=self.client.post(reverse('pos:dat_coc_return_sample',args=['TDC001']),
                                    {'uid':item['uid'],'token':item['token']})
        self.assertIn('depositSaved',result.headers['HX-Trigger'])
        state.refresh_from_db()
        self.assertEqual(state.pricing['held_codes'],['M02'])
        self.c.call.assert_not_called()

    def test_ready_and_cancel_keep_product_mark_until_explicit_return(self):
        sample={'uid':'a'*32,'code':'MAU1','status':'held','name':'Mẫu một'}
        pricing=E.index_samples({'lines':[{'ordered_name':'Nhẫn','code':'18K','samples':[sample]}]})
        state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',pricing=pricing,fulfilment='crafting')
        url=reverse('pos:dat_coc_popup',args=['TDC001','view'])
        with self.assertRaisesRegex(ValueError,'TDC001'):
            E.check_sample_conflicts('sandbox','TDC002',pricing['lines'])
        for progress in ('ready','cancel_keep'):
            data,_=self.payload()
            result=self.client.post(self.url,{**data,'Progress':progress,'NoteText':'Khách hủy' if progress=='cancel_keep' else ''})
            self.assertIn('HX-Trigger',result.headers,result.context and result.context.get('error'))
            self.assertEqual(json.loads(result.headers['HX-Trigger'])['depositSaved']['open_url'],url)
            self.assertEqual([s['code'] for s in E.held_products('sandbox')],['MAU1'])
        view=self.client.get(url)
        self.assertContains(view,'Trả kho')
        with patch.object(OP,'PmvClient',return_value=self.c):
            self.client.post(reverse('pos:dat_coc_return_sample',args=['TDC001']),
                             {'uid':sample['uid'],'token':view.context['sample_token']})
        self.assertEqual(list(E.held_products('sandbox')),[])
        state.refresh_from_db()
        self.assertEqual(state.fulfilment,'cancelled')
        self.assertEqual(state.pricing['lines'][0]['samples'][0]['status'],'returned')
        self.c.call.assert_not_called()

    def test_pmv_link_blocks_edit_and_unlock_even_if_confirmation_incomplete(self):
        with patch('apps.pos.deposit_money.financial',return_value={'links':[{'TrnID':'SALE'}],'changes':[],'applied':False}):
            response=self.client.get(self.url)
            self.assertContains(response,'chỉ xem, không cập nhật thêm')
            response=self.client.post(reverse('pos:dat_coc_unlock',args=['TDC001']),{'passcode':'own'})
            self.assertEqual(response.status_code,400)
            self.assertIn('HĐ PMV',response.json()['error'])

    def test_shared_passcode_cannot_unlock_when_own_code_missing(self):
        data,_=self.payload()
        with patch('apps.pos.views._passcode_cua',return_value=''),patch('apps.pos.views._passcode_dung',return_value=True) as verify:
            response=self.client.post(reverse('pos:dat_coc_unlock',args=['TDC001']),{'token':data['token'],'passcode':'shared'})
        self.assertEqual(response.status_code,400);verify.assert_not_called()

    def test_unlock_button_is_first_legend_and_requirements_locked(self):
        response=self.client.get(self.url)
        html=response.content.decode()
        start=html.index('<fieldset class="dc-editor-section dc-editor-items"')
        section=html[start:html.index('</fieldset>',start)]
        self.assertIn('<legend class="dc-line-heading">',section)
        self.assertLess(section.index('data-dc-unlock'),section.index('data-dc-add-line="stock"'))
        self.assertContains(response,'contenteditable="false"')
        self.assertContains(response,'Nội dung phiếu đặt')
    def test_requirements_roundtrip_and_view(self):
        state=DepositOrderState.objects.create(target=self.c.target,trn_id='TDC001',requirements_html='<p>💎 <b>Khắc tên</b></p>')
        response=self.client.get(self.url)
        self.assertContains(response,'<p>💎 <b>Khắc tên</b></p>',html=False)
        self.assertEqual(response.context['form'].initial['Requirements'],state.requirements_html)

    def test_print_preview_uses_receipt_data_and_requires_explicit_print(self):
        url=reverse('pos:dat_coc_popup',args=['TDC001','view'])
        normal=self.client.get(url)
        self.assertContains(normal,'?print=1')
        response=self.client.get(url,{'print':'1'})
        self.assertTemplateUsed(response,'pos/dat_coc_print.html')
        self.assertContains(response,'Xem trước · Giấy đảm bảo')
        self.assertContains(response,'PHIẾU ĐẶT HÀNG')
        self.assertContains(response,'TDC001')
        self.assertNotContains(response,'Ghi chú đã lưu')
        self.assertContains(response,'Vui lòng giữ phiếu để đối chiếu khi nhận hàng.')
        self.assertContains(response,'data:image/svg+xml')
        self.assertContains(response,'0,800')
        self.assertNotContains(response,'khbl-modal')
        self.assertNotContains(response,'onload=')
        self.assertEqual(response['Cache-Control'],'private, no-store')
        self.assertEqual(response['X-Frame-Options'],'SAMEORIGIN')
        self.assertContains(response,'data-store-copy',count=2)
        self.assertContains(response,'Nền giấy mẫu')
        self.assertContains(response,'dat_coc_print.js')
        self.assertContains(response,'size:auto;margin:0')
        self.c.call.assert_not_called()

    def test_print_json_product_labels_differ_for_customer_and_store(self):
        products={'2C600638':'Cara nam hxanh rồng','Khách đặt':'cặp nhẫn như mẫu + đặc lòng'}
        self.items=[dict(self.items[0],ProductDesc=json.dumps({code:name},ensure_ascii=False),Notes='')
                    for code,name in products.items()]
        response=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']),{'print':'1'})
        self.assertEqual(response.status_code,200)
        customer,store=response.content.decode().split('<section class="store-copies"',1)
        for code,name in products.items():
            self.assertIn(f'<span>[{code}]</span> <b>{name}</b>',customer)
            self.assertEqual(store.count(name),2)
            self.assertNotIn(code,store)
        self.c.call.assert_not_called()

    def test_direct_edit_requires_promise_and_active_employee(self):
        for changes in ({'PromiseDate':''},{'EmpID':'INACTIVE'}):
            data,_=self.payload(); data.update(changes)
            with patch.object(D,'save') as save:
                response=self.client.post(self.url,data)
                self.assertNotIn('depositSaved',response.headers.get('HX-Trigger',''))
                self.assertTrue(response.context['form'].errors)
                save.assert_not_called()
        self.c.call.assert_not_called()

    def test_applied_receipt_is_view_only_and_has_stamp(self):
        from apps.pos import deposit_money as F
        self.h.update(Status='C',CashPay=self.h['TienCoc'])
        state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',fulfilment='applied',promise=dt.date(2026,9,20),employee_id='NV1',employee_name='NV 1')
        fund={'h':self.h,'applied':True,'valid':True,'links':[{'TrnID':'INV','Status':'C'}],'changes':[],'refunded':False}
        with patch.object(F,'financial',return_value=fund):
            opened=self.client.get(self.url);self.assertContains(opened,'chỉ xem, không cập nhật thêm')
            response=self.client.post(self.url,{'NoteText':'Không được thêm','EmpID':'NV2'})
            self.assertNotIn('depositSaved',response.headers.get('HX-Trigger',''))
            state.refresh_from_db();self.assertEqual(state.employee_id,'NV1')
            view=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']))
            self.assertContains(view,'ĐÃ ÁP DỤNG');self.assertNotContains(view,'Sửa thông tin')
        self.c.call.assert_not_called()

    def test_w_direct_edit_preserves_every_product_digit_and_money(self):
        data,_=self.payload();data.update(NoteText='Khách hẹn lại',PromiseDate='2026-09-30',EmpID='NV2',Progress='crafting')
        with patch.object(D,'save',return_value='TDC001') as save:
            response=self.client.post(self.url,data)
        self.assertIn('depositSaved',response.headers.get('HX-Trigger',''),response.content.decode())
        save.assert_not_called();self.c.call.assert_not_called()
        state=DepositOrderState.objects.get();self.assertEqual((state.fulfilment,state.employee_id),('crafting','NV2'))
        self.assertEqual(X.entries(self.h,state)[-1],{'date':timezone.localdate().isoformat(),'text':'Khách hẹn lại'})

    def test_paid_direct_edit_is_local_and_appears_on_reopen_and_view(self):
        self.h.update(Status='P',CashPay=self.h['TienCoc'])
        data,opened=self.payload();self.assertTrue(opened.context['edit_locked']);self.assertTrue(opened.context['can_unlock'])
        data.update(NoteText='Thợ nhận làm',Progress='crafting',EmpID='NV2')
        response=self.client.post(self.url,data)
        self.assertIn('depositSaved',response.headers.get('HX-Trigger',''),response.content.decode())
        self.c.call.assert_not_called()
        state=DepositOrderState.objects.get();self.assertEqual(X.entries(self.h,state)[-1]['text'],'Thợ nhận làm')
        _,reopened=self.payload();self.assertEqual(len(reopened.context['form'].initial['NoteEntries']),2)
        view=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']));self.assertContains(view,'Thợ nhận làm')

    def test_old_notes_cannot_be_removed_or_modified(self):
        for notes in ([],[{'date':'2026-09-10','text':'Đã sửa'}]):
            data,_=self.payload();data['NoteEntries']=json.dumps(notes)
            response=self.client.post(self.url,data)
            self.assertContains(response,'Không được xóa hoặc sửa ghi chú đã lưu')
        self.c.call.assert_not_called();self.assertFalse(DepositOrderState.objects.exists())

    def test_protected_payload_requires_passcode(self):
        for changes in ({'CustID':'OTHER'},{'CashDeposit':'100'},{'items-0-GoldWeight':'5'}):
            data,_=self.payload();data.update(changes)
            response=self.client.post(self.url,data)
            self.assertContains(response,'cần xác nhận Passcode')
        self.c.call.assert_not_called()

    def test_invalid_progress_and_stale_local_version_are_rejected(self):
        data,_=self.payload();data['Progress']='fake'
        self.assertContains(self.client.post(self.url,data),'Vui lòng kiểm tra')
        data,_=self.payload();DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',version=1)
        self.assertContains(self.client.post(self.url,data),'Phiếu vừa thay đổi')
        self.c.call.assert_not_called()

    def test_passcode_grant_bound_to_form_and_requires_own_code(self):
        data,_=self.payload();url=reverse('pos:dat_coc_unlock',args=['TDC001'])
        with patch('apps.pos.views._passcode_dung',return_value=False):
            result=self.client.post(url,{'token':data['token'],'passcode':'wrong'})
            self.assertEqual(result.status_code,400)
        with patch('apps.pos.views._passcode_dung',return_value=True):
            result=self.client.post(url,{'token':data['token'],'passcode':'correct'})
            self.assertEqual(result.status_code,200,result.content)
        fresh,_=self.payload();fresh['edit_grant']=result.json()['grant']
        self.assertContains(self.client.post(self.url,fresh),'không thuộc phiếu này')
        self.h['Status']='P';data,_=self.payload()
        self.assertEqual(self.client.post(url,{'token':data['token'],'passcode':'correct'}).status_code,400)

    def test_cancel_and_completion_update_holds_without_moving_money(self):
        self.h.update(Status='P',CashPay=self.h['TienCoc'])
        for progress in ('cancel_refund','delivered'):
            DepositOrderState.objects.all().delete();DepositEvent.objects.all()._raw_delete('default')
            hold=DepositStockHold.objects.create(target='sandbox',trn_id='TDC001',product_code='SP1',active_key='sandbox:sp1',location='Khay',username='test')
            data,_=self.payload();data.update(Progress=progress,NoteText='Khách đổi kế hoạch')
            result=self.client.post(self.url,data)
            self.assertIn('depositSaved',result.headers.get('HX-Trigger',''),result.content.decode())
            state=DepositOrderState.objects.get();hold.refresh_from_db();self.assertIsNone(hold.active_key)
            if progress=='cancel_refund':
                self.assertEqual(state.cancellation_policy,'refund');self.assertNotIn('open_url',result.headers['HX-Trigger'])
            else: self.assertEqual(state.items[0]['delivered'],0)
        self.c.call.assert_not_called()

    def test_precision_display_keeps_source_when_other_fields_change(self):
        self.assertEqual(D.WeightInput().format_value(Q('0.80000000')),'0,800')
        old=[{'Mode':'new','GoldCode':'18K','GoldWeight':Q('.80012345')}]
        data={'items-0-Mode':'new','items-0-GoldCode':'18K','items-0-GoldWeight':'0,800'}
        self.assertEqual(E.keep_weight_precision(data,old)['items-0-GoldWeight'],'0.80012345')
        data['items-0-GoldWeight']='0,900'
        self.assertEqual(E.keep_weight_precision(data,old)['items-0-GoldWeight'],'0,900')

    def test_cancel_policy_change_requires_new_reason_and_can_reopen(self):
        self.h.update(Status='P',CashPay=self.h['TienCoc'])
        for progress in ('cancel_refund','cancel_keep'):
            data,_=self.payload();data['Progress']=progress
            self.assertContains(self.client.post(self.url,data),'phải có lý do trong ghi chú mới')
            data['NoteText']='Lý do mới '+progress
            result=self.client.post(self.url,data)
            self.assertIn('depositSaved',result.headers.get('HX-Trigger',''))
            self.assertNotIn('open_url',result.headers['HX-Trigger'])
        state=DepositOrderState.objects.get()
        self.assertEqual(state.cancellation_policy,'keep')
        self.assertEqual([n['text'] for n in X.entries(self.h,state)[1:]],['Lý do mới cancel_refund','Lý do mới cancel_keep'])
        view=self.client.get(reverse('pos:dat_coc_popup',args=['TDC001','view']))
        self.assertContains(view,'Hủy');self.assertNotContains(view,'chờ hoàn cọc')
        for progress in ('ready','crafting','ready','delivered'):
            data,_=self.payload();data['Progress']=progress
            response=self.client.post(self.url,data)
            self.assertIn('depositSaved',response.headers.get('HX-Trigger',''),response.content.decode())
            state.refresh_from_db();self.assertEqual(state.fulfilment,progress)
            self.assertEqual(state.cancellation_policy,'')
        self.assertContains(self.client.get(self.url),'đã hoàn thành')
        self.assertFalse(DepositMoneyOperation.objects.exists())
        self.c.call.assert_not_called()

    def test_status_change_ignores_pending_banking_and_does_not_collect_again(self):
        from apps.pos.deposit_models import DepositMoneyOperation
        self.h.update(Status='P',CashPay=self.h['TienCoc'])
        operation=DepositMoneyOperation.objects.create(target='sandbox',trn_id='TDC001',kind='bank_reconcile',
            status='uncertain',amount=self.h['TienCoc'],active_key='sandbox:TDC001',token='pending-bank')
        data,_=self.payload();data.update(Progress='cancel_keep',NoteText='Khách bỏ cọc')
        response=self.client.post(self.url,data)
        self.assertIn('depositSaved',response.headers.get('HX-Trigger',''),response.content.decode())
        operation.refresh_from_db();self.assertEqual(operation.status,'uncertain')
        self.assertEqual(DepositMoneyOperation.objects.count(),1)
        self.c.call.assert_not_called()

    def full_edit_data(self,bank=0):
        self.h.update(TienCoc=Q('500000'),CashPay=Q('500000')-bank,CardPay=Q(bank))
        data,opened=self.payload()
        with patch('apps.pos.views._passcode_dung',return_value=True):
            grant=self.client.post(reverse('pos:dat_coc_unlock',args=['TDC001']),{'token':data['token'],'passcode':'correct'}).json()['grant']
        data.update(edit_grant=grant,pricing_token=opened.context['pricing_token'],CustID='KH001',CashDeposit='1.000.000',BankDeposit='0',
                    **{'items-TOTAL_FORMS':'1','items-INITIAL_FORMS':'1','items-0-Mode':'new','items-0-ProductCode':'Khách đặt',
                       'items-0-ProductDesc':'Nhẫn sửa size','items-0-GoldCode':'18K','items-0-GoldWeight':'0,800',
                       'items-0-DiamondWeight':'0','items-0-TotalWeight':'0.80012345','items-0-SL':'1',
                       'items-0-TaskPrice':'100.000','items-0-Size':'13','items-0-DisplayUnits':'True'})
        return data

    def test_edit_keeps_warning_for_deposit_under_review(self):
        DepositOrderState.objects.create(target='sandbox',trn_id='TDC001',employee_id='NV1',
                                         payment_plan={'bank_status':'review'})
        data=self.full_edit_data()
        data.update(deposit_mode='total',TienCoc='1.500.000')
        with patch.object(D,'pmv_user_for_web_user',return_value=SimpleNamespace(user_id='U1',shop_id='S1')),patch.object(D,'save',return_value='TDC001'):
            response=self.client.post(self.url,data)
        self.assertEqual(json.loads(response.headers['HX-Trigger'])['depositSaved']['tone'],'warning')

    def test_edit_changes_total_and_uses_existing_cardpay_not_posted_split(self):
        from apps.pos.deposit_models import DepositUpdateSync
        data=self.full_edit_data(bank=500000)
        data.update(deposit_mode='total',TienCoc='1.500.000',BankDeposit='1.500.000',CashDeposit='0')
        with patch.object(D,'pmv_user_for_web_user',return_value=SimpleNamespace(user_id='U1',shop_id='S1')),patch.object(D,'save',return_value='TDC001') as save:
            self.assertContains(self.client.post(self.url,{**data,'TienCoc':'300.000'}),'thấp hơn CK')
            save.assert_not_called()
            result=self.client.post(self.url,data)
            self.assertIn('depositSaved',result.headers.get('HX-Trigger',''),result.context and result.context.get('error'))
        payload=DepositUpdateSync.objects.get().payload
        self.assertTrue(payload['auto_deposit_code'])
        self.assertEqual(payload['full_tender'],{'cash':'1000000','bank':'500000','direct':True})

    def test_full_update_validation_and_unsent_failures_allow_correction_on_same_token(self):
        from apps.pos.models import DepositSubmission
        from apps.pos.deposit_models import DepositUpdateSync
        data=self.full_edit_data()
        with patch.object(D,'pmv_user_for_web_user',return_value=SimpleNamespace(user_id='U1',shop_id='S1')), \
                patch.object(D,'save',side_effect=[ValueError('Chưa gửi PMV'),'TDC001']) as save:
            self.assertContains(self.client.post(self.url,{**data,'CashDeposit':'300.000'}),'Chỉ thu bổ sung')
            self.assertFalse(DepositSubmission.objects.filter(completed=True).exists())
            save.assert_not_called()
            self.assertContains(self.client.post(self.url,data),'Chưa gửi PMV')
            self.assertEqual(DepositUpdateSync.objects.get().status,'unsent')
            self.assertFalse(DepositSubmission.objects.filter(completed=True).exists())
            result=self.client.post(self.url,data)
            self.assertIn('depositSaved',result.headers.get('HX-Trigger',''),result.content.decode())
            self.assertEqual(save.call_count,2)
            self.assertTrue(DepositSubmission.objects.get().completed)

    def test_passcode_allows_product_edit_but_never_removes_saved_notes(self):
        data=self.full_edit_data()
        with patch.object(D,'pmv_user_for_web_user',return_value=SimpleNamespace(user_id='U1',shop_id='S1')),patch.object(D,'save',return_value='TDC001') as save:
            data['NoteEntries']='[]'
            self.assertContains(self.client.post(self.url,data),'Không được xóa hoặc sửa ghi chú đã lưu')
            save.assert_not_called()
            data['NoteEntries']=json.dumps(D.O.note_entries(self.h['Description']))
            data['Requirements']='<p onclick=bad()>💎 <b>Khắc tên</b></p><script>bad()</script>'
            result=self.client.post(self.url,data)
        self.assertIn('depositSaved',result.headers.get('HX-Trigger',''),result.content.decode())
        row=save.call_args.args[2][0]
        self.assertEqual(row['Size'],'13');self.assertEqual(row['GoldWeight'],Q('80.012345'))
        self.assertTrue(DepositEvent.objects.get().data['passcode_confirmed'])
        from apps.pos.deposit_models import DepositUpdateSync
        self.assertEqual(DepositUpdateSync.objects.get().payload['requirements_html'],'<p>💎 <b>Khắc tên</b></p>')
        self.assertEqual(DepositUpdateSync.objects.get().payload['full_tender'],{'cash':'1000000','bank':'0','direct':True})
