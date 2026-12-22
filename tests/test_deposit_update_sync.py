import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from django.test import TestCase, SimpleTestCase
from apps.pos import deposit_update_sync as U, deposit_orders as O, deposits as D, deposit_editing as X
from apps.pos.deposit_models import DepositOrderState, DepositUpdateSync, DepositEvent
from apps.pmv import gateway as G

class SyncTests(TestCase):
    def setUp(self):
        self.c=SimpleNamespace(target='sandbox')
        self.h={'TrnID':'TDC1','EmpID':'E1','Description':O.pack_description(dt.date(2026,10,20),[]),'estimate':None}
        self.enterContext(patch.object(D,'header',return_value=self.h))
        self.client_mock=self.enterContext(patch('apps.pmv.client.PmvClient'))
        self.client_mock.return_value.query.return_value=[]
        self.notes=[{'date':'2026-10-12','text':'Khách hẹn lại'}]
        self.state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC1',employee_id='E2',promise=dt.date(2026,10,22),extra_notes=self.notes,payment_plan={'metadata_sync_status':'pending','metadata_sync_notes':self.notes})
        payload=U.make_payload(self.h,dt.date(2026,10,22),'E2','NV2',self.notes,'ready',{},username='nv')
        self.op=U.create(self.c,'TDC1','token',payload,{'sample1':b'validated-jpeg'})
    def test_retry_after_lost_response_preserves_notes_and_images(self):
        with patch.object(G,'pmv_deposit_metadata',side_effect=TimeoutError('lost')):
            result=U.execute(self.op.pk)
        self.assertEqual(result.status,'pending');self.assertTrue(result.photos)
        after={**self.h,'Description':self.op.payload['desired']['Description']}
        self.state.refresh_from_db()
        self.assertEqual(X.entries(after,self.state),self.notes)
        with patch.object(G,'pmv_deposit_metadata') as write:
            result=U.execute(self.op.pk)
        self.assertEqual(result.status,'done');self.assertEqual(result.photos,{})
        self.state.refresh_from_db();self.assertEqual(self.state.extra_notes,[])
        self.assertEqual(X.entries(after,self.state),self.notes)
        with patch.object(G,'pmv_deposit_metadata') as write:
            U.execute(self.op.pk);write.assert_not_called()
    def test_external_conflict_is_not_overwritten(self):
        with patch.object(G,'pmv_deposit_metadata',side_effect=ValueError('changed')):
            result=U.execute(self.op.pk)
        self.assertEqual(result.status,'review');self.assertEqual(result.payload['notes'],self.notes)
        self.assertTrue(U.pending('sandbox','TDC1'))

    def test_recovery_rechecks_closed_and_linked_before_metadata_or_full_update(self):
        for kind in ('metadata','full'):
            self.op.kind=kind
            self.op.save(update_fields=['kind'])
            for status,links,progress in [('P',[{'TrnID':'INV'}],'ready'),('C',[],'ready'),('P',[],'applied')]:
                with self.subTest(kind=kind,status=status,linked=bool(links)),patch.object(G,'pmv_deposit_metadata') as write:
                    self.h['Status']=status
                    self.state.fulfilment=progress
                    self.state.save()
                    self.client_mock.return_value.query.return_value=links
                    result=U.execute(self.op.pk)
                    self.assertEqual(result.status,'review',result.message)
                    self.assertIn('chỉ xem',result.message)
                    write.assert_not_called()
                    self.state.refresh_from_db()
                    self.assertEqual(self.state.fulfilment,progress)
                    self.assertEqual(self.state.extra_notes,self.notes)
    def test_full_update_readback_never_resends_vendor_proc(self):
        row={'ProductDesc':'Nhẫn','ProductCode':'Khách đặt','Mode':'new','GoldCode':'18K','SL':1,'Size':'12','Notes':'','GoldWeight':Decimal('80.123'),'TotalWeight':Decimal('80.123'),'DiamondWeight':0,'TaskPrice':100}
        self.op.kind='full';self.op.payload={**self.op.payload,'desired':{**self.op.payload['desired'],'CustID':'C1','TienCoc':'200000'},'expected_xml':D.xml_lines([row]),'local_version':0,'new_notes':self.notes};self.op.save()
        h={**self.h,**self.op.payload['desired'],'Status':'W'}
        with patch.object(D,'header',return_value=h),patch.object(D,'lines',return_value=[row]),patch('apps.pmv.client.PmvClient') as client:
            client.return_value.query.return_value=[]
            result=U.execute(self.op.pk);client.return_value.call.assert_not_called()
        self.assertEqual(result.status,'done',result.message)
        self.state.refresh_from_db();self.assertEqual(bytes(self.state.dc_photo_sample1),b'validated-jpeg')
    def test_full_update_keeps_per_sample_and_finished_photos_on_retry(self):
        import base64
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from django.test import override_settings
        from apps.pos import deposit_editor as E, deposit_photos as P
        row=dict(ProductDesc='Nhẫn',ProductCode='Khách đặt',Mode='new',GoldCode='18K',SL=1,
                 Size='12',Notes='',GoldWeight=Decimal('80'),TotalWeight=Decimal('80'),DiamondWeight=0,TaskPrice=100)
        samples=[dict(uid=u*32,code=code,status=status) for u,code,status in [('a','M01','held'),('b','','reference')]]
        pricing=E.index_samples({'lines':[{'ordered_name':'Nhẫn','code':'18K','samples':samples}]})
        self.op.kind='full'
        self.op.payload.update(desired={**self.op.payload['desired'],'CustID':'C1','TienCoc':'200000'},
            expected_xml=D.xml_lines([row]),local_version=0,new_notes=self.notes,pricing=pricing,
            sync_sample_photos=True,cash='200000',bank='0',quote_amount='8000000')
        keys=[f"sample_{s['uid']}_1" for s in samples]+['finished3']
        self.op.photos={k:base64.b64encode(k.encode()).decode() for k in keys}
        self.op.save()
        h={**self.h,**self.op.payload['desired'],'Status':'W'}
        with TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)), \
                patch.object(D,'header',return_value=h),patch.object(D,'lines',return_value=[row]):
            result=U.execute(self.op.pk)
            self.assertEqual(result.status,'done',result.message)
            self.state.refresh_from_db()
            paths=self.state.photos.copy()
            self.assertEqual(set(paths),set(keys))
            self.assertEqual(self.state.pricing,pricing)
            for key in keys:
                with P.storage().open(paths[key],'rb') as photo:
                    self.assertEqual(photo.read(),key.encode())
            U.execute(self.op.pk)
            self.state.refresh_from_db()
            self.assertEqual(self.state.photos,paths)

    def test_only_one_unresolved_update_per_receipt(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            U.create(self.c,'TDC1','another',self.op.payload,{})

    def test_only_failed_preflight_can_release_token_and_lock(self):
        from apps.pos.models import DepositSubmission
        submission=DepositSubmission.objects.create(token='submission',completed=True)
        self.op.kind='full'
        self.op.status='executing'
        self.op.save()
        self.assertTrue(U.release_unsent(self.op,submission.token))
        self.assertIsNone(U.pending('sandbox','TDC1'))
        submission.refresh_from_db()
        self.assertFalse(submission.completed)
        self.assertEqual(U.execute(self.op.pk).status,'unsent')
        submission.completed=True
        submission.save()
        sent=U.create(self.c,'TDC1','token',{**self.op.payload,'expected_xml':'<N/>'},{},kind='full')
        self.assertFalse(U.release_unsent(sent,submission.token))
        submission.refresh_from_db()
        self.assertTrue(submission.completed)
        self.assertEqual(U.pending('sandbox','TDC1'),sent)

    def test_full_cash_addition_rebases_proof_on_same_receipt(self):
        self.op.delete()
        self.state.target='kk';self.state.trn_date=dt.date(2026,10,12);self.state.bill_code='TDC1';self.state.save()
        item={'ProductDesc':'{"Khách đặt":"Nhẫn"}','GoldCode':'18K','SL':1,'Size':'12','Notes':'','TotalWeight':Decimal(1),'GoldWeight':Decimal(1),'DiamondWeight':Decimal(0),'TaskPrice':Decimal(0)}
        desc=O.pack_description(dt.date(2026,10,22),[])
        h={**self.h,'CustID':'C1','EmpID':'E2','TienCoc':Decimal(300000),'CashPay':Decimal(300000),'CardPay':Decimal(0),'Status':'R','Description':desc}
        payload=U.make_payload(h,dt.date(2026,10,22),'E2','NV2',[],'ready',{},username='nv',local_version=self.state.version,cash='300000',bank='0')
        payload['desired'].update(CustID='C1',TienCoc='300000')
        payload.update(auto_deposit_code=True,auto_deposit_since='2026-10-12')
        payload.update(full_tender={'cash':'300000','bank':'0','direct':True},expected_xml=D.xml_lines([item],'TDC1'),requirements_flags={'requirements_enabled':True,'requirements_template':'pair','document_type':'order'},requirements_html='<p>Đặt 2 nhẫn giống y mẫu:</p>')
        op=U.create(SimpleNamespace(target='kk'),'TDC1','full-cash',payload,{},kind='full')
        with patch.object(D,'header',return_value=h),patch.object(D,'lines',return_value=[item]):
            result=U.execute(op.pk)
        self.assertEqual(result.status,'done',result.message)
        from apps.pos.deposit_money import direct_settlement_valid
        self.assertTrue(direct_settlement_valid('TDC1',Decimal(300000),Decimal(300000),Decimal(0)))
        self.state.refresh_from_db()
        self.assertTrue(self.state.payment_plan['requirements_enabled'])
        self.assertTrue(self.state.payment_plan['auto_deposit_code'])
        self.assertEqual(self.state.payment_plan['auto_deposit_since'],'2026-10-12')
        self.assertEqual(self.state.payment_plan['requirements_template'],'pair')
        self.assertEqual(self.state.payment_plan['document_type'],'order')
        self.assertIn('Đặt 2 nhẫn',self.state.requirements_html)

    def test_requirements_restored_from_outbox_and_sanitized(self):
        self.op.payload['requirements_html']='<p onclick=bad()>💎 <b>Khắc tên</b></p><script>bad()</script>'
        self.op.save(update_fields=['payload'])
        with patch.object(G,'pmv_deposit_metadata'):
            self.assertEqual(U.execute(self.op.pk).status,'done')
        self.state.refresh_from_db()
        self.assertEqual(self.state.requirements_html,'<p>💎 <b>Khắc tên</b></p>')

    def test_metadata_write_does_not_erase_refund_evidence(self):
        from apps.pos.deposit_money import same_completed_money, money_stamp
        before={'TrnID':'TDC1','CustID':'C1','Status':'W','TrnDateTime_Upd':'old','TienCoc':200000,'CashPay':0,'CardPay':0}
        after={**before,'TrnDateTime_Upd':'new'}
        self.assertTrue(same_completed_money(self.c,before,after))
        self.assertNotEqual(money_stamp(self.c,before),money_stamp(self.c,after))
        self.assertFalse(same_completed_money(self.c,before,{**after,'CashPay':1}))

    def test_canonical_xml_preserves_weights_and_ignores_row_order(self):
        self.assertEqual(U.canonical_xml('<N><R><GoldWeight>0.80000000</GoldWeight></R></N>'),U.canonical_xml('<N><R><GoldWeight>0.8</GoldWeight></R></N>'))

class MetadataGatewayTests(SimpleTestCase):
    def setUp(self):
        self.cn=MagicMock();self.cur=self.cn.cursor.return_value;self.cur.rowcount=1
        self.old=O.pack_description(dt.date(2026,10,20),[])
        self.new=O.pack_description(dt.date(2026,10,22),[{'date':'2026-10-12','text':'Ghi chú'}])
        for p in [patch.object(G,'_connect_dich',return_value=self.cn),patch.object(G,'_audit'),patch('apps.pmv.models.PmvState.get',return_value='0')]:
            p.start();self.addCleanup(p.stop)
    def call(self):
        return G.pmv_deposit_metadata('TDC1',{'Description':self.old,'EmpID':'E1'},{'Description':self.new,'EmpID':'E2'},target='sandbox')
    def test_only_metadata_updated(self):
        self.cur.fetchone.side_effect=[(self.old,'E1'),None,('E2',),(self.new,'E2')]
        self.call()
        updates=[c.args[0] for c in self.cur.execute.call_args_list if c.args[0].startswith('UPDATE')]
        self.assertEqual(len(updates),1)
        for forbidden in ('TienCoc','CashPay','CardPay','Status=','TRN_DATCOC_DT'):self.assertNotIn(forbidden,updates[0])
        self.cn.commit.assert_called_once()
    def test_retry_already_committed_does_not_update_again(self):
        self.cur.fetchone.side_effect=[(self.new,'E2'),None,(self.new,'E2')]
        self.call()
        self.assertFalse(any(c.args[0].startswith('UPDATE') for c in self.cur.execute.call_args_list))
    def test_external_edit_rolls_back(self):
        self.cur.fetchone.side_effect=[(O.pack_description(None,'Ngoài web'),'E3'),None]
        with self.assertRaisesMessage(ValueError,'không ghi đè'):self.call()
        self.cn.rollback.assert_called_once();self.cn.commit.assert_not_called()

    def test_metadata_blocks_when_linked_before_commit(self):
        self.cur.fetchone.side_effect=[(self.old,'E1'),('SALE',)]
        with self.assertRaisesMessage(ValueError,'HĐ PMV'):self.call()
        self.assertFalse(any(c.args[0].startswith('UPDATE') for c in self.cur.execute.call_args_list))
        self.cn.rollback.assert_called_once()


class FullUpdateTienDoThatTests(TestCase):
    """23/12/2026: UPDATE đầy đủ phải so với tình trạng THẬT của phiếu (trước đây work thiếu 'fulfilment' → luôn coi là 'new')."""
    def setUp(self):
        from apps.pos import deposit_operations as OP
        self.row={'ProductDesc':'Nhẫn','ProductCode':'Khách đặt','Mode':'new','GoldCode':'18K','SL':2,'Size':'12','Notes':'',
                  'GoldWeight':Decimal('8'),'TotalWeight':Decimal('8'),'DiamondWeight':0,'TaskPrice':100}
        self.h={'TrnID':'TDC1','EmpID':'E1','Description':O.pack_description(dt.date(2026,10,20),[]),'estimate':None}
        self.state=DepositOrderState.objects.create(target='sandbox',trn_id='TDC1',employee_id='E2',
            item_signature=OP.signature([O.item_info(self.row)]),payment_plan={'metadata_sync_status':'done'})
        self.n=0

    def chay(self, progress, new_notes=()):
        self.n+=1
        payload=U.make_payload(self.h,dt.date(2026,10,22),'E2','NV2',[],progress,{},username='nv')
        op=U.create(SimpleNamespace(target='sandbox'),'TDC1',f'tk{self.n}',payload,{},kind='full')
        self.state.refresh_from_db()
        op.payload={**op.payload,'desired':{**op.payload['desired'],'CustID':'C1','TienCoc':'200000'},
                    'expected_xml':D.xml_lines([self.row]),'local_version':self.state.version,'new_notes':list(new_notes)}
        op.save()
        h={**self.h,**op.payload['desired'],'Status':'P'}
        with patch.object(D,'header',return_value=h),patch.object(D,'lines',return_value=[self.row]),\
                patch('apps.pmv.client.PmvClient') as client:
            client.return_value.query.return_value=[]
            result=U.execute(op.pk)
        self.state.refresh_from_db()
        return result

    def test_phieu_moi_tren_phieu_dang_huy_thi_bo_huy_va_ghi_truoc_sau(self):
        self.state.fulfilment='cancelled';self.state.cancellation_policy='refund';self.state.save()
        result=self.chay('new')
        self.assertEqual(result.status,'done',result.message)
        self.assertEqual((self.state.fulfilment,self.state.cancellation_policy),('new',''))
        ev=DepositEvent.objects.get(action='update_synced')
        self.assertEqual((ev.data['before'],ev.data['after']),({'progress':'cancel_refund'},{'progress':'new'}))

    def test_giu_nguyen_huy_khong_doi_ly_do_lan_hai(self):
        self.state.fulfilment='cancelled';self.state.cancellation_policy='refund';self.state.save()
        result=self.chay('cancel_refund')
        self.assertEqual(result.status,'done',result.message)
        self.assertEqual((self.state.fulfilment,self.state.cancellation_policy),('cancelled','refund'))
        ev=DepositEvent.objects.get(action='update_synced')
        self.assertEqual(ev.data['after'],{'progress':'cancel_refund'})

    def test_giu_nguyen_tien_do_partial_khong_xoa_so_mon(self):
        mon=[{'quantity':2,'code':'Khách đặt','ready':2,'delivered':1}]
        self.state.fulfilment='partial';self.state.items=mon;self.state.save()
        result=self.chay('partial')
        self.assertEqual(result.status,'done',result.message)
        self.assertEqual((self.state.fulfilment,self.state.items),('partial',mon))

    def test_metadata_khong_ghi_truoc_sau(self):
        payload=U.make_payload(self.h,dt.date(2026,10,22),'E2','NV2',[],'ready',{},username='nv')
        op=U.create(SimpleNamespace(target='sandbox'),'TDC1','tk-meta',payload,{})
        with patch.object(D,'header',return_value={**self.h,'Status':'P'}),patch('apps.pmv.client.PmvClient') as client,\
                patch.object(G,'pmv_deposit_metadata'):
            client.return_value.query.return_value=[]
            result=U.execute(op.pk)
        self.assertEqual(result.status,'done',result.message)
        data=DepositEvent.objects.get(action='update_synced').data
        self.assertEqual((data['sync'],data['kind']),(op.pk,'metadata'))
        self.assertNotIn('before',data);self.assertNotIn('after',data)   # chỉ UPDATE đầy đủ mới ghi trước/sau

    def test_giu_huy_khi_mon_doi_khong_doi_ly_do_va_khong_ket(self):
        from apps.pos import deposit_operations as OP
        cu={**self.row,'Size':'13'}                                      # chữ ký món lúc hủy khác dòng PMV đọc lại
        self.state.fulfilment='cancelled';self.state.cancellation_policy='keep'
        self.state.item_signature=OP.signature([O.item_info(cu)]);self.state.save()
        result=self.chay('cancel_keep')
        self.assertEqual(result.status,'done',result.message)
        self.assertEqual((self.state.fulfilment,self.state.cancellation_policy),('cancelled','keep'))

    def test_doi_chinh_sach_huy_van_bat_buoc_ly_do(self):
        self.state.fulfilment='cancelled';self.state.cancellation_policy='keep';self.state.save()
        result=self.chay('cancel_refund')
        self.assertEqual(result.status,'review')
        self.assertIn('phải có lý do',result.message)
        self.state.refresh_from_db();self.assertEqual(self.state.cancellation_policy,'keep')
