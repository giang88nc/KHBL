from django.core.management.base import BaseCommand, CommandError

from apps.pos.mobile_order_items import sync_items
from apps.pos.models import MobileOrderMetadata


class Command(BaseCommand):
    help='Làm mới dòng bán cho các đơn đã lưu trong mobile_order_metadata; không nhập thêm hóa đơn thường.'

    def add_arguments(self, parser):
        parser.add_argument('--bill-code', dest='bill_code')

    def handle(self, *args, **options):
        rows=MobileOrderMetadata.objects.all()
        if options['bill_code']:
            rows=rows.filter(bill_code=options['bill_code'])
            if not rows.exists():raise CommandError('Không tìm thấy bill_code trong mobile_order_metadata.')
        ids=list(rows.values_list('trn_id',flat=True))
        count=sync_items(ids)
        self.stdout.write(self.style.SUCCESS(f'Đã làm mới {count} dòng hàng cho {len(ids)} đơn.'))
