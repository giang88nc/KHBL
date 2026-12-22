from types import SimpleNamespace
from django.test import TestCase,SimpleTestCase
from apps.pos import deposit_orders as O,deposit_editing as X,deposit_operations as OP
from apps.pos.deposit_models import DepositOrderState,DepositEvent

STOCK={'ProductDesc':'{"SP1":"Nhẫn sẵn"}','SL':1}
CUSTOM={'ProductDesc':'{"Khách đặt":"Nhẫn theo mẫu"}','SL':1}

class OrderKindTests(SimpleTestCase):
    def test_only_stock_is_ready_but_mixed_is_order(self):
        self.assertEqual(O.initial_progress([STOCK],'new'),'ready')
        self.assertEqual(O.initial_progress([STOCK,CUSTOM],'new'),'new')
        self.assertEqual(O.initial_progress([],'new'),'new')
        self.assertEqual(O.order_kind([STOCK,CUSTOM],'crafting'),'crafting')
        self.assertEqual(O.order_kind([STOCK],'crafting'),'stock')
    def test_deleted_custom_item_does_not_prevent_ready(self):
        self.assertEqual(O.initial_progress([STOCK,{**CUSTOM,'DELETE':True}],'new'),'ready')
    def test_ready_retains_latest_order_work_kind(self):
        state=DepositOrderState(target='sandbox',trn_id='D1')
        user=SimpleNamespace(username='staff')
        items=[O.item_info(STOCK),O.item_info(CUSTOM)]
        X.set_progress(state,'ordering',items,user,{})
        X.set_progress(state,'crafting',items,user,{})
        X.set_progress(state,'ready',items,user,{})
        self.assertEqual(state.payment_plan['order_kind'],'crafting')
        X.set_progress(state,'ordering',items,user,{})
        X.set_progress(state,'ready',items,user,{})
        self.assertEqual(state.payment_plan['order_kind'],'ordering')

    def test_edit_ready_legacy_receipt_keeps_classification_from_work(self):
        state=DepositOrderState(target='sandbox',trn_id='D1',fulfilment='ready')
        items=[O.item_info(CUSTOM)]
        X.set_progress(state,'ready',items,SimpleNamespace(username='staff'),{'fulfilment':'ready','order_kind':'crafting'})
        self.assertEqual(state.payment_plan['order_kind'],'crafting')

class LegacyOrderKindTests(TestCase):
    def test_legacy_nearest_stage_is_kept_after_ready(self):
        DepositEvent.objects.create(target='sandbox',trn_id='D1',action='edit_info',token='one',data={'after':{'progress':'ordering'}})
        DepositEvent.objects.create(target='sandbox',trn_id='D1',action='edit_info',token='two',data={'after':{'progress':'crafting'}})
        rows=[{'TrnID':'D1','fulfilment':'ready','items':[O.item_info(CUSTOM)]}]
        out=OP.overlay(rows,'sandbox')
        self.assertEqual(out[0]['order_kind_name'],'Thợ làm')
    def test_all_stock_ignores_old_workshop_stage(self):
        DepositEvent.objects.create(target='sandbox',trn_id='D1',action='edit_info',token='one',data={'progress':'crafting'})
        out=OP.overlay([{'TrnID':'D1','fulfilment':'ready','items':[O.item_info(STOCK)]}],'sandbox')
        self.assertEqual(out[0]['order_kind_name'],'Hàng sẵn')


class RequirementGateTests(SimpleTestCase):
    def form(self, **extra):
        from apps.pos.deposits import DepositForm
        data={'CustID':'C1','EmpID':'E1','TienCoc':'200000','PromiseDate':'2026-10-20','Requirements':'<p>Không được lưu</p>','requirements_version':'2',**extra}
        f=DepositForm(data);f.fields['EmpID'].choices=[('E1','NV')]
        self.assertTrue(f.is_valid(),f.errors)
        return f
    def test_unchecked_discards_text_even_if_posted(self):
        f=self.form();self.assertEqual(f.cleaned_data['Requirements'],'')
        self.assertFalse(f.cleaned_data['RequirementsEnabled'])
    def test_pair_template_is_used_when_enabled_empty(self):
        from apps.pos.deposit_requirements import TEMPLATES
        f=self.form(RequirementsEnabled='on',RequirementsTemplate='pair',Requirements='')
        self.assertEqual(f.cleaned_data['Requirements'],TEMPLATES['pair'])
    def test_stock_with_requirements_is_order_and_not_forced_ready(self):
        self.assertEqual(O.order_kind([STOCK],requirements_enabled=True),'ordering')
        self.assertEqual(O.initial_progress([STOCK],'new',requirements_enabled=True),'new')
        state=DepositOrderState(target='sandbox',trn_id='D1',payment_plan={'requirements_enabled':True})
        X.set_progress(state,'crafting',[O.item_info(STOCK)],SimpleNamespace(username='staff'),{})
        self.assertEqual(state.payment_plan['document_type'],'order')
        self.assertEqual(state.payment_plan['order_kind'],'crafting')
    def test_locked_form_keeps_original_flags_and_text(self):
        from apps.pos.deposits import DepositForm
        data={'CustID':'C1','EmpID':'E1','TienCoc':'200000','PromiseDate':'2026-10-20','Requirements':'tampered','requirements_version':'2'}
        f=DepositForm(data,initial={'Requirements':'<p>Đã chốt</p>','RequirementsEnabled':True,'RequirementsTemplate':'pair'})
        f.fields['EmpID'].choices=[('E1','NV')];f.restricted_edit=True
        for key in ('Requirements','RequirementsEnabled','RequirementsTemplate'):f.fields[key].disabled=True
        self.assertTrue(f.is_valid(),f.errors)
        self.assertEqual(f.cleaned_data['Requirements'],'<p>Đã chốt</p>');self.assertTrue(f.cleaned_data['RequirementsEnabled'])


class GoldPickerTests(SimpleTestCase):
    def test_picker_uses_three_labels_and_retains_stock_or_legacy_code(self):
        from apps.pos.deposit_editor import gold_choices
        rates={code:{} for code in ('18K','24K','N9999','SJC','BK')}
        self.assertEqual(gold_choices(rates),[('', 'Loại vàng'),('18K','610'),('24K','980'),('N9999','9999')])
        self.assertIn(('SJC','SJC'),gold_choices(rates,'SJC'))
        self.assertIn(('BK','BK'),gold_choices(rates,stock=True))
    def test_new_template_defaults_to_pair_without_enabling_requirements(self):
        from apps.pos.deposits import DepositForm
        f=DepositForm()
        self.assertEqual(f['RequirementsTemplate'].value(),'pair')
        self.assertFalse(f['RequirementsEnabled'].value())


class PrintRequirementsSummaryTests(SimpleTestCase):
    def test_summary_is_one_line_plain_text_and_ignores_scripts(self):
        from apps.pos.deposit_requirements import summary
        self.assertEqual(summary('<p>Đặt 2 nhẫn</p><p>Ni: 12 &amp; 16</p><script>bad()</script>'),'Đặt 2 nhẫn Ni: 12 & 16')
