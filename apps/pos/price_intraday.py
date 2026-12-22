"""Durable intraday MIN/MAX and arithmetic mean of observed fresh source ticks."""
from datetime import datetime,timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from zoneinfo import ZoneInfo
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from .models import GoldReferenceDay, GoldActualCoefficientDay
from . import price_world as W

VN=ZoneInfo('Asia/Ho_Chi_Minh')

def add_source(item, quote):
    # Rows recorded before the Kitco cutover were collected from Swissquote.
    counts = dict(item.source_counts or ({'Swissquote': item.count} if item.count else {}))
    source = quote.get('source') or 'Swissquote'
    counts[source] = counts.get(source, 0) + 1
    item.source_counts = counts



def record(board,now=None):
    now=now or timezone.now();q=board.get('quote',{});fx=board.get('fx',{})
    if board.get('stale') or not q.get('ok') or W.quote_is_stale(q) or not fx.get('usable',fx.get('ok') and not fx.get('stale',True)):
        return False
    at=datetime.fromisoformat(q['published_at'])
    if at>now or now-at>timedelta(seconds=30):
        return False
    day=at.astimezone(VN).date()
    ref=W.make_board(q,fx,coefficient=W.DEFAULT_COEFFICIENT,mode='auto',points=board.get('points'))
    if ref['stale']:
        return False
    k=Decimal(ref['coefficient'])
    value=(W.conversion(q['ask'],fx['rate'],Decimal('1'))*10*(1+k)).quantize(Decimal('.000001'))
    basis={'ask':str(q['ask']),'fx':str(fx['rate']),'coefficient':str(k),'vnd_luong':str(value),'source':q.get('source') or 'Swissquote',
           'timestamp_basis':q.get('timestamp_basis','source'),'chart_at':q.get('chart_at'),
           'chp':q.get('chp'),'coefficient_policy':ref['coefficient_policy'],
           'fx_basis':fx.get('basis'),'fx_field':fx.get('rate_field'),'fx_variant':fx.get('variant')}
    with transaction.atomic():
        GoldReferenceDay.objects.get_or_create(day=day)
        item=GoldReferenceDay.objects.select_for_update().get(day=day)
        # Reject repeats and late deliveries; retries never inflate the mean.
        if item.last_at and at<=item.last_at:
            return False
        add_source(item, q)
        item.count+=1;item.total+=value
        item.average=(item.total/item.count).quantize(Decimal(".000001"))
        if item.minimum is None or value<item.minimum:
            item.minimum=value;item.minimum_at=at;item.minimum_basis=basis
        if item.maximum is None or value>item.maximum:
            item.maximum=value;item.maximum_at=at;item.maximum_basis=basis
        item.first_at=item.first_at or at;item.last_at=at
        item.save()
    cache.delete('gold-reference:day:'+day.isoformat())
    return True


def public_state(now=None):
    day=(now or timezone.now()).astimezone(VN).date();key='gold-reference:day:'+day.isoformat()
    state=cache.get(key)
    if state is not None:
        return state
    item=GoldReferenceDay.objects.filter(day=day).first()
    state={'day':day.isoformat(),'count':0,'minimum':None,'maximum':None,'average':None}
    if item and item.count:
        state.update(count=item.count,source_counts=item.source_counts or {'Swissquote':item.count},
            minimum={'thousand':W.round_luong(item.minimum)//1000,'at':item.minimum_at.isoformat(),'basis':item.minimum_basis},
            maximum={'thousand':W.round_luong(item.maximum)//1000,'at':item.maximum_at.isoformat(),'basis':item.maximum_basis},
            average={'thousand':W.round_luong(item.average)//1000},
            first_at=item.first_at.isoformat(),last_at=item.last_at.isoformat())
    cache.set(key,state,1)
    return state


_UNSET = object()


def record_actual(board, market=_UNSET, now=None):
    """Persist measured premiums even without web clients; never replay old quotes as fresh."""
    now = now or timezone.now()
    quote, fx = board.get('quote', {}), board.get('fx', {})
    if board.get('stale') or not quote.get('ok') or W.quote_is_stale(quote):
        return False
    at = datetime.fromisoformat(quote['published_at'])
    if at > now or now - at > timedelta(seconds=30):
        return False
    if market is _UNSET:
        from .price_fixing import public_state as local_state
        market = local_state().get('market')
    from .price_actual import measure
    measured = measure(board, market)
    if measured['status'] != 'ready':
        return False
    # Preserve more precision than the six-place UI coefficient when aggregating.
    value = (Decimal(measured['local_sell']) / Decimal(measured['world_sell']) - 1).quantize(
        Decimal('.000000000001'), rounding=ROUND_HALF_UP)
    signature = hashlib.sha256(json.dumps([
        at.isoformat(), str(Decimal(quote['ask']).normalize()),
        str(Decimal(fx['rate']).normalize()), str(Decimal(measured['local_sell']).normalize()),
        quote.get('source') or 'Swissquote'
    ], separators=(',', ':')).encode()).hexdigest()
    # Observation time: KH2 or FX can change while the same source quote is still valid.
    day = now.astimezone(VN).date()
    basis = {'ask': str(quote['ask']), 'fx': str(fx['rate']), 'fx_at': fx.get('published_at'),
             'local_sell_luong': measured['local_sell'], 'local_at': measured['local_at'],
             'world_sell_luong': measured['world_sell'], 'coefficient': str(value),
             'quote_at': at.isoformat(), 'observed_at': now.isoformat(),
             'source': quote.get('source') or 'Swissquote',
             'fx_basis':fx.get('basis'),'fx_field':fx.get('rate_field'),'fx_variant':fx.get('variant'),
             'timestamp_basis': quote.get('timestamp_basis','source'), 'chart_at': quote.get('chart_at')}
    with transaction.atomic():
        GoldActualCoefficientDay.objects.get_or_create(day=day)
        item = GoldActualCoefficientDay.objects.select_for_update().get(day=day)
        if (item.last_signature == signature or (item.last_quote_at and at < item.last_quote_at)
                or (item.last_at and now <= item.last_at)):
            return False
        add_source(item, quote)
        item.count += 1
        item.total += value
        item.average = (item.total / item.count).quantize(Decimal('.000000000001'), rounding=ROUND_HALF_UP)
        if item.minimum is None or value < item.minimum:
            item.minimum = value; item.minimum_at = now; item.minimum_basis = basis
        if item.maximum is None or value > item.maximum:
            item.maximum = value; item.maximum_at = now; item.maximum_basis = basis
        item.first_at = item.first_at or now
        item.last_at = now; item.last_quote_at = at; item.last_signature = signature
        item.save()
    return True


def history(start, end, page=1, size=30, metric='reference'):
    """Read saved daily aggregates; never fetch quotes or reconstruct missing days."""
    if metric not in ('reference', 'actual'):
        raise ValueError('Unknown daily metric')
    model = GoldActualCoefficientDay if metric == 'actual' else GoldReferenceDay
    days = model.objects.filter(day__range=(start, end), count__gt=0).order_by('-day')
    total = days.count()
    fields = ('day', 'count', 'source_counts', 'minimum', 'maximum', 'average', 'minimum_at', 'maximum_at',
              'minimum_basis', 'maximum_basis', 'first_at', 'last_at')
    rows = []
    for item in days.only(*fields)[(page - 1) * size:page * size]:
        def value(amount, at=None, basis=None):
            if amount is None:
                return None
            if metric == 'actual':
                coefficient = amount.quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
                if not coefficient:
                    coefficient = abs(coefficient)
                result = {'value': str(coefficient), 'percent': str((coefficient * 100).quantize(Decimal('.0001')))}
            else:
                result = {'thousand': W.round_luong(amount) // 1000}
            if at is not None:
                result['at'] = at.astimezone(VN).isoformat()
                result['usd'] = (basis or {}).get('ask')
                result['source'] = (basis or {}).get('source') or 'Swissquote'
                if metric == 'actual':
                    result['basis'] = basis or {}
            return result
        rows.append({
            'day': item.day.isoformat(), 'count': item.count,
            'source_counts': item.source_counts or {'Swissquote': item.count},
            'minimum': value(item.minimum, item.minimum_at, item.minimum_basis),
            'maximum': value(item.maximum, item.maximum_at, item.maximum_basis),
            'average': value(item.average),
            'first_at': item.first_at.astimezone(VN).isoformat() if item.first_at else None,
            'last_at': item.last_at.astimezone(VN).isoformat() if item.last_at else None,
        })
    return {'rows': rows, 'start': start.isoformat(), 'end': end.isoformat(), 'metric': metric,
            'page': page, 'pages': max(1, (total + size - 1) // size),
            'total_days': total, 'has_more': page * size < total,
            'unit': 'hệ số · %' if metric == 'actual' else '1.000đ/lượng', 'timezone': str(VN)}
