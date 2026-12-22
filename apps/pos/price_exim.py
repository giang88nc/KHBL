"""Tỷ giá Eximbank Hội sở + USD Bán CK, chung phiên/cache; chỉ đọc."""
import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from django.conf import settings
from .price_cache import PriceFileCache
from django.utils import timezone
from .price_fx import fetch_lock

logger=logging.getLogger(__name__)
BASE='https://eximbank.com.vn/api/front/v1/'
SOURCE_URL='https://eximbank.com.vn/bang-ty-gia'
REFRESH_SECONDS=120
LOOKBACK_DAYS=7
MAX_PUBLICATION_AGE=timedelta(days=LOOKBACK_DAYS)
VERIFY_SECONDS=REFRESH_SECONDS*3
USD_VARIANT='USD (50-100)'
USD_RATE_FIELD='TTSELLRT'
USD_BASIS='Eximbank · Bán CK'
KEY,LAST='eib:usd:snapshot:sell:v4','eib:usd:last:sell:v4'


def directory():
    return Path(getattr(settings,'PRICE_EXIM_CACHE_DIR',Path(settings.BASE_DIR)/'runtime'/'exim-cache'))


def storage():
    return PriceFileCache(str(directory()),{'OPTIONS':{'MAX_ENTRIES':20}})


def read_json(path,params):
    request=Request(BASE+path+'?'+urlencode(params),headers={'User-Agent':'KHBL-price-reference/1.0','Accept':'application/json'})
    with urlopen(request,timeout=4) as response:
        raw=response.read(256001)
    if len(raw)>256000:
        raise ValueError('Phản hồi quá lớn.')
    return json.loads(raw.decode('utf-8'),parse_float=Decimal)


def latest_quote(data):
    if not isinstance(data,list):
        raise ValueError('Danh sách bảng tỷ giá không hợp lệ.')
    numbers=[]
    for item in data:
        value=str(item.get('QUOTECNT',''))
        if not value.isdigit() or not 0<int(value)<10000:
            raise ValueError('Số phiên tỷ giá không hợp lệ.')
        numbers.append(int(value))
    return max(numbers) if numbers else None


def parse_usd(data,day,quote):
    if not isinstance(data,list):
        raise ValueError('Bảng ngoại tệ không hợp lệ.')
    usd=[row for row in data if row.get('CCYCD')=='USD' and row.get('Cur_Type')==USD_VARIANT]
    if not usd:
        raise ValueError('Không có tỷ giá bán USD.')
    rates=[]
    stamps=[]
    for row in usd:
        if str(row.get('BRCD'))!='1000' or str(row.get('NOTICEDAY'))!=day or int(row.get('QUOTECNT',0))!=quote:
            raise ValueError('Sai chi nhánh, ngày hoặc phiên tỷ giá.')
        try:
            rate=Decimal(row[USD_RATE_FIELD])
        except (InvalidOperation,KeyError,TypeError):
            raise ValueError('Tỷ giá USD không hợp lệ.')
        if not rate.is_finite() or not 10000<rate<100000:
            raise ValueError('Tỷ giá USD ngoài giới hạn.')
        stamp=datetime.fromisoformat(row['QUOTETM'])
        if timezone.is_naive(stamp) or stamp>timezone.now()+timedelta(minutes=5) or timezone.localtime(stamp).strftime('%Y%m%d')!=day:
            raise ValueError('Thời điểm tỷ giá không hợp lệ.')
        rates.append(rate);stamps.append(stamp)
    if len(set(rates))!=1 or len(set(stamps))!=1:
        raise ValueError('Các dòng USD 50–100 có tỷ giá bán/thời gian mâu thuẫn.')
    return {'rate':str(rates[0]),'published_at':stamps[0].isoformat(),'quote_number':quote,'branch':'Hội sở (1000)',
            'rate_field':USD_RATE_FIELD,'variant':USD_VARIANT}


def parse_fx(data,day,quote):
    if not isinstance(data,list) or len(data)>100:
        raise ValueError('Bảng ngoại tệ không hợp lệ.')
    rows=[]
    for item in data:
        code=str(item.get('CCYCD',''))
        if len(code)!=3 or not code.isascii() or not code.isalpha() or code!=code.upper():
            raise ValueError('Mã ngoại tệ không hợp lệ.')
        if str(item.get('BRCD'))!='1000' or str(item.get('NOTICEDAY'))!=day or int(item.get('QUOTECNT',0))!=quote:
            raise ValueError('Sai chi nhánh, ngày hoặc phiên ngoại tệ.')
        stamp=datetime.fromisoformat(item['QUOTETM'])
        if timezone.is_naive(stamp) or stamp>timezone.now()+timedelta(minutes=5) or timezone.localtime(stamp).strftime('%Y%m%d')!=day:
            raise ValueError('Thời điểm ngoại tệ không hợp lệ.')
        row={'code':code,'name':str(item.get('Cur_NameVN') or code)[:100],
             'variant':str(item.get('Cur_Type') or code)[:80],'published_at':stamp.isoformat()}
        for field,key in [('CSHBUYRT','buy'),('TTBUYRT','transfer'),('CSHSELLRT','cash_sell'),('TTSELLRT','sell')]:
            value=item.get(field)
            if value is None or str(value).strip() in ('','-'):
                row[key]=None;continue
            try:rate=Decimal(str(value))
            except InvalidOperation:raise ValueError('Tỷ giá ngoại tệ không hợp lệ.')
            if not rate.is_finite() or not 0<=rate<1000000:
                raise ValueError('Tỷ giá ngoại tệ không hợp lệ.')
            row[key]=str(rate) if rate else None
        rows.append(row)
    return rows


def fetch_rate(last=None):
    try:
        today=timezone.localdate()
        for offset in range(LOOKBACK_DAYS):
            day=(today-timedelta(days=offset)).strftime('%Y%m%d')
            query={'strBRCD':'1000','strNoticeday':day}
            quote=latest_quote(read_json('quote-count-list',query))
            if quote is None:
                continue
            query['strQuoteCNT']=quote
            raw=read_json('exchange-rate',query)
            result={**parse_usd(raw,day,quote),'rows':parse_fx(raw,day,quote)}
            if last and datetime.fromisoformat(result['published_at'])<datetime.fromisoformat(last['published_at']):
                raise ValueError('Nguồn trả tỷ giá cũ hơn phiên đã nhận.')
            return {**result,'ok':True,'error':'','fetched_at':timezone.now().isoformat()}
        raise ValueError('Chưa có bảng tỷ giá trong các ngày gần nhất.')
    except Exception as exc:
        logger.warning('Không đọc được USD Eximbank Bán CK: %s',type(exc).__name__)
        return {**(last or {'rate':None,'published_at':None,'fetched_at':None,'quote_number':None}),
                'ok':False,'error':'Mất kết nối Eximbank · giữ phiên gần nhất' if last else 'Chưa có tỷ giá Eximbank Bán CK'}


def snapshot(refresh=True):
    store=storage();data=store.get(KEY)
    if data is None and not refresh:
        data=store.get(LAST) or {'rate':None,'published_at':None,'ok':False,'error':'Đang lấy Eximbank','fetched_at':None}
    if data is None:
        with fetch_lock(directory()) as acquired:
            data=store.get(KEY)
            if data is None and acquired:
                data=fetch_rate(store.get(LAST))
                if data['ok']:store.set(LAST,data,int(MAX_PUBLICATION_AGE.total_seconds()))
                store.set(KEY,data,REFRESH_SECONDS)
            elif data is None:
                data=store.get(LAST) or {'rate':None,'published_at':None,'ok':False,'error':'Đang đọc Eximbank','fetched_at':None}
    now=timezone.now()
    try:
        published=datetime.fromisoformat(data['published_at'])
        fetched=datetime.fromisoformat(data['fetched_at'])
        age=now-published
        verified=-30<=(now-fetched).total_seconds()<=VERIFY_SECONDS
        publication_old=age>timedelta(hours=24)
        # The latest confirmed bank session remains the published rate over a
        # weekend/holiday. Never relabel its publication time as today's quote.
        stale=(not data.get('rate') or age<timedelta(minutes=-5) or age>MAX_PUBLICATION_AGE
               or (publication_old and not verified))
    except (KeyError,TypeError,ValueError):
        stale=True;publication_old=False;verified=False
    return {**data,'source':'Eximbank','url':SOURCE_URL,'basis':USD_BASIS,'stale':bool(stale),
            'usable':bool(not stale),'degraded':not data.get('ok',False),
            'publication_old':publication_old,'carry_forward':bool(publication_old and not stale),
            'verified_recently':verified,
            'checked_at':now.isoformat(),'refresh_seconds':REFRESH_SECONDS}
