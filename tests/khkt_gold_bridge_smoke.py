"""Run KHKT's real reconciliation engine against isolated in-memory SQLite only."""
import datetime as dt
import sys
from decimal import Decimal
from pathlib import Path

bridge = Path(__file__).resolve().parents[1] / 'apps/pos/khkt_gold_bridge.py'
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from django.conf import settings
settings.configure(INSTALLED_APPS=['apps.ketso'], DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
                   USE_TZ=True, TIME_ZONE='Asia/Ho_Chi_Minh', SECRET_KEY='isolated-khkt-gold-test', DEFAULT_AUTO_FIELD='django.db.models.BigAutoField')
import django
django.setup()
from django.apps import apps
from django.db import connection
with connection.schema_editor() as schema:
    for model in apps.get_app_config('ketso').get_models():
        schema.create_model(model)
from apps.ketso.models import Nguon, LoaiNghiepVu, ButToan, DoiSoatDe, KySo
for code in ('18K', '24K', 'BK'):
    Nguon.objects.create(ma=code, ten=code, loai='VANG', don_vi_tl='gram' if code == 'BK' else 'chi')
for code in ('DOI_THU', 'THAU', 'CL_CAN_DE'):
    LoaiNghiepVu.objects.create(ma=code, ten=code, nhom='DE_BONG', ten_ngan=code)
day = dt.date(2026, 10, 16)
ButToan.objects.create(ngay=day, nguon_id='18K', loai_id='DOI_THU', he_nguon='KK', ma_goc='fixture', de_tl=Decimal('2.0'))
namespace = {}
exec(bridge.read_text(encoding='utf-8').split("\ntry:\n    response =")[0], namespace)
run = namespace['run']
data = dict(day=str(day), values={'18K|DOI_THU': '2.125', '24K|THAU': '3.500', 'BK|THAU': '50.000'}, actor='Kiểm kê thử SQLite', revision=1)
assert run(data)['ok']
assert DoiSoatDe.objects.get(ngay=day, nguon_id='18K', loai='DOI_THU').tl_thuc == Decimal('2.125')
assert ButToan.objects.get(he_nguon='KHKT_DE', nguon_id='18K', huy=False).de_tl == Decimal('.125')
assert run(data)['ok']
assert DoiSoatDe.objects.count() == 3
assert ButToan.objects.filter(he_nguon='KHKT_DE', huy=False).count() == 3
updated = dict(data, revision=2, values={'18K|DOI_THU': '2.250', '24K|THAU': None})
assert run(updated)['ok']
assert ButToan.objects.get(he_nguon='KHKT_DE', nguon_id='18K', huy=False).de_tl == Decimal('.250')
assert not DoiSoatDe.objects.filter(nguon_id='24K').exists()
assert DoiSoatDe.objects.get(nguon_id='BK').tl_thuc == 50
first = KySo.objects.create(tu_ngay=dt.date(2026,10,14), den_ngay=dt.date(2026,10,14), la_ky_dau=True)
KySo.objects.create(tu_ngay=day, den_ngay=day, ky_truoc=first, trang_thai='DA_CHOT')
try:
    run(dict(data, values={'18K|DOI_THU': '9'}))
    raise AssertionError('Closed period unexpectedly accepted')
except Exception as exc:
    assert 'đã chốt' in str(exc), str(exc)
assert DoiSoatDe.objects.get(nguon_id='18K').tl_thuc == Decimal('2.250')
print('KHKT GOLD BRIDGE SQLite smoke OK: exact date, actual+adjustment, repeat, update, clear, BK gram, closed-period rollback')
