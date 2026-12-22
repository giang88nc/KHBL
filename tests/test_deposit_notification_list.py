import datetime as dt
from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase
from django.template.loader import render_to_string
from django.core.paginator import Paginator
from apps.pos.deposit_messages import QueueFilter, notification_rows


class NotificationListTests(SimpleTestCase):
    def test_date_range_and_all_statuses(self):
        form=QueueFilter({'d1':'2026-10-07','d2':'2026-10-07','status':'','key':''})
        self.assertTrue(form.is_valid())
        with patch('apps.oa.models.ZaloMessage.objects') as manager:
            rows=manager.filter.return_value
            rows.filter.return_value=rows
            notification_rows(form.cleaned_data)
            manager.filter.assert_called_once_with(source_type='khbl_deposit')
            bounds=[c.kwargs for c in rows.filter.call_args_list]
            self.assertEqual(bounds[0]['scheduled_at__gte'].day,7)
            self.assertEqual(bounds[1]['scheduled_at__lt'].day,8)
            self.assertEqual(bounds[0]['scheduled_at__gte'].utcoffset(),dt.timedelta(hours=7))
            self.assertEqual(len(bounds),2)

    def test_blank_range_status_and_search(self):
        form=QueueFilter({'d1':'','d2':'','status':'cancelled','key':'TDC123'})
        self.assertTrue(form.is_valid())
        with patch('apps.oa.models.ZaloMessage.objects') as manager:
            rows=manager.filter.return_value; rows.filter.return_value=rows
            notification_rows(form.cleaned_data)
            self.assertEqual(rows.filter.call_args_list[0].kwargs,{'status':'cancelled'})
            query=str(rows.filter.call_args_list[1].args[0])
            for field in ('trn_id','bill_code','customer_phone'): self.assertIn(field,query)

    def test_reversed_range_rejected(self):
        self.assertFalse(QueueFilter({'d1':'2026-10-08','d2':'2026-10-07'}).is_valid())

    def test_empty_template(self):
        pager=Paginator([],30).get_page(1)
        html=render_to_string('pos/_dat_coc_messages.html',{'pager':pager,'queue':pager,'tab':'notifications','message_form':QueueFilter()})
        self.assertIn('colspan="6"',html)
        self.assertNotIn('Gợi ý nhắc khách',html)

    def test_statuses_from_log_supported(self):
        form=QueueFilter({'status':'provider_pending'},statuses=['provider_pending'])
        self.assertTrue(form.is_valid())
        self.assertIn(('provider_pending','provider_pending · provider_pending'),form.fields['status'].choices)
