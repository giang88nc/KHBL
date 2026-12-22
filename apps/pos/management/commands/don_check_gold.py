"""Dọn lịch sử CHECK GOLD cũ (GĐ chốt 22/12/2026: chỉ giữ 3 ngày, XÓA HẲN phần cũ hơn).

    gold_check_entry — sổ món lấy khỏi tủ: xóa các NGÀY cũ hơn GIU_NGAY (giữ hôm nay + 3 ngày trước);
    gold_check_moc   — mốc thẻ GIAO DỊCH: xóa dòng tạo cũ hơn GIU_NGAY ngày (chỉ để thẻ nháy/rời bảng).

Không đụng money_flow, sổ ngân hàng, hóa đơn KK. Bản sao lưu đêm (backup_toan_bo 01:00) vẫn còn bản cũ.
Mặc định chỉ ĐẾM; --apply mới xóa (job nền KHBL 22:40 mỗi ngày gọi --apply). Xóa theo lô 2.000 dòng để khóa
và binlog nhẹ. Mỗi lượt in đúng MỘT dòng vào scheduler.log.
"""
import datetime as dt

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.pos.models import GoldCheckEntry, GoldCheckMoc

GIU_NGAY = 3
LO = 2000


class Command(BaseCommand):
    help = 'Dọn lịch sử CHECK GOLD cũ hơn 3 ngày (gold_check_entry + gold_check_moc). Mặc định chỉ đếm.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Xóa thật; mặc định chỉ đếm số dòng sẽ xóa.')

    def handle(self, *args, **options):
        moc_ngay = timezone.localdate() - dt.timedelta(days=GIU_NGAY)
        moc_luc = timezone.now() - dt.timedelta(days=GIU_NGAY)
        ket = []
        for ten, qs in (('gold_check_entry', GoldCheckEntry.objects.filter(ngay__lt=moc_ngay)),
                        ('gold_check_moc', GoldCheckMoc.objects.filter(tao_luc__lt=moc_luc))):
            if not options['apply']:
                ket.append(f'{ten} sẽ xóa {qs.count()}')
                continue
            tong = 0
            while True:
                pk = list(qs.values_list('pk', flat=True)[:LO])
                if not pk:
                    break
                tong += qs.model.objects.filter(pk__in=pk).delete()[0]
            ket.append(f'{ten} đã xóa {tong}')
        self.stdout.write(f'Dọn CHECK GOLD (giữ từ ngày {moc_ngay:%d/%m/%Y}): ' + ' · '.join(ket))
