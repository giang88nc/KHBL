from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from apps.pos.money_flow_views import mobile_home


class DashboardCameraTests(TestCase):
    def test_login_cannot_capture_but_dedicated_scanner_can(self):
        login=self.client.get('/banle/mobile/')
        self.assertEqual(login['Permissions-Policy'],'camera=(), microphone=()')
        scanner=self.client.get('/banle/mobile/camera/')
        self.assertEqual(scanner['Permissions-Policy'],'camera=(self), microphone=()')

    def test_dashboard_forbids_live_capture_and_keeps_explicit_camera_links(self):
        user=get_user_model().objects.create_superuser('dashboard_camera',password='test')
        request=RequestFactory().get('/banle/mobile/dashboard/')
        request.user=user
        request.session={}
        response=mobile_home(request)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response['Permissions-Policy'],'camera=(), microphone=()')
        self.assertIn('no-store',response['Cache-Control'])
        html=response.content.decode()
        self.assertIn('name="khbl-camera-live" content="external"',html)
        self.assertIn('js/camera_session.js',html)
        self.assertIn('data-mobile-native-camera',html)
        self.assertIn('camera-open/?tab=scan',html)
        self.assertNotIn('<video',html)
