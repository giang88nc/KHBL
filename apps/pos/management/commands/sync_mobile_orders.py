import datetime as dt

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.pos.mobile_online import START_DATE, sync_range


class Command(BaseCommand):
    help='Import thủ công đơn Online/Cưới/Khách gửi từ KK (01/10/2026+); trang mobile chỉ đọc MySQL.'

    def add_arguments(self,parser):
        parser.add_argument('--from',dest='d1',default=START_DATE.isoformat())
        parser.add_argument('--to',dest='d2')

    def handle(self,*args,**options):
        try:
            d1=dt.date.fromisoformat(options['d1'])
            d2=dt.date.fromisoformat(options['d2']) if options['d2'] else timezone.localdate()
        except ValueError as exc:raise CommandError('Ngày phải theo YYYY-MM-DD.') from exc
        if d1<START_DATE or d1>d2:raise CommandError('Khoảng ngày phải bắt đầu từ 01/10/2026 và ngày đầu không sau ngày cuối.')
        count=sync_range(d1,d2)
        self.stdout.write(self.style.SUCCESS(f'Đã UPSERT {count} đơn Online/Cưới/Khách gửi vào MySQL ({d1} đến {d2}).'))
