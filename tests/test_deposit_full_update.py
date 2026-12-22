from decimal import Decimal as Q
from unittest.mock import patch,MagicMock
from django.test import SimpleTestCase
from apps.pmv import gateway as G

class FullGatewayTests(SimpleTestCase):
    def setUp(self):
        self.h={'TrnID':'TDC1','Status':'R','CustID':'C1','TienCoc':Q(200000),'CashPay':Q(200000),'CardPay':Q(0),'TrnDateTime_Upd':'old'}
        self.params={'p_TrnID':'TDC1','p_CustID':'C1','p_TienCoc':'300000','p_EmpID':'E1','p_Description':'{}','p_XML':'<NewDataSet/>','p_UserUpd':'U1','p_TrnDateTime_Upd':'old'}
        self.cn=MagicMock();self.cur=self.cn.cursor.return_value
        for p in [patch.object(G,'_connect_dich',return_value=self.cn),patch.object(G,'_audit'),patch('apps.pmv.models.PmvState.get',return_value='0'),patch.object(G,'_drain',return_value=(0,[[{'ErrCode':0,'TrnID':'TDC1'}]]))]:p.start();self.addCleanup(p.stop)
    def rows(self,till=False,linked=False):
        self.cur.fetchall.side_effect=[list([tuple(self.h.values())]),[('TILL',)] if till else [],[('HĐ',)] if linked else [],[]]
        self.cur.fetchone.side_effect=[None,('R',Q(300000),Q(300000),Q(0))]
    def test_vendor_full_preserves_progress_status_and_adds_cash_once(self):
        self.rows();G.pmv_deposit_full_update(self.h,self.params,300000,0,target='sandbox')
        writes=[c.args for c in self.cur.execute.call_args_list if c.args[0].startswith('UPDATE')]
        self.assertEqual(writes[0][0],"UPDATE TRN_DATCOC SET Status='W' WHERE TrnID=?")
        self.assertEqual(writes[-1][1],('R',Q(300000),Q(0),'TDC1'));self.cn.commit.assert_called_once()
    def test_unapplied_till_receipt_can_add_without_changing_old_till(self):
        self.rows(till=True)
        G.pmv_deposit_full_update(self.h,self.params,300000,0,target='sandbox')
        self.cn.commit.assert_called_once()
        self.assertFalse(any('UPDATE T_TILL' in c.args[0] for c in self.cur.execute.call_args_list))
    def test_linked_receipt_blocks_even_unchanged_money(self):
        self.params['p_TienCoc']='200000';self.rows(linked=True)
        with self.assertRaisesMessage(ValueError,'HĐ PMV'):G.pmv_deposit_full_update(self.h,self.params,200000,0,target='sandbox')
        self.assertFalse(any(c.args[0].startswith('UPDATE') for c in self.cur.execute.call_args_list))
    def test_linked_invoice_amount_is_not_changed(self):
        self.rows(linked=True)
        with self.assertRaisesMessage(ValueError,'HĐ PMV'):G.pmv_deposit_full_update(self.h,self.params,300000,0,target='sandbox')
        self.cn.commit.assert_not_called()
    def test_money_readback_mismatch_rolls_back(self):
        self.rows();self.cur.fetchone.side_effect=[None,('W',Q(300000),Q(300000),Q(0))]
        with self.assertRaises(ValueError):G.pmv_deposit_full_update(self.h,self.params,300000,0,target='sandbox')
        self.cn.rollback.assert_called_once();self.cn.commit.assert_not_called()

    def test_additional_half_million_retains_verified_bank_million(self):
        self.h.update(TienCoc=Q(1000000),CashPay=Q(0),CardPay=Q(1000000));self.params['p_TienCoc']='1500000'
        self.rows(till=True);self.cur.fetchone.side_effect=[None,('R',Q(1500000),Q(500000),Q(1000000))]
        G.pmv_deposit_full_update(self.h,self.params,500000,1000000,target='sandbox')
        self.cn.commit.assert_called_once()
        self.assertIn(('R',Q(500000),Q(1000000),'TDC1'),[c.args[1] for c in self.cur.execute.call_args_list if len(c.args)>1])
