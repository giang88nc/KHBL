"""Tồn kho hiện tại theo PCheck và các phiên kiểm kê độc lập của KHBL."""
import hashlib
import json
import logging
import threading
import time
import uuid
from contextlib import contextmanager

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from apps.pmv import gateway as G, money as M
from . import quyen as Q
from . import check_stock_sessions as counts
from .bao_cao import TUOI_VANG_BAN
from .deposit_stock_check import invalidate_receipt_checks

log = logging.getLogger(__name__)
CATALOG = """
SELECT p.ProductID,p.ProductCode,p.ProductDesc,p.GoldCode,p.TotalWeight,p.DiamondWeight,
       p.WeightUnit,p.PCheck,g.GroupName,s.SectionName
FROM T_PRODUCT p WITH (NOLOCK)
LEFT JOIN I_PRODUCT_GROUP g WITH (NOLOCK) ON p.GroupID=g.GroupID
LEFT JOIN T_SECTION s WITH (NOLOCK) ON p.SectionID=s.SectionID
WHERE p.Status='I' ORDER BY p.ProductCode
"""
MARKS = "SELECT ProductID,PCheck FROM T_PRODUCT WITH (NOLOCK) WHERE Status='I'"
STALE = 'Kho vừa thay đổi trên một máy khác. Hãy kiểm tra lại danh sách và xác nhận lại.'
SWITCHED = 'Đích dữ liệu đã thay đổi. Tải lại trang trước khi kiểm kho.'
NEW_ROUND = 'Đã bắt đầu lượt kiểm mới. Hãy kiểm tra danh sách và quét lại mã này.'


def _product(row):
    gold = (row['GoldCode'] or '').strip().upper()
    unit = (row['WeightUnit'] or ('G' if gold in ('BK', 'VT') else 'L')).strip().upper()
    # Số nguyên, giữ đủ 8 số lẻ của trọng lượng PMV kể cả sau quy đổi ly sang chỉ.
    scale = 10**10 / M.hs(unit)
    return {
        'code': row['ProductCode'].strip(),
        'name': (row['ProductDesc'] or '').strip(),
        'gold': TUOI_VANG_BAN.get(gold, gold or 'Khác'),
        'group': (row['GroupName'] or '').strip() or 'Chưa xếp nhóm',
        'section': (row['SectionName'] or '').strip() or 'Chưa xếp quầy',
        'unit': 'chỉ' if M.hs(unit) == 100 else 'g',
        'gross': int(M.dec(row['TotalWeight']) * scale),
        'stone': int(M.dec(row['DiamondWeight']) * scale),
    }


def _signature(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()[:32]


class Inventory:
    """Mỗi đích một bộ nhớ chung cho các máy quầy trong tiến trình Waitress.

    Chỉ làm mới danh mục khi có mã vào/ra kho, hoặc định kỳ để lấy thay đổi tên,
    cân nặng và quầy. Giữa các lần đó chỉ đọc mã định danh và dấu kiểm.
    """
    def __init__(self, target):
        self.target = target
        self.lock = threading.Lock()
        self.epoch = uuid.uuid4().hex
        self.products = []
        self.by_id = {}
        self.ids = {}
        self.positions = {}
        self.checked = set()
        self.catalog = self.version = ''
        self.refresh_at = self.check_at = 0

    @contextmanager
    def exclusive(self):
        # Không giữ các luồng bán hàng chờ một máy KK chậm.
        if not self.lock.acquire(timeout=0.6):
            raise TimeoutError('Đang cập nhật kiểm kho')
        try:
            yield
        finally:
            self.lock.release()

    def read(self, sql):
        return G.pmv_read(sql, target=self.target, tag='check-stock', timeout=4,
                          query_timeout=5, audit=False)

    def update_marks(self, checked):
        self.checked = checked
        self.version = _signature([self.epoch, self.catalog, sorted(checked)])

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now < self.check_at and now < self.refresh_at:
            return
        if not force and now < self.refresh_at:
            rows = self.read(MARKS)
            if len(rows) == len(self.by_id) and {r['ProductID'] for r in rows} == self.by_id.keys():
                self.update_marks({self.by_id[r['ProductID']] for r in rows if r['PCheck'] == 'X'})
                self.check_at = now + 1.5
                return
        rows = self.read(CATALOG)
        products = [_product(r) for r in rows]
        by_id = {r['ProductID']: p['code'] for r, p in zip(rows, products)}
        ids = {code.casefold(): (code, str(pid).strip()) for pid, code in by_id.items()}
        if len(ids) != len(rows) or '' in ids:
            raise RuntimeError('Danh mục tồn có mã thiếu hoặc trùng.')
        self.products, self.by_id, self.ids = products, by_id, ids
        self.positions = {p['code']: i for i, p in enumerate(products)}
        # Bắt các tab đang giữ danh mục cũ nạp lại bản đã ẩn mã.
        self.catalog = _signature(['masked-v1', products, list(by_id)])
        self.update_marks({by_id[r['ProductID']] for r in rows if r['PCheck'] == 'X'})
        self.refresh_at, self.check_at = now + 45, now + 1.5

    def snapshot(self, params):
        with self.exclusive():
            self.refresh(force=params.get('fresh') == '1')
            if params.get('version') == self.version:
                return None
            data = {'epoch': self.epoch, 'version': self.version, 'catalog': self.catalog,
                    'checked': sorted(self.checked),
                    'revealed': {self.positions[c]: c for c in self.checked}}
            if params.get('catalog') != self.catalog:
                data['products'] = [counts.visible_product(p, p['code'], p['code'] in self.checked)
                                    for p in self.products]
            return data

    def scan(self, code, epoch, tag, user=None, catalog=None):
        with self.exclusive():
            if self.epoch != epoch:
                raise ValueError(NEW_ROUND)
            if code.casefold() not in self.ids:
                self.refresh(force=True)
            pair = self.ids.get(code.casefold())
            if not pair:
                raise ValueError('Không tìm thấy mã này trong kho. Kiểm tra lại mã sản phẩm.')
            canonical, pid = pair
            changed = G.pmv_stock_pcheck([canonical], 'X', target=self.target, tag=tag,
                                         expected_ids={canonical: pid})
            # Thành công (kể cả trùng) đã được xác minh dưới khóa tại PMV.
            if canonical not in self.checked:
                self.update_marks(self.checked | {canonical})
            if user is not None and changed:
                counts.record(self.target, [canonical], 'scan', user)
            data = {'code': canonical, 'duplicate': not changed}
            if catalog == self.catalog:
                data['position'] = self.positions[canonical]
            return data

    def reset(self, codes, version, tag, user=None):
        with self.exclusive():
            self.refresh(force=True)
            if version != self.version or not self.checked.issuperset(codes):
                raise ValueError(STALE)
            ids = {c: self.ids[c.casefold()][1] for c in codes}
            changed = G.pmv_stock_pcheck(codes, None, target=self.target, tag=tag, expected_ids=ids)
            # Làm hết hiệu lực các lượt quét xếp hàng trước khi bấm kiểm lại.
            self.epoch = uuid.uuid4().hex
            self.update_marks(self.checked.difference(changed))
            self.check_at = 0
            if user is not None:
                counts.record(self.target, changed, 'reset', user)
            return changed


_inventories = {target: Inventory(target) for target in ('kk', 'sandbox')}


@never_cache
@require_GET
def page(request, scanning=False):
    Q.chan(request, 'BAO_CAO')
    return render(request, 'pos/check_stock.html', {
        'nav_active': 'baocao', 'target': G.dich_hien_tai(), 'scanning': scanning,
        'stock_sessions': scanning,
        'can_scan': scanning and Q.duoc(request.user, 'BAO_CAO', 'can_edit'),
        'can_reset': scanning and Q.duoc(request.user, 'BAO_CAO', 'can_delete'),
    })


def _error(message, status=409):
    return JsonResponse({'error': message}, status=status)


@never_cache
@require_GET
def status(request):
    Q.chan(request, 'BAO_CAO')
    target = G.dich_hien_tai()
    if request.GET.get('target') != target:
        return _error(SWITCHED)
    try:
        if 'session' in request.GET:
            data = counts.snapshot(target, request.GET)
        else:
            data = _inventories[target].snapshot(request.GET)
        return HttpResponse(status=204) if data is None else JsonResponse(data)
    except ValueError as exc:
        return _error(str(exc))
    except Exception as exc:
        if not isinstance(exc, TimeoutError):
            log.exception('Không đọc được tồn kho %s', target)
        return _error('Chưa đồng bộ được kho. Đang thử lại…', 503)


@never_cache
@require_http_methods(['GET', 'POST'])
def sessions(request):
    post = request.method == 'POST'
    Q.chan(request, 'BAO_CAO', 'can_edit' if post else 'can_view')
    target = G.dich_hien_tai()
    params = request.POST if post else request.GET
    if params.get('target') != target:
        return _error(SWITCHED)
    try:
        if not post:
            return JsonResponse(counts.browse(target, params))
        if params.get('action') == 'create':
            session = counts.create(_inventories[target], params, request.user.username)
        elif params.get('action') == 'close':
            session = counts.close(target, params, request.user.username)
        else:
            return _error('Thao tác phiên không hợp lệ.', 400)
        return JsonResponse({'session': session})
    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        log.exception('Lỗi phiên kiểm kê %s', target)
        return _error('Chưa xác nhận được kết quả. Vui lòng xem lại danh sách phiên.', 503)


@never_cache
@require_POST
def update(request, reset=False):
    Q.chan(request, 'BAO_CAO', 'can_delete' if reset else 'can_edit')
    target = G.dich_hien_tai()
    if request.POST.get('target') != target:
        return _error(SWITCHED)
    inventory = _inventories[target]
    user = request.user.username
    tag = f'check-stock:{user}'[:100]
    selected = 'session' in request.POST
    try:
        if not reset:
            code = request.POST.get('code', '').strip()
            if not code or len(code) > 100 or not code.isprintable() or any(c.isspace() for c in code):
                return _error('Vui lòng quét một mã sản phẩm hợp lệ.', 400)
            if selected:
                with inventory.exclusive():
                    return JsonResponse(counts.scan(inventory, request.POST, code, user, tag))
            return JsonResponse(inventory.scan(code, request.POST.get('epoch'), tag, user,
                                               request.POST.get('catalog')))
        try:
            codes = json.loads(request.POST.get('codes', ''))
        except (ValueError, RecursionError):
            codes = None
        if (not isinstance(codes, list) or not 1 <= len(codes) <= 100000
                or any(not isinstance(c, str) or not 1 <= len(c) <= 100 for c in codes)
                or len(set(codes)) != len(codes)):
            return _error('Cần xác nhận chính xác các mã muốn kiểm lại.', 400)
        if selected:
            with inventory.exclusive():
                changed = counts.reset(inventory, request.POST, codes, user, tag)
        else:
            changed = inventory.reset(codes, request.POST.get('version'), tag, user)
    except (ValueError, G.PmvBlocked) as exc:
        return _error(str(exc))
    except Exception:
        log.exception('Không xác minh được dấu kiểm kho %s', target)
        return _error('Chưa xác nhận được kết quả. Đồng bộ lại kho để kiểm tra dấu trước khi thử lại.', 503)
    result = {'cleared': len(codes) if selected else len(changed)}
    if changed and target == 'kk':
        try:
            invalidate_receipt_checks(set(), changed)
        except Exception:
            log.exception('Đã bỏ dấu kiểm kho nhưng chưa đồng bộ phiếu đặt cọc')
            result['warning'] = 'Đã bỏ dấu trong kho. Cần kiểm tra lại trạng thái các phiếu đặt cọc liên quan.'
    return JsonResponse(result)
