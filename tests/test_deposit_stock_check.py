import json
from types import SimpleNamespace
from unittest.mock import patch,MagicMock
from django.test import TestCase,SimpleTestCase,RequestFactory,Client
from apps.pos import deposit_stock_check as C
from apps.pos.deposit_models import DepositStockCheck,DepositEvent
from apps.pmv import gateway as G

class ReceiptCheckTests(TestCase):
    def req(self,values,post=True):
        r=RequestFactory().post('/',values) if post else RequestFactory().get('/',values)
        r.user=SimpleNamespace(username='nv',is_authenticated=True,is_superuser=True)
        return r
    def row(self):
        return {'id':'TDC1','customer':'Khách','items':[{'key':'detail1','code':'SP1','name':'Nhẫn','gold':'18K','size':'14','checkable':True,'checked':False},{'key':'detail2','code':'Khách đặt','name':'Nhẫn đặt','gold':'24K','size':'','checkable':False,'checked':False}]}
    def test_scan_receipt_updates_only_stock_codes_and_remove_resets_null(self):
        with patch.object(C,'receipt',side_effect=lambda *args:self.row()),patch.object(C.G,'pmv_product_pcheck',return_value={'SP1':'X'}) as write:
            response=C.update(self.req({'code':'TDC1'}))
            self.assertEqual(response.status_code,200)
            self.assertEqual([i['checked'] for i in json.loads(response.content)['receipt']['items']],[True,False])
            write.assert_called_once_with(['SP1'],'X',target='kk')
            C.update(self.req({'action':'remove','code':'TDC1','item':'detail1'}))
            self.assertEqual(write.call_args.args,(['SP1'],None))
            self.assertEqual(C.update(self.req({'action':'remove','code':'TDC1','item':'detail2'})).status_code,409)
        self.assertEqual(DepositStockCheck.objects.count(),1)
        self.assertFalse(DepositStockCheck.objects.get().checks['receipt_checked'])
        self.assertEqual(DepositEvent.objects.count(),2)
    def test_clear_only_visible_codes_even_if_other_receipt_codes_are_missing(self):
        with patch.object(C,'PmvClient') as client,patch.object(C.G,'pmv_product_pcheck') as write:
            client.return_value.query.return_value=[{'TrnID':'TDC1','ProductDesc':'{"SP1":"Nhẫn"}'},{'TrnID':'TDC1','ProductDesc':'{"MISSING":"Mã cũ không có trên KK"}'},{'TrnID':'TDC1','ProductDesc':'{"Khách đặt":"Nhẫn đặt"}'}]
            response=C.update(self.req({'action':'clear','items':json.dumps([{'receipt':'TDC1','code':'SP1'}])}))
            self.assertEqual(response.status_code,200)
            self.assertEqual(client.return_value.query.call_args.args[1],('TDC1',))
            write.assert_called_once_with(['SP1'],None,target='kk')
    def test_clear_preserves_workshop_flag_for_same_code(self):
        from apps.pos.deposit_models import DepositOrderState
        from apps.pos.deposit_editor import held_products,index_samples
        sample={'uid':'c'*32,'code':'SP1','name':'Nhẫn','status':'held'}
        DepositOrderState.objects.create(target='kk',trn_id='TDC2',fulfilment='ready',
            pricing=index_samples({'lines':[{'samples':[sample]}]}))
        with patch.object(C,'PmvClient') as client,patch.object(C.G,'pmv_product_pcheck') as write:
            client.return_value.query.return_value=[{'TrnID':'TDC1','ProductDesc':'{"SP1":"Nhẫn"}'}]
            result=C.update(self.req({'action':'clear','items':json.dumps([{'receipt':'TDC1','code':'SP1'}])}))
            self.assertEqual(result.status_code,200)
            write.assert_called_once_with(['SP1'],None,target='kk')
        self.assertEqual([(s['id'],s['code'],s['due']) for s in held_products('kk')],[('TDC2','SP1',True)])
        self.assertContains(C.popup(self.req({},False)),'Cần trả')

    def test_clear_rejects_codes_not_in_selected_receipt(self):
        with patch.object(C,'PmvClient') as client,patch.object(C.G,'pmv_product_pcheck') as write:
            client.return_value.query.return_value=[{'TrnID':'TDC1','ProductDesc':'{"SP1":"Nhẫn"}'}]
            response=C.update(self.req({'action':'clear','items':json.dumps([{'receipt':'TDC1','code':'SP999'}])}))
            self.assertEqual(response.status_code,409);write.assert_not_called()
    def test_clear_malformed_list_does_not_write(self):
        with patch.object(C.G,'pmv_product_pcheck') as write:
            for payload in ('oops','{}','[null]'):
                self.assertEqual(C.update(self.req({'action':'clear','items':payload})).status_code,400)
            write.assert_not_called()
    def test_unknown_receipt_and_invalid_code_cannot_write(self):
        with patch.object(C,'receipt',return_value=None) as read,patch.object(C.G,'pmv_product_pcheck') as write:
            self.assertEqual(C.update(self.req({'code':'TDC NO'})).status_code,400);read.assert_not_called()
            self.assertEqual(C.update(self.req({'code':'TDC999'})).status_code,404)
            write.assert_not_called()
    def test_read_uses_kk_flags_and_does_not_write(self):
        row=self.row();row['items'][0]['checked']=True
        with patch.object(C,'receipt',return_value=row),patch.object(C.G,'pmv_product_pcheck') as write:
            data=json.loads(C.lookup(self.req({'code':'TDC1'},False)).content)
        self.assertEqual([i['checked'] for i in data['receipt']['items']],[True,False]);write.assert_not_called()
    def test_receipt_reads_pcheck_and_changed_detail_key(self):
        with patch.object(C.D,'header',return_value={'TrnID':'TDC1'}):
            c=MagicMock();raw={'TrnDTID':'1','ProductDesc':'{"SP1":"Nhẫn"}','GoldCode':'18K'}
            c.query.side_effect=[[raw],[{'ProductCode':'SP1','PCheck':'X'}]]
            first=C.receipt(c,'TDC1')['items'][0];self.assertTrue(first['checked'])
            c.query.side_effect=[[{**raw,'ProductDesc':'{"SP2":"Nhẫn"}'}],[{'ProductCode':'SP2','PCheck':None}]]
            second=C.receipt(c,'TDC1')['items'][0]
            self.assertNotEqual(first['key'],second['key']);self.assertFalse(second['checked'])

    def test_scan_skips_redundant_flag_lookup_and_uses_verified_gateway_result(self):
        with patch.object(C.D,'header',return_value={'TrnID':'TDC1'}), patch.object(C,'PmvClient') as client, \
             patch.object(C.G,'pmv_product_pcheck',return_value={'SP1':'X'}):
            client.return_value.query.return_value=[{'TrnDTID':'1','ProductDesc':'{"SP1":"Nhẫn"}','GoldCode':'610'}]
            r=C.update(self.req({'code':'TDC1'}))
            self.assertTrue(json.loads(r.content)['receipt']['items'][0]['checked'])
            client.return_value.query.assert_called_once()
            self.assertIn('TRN_DATCOC_DT',client.return_value.query.call_args.args[0])

    def test_successful_scan_marks_receipt_and_matches_workspace_items(self):
        with patch.object(C,'receipt',return_value=self.row()),patch.object(C.G,'pmv_product_pcheck',return_value={'SP1':'X'}):
            self.assertEqual(C.update(self.req({'code':'TDC1'})).status_code,200)
        raw=[{'ProductDesc':'{"SP1":"Nhẫn"}','GoldCode':'18K','Size':'14','SL':'1.000'},
             {'ProductDesc':'{"Khách đặt":"Nhẫn đặt"}','GoldCode':'24K','Size':''}]
        rows=[{'TrnID':'TDC1','items':[C.O.item_info(i) for i in raw]}, {'TrnID':'TDC2','items':raw}]
        C.annotate_receipt_checks(rows,'kk')
        self.assertEqual([r['receipt_checked'] for r in rows],[True,False])
        rows[0]['items'][0]['ProductCode']='SP2'
        C.annotate_receipt_checks(rows,'kk');self.assertFalse(rows[0]['receipt_checked'])
        rows[0]['items']=raw
        C.annotate_receipt_checks(rows,'sandbox');self.assertFalse(rows[0]['receipt_checked'])
    def test_unverified_scan_never_marks_receipt(self):
        with patch.object(C,'receipt',return_value=self.row()),patch.object(C.G,'pmv_product_pcheck',return_value={'SP1':None}):
            self.assertEqual(C.update(self.req({'code':'TDC1'})).status_code,409)
        self.assertFalse(DepositStockCheck.objects.exists())
    def test_clear_invalidates_other_scanned_receipts_with_same_product(self):
        for pk,codes in [('TDC1',['SP1']),('TDC2',['sp1']),('TDC3',['SP3'])]:
            DepositStockCheck.objects.create(target='kk',trn_id=pk,checks={'receipt_checked':True,'codes':codes})
        with patch.object(C,'PmvClient') as client,patch.object(C.G,'pmv_product_pcheck'):
            client.return_value.query.return_value=[{'TrnID':'TDC1','ProductDesc':'{"SP1":"Nhẫn"}'}]
            response=C.update(self.req({'action':'clear','items':json.dumps([{'receipt':'TDC1','code':'SP1'}])}))
            self.assertEqual(response.status_code,200)
        self.assertEqual(dict((r.trn_id,r.checks['receipt_checked']) for r in DepositStockCheck.objects.all()),{'TDC1':False,'TDC2':False,'TDC3':True})
    def test_clear_can_remove_marker_for_custom_only_receipt(self):
        row=self.row();row['items']=row['items'][1:]
        with patch.object(C,'receipt',return_value=row),patch.object(C.G,'pmv_product_pcheck',return_value={}):
            self.assertEqual(C.update(self.req({'code':'TDC1'})).status_code,200)
            self.assertTrue(DepositStockCheck.objects.get().checks['receipt_checked'])
            self.assertEqual(C.update(self.req({'action':'clear','items':'[]','receipts':'["TDC1"]'})).status_code,200)
        self.assertFalse(DepositStockCheck.objects.get().checks['receipt_checked'])
    def test_csrf_required_for_check_update(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post('/banle/dat-coc/kiem-hang/update/',{'code':'TDC1'}).status_code,403)

class PCheckGatewayTests(SimpleTestCase):
    def test_only_pcheck_is_written_and_read_back_before_commit(self):
        for value in ('X',None):
            cn=MagicMock();cur=cn.cursor.return_value;cur.rowcount=1;cur.fetchall.side_effect=[[('P1','SP1',None if value else 'X')],[('P1','SP1',value)]]
            with patch.object(G,'duoc_ghi_kk',return_value=True),patch('apps.pmv.models.PmvState.get',return_value='0'),patch.object(G,'_connect_dich',return_value=cn),patch.object(G,'_audit'):
                self.assertEqual(G.pmv_product_pcheck(['SP1'],value,target='kk'),{'SP1':value})
            statements=[call.args for call in cur.execute.call_args_list if call.args[0].startswith('UPDATE')]
            self.assertEqual(statements,[('UPDATE T_PRODUCT SET PCheck=? WHERE ProductID=?',(value,'P1'))]);cn.commit.assert_called_once()
    def test_failed_verification_rolls_back_entire_batch(self):
        cn=MagicMock();cur=cn.cursor.return_value;cur.rowcount=1;cur.fetchall.side_effect=[[('P1','SP1',None)],[('P1','SP1',None)]]
        with patch('apps.pmv.models.PmvState.get',return_value='0'),patch.object(G,'_connect_dich',return_value=cn),patch.object(G,'_audit'):
            with self.assertRaises(ValueError):G.pmv_product_pcheck(['SP1'],'X',target='sandbox')
        cn.rollback.assert_called_once();cn.commit.assert_not_called()
    def test_closed_kk_gate_never_connects(self):
        with patch.object(G,'duoc_ghi_kk',return_value=False),patch.object(G,'_connect_dich') as connect:
            with self.assertRaises(G.PmvBlocked):G.pmv_product_pcheck(['SP1'],'X',target='kk')
        connect.assert_not_called()


class RestoreCheckedTests(TestCase):
    def test_scanned_custom_items_restored_only_while_signature_matches(self):
        row={'TrnID':'D1','TrnDTID':'1','ProductDesc':'{"Khách đặt":"Nhẫn"}','CustName':'Khách A'}
        DepositStockCheck.objects.create(target='kk',trn_id='D1',checks={
            'receipt_checked':True,'signature':C.receipt_signature([row]),'codes':[]})
        c=MagicMock()
        c.query.return_value=[row]
        saved=C.checked_receipts(c)
        self.assertEqual([r['id'] for r in saved],['D1'])
        self.assertFalse(saved[0]['items'][0]['checkable'])
        c.query.return_value=[dict(row,Size='15')]
        self.assertEqual(C.checked_receipts(c),[])

    def test_restores_only_checked_stock_items_in_existing_receipts(self):
        raw=[{'TrnID':'D1','TrnDTID':'1','ProductDesc':'{"SP1":"Nhẫn"}','CustName':'Khách A'},
             {'TrnID':'D1','TrnDTID':'2','ProductDesc':'{"SP2":"Dây"}'},
             {'TrnID':'D2','TrnDTID':'3','ProductDesc':'{"Khách đặt":"Đặt mẫu"}'},
             {'TrnID':'D3','TrnDTID':'4','ProductDesc':'{"SP10":"Bông"}'}]
        c=MagicMock();c.query.side_effect=[raw,[{'ProductCode':'sp1'}]]
        rows=C.checked_receipts(c)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['id'],'D1')
        self.assertEqual([i['code'] for i in rows[0]['items']],['SP1'])
        self.assertTrue(rows[0]['items'][0]['checked'])
        self.assertIn("PCheck='X'",c.query.call_args.args[0])
        self.assertEqual(rows[0]['items'][0]['key'],C.item_payload({k:v for k,v in raw[0].items() if k not in ('TrnID','CustName')})['key'])
    def test_empty_receipts_do_not_query_entire_inventory(self):
        c=MagicMock();c.query.return_value=[]
        self.assertEqual(C.checked_receipts(c),[]);c.query.assert_called_once()
    def test_restore_is_read_only_and_requires_permission(self):
        req=RequestFactory().get('/');req.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        with patch.object(C,'checked_receipts',return_value=[]),patch.object(C.G,'pmv_product_pcheck') as write:
            self.assertEqual(json.loads(C.restore(req).content),{'receipts':[]});write.assert_not_called()
        req.user=SimpleNamespace(is_authenticated=False)
        from django.core.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):C.restore(req)
