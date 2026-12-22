from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.pos import mobile_camera


class CameraTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_public_page_and_decoder(self):
        response = self.client.get('/banle/mobile/camera/?user=24')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Permissions-Policy'], 'camera=(self), microphone=()')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.get('/banle/mobile/camera/decoder.js').status_code, 200)

    def test_invalid_code_does_not_query(self):
        with patch.object(mobile_camera.services, 'quet_ma') as scan:
            self.assertEqual(self.client.get('/banle/mobile/camera/lookup/?code=https://example.org').status_code, 400)
            scan.assert_not_called()

    def test_public_price_only_and_user_hint_is_ignored(self):
        item = dict(code='SP1', name='Nhẫn', gold_desc='980', section='Nhẫn', tw='100', dw='0', gr='100', task='200', amount='14200000', unit='L', rate='14000', pid='secret')
        with patch.object(mobile_camera.services, 'quet_ma', return_value={'ok': True, 'item': item}) as scan:
            result = self.client.get('/banle/mobile/camera/lookup/?code=sp1&user=999')
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('pid', result.json()['item'])
        scan.assert_called_once_with('SP1')

    def test_errors_and_post_rejected(self):
        with patch.object(mobile_camera.services, 'quet_ma', return_value={'ok': False, 'err': {'desc': 'Không có mã'}}):
            self.assertEqual(self.client.get('/banle/mobile/camera/lookup/?code=SP1').status_code, 404)
        self.assertEqual(self.client.post('/banle/mobile/camera/lookup/').status_code, 405)

    def test_rate_limit(self):
        cache.set('camera-rate:127.0.0.1', 120, 60)
        with patch.object(mobile_camera.services, 'quet_ma') as scan:
            self.assertEqual(self.client.get('/banle/mobile/camera/lookup/?code=SP1').status_code, 429)
            scan.assert_not_called()
