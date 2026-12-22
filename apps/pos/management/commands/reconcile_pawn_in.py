import datetime as dt
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db.models import Q
from apps.pos.models import MoneyFlowPayment, MoneyFlowSourceWrite
from apps.pos.money_in import reconcile, unscanned_deposit_flows

# CHỈ IN KHI ĐỔI (22/12/2026): job 30 giây từng in lại MỌI flow đã xác minh ở MỌI lượt
# (~200 dòng/lượt → scheduler.log ~90 MB/ngày, 8,9 GB). Nhớ kết quả gần nhất của từng flow
# trong tiến trình scheduler (module nạp 1 lần, call_command dùng lại); chỉ ảnh hưởng phần IN,
# không đổi lệnh đối soát hay dữ liệu ghi. Lỗi vẫn in mọi lượt.
_KET_QUA_CU = {}      # flow_id -> chuỗi kết quả gần nhất (chỉ giữ flow còn trong phạm vi lượt vừa xét)
_DA_KHOI_TAO = False  # lượt --apply đầu tiên của tiến trình: flow 'success' sẵn có không in lại


class Command(BaseCommand):
    help = 'Đối soát IN KHBL/KHCD; chỉ phân bổ tiền nguồn, không ghi quỹ/kho.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Ghi nguồn và chứng từ; mặc định chỉ liệt kê phạm vi.')

    def handle(self, *args, **options):
        global _KET_QUA_CU, _DA_KHOI_TAO
        luot_dau = options['apply'] and not _DA_KHOI_TAO
        doi = loi = im_lang = 0
        day = timezone.localdate()
        qs = MoneyFlowPayment.objects.filter(method='BANK', status__in=['ready','success'],
            flow__direction='IN', flow__is_void=False).filter(
                Q(flow__business_date__range=(day-dt.timedelta(days=1),day)) |
                Q(flow__source_type='gold_bill_deposit',flow__cash_amount__gt=0))
        seen=set()
        for instruction in qs.iterator():
            if instruction.flow_id in seen:continue
            seen.add(instruction.flow_id)
            if not options['apply']:
                self.stdout.write(f'flow={instruction.flow_id}; QR={instruction.pk}; reference={instruction.transfer_content}')
                continue
            try:
                result = reconcile(instruction.flow_id)
                dong = str(result)
                cu = _KET_QUA_CU.get(instruction.flow_id)
                _KET_QUA_CU[instruction.flow_id] = dong
                if result['status'] != 'waiting' and dong != cu:
                    if luot_dau and result['status'] == 'success':
                        im_lang += 1
                    else:
                        doi += 1
                        self.stdout.write(f'flow={instruction.flow_id}: {result}')
            except Exception as exc:
                loi += 1
                _KET_QUA_CU[instruction.flow_id] = f'LOI: {exc}'  # hết lỗi → kết quả khác → in lại 1 lần
                self.stderr.write(f'flow={instruction.flow_id}: {exc}')
        if options['apply']:
            for pk in MoneyFlowSourceWrite.objects.filter(status='pending').exclude(flow_id__in=seen).values_list('flow_id',flat=True).distinct():
                seen.add(pk)
                try:reconcile(pk)
                except Exception as exc:
                    loi += 1
                    self.stderr.write(f'pending flow={pk}: {exc}')
            for pk in unscanned_deposit_flows(seen):
                seen.add(pk)
                try:
                    result=reconcile(pk)
                    if result['status']!='waiting':
                        self.stdout.write(f'deposit flow={pk}: {result}')
                except Exception as exc:
                    loi+=1
                    self.stderr.write(f'deposit flow={pk}: {exc}')
            _KET_QUA_CU = {k: v for k, v in _KET_QUA_CU.items() if k in seen}
            _DA_KHOI_TAO = True
            if luot_dau:
                self.stdout.write(f'Đối soát IN: khởi tạo — xét {len(seen)} flow, {im_lang} flow đã xác minh từ trước '
                                  f'(không in lại), in {doi} flow khác, lỗi {loi}. Từ lượt sau chỉ in flow đổi kết quả.')
            elif doi:  # lỗi đã tự in từng dòng ở trên — lượt chỉ có lỗi cũ không thêm dòng tóm tắt
                self.stdout.write(f'Đối soát IN: xét {len(seen)} flow · đổi {doi} · lỗi {loi}')
