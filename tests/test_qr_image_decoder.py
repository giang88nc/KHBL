import io
from unittest.mock import patch, MagicMock

from django.test import SimpleTestCase, RequestFactory
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, ImageOps
import segno

from apps.pos import vietqr, views


class QRImageDecoderTests(SimpleTestCase):
    cccd = '012345678901|123456789|Nguyễn Văn An|01011990|Nam|Hà Nội|01012020'

    def qr(self, text):
        stream = io.BytesIO()
        segno.make(text, micro=False, error='h', encoding='utf-8', eci=True).save(stream, kind='png', scale=5, border=4)
        return Image.open(io.BytesIO(stream.getvalue())).convert('RGB')

    def encoded(self, image, fmt='PNG', **kwargs):
        stream = io.BytesIO(); image.save(stream, format=fmt, **kwargs)
        return stream.getvalue()

    def test_cccd_and_bank_across_image_formats_and_orientation(self):
        bank = vietqr.payload('MB', '123456789', ten='NGUYEN VAN AN')
        for raw in (self.cccd, bank):
            image = self.qr(raw)
            transparent = image.convert('RGBA')
            transparent.putalpha(ImageOps.invert(image.convert('L')))
            exif = Image.Exif(); exif[274] = 6
            variants = [
                self.encoded(image), self.encoded(image, 'JPEG', quality=80),
                self.encoded(image, 'WEBP'), self.encoded(image, 'BMP'),
                self.encoded(image.rotate(90, expand=True)),
                self.encoded(image.rotate(19, expand=True, fillcolor='white')),
                self.encoded(ImageOps.invert(image)),
                self.encoded(transparent),
                self.encoded(image, 'JPEG', exif=exif),
            ]
            for index, data in enumerate(variants):
                with self.subTest(kind='bank' if raw == bank else 'cccd', variant=index):
                    self.assertEqual(vietqr.doc_anh(data), raw)

    def test_different_codes_in_one_image_require_selection(self):
        first, second = self.qr(self.cccd), self.qr(vietqr.payload('MB', '123456789'))
        image = Image.new('RGB', (first.width + second.width + 50, max(first.height, second.height)), 'white')
        image.paste(first, (0, 0)); image.paste(second, (first.width + 50, 0))
        with self.assertRaisesMessage(RuntimeError, 'nhiều mã QR'):
            vietqr.doc_anh(self.encoded(image))

    def test_invalid_image_returns_no_qr(self):
        self.assertEqual(vietqr.doc_anh(b'not-an-image'), '')
        self.assertEqual(vietqr.doc_anh(self.encoded(Image.new('RGB', (200, 200), 'white'))), '')

    def test_saved_raw_is_reused_and_empty_photo_remains_not_detected(self):
        from types import SimpleNamespace
        from apps.pos.mobile_camera import photo_qr_text
        photo = SimpleNamespace(qr_state='readable', qr_text=self.cccd, jpeg=b'not-readable')
        with patch.object(vietqr, 'doc_anh') as decoder:
            self.assertEqual(photo_qr_text(photo), self.cccd)
            decoder.assert_not_called()
        photo.qr_state = 'not_detected'; photo.qr_text = ''; photo.jpeg = self.encoded(self.qr(self.cccd))
        with patch.object(vietqr, 'doc_anh') as decoder:
            self.assertEqual(photo_qr_text(photo), '')
            decoder.assert_not_called()

    def test_micro_qr_is_read_without_changing_payload(self):
        output = io.BytesIO()
        segno.make('1234', micro=True).save(output, kind='png', scale=8, border=4)
        self.assertEqual(vietqr.doc_anh(output.getvalue()), '1234')

    def test_customer_image_input_explains_bank_qr(self):
        bank = vietqr.payload('MB', '123456789')
        request = RequestFactory().post('/banle/khach-hang/qr/doc-anh/',
            {'image': SimpleUploadedFile('bank.png', self.encoded(self.qr(bank)), content_type='image/png')})
        response = views.khach_qr_doc_anh(request)
        self.assertEqual(response.status_code, 422)
        import json
        self.assertIn('QR ngân hàng', json.loads(response.content)['error'])

    def test_retail_bank_photo_uses_saved_raw_before_image_decoder(self):
        from apps.pos import ck_tra_khach as CK
        raw = vietqr.payload('MB', '123456789')
        request = RequestFactory().post('/banle/ban-hang/anh/len/', {
            'anh_bqr': SimpleUploadedFile('bank.jpg', b'synthetic-image', content_type='image/jpeg'),
            'camera_qr_text': raw})
        request.session = {}
        gateway = MagicMock(); gateway._dang_khoa.return_value = False
        with patch.object(CK, '_views', return_value=gateway), patch('apps.pos.cart.get', return_value={}), \
                patch('apps.pos.cart.save'), patch('apps.pos.views_thau._nen_anh', return_value=b'prepared'), \
                patch('apps.pos.models.ThauAnhTam.objects.update_or_create'), patch.object(CK, '_skey', return_value='test'), \
                patch.object(CK, 'quet_qr', return_value=('ok', '')) as parse, patch.object(vietqr, 'doc_anh') as decode:
            CK.ban_anh_len(request)
        parse.assert_called_once_with({}, raw)
        decode.assert_not_called()

    def test_thau_saved_raw_is_bound_to_current_photo(self):
        import hashlib
        from apps.pos import views_thau as TH
        raw = vietqr.payload('MB', '123456789')
        for current in (True, False):
            request = RequestFactory().post('/banle/thau-vao/qr/quet/')
            request.session = {'thau_camera_qr': {'raw': raw,
                'sha256': hashlib.sha256(b'current' if current else b'old').hexdigest()}}
            data = {'ck_ten':'', 'cust':{}}
            with patch.object(TH, '_dang_khoa', return_value=False), patch.object(TH.TC, 'get', return_value=data), \
                    patch.object(TH, '_anh_slot_data', return_value=b'current'), patch.object(TH, '_oob'), \
                    patch.object(TH.TC, 'noi_dung_ck', return_value='test'), patch.object(TH.TC, 'save'), patch.object(TH, '_ten_tk_da_biet', return_value=''), \
                    patch.object(vietqr, 'doc_anh', return_value=raw) as decode:
                TH.thau_qr_quet(request)
            self.assertEqual(data['ck_stk'], '123456789')
            self.assertEqual(decode.call_count, 0 if current else 1)
