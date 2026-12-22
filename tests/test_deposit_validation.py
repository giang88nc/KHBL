from decimal import Decimal as Q
from unittest.mock import patch
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from apps.pos import deposits as D
from apps.pos.models import DepositSubmission
from tests.test_deposits import DepositViewTests


class RequiredFieldsTests(SimpleTestCase):
    def header(self, **changes):
        data = dict(CustID='C1', EmpID='E1', PromiseDate='2026-09-25', TienCoc='999999999',
                    CashDeposit='100000', BankDeposit='1', editor_version='2')
        data.update(changes)
        f = D.DepositForm(data); f.fields['EmpID'].choices = [('E1','Nhân viên hoạt động')]
        return f

    def test_required_header_and_active_employee(self):
        for key, value in [('CustID',''), ('PromiseDate',''), ('PromiseDate','2026-02-30'), ('EmpID',''), ('EmpID','INACTIVE')]:
            with self.subTest(key=key, value=value):
                f=self.header(**{key:value}); self.assertFalse(f.is_valid()); self.assertIn(key,f.errors)

    def test_strict_minimum_and_recomputed_total_even_without_editor_flag(self):
        for cash, bank in [('0','0'), ('99999','0'), ('100000','0'), ('50000','50000')]:
            f=self.header(CashDeposit=cash,BankDeposit=bank)
            self.assertFalse(f.is_valid()); self.assertIn('TienCoc',f.errors)
        for version in ['2','']:
            f=self.header(editor_version=version)
            self.assertTrue(f.is_valid(),f.errors); self.assertEqual(f.cleaned_data['TienCoc'],Q('100001'))
        f=self.header(CashDeposit='0',BankDeposit='100001')
        self.assertTrue(f.is_valid(),f.errors)

    def test_money_parts_reject_missing_negative_and_non_number(self):
        for key in ('CashDeposit','BankDeposit'):
            for value in ('','-1','abc'):
                f=self.header(**{key:value}); self.assertFalse(f.is_valid()); self.assertIn(key,f.errors)
        f=self.header(CashDeposit='100.000',BankDeposit='1',money_format='vi')
        self.assertTrue(f.is_valid(),f.errors); self.assertEqual(f.cleaned_data['TienCoc'],Q('100001'))

    def test_custom_item_requires_name_type_explicit_positive_gold_weight(self):
        data=dict(Mode='new',ProductDesc='Nhẫn đặt',GoldCode='18K',GoldWeight='0.8',TotalWeight='0.8',
                  DiamondWeight='0',SL='1',TaskPrice='0')
        for key,value in [('ProductDesc','  '),('GoldCode',''),('GoldWeight',''),('GoldWeight','0'),('GoldWeight','-1')]:
            f=D.OrderLineForm({**data,key:value}); f.fields['GoldCode'].choices=[('18K','18K')]
            self.assertFalse(f.is_valid()); self.assertIn(key,f.errors)
        f=D.OrderLineForm(data); f.fields['GoldCode'].choices=[('18K','18K')]
        self.assertTrue(f.is_valid(),f.errors)


class InvalidCrudTests(TestCase):
    def setUp(self):
        DepositViewTests.setUp(self)
        staff=patch('apps.pos.services.nhan_vien_ban',return_value=[{'EmpID':'NV1','EmpName':'Đang hoạt động'}]);staff.start();self.addCleanup(staff.stop)
        self.c.query.side_effect=lambda sql,*a: ([{'EmpID':'NV1','EmpName':'Đang hoạt động'}] if 'T_EMPLOYEE' in sql else
            [{'GoldCode':'18K','WeightUnit':'L','PriceUnit':'L'}] if 'FROM I_GOLD' in sql else [{'factor':1}] if 'fun_GetHS' in sql else [])

    def payload(self):
        opened=self.client.get(reverse('pos:dat_coc_add'))
        self.assertContains(opened,'required')
        self.assertIn(('NV1','Đang hoạt động'),opened.context['form'].fields['EmpID'].choices)
        return {'token':opened.context['token'],'pricing_token':opened.context['pricing_token'],'editor_version':'2','row_version':'3',
            'CustID':'KH001','EmpID':'NV1','PromiseDate':'2026-09-25','CashDeposit':'200000','BankDeposit':'0','TienCoc':'200000',
            'items-TOTAL_FORMS':'1','items-INITIAL_FORMS':'0','items-0-Mode':'new','items-0-ProductDesc':'Nhẫn đặt',
            'items-0-GoldCode':'18K','items-0-GoldWeight':'1','items-0-TotalWeight':'1','items-0-DiamondWeight':'0',
            'items-0-SL':'1','items-0-TaskPrice':'0'}

    def test_invalid_header_never_consumes_token_or_writes_pmv(self):
        for key,value in [('PromiseDate',''),('CustID',''),('EmpID','INACTIVE'),('CashDeposit','100000')]:
            data=self.payload(); data[key]=value
            with patch.object(D,'save') as save:
                response=self.client.post(reverse('pos:dat_coc_add'),data)
                self.assertIn('TienCoc' if key=='CashDeposit' else key,response.context['form'].errors)
                save.assert_not_called()
        self.assertFalse(DepositSubmission.objects.exists()); self.c.call.assert_not_called()

    def test_invalid_stock_code_shows_row_error_without_any_write(self):
        data=self.payload(); data.update({'items-0-Mode':'stock','items-0-ProductCode':'SAI-MA'})
        with patch.object(D,'save') as save:
            response=self.client.post(reverse('pos:dat_coc_add'),data)
            self.assertIn('ProductCode',response.context['line_set'].forms[0].errors)
            save.assert_not_called()
        self.assertFalse(DepositSubmission.objects.exists()); self.c.call.assert_not_called()

    def test_holding_a_sample_requires_current_stock_at_save_time(self):
        data=self.payload()
        data.update({'samples_version':'2','items-0-SampleId':'a'*32,'items-0-SampleCode':'M02',
                     'items-0-SampleStatus':'held','items-0-DisplayUnits':'True'})
        with patch('apps.pos.deposit_editor.sample_product',return_value={'code':'M02','in_stock':False}):
            result=self.client.post(reverse('pos:dat_coc_add'),data)
        self.assertContains(result,'không còn trong kho')
        self.c.call.assert_not_called()

    def test_bad_held_sample_can_be_corrected_on_validation_error(self):
        data=self.payload()
        data.update({'samples_version':'2','items-0-SampleId':'a'*32,'items-0-SampleCode':'UNKNOWN',
                     'items-0-SampleStatus':'held','items-0-DisplayUnits':'True'})
        with patch('apps.pos.deposit_editor.sample_product',return_value=None):
            result=self.client.post(reverse('pos:dat_coc_add'),data)
        sample=result.context['line_set'].forms[0].samples[0]
        self.assertFalse(sample['held_saved'])
        self.assertIn('Không xác minh',sample['error'])
        self.c.call.assert_not_called()

    def test_invalid_sample_stays_on_its_own_field_before_any_write(self):
        data=self.payload()
        data['items-0-SampleCode']='SAI-MAU'
        with patch.object(D,'save') as save:
            response=self.client.post(reverse('pos:dat_coc_add'),data)
            item=response.context['line_set'].forms[0]
            self.assertIn('SampleCode',item.errors)
            self.assertEqual(item.cleaned_data['ProductCode'],'Khách đặt')
            self.assertContains(response,'Không xác minh được mã mẫu')
            save.assert_not_called()
        self.assertFalse(DepositSubmission.objects.exists())
        self.c.call.assert_not_called()

    def test_sample_lookup_exact_not_stock_and_server_validates_on_submit(self):
        data=self.payload()
        data.update({'items-0-SampleCode':'M01','items-0-SampleName':'Giả','PromiseDate':''})
        original=self.c.query.side_effect
        sample=dict(ProductCode='M01',ProductDesc='Mẫu hoa',GoldCode='24K',
                    TotalWeight=Q('150'),DiamondWeight=Q('25'),WeightUnit='L')
        self.c.query.side_effect=lambda sql,*args: [sample] if 'FROM T_PRODUCT' in sql else original(sql,*args)
        url=reverse('pos:dat_coc_products')
        result=self.client.get(url,{'q':'M01','sample':'1'}).json()['sample']
        sql,params=self.c.query.call_args.args
        self.assertIn('p.ProductCode=?',sql)
        self.assertNotIn("Status='I'",sql)
        self.assertEqual(params,('M01',))
        self.assertEqual(result,{'code':'M01','name':'Mẫu hoa','gold':'24K','weight':'1,250','unit':'chỉ','in_stock':False})
        for status in ('I','O','S'):
            sample['Status']=status
            self.assertEqual(self.client.get(url,{'q':'M01','sample':'1'}).json()['sample']['in_stock'],status=='I')
        response=self.client.post(reverse('pos:dat_coc_add'),data)
        item=response.context['line_set'].forms[0]
        self.assertEqual(item.cleaned_data['sample'],result)
        self.assertEqual(item.cleaned_data['GoldWeight'],1)
        self.assertContains(response,'Mẫu hoa')
        self.assertNotContains(response,'Giả')
        self.c.call.assert_not_called()

    @patch('apps.pos.deposit_editor.S.gia_mysql',return_value={'18K':{'SellRate':Q('8000')}})
    def test_created_order_keeps_sample_only_on_quoted_line(self,_prices):
        self.create_with_samples(False)

    @patch('apps.pos.deposit_editor.S.gia_mysql',return_value={'18K':{'SellRate':Q('8000')}})
    def test_multi_sample_order_does_not_add_sales_or_change_total(self,_prices):
        self.create_with_samples(True)

    def create_with_samples(self,multiple):
        from types import SimpleNamespace
        from apps.pos import deposit_money as F
        from apps.pos.models import DepositOrderState
        sample={'code':'M01','name':'Nhẫn mẫu','gold':'24K','weight':'2,050','unit':'chỉ','in_stock':True}
        pu=SimpleNamespace(user_id='U1',shop_id='S1',emp_id='NV1',till_id='T1')
        with patch.object(D,'pmv_user_for_web_user',return_value=pu):
            data=self.payload()
            data.update({'items-0-SampleCode':'M01','items-0-DisplayUnits':'True'})
            if multiple:
                data.update(deposit_mode='total',TienCoc='1.500.000',money_format='vi')
                del data['CashDeposit'],data['BankDeposit']
                data.update({'samples_version':'2','items-0-SampleId':['a'*32,'b'*32],
                             'items-0-SampleCode':['M01','M02'],'items-0-SampleStatus':['held','reference']})
            with patch('apps.pos.deposit_editor.sample_product',side_effect=lambda c,code:{**sample,'code':code}), \
                    patch.object(D,'save',return_value='TDC001') as save, \
                    patch.object(D,'header',return_value=self.h.copy()),patch.object(D,'lines',return_value=[]), \
                    patch.object(F,'validate_operation'),patch.object(F,'execute',side_effect=lambda op:op):
                response=self.client.post(reverse('pos:dat_coc_add'),data)
        self.assertIn('depositSaved',response.headers.get('HX-Trigger',''),response.context and response.context.get('error'))
        state=DepositOrderState.objects.get(target='sandbox',trn_id='TDC001')
        self.assertEqual(state.pricing['lines'][0]['sample'],sample)
        if multiple:
            from apps.pos.deposit_models import DepositMoneyOperation
            op=DepositMoneyOperation.objects.get()
            self.assertEqual((op.amount,op.cash,op.bank),(1500000,1500000,0))
            self.assertTrue(op.evidence['auto_deposit_code'])
            self.assertEqual(state.pricing['held_codes'],['M01'])
            self.assertEqual([(s['code'],s['status']) for s in state.pricing['lines'][0]['samples']],
                             [('M01','held'),('M02','reference')])
            self.assertNotIn('M02',D.xml_lines(save.call_args.args[2]))
        self.assertEqual(state.quote_amount,Q('8000000'))
        self.assertEqual(state.payment_plan['order_kind'],'ordering')
        self.assertNotIn('M01',D.xml_lines(save.call_args.args[2]))
