import io
import json
import uuid
from unittest.mock import patch

from PIL import Image
import zxingcpp
from django.core import signing
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.pos import mobile_camera as camera
from apps.pos.models import MobileCameraPhoto
from apps.pos.photo_codes import decode_photo


def barcode_image(raw,format):
    barcode=zxingcpp.create_barcode(raw,format)
    return Image.fromarray(zxingcpp.write_barcode_to_image(barcode,scale=5)).convert('RGB')


def encoded(image):
    stream=io.BytesIO();image.save(stream,format='PNG');return stream.getvalue()


class PhotoCodeTests(SimpleTestCase):
    def setUp(self):cache.clear()

    def test_single_types_keep_raw_and_format(self):
        for format,kind,state,raw in (
            (zxingcpp.BarcodeFormat.QRCode,'qr','readable','SP260123'),
            (zxingcpp.BarcodeFormat.Code39,'barcode','barcode_readable','261007000121'),
            (zxingcpp.BarcodeFormat.Code128,'barcode','barcode_readable','BILL-001'),
            (zxingcpp.BarcodeFormat.DataMatrix,'2d','matrix_readable','DM260123'),
            (zxingcpp.BarcodeFormat.Aztec,'2d','matrix_readable','AZ260123'),
            (zxingcpp.BarcodeFormat.PDF417,'2d','matrix_readable','PDF260123'),
        ):
            with self.subTest(format=str(format)):
                result=decode_photo(encoded(barcode_image(raw,format)))
                self.assertEqual(result['codes'][0]['text'],raw)
                self.assertEqual(result['codes'][0]['kind'],kind)
                self.assertFalse(result['multiple'])
                self.assertEqual(camera._code_fields(result),(state,raw))

    def test_multiple_qr_and_mixed_and_identical_instances(self):
        qr=barcode_image('SP260123',zxingcpp.BarcodeFormat.QRCode)
        for second in (qr,barcode_image('SP260124',zxingcpp.BarcodeFormat.QRCode),
                       barcode_image('261007000121',zxingcpp.BarcodeFormat.Code39)):
            image=Image.new('RGB',(qr.width+second.width+80,max(qr.height,second.height)+40),'white')
            image.paste(qr,(10,10));image.paste(second,(qr.width+60,10))
            result=decode_photo(encoded(image))
            self.assertTrue(result['multiple'])
            self.assertGreaterEqual(result['detected_count'],2)
            self.assertEqual(camera._code_fields(result),('multiple_qr',''))

    def test_empty_text_is_not_detected(self):
        self.assertEqual(camera._code_fields({'codes':[{'text':'','format':'Code39'}]}),('not_detected',''))
        self.assertEqual(camera._code_fields(None),('not_detected',''))
        self.assertEqual(decode_photo(encoded(Image.new('RGB',(1200,900),'white')))['codes'],[])

    def test_prepare_uses_no_sql_and_reuses_work(self):
        owner={'key':'employee:24','employee_id':24,'name':'Test employee'}
        token=signing.dumps(owner,salt='camera-owner')
        request=RequestFactory().post('/banle/mobile/camera/photos/',{
            'action':'prepare','photo':SimpleUploadedFile('qr.png',encoded(barcode_image('SP260123',zxingcpp.BarcodeFormat.QRCode)))},HTTP_X_CAMERA_OWNER=token)
        response=camera.photos(request)
        self.assertEqual(response.status_code,200)
        result=json.loads(response.content)
        prepared=camera._prepared_from_token(owner,result['prepared'])
        self.assertTrue(prepared['jpeg'])
        self.assertEqual(camera._code_fields(prepared['result']),('readable','SP260123'))
        with patch('apps.pos.photo_codes.decode_photo') as decode:
            request=RequestFactory().post('/banle/mobile/camera/photos/',{'action':'check','prepared':result['prepared']},HTTP_X_CAMERA_OWNER=token)
            self.assertEqual(camera.photos(request).status_code,200)
            decode.assert_not_called()


class PreparedPhotoSaveTests(TestCase):
    def setUp(self):
        cache.clear();self.factory=RequestFactory()
        self.owner={'key':'employee:24','employee_id':24,'name':'Test employee'}
        self.token=signing.dumps(self.owner,salt='camera-owner')

    def prepare(self,image):
        prepared,token=camera._prepare_photo(self.owner,encoded(image))
        return prepared,token

    def save(self,token,id=None,owner_token=None):
        request=self.factory.post('/banle/mobile/camera/photos/',{'prepared':token,'capture_id':str(id or uuid.uuid4())},HTTP_X_CAMERA_OWNER=owner_token or self.token)
        return camera.photos(request)

    def test_token_only_save_keeps_all_single_code_types_and_is_idempotent(self):
        for format,raw in ((zxingcpp.BarcodeFormat.QRCode,'SP1'),(zxingcpp.BarcodeFormat.Code39,'261007000121'),(zxingcpp.BarcodeFormat.DataMatrix,'DM1')):
            prepared,token=self.prepare(barcode_image(raw,format));id=uuid.uuid4()
            with patch('apps.pos.photo_codes.decode_photo') as decode,patch('apps.pos.mobile_camera.purge_photos') as purge:
                response=self.save(token,id);self.assertEqual(response.status_code,200)
                self.assertEqual(self.save(token,id).status_code,200)
                decode.assert_not_called();purge.assert_not_called()
            row=MobileCameraPhoto.objects.get(pk=id)
            self.assertEqual(row.qr_text,raw);self.assertEqual(row.byte_size,len(prepared['jpeg']))
            self.assertEqual(MobileCameraPhoto.objects.filter(pk=id).count(),1)
            with patch('apps.pos.photo_codes.decode_photo') as decode:
                self.assertEqual(camera.photo_qr_text(row),raw);decode.assert_not_called()

    def test_multiple_warns_without_choosing_raw(self):
        qr=barcode_image('SP1',zxingcpp.BarcodeFormat.QRCode)
        image=Image.new('RGB',(qr.width*2+100,qr.height+20),'white');image.paste(qr,(0,0));image.paste(qr,(qr.width+100,0))
        _,token=self.prepare(image);response=self.save(token)
        row=MobileCameraPhoto.objects.get(pk=json.loads(response.content)['id'])
        self.assertEqual(row.qr_state,'multiple_qr');self.assertEqual(row.qr_text,'')
        with self.assertRaisesMessage(RuntimeError,'Hơn 1 mã trên hình'):camera.photo_qr_text(row)

    def test_blank_and_cache_expiry_and_cross_owner(self):
        _,token=self.prepare(Image.new('RGB',(400,400),'white'))
        response=self.save(token);row=MobileCameraPhoto.objects.get(pk=json.loads(response.content)['id'])
        self.assertEqual((row.qr_state,row.qr_text),('not_detected',''))
        other=signing.dumps({**self.owner,'key':'employee:99','employee_id':99},salt='camera-owner')
        self.assertEqual(self.save(token,owner_token=other).status_code,403)
        cache.clear();response=self.save(token)
        self.assertEqual(response.status_code,409)
        self.assertEqual(json.loads(response.content)['code'],'prepared_expired')

    def test_cannot_update_other_owners_capture(self):
        _,token=self.prepare(Image.new('RGB',(400,400),'white'))
        id=uuid.UUID(json.loads(self.save(token).content)['id'])
        other={**self.owner,'key':'employee:99','employee_id':99}
        _,other_prepared=camera._prepare_photo(other,encoded(Image.new('RGB',(400,400),'white')))
        owner_token=signing.dumps(other,salt='camera-owner')
        self.assertEqual(self.save(other_prepared,id,owner_token).status_code,403)
        self.assertEqual(MobileCameraPhoto.objects.get(pk=id).owner_key,self.owner['key'])

    def test_thumbnail_reads_only_thumbnail_and_does_not_purge(self):
        prepared,token=self.prepare(barcode_image('SP1',zxingcpp.BarcodeFormat.QRCode))
        id=json.loads(self.save(token).content)['id']
        request=self.factory.get('/banle/mobile/camera/photos/'+id+'/?thumb=1',HTTP_X_CAMERA_OWNER=self.token)
        with CaptureQueriesContext(connection) as queries,patch.object(camera,'purge_photos') as purge:
            response=camera.photos(request,id)
            purge.assert_not_called()
        self.assertEqual(response.content,prepared['thumbnail'])
        self.assertEqual(len(queries),1)
        self.assertNotIn('"jpeg"',queries[0]['sql'])

    def test_empty_text_migration_preserves_multiple_and_readable_raw(self):
        import importlib
        from django.apps import apps
        from types import SimpleNamespace
        _,token=self.prepare(Image.new('RGB',(400,400),'white'))
        id=json.loads(self.save(token).content)['id']
        migration=importlib.import_module('apps.pos.migrations.0059_camera_empty_text_not_detected')
        MobileCameraPhoto.objects.filter(pk=id).update(qr_state='barcode_readable')
        migration.normalize_empty_text(apps,SimpleNamespace(connection=connection))
        self.assertEqual(MobileCameraPhoto.objects.get(pk=id).qr_state,'not_detected')
        MobileCameraPhoto.objects.filter(pk=id).update(qr_state='multiple_qr')
        migration.normalize_empty_text(apps,SimpleNamespace(connection=connection))
        self.assertEqual(MobileCameraPhoto.objects.get(pk=id).qr_state,'multiple_qr')

    def test_one_hour_gallery_and_direct_access_including_legacy_expiry(self):
        from datetime import timedelta
        from django.utils import timezone
        from types import SimpleNamespace
        from apps.pos import customer_bridge
        _,token=self.prepare(Image.new('RGB',(40,40),'white'))
        ids=[json.loads(self.save(token).content)['id'] for _ in range(3)]
        now=timezone.now()
        for id,age in zip(ids,(59,60,61)):
            MobileCameraPhoto.objects.filter(pk=id).update(created_at=now-timedelta(minutes=age),expires_at=now+timedelta(hours=24))
        request=self.factory.get('/banle/mobile/camera/photos/',HTTP_X_CAMERA_OWNER=self.token)
        with patch.object(camera.timezone,'now',return_value=now):
            result=json.loads(camera.photos(request).content)
            self.assertEqual([p['id'] for p in result['photos']],[ids[0]])
            self.assertEqual(result['total'],1)
            self.assertEqual(result['photos'][0]['expires_at'],(now+timedelta(minutes=1)).isoformat())
            for id in ids[1:]:
                for query in ('','?thumb=1','?qr=1'):
                    r=self.factory.get('/banle/mobile/camera/photos/'+id+'/'+query,HTTP_X_CAMERA_OWNER=self.token)
                    self.assertEqual(camera.photos(r,id).status_code,404)
            with patch.object(customer_bridge,'PmvClient'),patch.object(customer_bridge.C,'duoc_xem',return_value=True),patch('apps.pos.quyen.duoc',return_value=True):
                user=SimpleNamespace(pk=1)
                gallery=customer_bridge.dispatch({'action':'camera_photos'},user,'sandbox')
                self.assertEqual([p['id'] for p in gallery['photos']],[ids[0]])
                for id in ids[1:]:
                    for flags in ({},{'thumbnail':True},{'qr_text':True}):
                        with self.assertRaisesMessage(ValueError,'Ảnh đã xóa hoặc hết hạn.'):
                            customer_bridge.dispatch({'action':'camera_photos','photo_id':id,**flags},user,'sandbox')
        self.assertEqual(MobileCameraPhoto.objects.filter(pk__in=ids).count(),3)

    def test_new_photo_expires_one_hour_from_creation(self):
        from datetime import timedelta
        _,token=self.prepare(Image.new('RGB',(40,40),'white'))
        id=json.loads(self.save(token).content)['id']
        photo=MobileCameraPhoto.objects.get(pk=id)
        self.assertLess(abs((photo.expires_at-photo.created_at).total_seconds()-3600),2)
