"""Tỷ giá Vietcombank chỉ đọc; tối đa một lần lấy XML mỗi 5 phút trên máy chủ."""
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from django.conf import settings
from .price_cache import PriceFileCache
from django.utils import timezone

logger = logging.getLogger(__name__)
XML_URL = 'https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx?b=10'
SOURCE_URL = 'https://www.vietcombank.com.vn/vi-VN/KHCN/Cong-cu-Tien-ich/Ty-gia'
REFRESH_SECONDS = 300
CACHE_KEY = 'vcb:snapshot:v1'
LAST_KEY = 'vcb:last:v1'


def cache_directory():
    return Path(getattr(settings, 'PRICE_FX_CACHE_DIR', Path(settings.BASE_DIR) / 'runtime' / 'fx-cache'))


def reference_cache():
    # Đĩa dùng chung giữa các worker; LocMem mặc định không giới hạn được số lần gọi nguồn.
    return PriceFileCache(str(cache_directory()), {'OPTIONS': {'MAX_ENTRIES': 20}})


@contextmanager
def fetch_lock(directory=None):
    directory = Path(directory) if directory is not None else cache_directory()
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'fetch.lock').open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        acquired = False
        try:
            import os
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            pass
        try:
            yield acquired
        finally:
            if acquired:
                handle.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def rate(value):
    if value in ('-', '', None):
        return None
    try:
        result = Decimal(value.replace(',', ''))
    except (InvalidOperation, AttributeError):
        raise ValueError('Tỷ giá không hợp lệ.')
    if not result.is_finite() or not 0 < result < 1_000_000_000:
        raise ValueError('Tỷ giá ngoài giới hạn.')
    return str(result)


def parse_vcb(raw):
    if '<!DOCTYPE' in raw.upper() or '<!ENTITY' in raw.upper():
        raise ValueError('XML không hợp lệ.')
    root = ElementTree.fromstring(raw)
    if root.tag != 'ExrateList':
        raise ValueError('Không tìm thấy bảng tỷ giá Vietcombank.')
    stamp = root.findtext('DateTime', '').strip()
    published = timezone.make_aware(datetime.strptime(stamp, '%m/%d/%Y %I:%M:%S %p'),
                                    timezone.get_current_timezone())
    if published > timezone.now() + timedelta(minutes=5):
        raise ValueError('Thời điểm nguồn nằm trong tương lai.')
    rows, seen = [], set()
    for item in root.findall('Exrate'):
        code = item.get('CurrencyCode', '')
        if len(code) != 3 or not code.isascii() or not code.isalpha() or not code.isupper() or code in seen:
            raise ValueError('Mã ngoại tệ không hợp lệ hoặc trùng.')
        seen.add(code)
        buy, transfer, sell = (rate(item.get(key)) for key in ('Buy', 'Transfer', 'Sell'))
        if sell is None or (buy and Decimal(buy) > Decimal(sell)) or (transfer and Decimal(transfer) > Decimal(sell)):
            raise ValueError('Thiếu giá bán hoặc tỷ giá mua vượt giá bán.')
        rows.append({'code': code, 'name': item.get('CurrencyName', code).strip(),
                     'buy': buy, 'transfer': transfer, 'sell': sell})
    if not rows or 'USD' not in seen:
        raise ValueError('Bảng ngoại tệ chưa đầy đủ.')
    priority = ['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'SGD', 'CNY', 'CHF', 'CAD', 'THB']
    rows.sort(key=lambda r: (priority.index(r['code']) if r['code'] in priority else len(priority), r['code']))
    return {'rows': rows, 'published_at': published.isoformat()}


def unavailable(last=None, loading=False):
    return {**(last or {'rows': [], 'published_at': None, 'fetched_at': None}), 'ok': False,
            'error': 'Đang lấy dữ liệu nguồn' if loading else 'Mất kết nối · giữ phiên gần nhất' if last else 'Chưa đọc được nguồn Vietcombank'}


def snapshot():
    storage = reference_cache()
    data = storage.get(CACHE_KEY)
    if data is None:
        with fetch_lock() as acquired:
            data = storage.get(CACHE_KEY)
            if data is None and acquired:
                try:
                    request = Request(XML_URL, headers={'User-Agent': 'KHBL-FX-reference/1.0', 'Accept': 'application/xml'})
                    with urlopen(request, timeout=8) as response:
                        raw = response.read(256_001)
                    if len(raw) > 256_000:
                        raise ValueError('Phản hồi quá lớn.')
                    data = {**parse_vcb(raw.decode('utf-8-sig')), 'ok': True, 'error': '',
                            'fetched_at': timezone.now().isoformat()}
                    storage.set(LAST_KEY, data, 86400)
                except Exception:
                    logger.warning('Không đọc được XML ngoại tệ Vietcombank')
                    data = unavailable(storage.get(LAST_KEY))
                # Cache cả lỗi để nút tải lại và nhiều worker không gọi nguồn dồn dập.
                storage.set(CACHE_KEY, data, REFRESH_SECONDS)
            elif data is None:
                data = unavailable(storage.get(LAST_KEY), loading=True)
    now = timezone.now()
    stamp = data.get('published_at')
    stale = not data['ok'] or not stamp or now - datetime.fromisoformat(stamp) > timedelta(hours=24)
    return {**data, 'source': 'Vietcombank', 'url': SOURCE_URL, 'unit': 'VND / 1 đơn vị ngoại tệ',
            'stale': bool(stale), 'checked_at': now.isoformat(), 'refresh_seconds': REFRESH_SECONDS,
            'stale_after_hours': 24}
