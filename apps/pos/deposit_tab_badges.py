"""Số đếm toàn bộ phiếu đang theo dõi, không phụ thuộc bộ lọc/phân trang."""
import logging
from django.core.cache import cache
from apps.pmv.client import PmvClient
from . import deposit_workspace as W
from .deposit_stock import DEFAULT_PROGRESS

log=logging.getLogger(__name__)


def calculate(rows,c):
    # Mẫu chưa trả vẫn được tính kể cả khi phiếu đã đóng. Một mã chỉ tính một lần.
    held=set()
    alerts=set()
    for row in rows:
        for sample in row.get('held_samples',()):
            code=(sample.get('code') or '').strip().casefold()
            if not code:continue
            held.add(code)
            if row['fulfilment'] in W.SAMPLE_ALERT_STAGES:
                alerts.add(code)
    current=[r for r in rows if r['fulfilment'] in DEFAULT_PROGRESS and not r.get('application_applied')]
    result={'new':sum(r['fulfilment'] in ('waiting','new') for r in current),
            'samples':len(held),'sample_alerts':len(alerts)}
    if all('stock_statuses' in r for r in current):
        actual={code for r in current for code,status in r['stock_statuses'].items() if status in ('S','O')}
        return {**result,'stock':len(actual)}
    codes={str(i.get('ProductCode') or '').strip().casefold() for r in current for i in r['items'] if i.get('Mode')=='stock'}-{'','khách đặt'}
    actual=set()
    codes=sorted(codes)
    for start in range(0,len(codes),500):
        batch=codes[start:start+500]
        for item in c.query("SELECT ProductCode,Status FROM T_PRODUCT WITH (NOLOCK) WHERE ProductCode IN ("+','.join('?' for _ in batch)+')',tuple(batch)):
            if str(item.get('Status') or '').strip() in ('S','O'):
                actual.add(str(item['ProductCode']).strip().casefold())
    return {**result,'stock':len(actual)}


def counts(c=None,rows=None,refresh=False, *, cache_only=False):
    try:
        c=c or PmvClient(tag='deposit-tab-counts')
        key=W.TAB_COUNTS_KEY+c.target
        saved=None if refresh else cache.get(key)
        if saved is not None or cache_only:return saved
        if rows is None:
            from .deposit_operations import overlay
            rows=overlay(W.prepare(W.read_snapshot(c,refresh=refresh)),c.target)
        stock_client=c if c.target=='kk' else PmvClient('kk',tag='deposit-tab-stock-live')
        result=calculate(rows,stock_client)
        cache.set(key,result,30)
        return result
    except Exception:
        log.exception('Không tải được số đếm tab đặt cọc')
        return None
