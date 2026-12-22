from unittest.mock import patch, MagicMock
from decimal import Decimal as Q
from django.test import SimpleTestCase
from apps.pos.deposit_money import batch_direct_settlements
from apps.pos import deposit_workspace as W

class DirectBatchTests(SimpleTestCase):
    def test_direct_proof_requires_flow_write_and_matching_bank_receipts(self):
        h={'TrnID':'D1','Status':'C','TienCoc':Q(1000),'CashPay':Q(700),'CardPay':Q(300)}
        with patch('apps.pos.models.MoneyFlow.objects') as flows,patch('apps.pos.models.MoneyFlowSourceWrite.objects') as writes,patch('apps.pos.models.MoneyFlowBankReceipt.objects') as receipts:
            flows.filter.return_value.values.return_value=[{'id':1,'source_id':'D1','expected_amount':Q(1000),'cash_amount':Q(700),'bank_amount':Q(300)}]
            writes.filter.return_value.values.return_value=[{'flow_id':1,'total':Q(1000),'cash':Q(700),'bank':Q(300)}]
            records=receipts.filter.return_value.values.return_value.annotate
            records.return_value=[{'flow_id':1,'total':Q(300)}]
            self.assertEqual(batch_direct_settlements([h],'kk'),{'D1'})
            records.return_value=[{'flow_id':1,'total':Q(299)}]
            self.assertEqual(batch_direct_settlements([h],'kk'),set())
    def test_workspace_accepts_proven_direct_receipt_without_till(self):
        h={'TrnID':'D1','Status':'C','ShopID':'S1','CustID':'C1','TienCoc':1000,'CashPay':700,'CardPay':300}
        link={'DatCocID':'D1','TrnID':'INV','Status':'C','kind':'sell','CustID':'C1','TienCoc':1000,'invoice_tx_count':1,'invoice_posted':1}
        snapshot={'headers':[h],'items':{},'links':[link],'direct_settlements':{'D1'}}
        r=W.prepare(snapshot)[0]
        self.assertTrue(r['application_applied'])
        link['TienCoc']=900
        self.assertFalse(W.prepare(snapshot)[0]['application_applied'])
