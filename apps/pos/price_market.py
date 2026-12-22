"""Đối chiếu giá công khai, chỉ đọc; không tham gia lưu/đồng bộ giá của tiệm."""
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from html import unescape
from urllib.request import Request, urlopen
from urllib.parse import urlencode

from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)
SOURCES = {
    'mihong': ('Mi Hồng', 'TP.HCM', 'https://www.mihong.vn/vi/gia-vang-trong-nuoc',
               'https://api.mihong.com/v1/gold-prices?market=domestic'),
    'sjc': ('Vàng SJC', 'Hồ Chí Minh', 'https://sjc.com.vn/gia-vang-online',
            'https://sjc.com.vn/GoldPrice/Services/PriceService.ashx'),
}


def source_time(value, fmt):
    date = timezone.make_aware(datetime.strptime(value, fmt), timezone.get_current_timezone())
    if date > timezone.now() + timedelta(minutes=5):
        raise ValueError('Thời điểm nguồn nằm trong tương lai.')
    return date.isoformat()


def number(value, multiplier=1):
    text = str(value).strip().replace(',', '').replace('.', '')
    if not text.isdigit():
        return None
    value = int(text) * multiplier
    if not 0 < value <= 999_999_999:
        return None
    return value


def parse_mihong(raw):
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError('Dữ liệu Mi Hồng không hợp lệ.')
    rows = []
    for item in data:
        code = item.get('code')
        if code not in ('SJC', '9999', '999', '980', '610'):
            continue
        buy, sell = number(item.get('buyingPrice')), number(item.get('sellingPrice'))
        if buy is None or sell is None or buy > sell:
            continue
        rows.append({'code': code, 'local_type': '9999' if code == '999' else code,
                     'product': 'Miếng SJC' if code == 'SJC' else 'Vàng ' + code,
                     'comparison_note': 'Vàng 9999 của tiệm đối chiếu giá Vàng 999 Mi Hồng.' if code == '999' else '',
                     'buy': buy, 'sell': sell,
                     'published_at': source_time(item['dateTime'], '%d/%m/%Y %H:%M')})
    if not rows:
        raise ValueError('Chưa có giá Mi Hồng hợp lệ.')
    # Ưu tiên mã 9999 thật nếu nguồn bổ sung; 999 là mốc tham khảo đã được chọn.
    if any(row['code'] == '9999' for row in rows):
        rows = [row for row in rows if row['code'] != '999']
    return rows


def parse_btmc(raw):
    table = re.search(r'<table\b[^>]*class=["\'][^"\']*\bbd_price_home\b[^"\']*["\'][^>]*>(.*?)</table>', raw, re.S | re.I)
    if not table:
        raise ValueError('Không tìm thấy bảng niêm yết BTMC.')
    after = raw[table.end():table.end() + 2000]
    stamp = re.search(r'Cập nhật lúc\s*(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})', unescape(re.sub('<[^>]+>', ' ', after)))
    if not stamp or not re.search(r'ĐVT\s*1\s*=\s*1[.,]000\s*VNĐ', after, re.I):
        raise ValueError('Chưa xác định thời điểm hoặc thang giá BTMC.')
    published = source_time(stamp.group(1), '%d/%m/%Y %H:%M')
    rows = []
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', table.group(1), re.S | re.I):
        cells = [re.sub(r'\s+', ' ', unescape(re.sub('<[^>]+>', ' ', cell))).strip()
                 for cell in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', tr, re.S | re.I)]
        if len(cells) < 4:
            continue
        name = cells[-4].upper()
        if 'NHẪN TRÒN TRƠN' in name:
            code, product = '9999', 'Nhẫn trơn 9999'
        elif 'VÀNG MIẾNG SJC' in name:
            code, product = 'SJC', 'Miếng SJC'
        else:
            continue
        buy, sell = number(cells[-2], 1000), number(cells[-1], 1000)
        if buy and sell and buy <= sell:
            rows.append({'code': code, 'local_type': code, 'product': product, 'buy': buy, 'sell': sell,
                         'published_at': published})
    if not rows:
        raise ValueError('Chưa có giá BTMC hợp lệ.')
    return rows


def parse_sjc(raw):
    """Use the published Buy/Sell strings, not hidden unrounded BuyValue/SellValue."""
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('success') is not True or not isinstance(data.get('data'), list):
        raise ValueError('Dữ liệu SJC không hợp lệ.')
    published = source_time(str(data.get('latestDate', '')).strip(), '%H:%M %d/%m/%Y')
    products = {'vàng sjc 1l, 10l, 1kg': 'SJC', 'nữ trang 99,99%': '9999', 'nữ trang 61%': '610'}
    selected = {}
    for item in data['data']:
        name = ' '.join(str(item.get('TypeName', '')).split())
        code = products.get(name.casefold())
        if not code or item.get('BranchName') != 'Hồ Chí Minh':
            continue
        buy, sell = number(item.get('Buy')), number(item.get('Sell'))
        if buy is None or sell is None or buy > sell or buy % 10 or sell % 10:
            raise ValueError('Giá SJC niêm yết không hợp lệ.')
        row = {'code': code, 'local_type': code, 'product': name, 'buy': buy//10, 'sell': sell//10,
               'buy_luong': buy, 'sell_luong': sell, 'published_at': published, 'branch': 'Hồ Chí Minh'}
        if code in selected and (selected[code]['buy'], selected[code]['sell']) != (row['buy'], row['sell']):
            raise ValueError('SJC có các dòng cùng loại nhưng giá mâu thuẫn.')
        selected[code] = row
    if not selected:
        raise ValueError('Chưa có giá SJC đúng sản phẩm/chi nhánh.')
    return list(selected.values())


def fetch_source(key):
    name, region, url, endpoint = SOURCES[key]
    try:
        headers = {'User-Agent': 'KHBL-price-reference/1.0', 'Accept': 'application/json'}
        body = None
        if key == 'sjc':
            body = urlencode({'method': 'GetCurrentGoldPricesByBranch', 'BranchId': ''}).encode()
            headers.update({'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'Referer': url})
        else:
            headers['x-market'] = 'mihong'
        request = Request(endpoint, data=body, headers=headers)
        with urlopen(request, timeout=6) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError('Phản hồi bảng giá quá lớn.')
        rows = (parse_mihong if key == 'mihong' else parse_sjc)(raw.decode('utf-8'))
        data = {'key': key, 'name': name, 'region': region, 'url': url, 'rows': rows,
                'fetched_at': timezone.now().isoformat(), 'ok': True, 'error': ''}
        cache.set('khbl:market:last:' + key, data, 86400)
        return data
    except Exception:
        logger.warning('Không đọc được nguồn giá công khai %s', key)
        data = cache.get('khbl:market:last:' + key)
        if data:
            return {**data, 'ok': False, 'error': 'Mất kết nối · giữ phiên đã đọc'}
        return {'key': key, 'name': name, 'region': region, 'url': url, 'rows': [], 'ok': False,
                'error': 'Chưa đọc được nguồn', 'fetched_at': None}


def market_snapshot():
    key = 'khbl:market:snapshot:v3-sjc'
    sources = cache.get(key)
    if sources is None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            sources = list(pool.map(fetch_source, SOURCES))
        cache.set(key, sources, 120)
    now = timezone.now()
    result = []
    for source in sources:
        rows = []
        for row in source['rows']:
            published = datetime.fromisoformat(row['published_at'])
            rows.append({**row, 'stale': not source['ok'] or now - published > timedelta(minutes=60),
                         'unit': 'đ/chỉ', 'source': source['name'], 'region': source['region'],
                         'url': source['url']})
        result.append({**source, 'rows': rows})
    return {'sources': result, 'checked_at': now.isoformat(), 'refresh_seconds': 120}
