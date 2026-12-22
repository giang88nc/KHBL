from decimal import Decimal
from django.test import SimpleTestCase
from apps.pos.deposit_lifecycle import project

class LifecycleTests(SimpleTestCase):
    def row(self,**values):
        return dict(Status='P',CardPay=0,fulfilment='ready',money_confirmed=True,**values)
    def test_cash_default_received(self):
        r=project(self.row())
        self.assertEqual(r['money_status'],'received')
        self.assertEqual(r['application_status'],'unused')
    def test_declared_bank_waits_for_matching(self):
        r=project(self.row(),{'initial_bank':'300000'})
        self.assertEqual(r['money_status'],'pending')
        r['bank_status']='matched';project(r)
        self.assertEqual(r['money_status'],'received')
    def test_progress_is_separate_from_application(self):
        r=self.row();r.update(fulfilment='applied',application_applied=True)
        project(r)
        self.assertEqual(r['progress_name'],'Hoàn thành')
        self.assertEqual(r['application_name'],'Đã áp dụng')
        self.assertEqual(r['money_status_name'],'Đã thu')
    def test_cancel_order_does_not_mean_refunded(self):
        r=self.row();r['fulfilment']='cancelled';project(r)
        self.assertEqual(r['money_status'],'received')
        r['money_name']='Đã hoàn toàn bộ';project(r)
        self.assertEqual(r['money_status'],'refunded')
    def test_detached_application_remains_visible(self):
        r=project(self.row(),{'application_status':'cancelled'})
        self.assertEqual(r['application_name'],'Hủy áp dụng')
        self.assertEqual(r['progress_name'],'Sẵn sàng')

    def test_confirmed_mixed_bank_is_received(self):
        r=self.row();r.update(CardPay=300000,bank_status='partial')
        project(r,{'money_flow_in_v2':True,'initial_bank':'300000'})
        self.assertEqual(r['money_status'],'received')

    def test_latest_bank_declaration_after_cash_and_mixed_topups(self):
        from types import SimpleNamespace
        from apps.pos.deposit_money import bank_payment_pending
        plan={'money_flow_in_v2':True,'initial_bank':'0','declared_bank':'500000','bank_status':'waiting'}
        state=SimpleNamespace(payment_plan=plan)
        r=self.row(CashPay=1500000)
        for paid in (0,200000,500000):
            with self.subTest(paid=paid):
                plan.update(verified_bank=str(paid),bank_status='partial' if paid else 'waiting')
                r.update(CashPay=1500000-paid,CardPay=paid,direct_valid=paid==500000)
                project(r,plan)
                self.assertEqual(r['bank_due'],500000-paid)
                self.assertEqual(r['money_status'],'pending' if paid<500000 else 'received')
                self.assertEqual(bank_payment_pending(state,paid,direct_valid=r['direct_valid']),paid<500000)
        self.assertEqual(r['payment_label'],'Đã thu TM + CK')

    def test_missing_proof_never_shows_cash_received(self):
        r=self.row(CashPay=1000000)
        r['money_confirmed']=False
        project(r)
        self.assertTrue(r['financial_warning'])
        self.assertEqual(r['payment_label'],'Cần xác minh')
        self.assertEqual(r['money_status'],'pending')
        r.update(settlement_valid=True,application_links=[{'Status':'W'}])
        project(r)
        self.assertFalse(r['financial_warning'])
        self.assertEqual(r['payment_label'],'Đã thu TM')
        self.assertEqual(r['application_status'],'review')

    def test_historical_matched_flag_does_not_show_verified_bank_without_proof(self):
        r=self.row()
        r.update(CardPay=500000, money_confirmed=False, settlement_valid=False)
        project(r,{'bank_status':'matched','initial_bank':'500000'})
        self.assertEqual((r['bank_verified'],r['bank_due']),(0,500000))
        self.assertEqual(r['payment_label'],'Cần xác minh CK')
        r.update(money_confirmed=True,settlement_valid=True,direct_valid=False)
        project(r,{'bank_status':'matched','money_flow_in_v2':True,'declared_bank':'500000'})
        self.assertEqual(r['payment_label'],'Cần xác minh CK')
        self.assertTrue(r['financial_warning'])

    def test_confirmed_bank_then_extra_cash_does_not_require_second_transfer(self):
        r=self.row(CashPay=500000,direct_valid=True)
        r['CardPay']=1000000
        project(r,{'money_flow_in_v2':True,'initial_bank':'1000000','declared_bank':'1000000','bank_status':'none'})
        self.assertEqual(r['payment_label'],'Đã thu TM + CK')
        self.assertEqual(r['bank_due'],0)

    def test_completed_without_invoice_is_used(self):
        r=self.row();r['fulfilment']='delivered';project(r)
        self.assertEqual(r['application_name'],'Đã sử dụng')
    def test_unverified_invoice_is_not_labelled_unused(self):
        r=self.row();r['application_links']=[{'Status':'C'}];project(r)
        self.assertEqual(r['application_name'],'Chờ xác minh')

    def test_payment_label_shows_actual_cash_bank_allocation(self):
        for cash,bank,label in [(1000,0,'Đã thu TM'),(0,1000,'Đã thu CK'),(700,300,'Đã thu TM + CK')]:
            r=self.row();r.update(CashPay=cash,CardPay=bank,bank_status='matched')
            project(r)
            self.assertEqual(r['payment_label'],label)
        r=self.row();r.update(CashPay=700,CardPay=300)
        project(r)
        self.assertEqual(r['payment_label'],'Chờ đối soát CK')

    def test_usage_date_comes_from_completion_or_confirmed_invoice(self):
        import datetime as dt
        from django.utils import timezone
        stamp=timezone.make_aware(dt.datetime(2026,10,18,14,30))
        r=self.row();r.update(fulfilment='delivered',delivered_at=stamp)
        self.assertEqual(project(r)['used_at'],stamp)
        r.update(application_applied=True,application_links=[{'Status':'C','invoice_date':dt.datetime(2026,10,19),'invoice_time':'09:15:00'}])
        self.assertEqual(timezone.localtime(project(r)['used_at']).strftime('%d/%m/%Y %H:%M'),'19/10/2026 09:15')
        r['application_links'][0]['Status']='W'
        self.assertIsNone(project(r)['used_at'])

    def test_completed_without_known_date_does_not_invent_usage_date(self):
        r=self.row();r.update(fulfilment='delivered',TrnDate='2026-10-19')
        self.assertIsNone(project(r)['used_at'])
