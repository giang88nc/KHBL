import datetime as dt
from decimal import Decimal as Q
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from apps.pos import money_in as M
from apps.pos.models import MoneyFlow,MoneyFlowPayment,MoneyFlowBankReceipt,GoldBill
from apps.pos.pawn_bank_reconcile import checked_total

class CumulativeBankTests(TestCase):
    def setUp(self):
        self.ref='TDC260900000001'
        GoldBill.all_objects.create(target='kk',trn_id=self.ref,bill_kind='deposit',bill_code='26-09-10-000001',trn_date=dt.date(2026,9,10),status='P')
        self.flow=MoneyFlow.objects.create(service='DEPOSIT',direction='IN',source_system='KHBL',source_type='gold_bill_deposit',source_id=self.ref,source_bill_code=self.ref,expected_amount=1000000,cash_amount=1000000,business_date=dt.date(2026,9,10))
        MoneyFlowPayment.objects.create(flow=self.flow,method='BANK',bank_account='123',bank_code='VCB',transfer_content=self.ref,amount=500000)
    def row(self,n,amount,day):
        return {'id':n,'ref_code':'BANK'+str(n),'bank_number':'123','bank_name':'VCB','transaction_time':day+' 10:00:00','trans_amount':Q(amount),'direction':'in','description':'khach nop them '+self.ref,'is_check':0}
    def test_same_receipt_accumulates_unique_transfers_across_days(self):
        rows=[self.row(1,100000,'2026-09-10'),self.row(2,200000,'2026-10-12')]
        with patch.object(M.P,'query',return_value=rows),patch.object(M.P,'same_bank',return_value=True):
            old,new=M.collect(self.flow,dt.datetime(2026,9,10),dt.datetime(2026,10,12,23,59))
        self.assertEqual(len(new),2)
        self.assertEqual(checked_total(self.flow.expected_amount,[r['trans_amount'] for r,k in new]),(Q(300000),Q(700000)))
    def test_already_consumed_notification_is_not_counted_again(self):
        row=self.row(1,100000,'2026-09-10');row['is_check']=1
        MoneyFlowBankReceipt.objects.create(flow=self.flow,notification_id=1,bank_identity=M.P.identity(row),amount=100000,status='applied',evidence={k:str(v) if isinstance(v,Q) else v for k,v in row.items()})
        with patch.object(M.P,'query',return_value=[row]),patch.object(M.P,'same_bank',return_value=True):
            old,new=M.collect(self.flow,dt.datetime(2026,9,10),dt.datetime(2026,10,12,23,59))
        self.assertEqual(len(old),1);self.assertEqual(new,[])
    def test_source_date_limit_removed_only_for_deposit(self):
        stamp=dt.datetime(2026,9,10);now=timezone.make_aware(dt.datetime(2026,10,12,12))
        with patch.object(M,'source',return_value=(stamp,Q(1000000),{})),patch.object(M.timezone,'localtime',return_value=now):
            M.check_source(self.flow,creating=True)
            self.flow.source_type='gold_bill_retail'
            with self.assertRaises(ValueError):M.check_source(self.flow,creating=True)

    def test_previous_day_one_million_plus_today_half_million(self):
        self.flow.expected_amount=Q(1500000);self.flow.bank_amount=Q(1000000);self.flow.cash_amount=Q(500000);self.flow.save()
        old_row=self.row(1,1000000,'2026-09-10');old_row['is_check']=1
        MoneyFlowBankReceipt.objects.create(flow=self.flow,notification_id=1,bank_identity=M.P.identity(old_row),amount=1000000,status='applied',evidence={k:str(v) if isinstance(v,Q) else v for k,v in old_row.items()})
        rows=[old_row,self.row(2,500000,'2026-10-12')]
        with patch.object(M.P,'query',return_value=rows),patch.object(M.P,'same_bank',return_value=True):
            old,new=M.collect(self.flow,dt.datetime(2026,9,10),dt.datetime(2026,10,12,23,59))
        bank,cash=checked_total(self.flow.expected_amount,[r.amount for r in old]+[r['trans_amount'] for r,k in new])
        self.assertEqual((bank,cash),(Q(1500000),Q(0)))
        self.assertEqual([r['id'] for r,k in new],[2])

    def test_verified_old_engine_evidence_is_moved_once(self):
        from apps.pos.deposit_models import DepositMoneyOperation
        from apps.pos.deposit_bank import fingerprint
        row=self.row(1,1000000,'2026-09-10');row.update(is_check=1,bill_code_raw=self.ref)
        self.flow.bank_amount=Q(1000000);self.flow.save()
        DepositMoneyOperation.objects.create(target='kk',trn_id=self.ref,kind='bank_reconcile',status='done',amount=1000000,cash=0,bank=1000000,token='legacy-1',evidence={'bank':{k:str(v) if isinstance(v,Q) else v for k,v in row.items()},'bank_fingerprint':fingerprint(row)})
        with patch.object(M.P,'query',return_value=[row]):
            M.import_verified_deposit_receipts(self.flow)
            M.import_verified_deposit_receipts(self.flow)
        self.assertEqual(MoneyFlowBankReceipt.objects.filter(flow=self.flow).count(),1)
        self.assertEqual(self.flow.bank_receipts.get().amount,Q(1000000))

    def test_background_job_includes_old_deposit_with_added_unreconciled_amount(self):
        from io import StringIO
        from django.core.management import call_command
        self.flow.business_date=dt.date(2026,9,10);self.flow.cash_amount=500000;self.flow.save()
        MoneyFlowPayment.objects.filter(flow=self.flow).update(status='success')
        out=StringIO()
        with patch('apps.pos.management.commands.reconcile_pawn_in.timezone.localdate',return_value=dt.date(2026,10,12)):
            call_command('reconcile_pawn_in',stdout=out)
        self.assertIn('reference='+self.ref,out.getvalue())

    def test_bank_allocation_blocks_pmv_link_before_any_write(self):
        from unittest.mock import MagicMock
        from apps.pmv import gateway as G
        expected=dict(TrnID=self.ref,BillCode='',TrnDate='2026-09-10 00:00:00',TrnTime='10:00:00',TrnDateTime_Upd='old',Status='P',CashPay='500000',CardPay='1000000',TienCoc='1500000')
        cn=MagicMock();cur=cn.cursor.return_value
        cur.fetchall.return_value=[tuple(expected.values())];cur.fetchone.side_effect=[None,('SALE',)]
        with patch.object(G,'_connect_dich',return_value=cn),patch('apps.pmv.models.PmvState.get',return_value='0'),patch.object(G,'_audit'):
            with self.assertRaisesMessage(ValueError,'HĐ PMV'):G.pmv_in_allocate('DEPOSIT',expected,1500000,target='sandbox')
        self.assertFalse(any(c.args[0].startswith('UPDATE') for c in cur.execute.call_args_list))
        cn.rollback.assert_called_once()
