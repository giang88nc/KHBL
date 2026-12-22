"""Phiên có danh sách cố định. PCheck chung không quyết định kết quả của phiên."""
import re
import unicodedata
import uuid

from django.core.paginator import Paginator
from django.db import transaction
from django.utils import timezone

from apps.pmv import gateway as G
from .check_stock_models import StockCount, StockCountEvent, StockCountLine


STALE = 'Kết quả đã thay đổi trên máy khác. Vui lòng xem lại trước khi xác nhận.'
CLOSED = 'Phiên đã chốt. Chỉ có thể xem kết quả.'
NOT_FOUND = 'Không tìm thấy phiên trong kho đang chọn.'


def _date(value):
    return timezone.localtime(value).strftime('%d/%m/%Y %H:%M:%S') if value else None


def describe(s):
    return {
        'id': s.pk, 'name': s.name, 'gold': s.gold, 'group': s.group, 'section': s.section,
        'total': s.total, 'done': s.done, 'missing': s.total - s.done,
        'created_at': _date(s.created_at), 'created_by': s.created_by,
        'closed_at': _date(s.closed_at), 'closed_by': s.closed_by,
    }


def _version(s):
    return f'{s.epoch.hex}:{s.revision}'


def _get(target, sid, *, lock=False):
    if not sid or len(sid) > 18 or not sid.isascii() or not sid.isdecimal():
        raise ValueError(NOT_FOUND)
    qs = StockCount.objects.filter(target=target)
    try:
        return (qs.select_for_update() if lock else qs).get(pk=int(sid))
    except StockCount.DoesNotExist:
        raise ValueError(NOT_FOUND) from None


def _open(target, params):
    session = _get(target, params.get('session'), lock=True)
    if session.closed_at:
        raise ValueError(CLOSED)
    return session


def _text(value, limit):
    value = unicodedata.normalize('NFC', value.strip())
    if len(value) > limit or (value and not value.isprintable()):
        raise ValueError('Tên phiên hoặc phạm vi không hợp lệ.')
    return value


def create(inventory, params, user):
    name = _text(params.get('name', ''), 120)
    if not name:
        raise ValueError('Cần nhập tên phiên kiểm kê.')
    scope = {key: _text(params.get(key, ''), 100 if key == 'gold' else 255)
             for key in ('gold', 'group', 'section')}
    wanted = {k: v.casefold() for k, v in scope.items() if v}
    with inventory.exclusive():
        # Đọc lại hiện trạng khi bấm Tạo, không sử dụng danh sách từ trình duyệt.
        inventory.refresh(force=True)
        products = [p for p in inventory.products if all(
            unicodedata.normalize('NFC', p[k]).casefold() == v for k, v in wanted.items())]
        ids = inventory.ids
        created_at = timezone.now()
    if not products:
        raise ValueError('Không có sản phẩm tồn trong phạm vi này.')
    with transaction.atomic():
        session = StockCount.objects.create(target=inventory.target, name=name, **scope,
                                            created_by=user, created_at=created_at, total=len(products))
        StockCountLine.objects.bulk_create([
            StockCountLine(session=session, position=i, code=p['code'],
                           product_id=ids[p['code'].casefold()][1],
                           attributes={k: v for k, v in p.items() if k != 'code'})
            for i, p in enumerate(products)
        ], batch_size=300)
    return describe(session)


def visible_product(attributes, code, checked):
    # Không chuyển mã chưa kiểm (kể cả trường hợp tên trùng mã) đến trình duyệt.
    product = dict(attributes, code=code if checked else '')
    if code.casefold() in product['name'].casefold():
        product['name'] = re.sub(re.escape(code), '********', product['name'], flags=re.IGNORECASE)
    return product


def snapshot(target, params):
    sid = params.get('session')
    session = _get(target, sid)
    if params.get('version') == _version(session):
        return None
    # Một phiên bản phải khớp cả số đếm lẫn các dòng, kể cả khi PC khác đang quét.
    with transaction.atomic():
        session = _get(target, sid, lock=True)
        catalog = f'count:{session.pk}'
        data = {'session': describe(session), 'epoch': session.epoch.hex, 'version': _version(session),
                'catalog': catalog, 'checked': [], 'revealed': {}}
        lines = session.lines.order_by('position')
        closed = session.closed_at is not None
        if params.get('catalog') != catalog:
            data['products'] = [
                dict(attrs, code=code) if closed else visible_product(attrs, code, at is not None)
                for attrs, code, at in lines.values_list('attributes', 'code', 'checked_at')
            ]
        # Máy giữ danh mục cũ cũng nhận đủ mã ngay khi chốt. Chỉ các dòng
        # thực sự có lần quét mới được cộng vào số đã kiểm.
        visible = lines if closed else lines.filter(checked_at__isnull=False)
        for index, code, at in visible.values_list('position', 'code', 'checked_at'):
            if at is not None:
                data['checked'].append(code)
            data['revealed'][index] = code
    return data


def record(target, codes, action, user, session=None):
    at = timezone.now()
    StockCountEvent.objects.bulk_create([
        StockCountEvent(target=target, session=session, code=code, action=action, by=user, at=at)
        for code in codes
    ], batch_size=300)
    return at


@transaction.atomic
def scan(inventory, params, code, user, tag):
    s = _open(inventory.target, params)
    if params.get('epoch') != s.epoch.hex:
        raise ValueError(STALE)
    line = s.lines.filter(code__iexact=code).first()
    if line is None or line.code.casefold() != code.casefold():
        raise ValueError('Mã này không thuộc danh sách lúc tạo phiên.')
    duplicate = line.checked_at is not None
    if not duplicate:
        line.checked_at = record(s.target, [line.code], 'scan', user, s)
        line.checked_by = user
        line.save(update_fields=['checked_at', 'checked_by'])
        s.done += 1
        s.revision += 1
        s.save(update_fields=['done', 'revision'])
    # Mã đã có X từ lần kiểm trước vẫn phải được xác minh lại đúng ProductID.
    # Nếu PMV từ chối, transaction KHBL hủy cả dấu lẫn sự kiện.
    G.pmv_stock_pcheck([line.code], 'X', target=s.target, tag=tag,
                       expected_ids={line.code: line.product_id})
    inventory.check_at = 0
    return {'code': line.code, 'duplicate': duplicate, 'position': line.position}


@transaction.atomic
def reset(inventory, params, codes, user, tag):
    s = _open(inventory.target, params)
    if params.get('version') != _version(s):
        raise ValueError(STALE)
    rows = s.lines.filter(checked_at__isnull=False)
    # So khớp chính xác trong Python để không phụ thuộc collation của MySQL.
    wanted = set(codes)
    ids = {c: pk for c, pk in rows.values_list('code', 'product_id') if c in wanted}
    if ids.keys() != wanted:
        raise ValueError(STALE)
    for start in range(0, len(codes), 400):
        batch = codes[start:start+400]
        if rows.filter(code__in=batch).update(checked_at=None, checked_by='') != len(batch):
            raise ValueError(STALE)
    s.done -= len(codes)
    s.epoch = uuid.uuid4()
    s.revision += 1
    s.save(update_fields=['done', 'epoch', 'revision'])
    record(s.target, codes, 'reset', user, s)
    # Một máy khác có thể đã bỏ dấu chung qua Kiểm nhanh. Không xóa nhầm
    # dấu của sản phẩm mới nếu cùng mã đã được cấp lại.
    inventory.refresh(force=True)
    marked = [c for c in codes if c in inventory.checked]
    if marked:
        G.pmv_stock_pcheck(marked, None, target=s.target, tag=tag,
                           expected_ids={c: ids[c] for c in marked})
        inventory.epoch = uuid.uuid4().hex
        inventory.update_marks(inventory.checked.difference(marked))
        inventory.check_at = 0
    return marked


@transaction.atomic
def close(target, params, user):
    s = _open(target, params)
    if (params.get('version') != _version(s) or s.lines.count() != s.total
            or s.lines.filter(checked_at__isnull=False).count() != s.done):
        raise ValueError(STALE)
    s.closed_at = timezone.now()
    s.closed_by = user
    s.revision += 1
    s.save(update_fields=['closed_at', 'closed_by', 'revision'])
    return describe(s)


def browse(target, params):
    if 'code' in params:
        code = _text(params['code'], 100)
        if not code:
            raise ValueError('Nhập đầy đủ mã sản phẩm.')
        rows = StockCountEvent.objects.filter(target=target, code__iexact=code).select_related('session')

        def serialize(e):
            return {'session': describe(e.session) if e.session else None, 'code': e.code,
                    'at': _date(e.at), 'by': e.by, 'action': e.action}
    else:
        rows = StockCount.objects.filter(target=target)
        state = params.get('state', '')
        if state in ('open', 'closed'):
            rows = rows.filter(closed_at__isnull=state == 'open')
        query = _text(params.get('q', ''), 120)
        if query:
            rows = rows.filter(name__icontains=query)
        serialize = describe
    pages = Paginator(rows.order_by('-pk'), 15)
    page = pages.get_page(params.get('page', 1))
    return {'items': [serialize(row) for row in page], 'total': pages.count, 'pages': pages.num_pages}
