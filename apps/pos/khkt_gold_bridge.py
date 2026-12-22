"""Executed in the isolated KHKT Django runtime; JSON stdin/stdout only."""
import datetime as dt
import json
import sys
from decimal import Decimal
from django.db import transaction
from apps.ketso import so_cai
from apps.ketso.models import DoiSoatDe, Nguon


def run(data):
    day = dt.date.fromisoformat(data['day'])
    values = {}
    for key, raw in data['values'].items():
        source, kind = key.split('|')
        if source not in ('18K', '24K', 'BK') or kind not in ('DOI_THU', 'THAU'):
            raise ValueError('Nguồn hoặc loại dẻ không hợp lệ.')
        value = None if raw is None else Decimal(raw)
        if value is not None and (not value.is_finite() or value < 0 or value > Decimal('9999999999.9999') or value != value.quantize(Decimal('.0001'))):
            raise ValueError('Trọng lượng vượt giới hạn Sổ dẻ KHKT.')
        values[source, kind] = value
    units = dict(Nguon.objects.filter(pk__in={n for n, _ in values}).values_list('ma', 'don_vi_tl'))
    for source, _ in values:
        if units.get(source) != ('gram' if source == 'BK' else 'chi'):
            raise ValueError('Đơn vị nguồn dẻ KHKT không khớp: ' + source)
    with transaction.atomic():
        so_cai.kiem_ngay_mo(day)
        if data.get('action') != 'check':
            so_cai.luu_doi_soat_de(day, values, data['actor'][:150], 'Đồng bộ Chốt ngày KHBL · phiên ' + str(data['revision']))
        saved = {(d.nguon_id, d.loai): d.tl_thuc for d in DoiSoatDe.objects.filter(ngay=day)}
        if data.get('action') != 'check' and any(saved.get(key) != value for key, value in values.items()):
            raise ValueError('Đọc lại đối soát KHKT không khớp dữ liệu gửi.')
        return dict(ok=True, day=str(day), saved={n + '|' + k: str(v) for (n, k), v in saved.items()})


try:
    response = run(json.load(sys.stdin))
except Exception as exc:
    response = dict(ok=False, error=str(exc)[:1000])
print('KHBL_GOLD_SYNC:' + json.dumps(response, ensure_ascii=False))
