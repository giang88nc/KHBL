import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.pos import money_in as M
from apps.pos import ma_chung_tu_ck as MC, money_flow_payment as QR
from apps.pos.money_flow_payment import transfer_content
from apps.pos.models import GoldBill, MoneyFlow, MoneyFlowPayment, MoneyFlowBankReceipt, MoneyFlowSourceWrite


class DepositBillReferenceTests(TestCase):
    def setUp(self):
        self.day = dt.date(2026, 10, 17)
        self.bill = GoldBill.all_objects.create(target='kk', trn_id='TDC261000000070',
            bill_kind='deposit', bill_code='26-10-17-000266', trn_date=self.day, status='P')
        self.flow = MoneyFlow.objects.create(source_system='KHBL', source_type='gold_bill_deposit',
            service='DEPOSIT', direction='IN', source_id=self.bill.trn_id, source_bill_code=self.bill.trn_id,
            expected_amount=1800000, bank_amount=1800000, business_date=self.day)
        MoneyFlowPayment.objects.create(flow=self.flow, method='BANK', transfer_content='261017000266',
            bank_account='123', bank_code='ACB', amount=1800000)
        self.row = dict(id=33936, direction='in', transaction_time='2026-10-17 18:54:29',
            trans_amount=Decimal(1800000), is_check=1, description='TDC261000000070',
            ref_code='ref1', bank_number='123', bank_name='ACB')
        with connection.cursor() as cur:
            cur.execute('CREATE TABLE bank_notifications (id INTEGER PRIMARY KEY,direction TEXT,'
                'transaction_time TEXT,trans_amount NUMERIC,is_check INTEGER,description TEXT,ref_code TEXT,'
                'bank_number TEXT,ma_chung_tu TEXT,loai_chung_tu TEXT,nhan_dien_luc TEXT)')
            cur.execute('INSERT INTO bank_notifications (id,direction,transaction_time,trans_amount,is_check,'
                'description,ref_code,bank_number) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                [self.row[k] for k in ('id','direction','transaction_time','trans_amount','is_check',
                                      'description','ref_code','bank_number')])

    def tearDown(self):
        with connection.cursor() as cur:
            cur.execute('DROP TABLE bank_notifications')

    def receipt(self, status='applied'):
        return MoneyFlowBankReceipt.objects.create(flow=self.flow, notification_id=self.row['id'],
            bank_identity='verified1', amount=1800000, status=status,
            evidence={k: str(v) if isinstance(v, Decimal) else v for k,v in self.row.items()})

    def code(self):
        with connection.cursor() as cur:
            cur.execute('SELECT ma_chung_tu,loai_chung_tu FROM bank_notifications')
            return cur.fetchone()

    def test_qr_resolves_bill_code_even_for_old_tdc_projection(self):
        self.assertEqual(transfer_content(self.flow), '261017000266')
        self.bill.bill_code = ''; self.bill.save(update_fields=['bill_code'])
        with self.assertRaisesMessage(ValueError, 'BillCode 12 số'):
            transfer_content(self.flow)

    def test_applied_link_backfills_code_idempotently_without_allocating_money(self):
        self.receipt()
        with patch.object(M.gateway, 'pmv_in_allocate') as allocate:
            self.assertEqual(M.sync_deposit_bank_codes(self.flow), 1)
            self.assertEqual(M.sync_deposit_bank_codes(self.flow), 0)
            allocate.assert_not_called()
        self.assertEqual(self.code(), ('261017000266', 'HD'))
        self.assertEqual(MoneyFlowBankReceipt.objects.count(), 1)

    def test_pending_link_does_not_publish_code(self):
        self.receipt('pending')
        self.assertEqual(M.sync_deposit_bank_codes(self.flow), 0)
        self.assertEqual(self.code(), (None, None))

    def test_finish_publishes_code_after_successful_source_allocation(self):
        self.receipt('pending')
        op = MoneyFlowSourceWrite.objects.create(flow=self.flow, expected={}, total=1800000,
            bank=1800000, cash=0, active_key='in:test')
        with patch.object(M.gateway, 'pmv_in_allocate') as allocate:
            M.finish(op)
        allocate.assert_called_once()
        self.assertEqual(self.code(), ('261017000266', 'HD'))
        self.assertEqual(self.flow.bank_receipts.get().status, 'applied')
        op.refresh_from_db()
        self.assertEqual(op.status, 'applied')

    def test_conflicting_code_or_changed_evidence_requires_review(self):
        self.receipt()
        with connection.cursor() as cur:
            cur.execute("UPDATE bank_notifications SET ma_chung_tu='261017000327',loai_chung_tu='HD'")
        with self.assertRaisesMessage(ValueError, 'mã/loại khác'):
            M.sync_deposit_bank_codes(self.flow)
        with connection.cursor() as cur:
            cur.execute('UPDATE bank_notifications SET ma_chung_tu=NULL,trans_amount=500000')
        with self.assertRaisesMessage(ValueError, 'không khớp biên nhận'):
            M.sync_deposit_bank_codes(self.flow)
        self.assertIsNone(self.code()[0])

    def test_cross_day_legacy_receipt_is_not_stamped_with_wrong_day_code(self):
        self.row['transaction_time'] = '2026-10-18 10:00:00'
        self.receipt()
        with connection.cursor() as cur:
            cur.execute('UPDATE bank_notifications SET transaction_time=%s', [self.row['transaction_time']])
        self.assertEqual(M.sync_deposit_bank_codes(self.flow), 0)
        self.assertIsNone(self.code()[0])

    def test_new_numeric_transfer_uses_shared_recognizer_and_rejects_multiple_codes(self):
        self.row.update(is_check=0, description='261017000266')
        start, end = dt.datetime(2026,10,17), dt.datetime(2026,10,18)
        with patch.object(M.P,'query',return_value=[self.row]), patch.object(M.P,'same_bank',return_value=True):
            old,new = M.collect(self.flow,start,end)
            self.assertEqual([r['id'] for r,k in new], [33936])
            self.row['description'] += ' 261017000327'
            with self.assertRaises(M.AmbiguousReceipt):
                M.collect(self.flow,start,end)
            self.row.update(transaction_time='2026-10-18 10:00:00',description='261017000266')
            self.assertEqual(M.collect(self.flow,start,dt.datetime(2026,10,19)), ([],[]))

    def issue_topup(self):
        self.now=timezone.make_aware(dt.datetime(2026,10,18,9,0))
        self.bank=dict(bank_bin='ACB',bank_number='123',bank_user='TEST',bank_name='ACB')
        self.flow.expected_amount=1500000
        self.flow.bank_amount=1000000
        self.flow.cash_amount=500000
        self.flow.save()
        self.bill.payment_plan={'declared_bank':'1500000','initial_bank':'1000000','money_flow_in_v2':True}
        self.bill.save()
        MoneyFlowPayment.objects.filter(flow=self.flow).update(status='success',amount=1000000)
        self.row.update(description='261017000266',trans_amount=Decimal(1000000))
        with connection.cursor() as cur:
            cur.execute('ALTER TABLE bank_notifications ADD COLUMN bank_name TEXT')
            cur.execute("UPDATE bank_notifications SET bank_name='ACB',trans_amount=1000000,description='261017000266'")
        MoneyFlowBankReceipt.objects.create(flow=self.flow,notification_id=self.row['id'],
            bank_identity=M.P.identity(self.row),bank_account='123',bill_code='261017000266',amount=1000000,
            evidence={k:str(v) if isinstance(v,Decimal) else v for k,v in self.row.items()})
        self.snap={'TienCoc':'1500000','CardPay':'1000000','CashPay':'500000','Status':'P',
                   'TrnID':self.bill.trn_id,'BillCode':self.bill.bill_code,'TrnDate':self.day.isoformat(),'TrnTime':'00:00:00'}
        self.enterContext(patch.object(M.gateway,'pmv_in_snapshot',return_value=self.snap))
        self.pmv=self.enterContext(patch('apps.pmv.client.PmvClient')).return_value
        self.pmv.query.return_value=[]
        self.enterContext(patch.object(M.P,'ensure_transactional'))
        self.enterContext(patch.object(timezone,'now',side_effect=lambda:self.now))
        return QR.save_instruction(self.flow,'BANK',SimpleNamespace(username='nv'),company_bank=self.bank)

    def transfer(self,code,amount=500000,at='2026-10-18 09:01:00',pk=33937):
        with connection.cursor() as cur:
            cur.execute("INSERT INTO bank_notifications (id,direction,transaction_time,trans_amount,is_check,"
                "description,ref_code,bank_number,bank_name) VALUES (%s,'in',%s,%s,0,%s,%s,'123','ACB')",
                [pk,at,amount,code,'ref'+str(pk)])
        self.now+=dt.timedelta(minutes=5)

    def auto_deposit(self, initial=1000000):
        self.issue_topup()
        MoneyFlowPayment.objects.filter(flow=self.flow).delete()
        if not initial:
            self.flow.bank_receipts.all().delete()
            with connection.cursor() as cur:
                cur.execute('DELETE FROM bank_notifications')
            self.snap.update(CardPay='0',CashPay='1500000')
            self.flow.bank_amount=0
            self.flow.cash_amount=1500000
            self.flow.save()
        self.bill.payment_plan.update(auto_deposit_code=True,declared_bank=str(initial),
            initial_bank=str(initial),verified_bank=str(initial),bank=str(initial),cash=str(1500000-initial),
            bank_status='matched' if initial else 'none')
        self.bill.save()
        self.enterContext(patch('apps.pos.vietqr.active_banks',return_value=[self.bank]))
        return self.enterContext(patch.object(M.gateway,'pmv_in_allocate'))

    def test_scheduler_accumulates_code_transfers_without_new_qr(self):
        from io import StringIO
        from django.core.management import call_command
        allocate=self.auto_deposit()
        for pk,amount,total in [(33937,200000,1200000),(33938,300000,1500000)]:
            self.transfer('ck '+self.bill.trn_id.lower(),amount,pk=pk)
            self.assertEqual(M.unscanned_deposit_flows(set()),[self.flow.pk])
            err=StringIO()
            call_command('reconcile_pawn_in',apply=True,stdout=StringIO(),stderr=err)
            self.assertEqual(err.getvalue(),'')
            self.flow.refresh_from_db()
            self.bill.refresh_from_db()
            self.assertEqual(self.flow.expected_amount,1500000)
            self.assertEqual((self.flow.bank_amount,self.flow.cash_amount),(total,1500000-total))
            self.assertEqual(Decimal(self.bill.payment_plan['verified_bank']),total)
            self.snap.update(CardPay=str(total),CashPay=str(1500000-total))
            self.assertEqual(M.unscanned_deposit_flows(set()),[])
            self.assertEqual(Decimal(M.reconcile(self.flow.pk)['received']),total)
        self.assertEqual(allocate.call_count,2)
        self.assertEqual(self.flow.bank_receipts.filter(status='applied').count(),3)

    def test_no_qr_recovers_pending_write_without_claiming_the_transfer_twice(self):
        allocate=self.auto_deposit(0)
        self.transfer(self.bill.trn_id,400000)
        allocate.side_effect=[TimeoutError(),None]
        self.assertEqual(M.reconcile(self.flow.pk)['status'],'pending')
        self.assertEqual(self.flow.bank_receipts.get().status,'pending')
        with patch('apps.pos.vietqr.active_banks',return_value=[]):
            self.assertEqual(Decimal(M.reconcile(self.flow.pk)['received']),400000)
        self.assertEqual(self.flow.bank_receipts.get().status,'applied')
        self.assertEqual(MoneyFlowSourceWrite.objects.get(flow=self.flow).status,'applied')

    def test_topup_qr_and_manual_code_share_one_receipt_ledger(self):
        qr=self.issue_topup()
        self.bill.refresh_from_db()
        self.bill.payment_plan['auto_deposit_code']=True
        self.bill.save()
        self.transfer(qr.transfer_content,200000)
        self.transfer('CK '+self.bill.trn_id,300000,pk=33938)
        with patch('apps.pos.vietqr.active_banks',return_value=[self.bank]),patch.object(M.gateway,'pmv_in_allocate') as allocate:
            result=M.reconcile(self.flow.pk,qr.pk)
            self.assertEqual(result['status'],'success')
            self.assertTrue(result['fully_bank_paid'])
            self.assertEqual(Decimal(result['received']),1500000)
            self.assertEqual(self.flow.bank_receipts.count(),3)
            self.assertEqual(M.reconcile(self.flow.pk,qr.pk)['status'],'success')
            allocate.assert_called_once_with('DEPOSIT',self.snap,Decimal(1500000),bank_account='123')

    def test_first_topup_on_old_deposit_does_not_claim_unmatched_history(self):
        allocate=self.auto_deposit()
        self.bill.payment_plan['auto_deposit_since']='2026-10-18'
        self.bill.save()
        self.transfer(self.bill.trn_id,100000,at='2026-10-17 19:00:00')
        self.assertEqual(M.unscanned_deposit_flows(set()),[])
        self.transfer(self.bill.trn_id,250000,pk=33938)
        self.assertEqual(M.unscanned_deposit_flows(set()),[self.flow.pk])
        self.assertEqual(Decimal(M.reconcile(self.flow.pk)['received']),1250000)
        self.assertFalse(self.flow.bank_receipts.filter(notification_id=33937).exists())
        allocate.assert_called_once()

    def test_cash_only_receipt_reallocates_once_without_qr(self):
        allocate=self.auto_deposit(0)
        self.transfer(self.bill.trn_id,400000)
        self.transfer(self.bill.trn_id,400000,pk=33938)
        with connection.cursor() as cur:
            cur.execute("UPDATE bank_notifications SET ref_code='ref33937' WHERE id=33938")
        result=M.reconcile(self.flow.pk)
        self.assertEqual((Decimal(result['received']),Decimal(result['cash'])),(400000,1100000))
        allocate.assert_called_once()

    def test_auto_code_does_not_claim_ambiguous_excess_or_closed(self):
        allocate=self.auto_deposit()
        self.transfer(self.bill.trn_id+' TDC261000000071')
        with self.assertRaises(M.AmbiguousReceipt): M.reconcile(self.flow.pk)
        with connection.cursor() as cur:
            cur.execute('UPDATE bank_notifications SET description=%s,trans_amount=510000 WHERE id=33937',[self.bill.trn_id])
        with self.assertRaises(ValueError): M.reconcile(self.flow.pk)
        self.bill.fulfilment='applied'
        self.bill.save()
        self.assertEqual(M.unscanned_deposit_flows(set()),[])
        with self.assertRaisesMessage(ValueError,'đã đóng'): M.reconcile(self.flow.pk)
        allocate.assert_not_called()
        self.assertEqual(self.flow.bank_receipts.count(),1)

    def test_next_day_qr_links_back_to_one_deposit_and_allocates_only_once(self):
        GoldBill.objects.create(target='kk',trn_id='SALE',bill_code='26-10-18-999999',trn_date=dt.date(2026,10,18))
        qr=self.issue_topup()
        self.assertEqual(qr.amount,500000)
        self.assertEqual(qr.transfer_content,'261018999998')
        self.assertEqual(QR.transfer_content(self.flow),'261017000266')
        code=MC.nhan_dien(qr.transfer_content,'in',self.now.date())[0]
        self.assertEqual(MC.tra_so(code,self.now.date()),[self.flow])
        self.assertEqual(MC.tra_so(code,self.day),[])
        self.transfer(qr.transfer_content)
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            for _ in range(2):
                result=M.reconcile(self.flow.pk,qr.pk)
                self.assertEqual(result['status'],'success',result)
            write.assert_called_once_with('DEPOSIT',self.snap,Decimal(1500000),bank_account='123')
        self.flow.refresh_from_db()
        self.bill.refresh_from_db()
        self.assertEqual((self.flow.expected_amount,self.flow.bank_amount,self.flow.cash_amount),(1500000,1500000,0))
        self.assertEqual(self.flow.bank_receipts.count(),2)
        self.assertEqual(self.bill.bill_code,'26-10-17-000266')
        self.assertEqual(self.bill.payment_plan['bank_status'],'matched')
        with connection.cursor() as cur:
            cur.execute('SELECT ma_chung_tu,loai_chung_tu FROM bank_notifications ORDER BY id')
            self.assertEqual(cur.fetchall(),[('261017000266','HD'),(qr.transfer_content,'HD')])

    def test_reference_never_matches_before_issue_or_on_another_day(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content,at='2026-10-18 08:59:59')
        self.transfer(qr.transfer_content,at='2026-10-19 09:01:00',pk=33938)
        self.transfer('261017000266',pk=33939)
        self.now+=dt.timedelta(days=1)
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            self.assertNotEqual(M.reconcile(self.flow.pk,qr.pk)['status'],'success')
            write.assert_not_called()
        with self.assertRaisesMessage(ValueError,'qua ngày'):
            QR.reopen_instruction(self.flow,qr.pk,None)
        fresh=QR.save_instruction(self.flow,'BANK',None,company_bank=self.bank)
        self.assertTrue(fresh.transfer_content.startswith('261019'))
        self.assertEqual(self.flow.bank_receipts.count(),1)

    def test_polling_without_new_transfer_does_not_stamp_old_bank_history(self):
        qr=self.issue_topup()
        self.bill.refresh_from_db()
        before=self.bill.payment_plan
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            M.reconcile(self.flow.pk,qr.pk)
            write.assert_not_called()
        self.bill.refresh_from_db()
        self.assertEqual(before,self.bill.payment_plan)
        self.assertEqual(self.code(),(None,None))

    def test_review_is_not_overwritten_by_poll_or_fresh_qr(self):
        qr=self.issue_topup()
        self.bill.payment_plan=dict(self.bill.payment_plan,bank_status='review')
        self.bill.save(update_fields=['payment_plan'])
        self.transfer(qr.transfer_content)
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            with self.assertRaisesMessage(ValueError,'xác minh'):
                M.reconcile(self.flow.pk,qr.pk)
            with self.assertRaises(ValueError):
                QR.save_instruction(self.flow,'BANK',None,company_bank=self.bank)
            write.assert_not_called()
        self.assertEqual(self.code(),(None,None))
        self.assertEqual(self.flow.bank_receipts.count(),1)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.payment_plan['bank_status'],'review')

    def test_matched_history_missing_evidence_cannot_trigger_a_second_receipt(self):
        qr=self.issue_topup()
        self.bill.payment_plan=dict(self.bill.payment_plan,bank_status='matched')
        self.bill.save(update_fields=['payment_plan'])
        self.flow.bank_receipts.all().delete()
        self.transfer(qr.transfer_content)
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            with self.assertRaisesMessage(ValueError,'thiếu bằng chứng'):
                M.reconcile(self.flow.pk,qr.pk)
            write.assert_not_called()
        self.assertFalse(self.flow.bank_receipts.exists())
        self.assertEqual(self.code(),(None,None))

    def test_partial_topups_use_separate_codes_on_same_deposit(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content,amount=200000)
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            self.assertEqual(M.reconcile(self.flow.pk,qr.pk)['status'],'partial')
            self.bill.refresh_from_db()
            self.assertEqual(self.bill.payment_plan['bank_status'],'partial')
            self.snap.update(CardPay='1200000',CashPay='300000')
            next_qr=QR.save_instruction(self.flow,'BANK',None,company_bank=self.bank)
            self.assertEqual(next_qr.amount,300000)
            self.assertNotEqual(next_qr.transfer_content,qr.transfer_content)
            self.transfer(next_qr.transfer_content,amount=300000,at='2026-10-18 09:06:00',pk=33938)
            self.assertEqual(M.reconcile(self.flow.pk,next_qr.pk)['status'],'success')
            self.assertEqual([args.args[2] for args in write.call_args_list],[1200000,1500000])
        qr.refresh_from_db()
        self.assertEqual(qr.status,'superseded')

    def test_ambiguous_or_preassigned_transfer_never_claimed(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content+' 261018000123')
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            with self.assertRaises(M.AmbiguousReceipt):M.reconcile(self.flow.pk,qr.pk)
            with connection.cursor() as cur:
                cur.execute("UPDATE bank_notifications SET description=%s,ma_chung_tu='261018000123' WHERE id=33937",[qr.transfer_content])
            with self.assertRaises(M.AmbiguousReceipt):M.reconcile(self.flow.pk,qr.pk)
            write.assert_not_called()
        self.assertEqual(self.flow.bank_receipts.count(),1)

    def test_deposit_scan_locks_selected_ids_and_rechecks_changes_before_claim(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content)
        rows=[self.row,dict(self.row,id=33937,is_check=0,ref_code='ref33937',description=qr.transfer_content,
                            transaction_time='2026-10-18 09:01:00',trans_amount=Decimal(500000)),
              dict(self.row,id=40000,description='khách khác')]
        with patch.object(connection.features,'has_select_for_update',True),patch.object(M.P,'query',
                side_effect=[rows,[rows[0],dict(rows[1],is_check=1)]]) as query:
            with self.assertRaisesMessage(ValueError,'vừa thay đổi'):
                M.collect(self.flow,dt.datetime(2026,10,17),dt.datetime(2026,10,18,10))
        self.assertNotIn('FOR UPDATE',query.call_args_list[0].args[0])
        self.assertIn('WHERE id IN (%s,%s) ORDER BY id FOR UPDATE',query.call_args_list[1].args[0])
        self.assertEqual(query.call_args_list[1].args[1],[33936,33937])
        self.assertEqual(self.flow.bank_receipts.count(),1)

    def test_closed_deposit_blocks_supplement_before_any_writes(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content)
        self.bill.fulfilment='delivered'
        self.bill.save(update_fields=['fulfilment'])
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            with self.assertRaisesMessage(ValueError,'đã đóng'):M.reconcile(self.flow.pk,qr.pk)
            with self.assertRaisesMessage(ValueError,'hoàn thành'):QR.save_instruction(self.flow,'BANK',None,company_bank=self.bank)
            write.assert_not_called()
        self.assertEqual(self.flow.bank_receipts.count(),1)

    def test_linked_draft_blocks_new_qr_before_reserving_bank_receipt(self):
        qr=self.issue_topup()
        self.transfer(qr.transfer_content)
        self.pmv.query.return_value=[{'TrnID':'DRAFT'}]
        with patch.object(M.gateway,'pmv_in_allocate') as write:
            with self.assertRaisesMessage(ValueError,'liên kết HĐ'):QR.save_instruction(self.flow,'BANK',None,company_bank=self.bank)
            with self.assertRaisesMessage(ValueError,'liên kết HĐ'):M.reconcile(self.flow.pk,qr.pk)
            write.assert_not_called()
        self.assertEqual(self.flow.bank_receipts.count(),1)
        self.assertEqual(MoneyFlowPayment.objects.filter(flow=self.flow).count(),2)
        with connection.cursor() as cur:
            cur.execute('SELECT is_check FROM bank_notifications WHERE id=33937')
            self.assertEqual(cur.fetchone()[0],0)

    def test_mobile_search_exact_old_tdc_only_while_due_without_changing_default_feed(self):
        from django.test import RequestFactory
        from apps.pos.money_flow_views import mobile_in, payment
        from django.urls import reverse
        self.issue_topup()
        self.enterContext(patch('apps.pos.quyen.chan'))
        self.enterContext(patch('apps.pos.mobile_customers.hydrate_customers'))
        self.enterContext(patch('apps.pos.vietqr.active_banks',return_value=[]))
        def get(key):
            request=RequestFactory().get('/banle/mobile/money-in/',{'key':key,'mine':'0'},HTTP_HX_REQUEST='true')
            request.user=SimpleNamespace(username='nv',is_authenticated=False)
            request.session={}
            return mobile_in(request)
        key=self.flow.source_id
        url=reverse('pos:money_flow_payment',args=[self.flow.pk,'BANK'])
        self.assertNotContains(get(''),url)
        self.assertNotContains(get(key[:-1]),url)
        self.assertContains(get(key.lower()),url)
        request=RequestFactory().get(url)
        request.session={}
        request.user=SimpleNamespace(username='nv',is_authenticated=False)
        self.assertContains(payment(request,self.flow.pk,'BANK'),'name="bank_amount" type="hidden" value="500000"')
        self.bill.fulfilment='applied'
        self.bill.save(update_fields=['fulfilment'])
        self.assertNotContains(get(key),url)
        self.bill.fulfilment='ready'
        self.bill.payment_plan={'declared_bank':'1000000'}
        self.bill.save()
        self.assertNotContains(get(key),url)
