"""Bid/Ask XAU thật + Eximbank Bán CK + mô hình tham khảo x × (1 + hệ số); không ghi gold_prices."""
import json
import logging
import time
import http.client
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.error import HTTPError

from django.conf import settings
from .price_cache import PriceFileCache
from django.utils import timezone
from . import price_fx, price_exim, price_oanda

logger = logging.getLogger(__name__)
ENDPOINT = price_oanda.WS_URL
SOURCE_URL = price_oanda.SOURCE_URL
REFRESH_SECONDS = 1
TROY_GRAMS = Decimal('31.1034768')
CHI_GRAMS = Decimal('3.75')
PURITY_9999 = Decimal('0.9999')
PURITY_999 = Decimal('0.999')
DEFAULT_COEFFICIENT = Decimal('0.02')
COEFFICIENT_POLICY = 'chp-direct-base-0.02:v2'
GOOD_BOARD_KEY = 'xau:oanda:good-board:chp-direct-sell:v5'
KEY, LAST_KEY, BOARD_KEY = 'xau:oanda:chp-direct-sell:v5', 'xau:oanda:last:v1', 'xau:oanda:board:chp-direct-sell:v5'


def cache_directory():
    return Path(getattr(settings, 'PRICE_WORLD_CACHE_DIR', Path(settings.BASE_DIR) / 'runtime' / 'world-cache'))


def storage():
    return PriceFileCache(str(cache_directory()), {'OPTIONS': {'MAX_ENTRIES': 30}})


def positive(value, maximum):
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError('Giá không hợp lệ.')
    if not result.is_finite() or not 0 < result < maximum:
        raise ValueError('Giá ngoài giới hạn.')
    return result


def parse_quote(raw):
    return price_oanda.parse_quote(raw)


def close_transport():
    price_oanda.close_transport()


def read_quote_body():
    return price_oanda.read_quote_body()


_last_warning=0.0



def fetch_quote(last=None):
    global _last_warning
    try:
        for attempt in range(2):
            try:
                raw=read_quote_body()
                break
            except HTTPError:
                raise
            except (OSError,http.client.HTTPException):
                if attempt:
                    raise
                time.sleep(.2)
        quote=parse_quote(raw.decode('utf-8'))
        if last and datetime.fromisoformat(quote['published_at']) < datetime.fromisoformat(last['published_at']):
            raise ValueError('Nguồn trả về thời điểm cũ hơn phiên đã nhận.')
        return {**quote,'ok':True,'error':'','fetched_at':timezone.now().isoformat()}
    except Exception as exc:
        if time.monotonic()-_last_warning>=60:
            logger.warning('Nguồn XAU đang kết nối lại: %s: %s',type(exc).__name__,str(exc)[:180])
            _last_warning=time.monotonic()
        return {**(last or {'price':None,'published_at':None,'fetched_at':None}), 'ok':False,
                'error':'Đang kết nối lại nguồn XAU · giữ giá hợp lệ gần nhất' if last else 'Đang kết nối nguồn XAU/USD'}


def conversion(price, usd_vnd, purity):
    # Decimal xuyên suốt; chỉ làm tròn đến đồng khi đưa lên bảng.
    value=positive(price,Decimal('100000'))*positive(usd_vnd,Decimal('1000000'))*CHI_GRAMS/TROY_GRAMS*purity
    return value


def rounded(value):
    return int(value.quantize(Decimal('1'),rounding=ROUND_HALF_UP))


def quote_is_stale(quote):
    if quote.get('market_closed') or not quote.get('published_at') or quote.get('bid') is None or quote.get('ask') is None:
        return True
    try:
        now=timezone.now()
        clocks=[quote['published_at']]
        if quote.get('chart_at'):
            clocks.append(quote['chart_at'])
        return any(not -30 <= (now-datetime.fromisoformat(value)).total_seconds() <= 30 for value in clocks)
    except (TypeError,ValueError):
        return True


def round_luong(value):
    return int((value/Decimal('1000')).quantize(Decimal('1'),rounding=ROUND_HALF_UP)*1000)


def reference_coefficient(value):
    try:
        if len(str(value))>40:
            raise ValueError
        number=Decimal(str(value))
        if not number.is_finite() or not Decimal('-1')<=number<=Decimal('1'):
            raise ValueError
        if number.as_tuple().exponent < -6:
            raise ValueError
    except (InvalidOperation,ValueError):
        raise ValueError('Hệ số phải từ -1 đến 1, tối đa 6 số lẻ.')
    return number


def adaptive_coefficient(quote):
    """Quy ước dùng trực tiếp trị số chp nguồn: 0.32 -> h_t 0.0136."""
    base=DEFAULT_COEFFICIENT
    if quote_is_stale(quote):
        return base,'paused'
    try:
        # Quy ước đã chốt: nguồn hiển thị +0,32% thì dùng chp=0,32, không chia 100.
        chp=Decimal(str(quote.get('chp')))
        if not chp.is_finite() or chp<=-100:
            raise ValueError
        adjusted=(base*(1-chp)).quantize(Decimal('0.000001'),rounding=ROUND_HALF_UP)
        reference_coefficient(adjusted)
    except (InvalidOperation,ValueError):
        return base,'missing_chp'
    return adjusted,'ready'


def make_board(quote, fx, baseline=None, coefficient=DEFAULT_COEFFICIENT, mode='manual', points=None):
    coefficient=reference_coefficient(coefficient)
    if mode not in ('manual','auto'):
        raise ValueError('Chế độ hệ số không hợp lệ.')
    if mode=='auto':
        coefficient=DEFAULT_COEFFICIENT
    rate=fx.get('rate')
    valid=(quote.get('bid') is not None and quote.get('ask') is not None and rate is not None
           and not quote_is_stale(quote) and fx.get('usable',fx.get('ok',False) and not fx.get('stale',True)))
    applied,auto_status=coefficient,'manual'
    if mode=='auto':
        applied,auto_status=adaptive_coefficient(quote) if valid else (coefficient,'paused')
    # Người dùng xác nhận: 9999 = x × (1 + hệ số), x là giá nền quy đổi.
    # ĐVT hiển thị 1.000đ/lượng, chỉ làm tròn ở kết quả cuối đến đồng.
    base_buy=conversion(quote['bid'],rate,Decimal('1'))*10 if valid else None
    base_sell=conversion(quote['ask'],rate,Decimal('1'))*10 if valid else None
    extra_buy=base_buy*applied if valid else None
    extra_sell=base_sell*applied if valid else None
    rows=[]
    for code,purity in [('9999',PURITY_9999),('999',PURITY_999)]:
        ratio=purity/PURITY_9999
        raw_row_buy=(base_buy+extra_buy)*ratio if valid else None
        raw_row_sell=(base_sell+extra_sell)*ratio if valid else None
        row_buy=rounded(raw_row_buy) if valid else None
        row_sell=rounded(raw_row_sell) if valid else None
        rows.append({'code':code,'buy':row_buy,'sell':row_sell,'value':row_sell,
                     'buy_display':round_luong(raw_row_buy)//1000 if valid else None,
                     'sell_display':round_luong(raw_row_sell)//1000 if valid else None,
                     'spread':row_sell-row_buy if valid else None,
                     'purity':str(purity),'unit':'1.000đ/lượng'})
    # Independent pure conversion for the world-motion tab; never uses applied h_t.
    pure_rows=[]
    for code,purity in [('9999',PURITY_9999),('999',PURITY_999)]:
        buy=base_buy*purity if valid else None
        sell=base_sell*purity if valid else None
        pure_rows.append({'code':code,'purity':str(purity),
                          'buy':rounded(buy) if valid else None,'sell':rounded(sell) if valid else None,
                          'buy_display':round_luong(buy)//1000 if valid else None,
                          'sell_display':round_luong(sell)//1000 if valid else None,
                          'unit':'1.000đ/lượng'})
    # Tab thế giới: phép nhân trực tiếp USD/oz × VNĐ/USD, đơn vị VNĐ/oz.
    spot_buy=Decimal(quote['bid'])*Decimal(str(rate)) if valid else None
    spot_sell=Decimal(quote['ask'])*Decimal(str(rate)) if valid else None
    spot={'buy':rounded(spot_buy) if valid else None,'sell':rounded(spot_sell) if valid else None,
          'buy_display':round_luong(spot_buy)//1000 if valid else None,
          'sell_display':round_luong(spot_sell)//1000 if valid else None,
          'unit':'1.000đ/troy oz','formula':'Bid/Ask USD × Eximbank Bán CK'}
    return {'quote':quote,'fx':fx,'rows':rows,'baseline':baseline,'stale':bool(not valid),
            'spot':spot,'pure_rows':pure_rows,'coefficient':str(applied),'base_coefficient':str(coefficient),
            'coefficient_mode':mode,'auto_status':auto_status,
            'coefficient_policy':COEFFICIENT_POLICY if mode=='auto' else 'manual',
            'degraded':bool(valid and (not quote.get('ok') or not fx.get('ok'))),
            'world_buy':rounded(base_buy*PURITY_9999) if valid else None,
            'world_sell':rounded(base_sell*PURITY_9999) if valid else None,
            'base_buy':rounded(base_buy) if valid else None,'base_sell':rounded(base_sell) if valid else None,
            'extra_buy':rounded(extra_buy) if valid else None,'extra_sell':rounded(extra_sell) if valid else None,
            'formula':'ĐVT 1.000đ/lượng: x = Bid/Ask × (Eximbank Bán CK ÷ 1.000) ÷ 31,1034768 × 37,5; y = x × hệ số; 9999 = x × (1 + hệ số); 999 = 9999 × 0,999 / 0,9999',
            'source':'OANDA','url':SOURCE_URL,'refresh_seconds':REFRESH_SECONDS,
            'checked_at':timezone.now().isoformat()}




def snapshot(refresh=True,force=False):
    store=storage()
    data=None if force else store.get(KEY)
    if data is None and not refresh:
        data=store.get(BOARD_KEY)
        if data is None:
            data={**make_board({'ok':False,'price':None,'error':'Đang khởi động nguồn giá'},
                              {'rate':None,'ok':False,'stale':True}),'points':[]}
        data={**data,'refreshing':True}
    if data is None:
        with price_fx.fetch_lock(cache_directory()) as acquired:
            data=None if force else store.get(KEY)
            if data is None and acquired:
                quote=fetch_quote(store.get(LAST_KEY))
                if quote['ok']:
                    store.set(LAST_KEY,quote,86400)
                fx=price_exim.snapshot(refresh=False)
                day=timezone.localdate().isoformat()
                history_key='xau:oanda:observed:v1:'+day
                history=store.get(history_key) or {'baseline':None,'points':[]}
                board=make_board(quote,fx,history['baseline'])
                if quote.get('ok') and not quote_is_stale(quote):
                    current={'price':quote['ask'],'bid':quote['bid'],'ask':quote['ask'],'spread':quote['spread'],
                             'fx_rate':fx.get('rate'),'at':quote['published_at'],'observed_at':timezone.now().isoformat(),
                             'quote_at':quote['published_at'],'fx_at':fx.get('published_at')}
                    if not history['baseline'] and not board['stale']:
                        history['baseline']=current
                    previous=history['points'][-1] if history['points'] else None
                    if not previous or (previous['quote_at'],previous['bid'],previous['ask']) != (current['quote_at'],current['bid'],current['ask']):
                        history['points'].append(current)
                        history['points']=history['points'][-360:]
                    store.set(history_key,history,86400)
                data={**make_board(quote,fx,history['baseline'],mode='auto',points=history['points']),'points':history['points']}
                if not data['stale'] and quote.get('ok'):
                    store.set(GOOD_BOARD_KEY,{key:value for key,value in data.items() if key!='points'},86400)
                store.set(BOARD_KEY,data,86400)
                # Nguồn lỗi: giảm nhịp thử lại; polling web vẫn hiển thị trạng thái đã lưu.
                store.set(KEY,data,REFRESH_SECONDS if quote['ok'] else 5)
            elif data is None:
                last=store.get(LAST_KEY)
                data=store.get(BOARD_KEY) or {**make_board(last or {'price':None,'ok':False,'error':'Đang lấy dữ liệu XAU'},
                        {'rate':None,'ok':False,'stale':True}),'points':[]}
                data={**data,'refreshing':True}
    # Tình trạng vẫn được xét theo timestamp khi trả cache.
    data={**data,'quote':{**data['quote']}}
    data['stale']=bool(data['stale'] or quote_is_stale(data['quote']))
    data['checked_at']=timezone.now().isoformat()
    if data['stale']:
        data['last_good']=store.get(GOOD_BOARD_KEY)
    return data
