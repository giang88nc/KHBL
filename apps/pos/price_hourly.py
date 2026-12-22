"""Hourly OANDA Ask -> domestic reference VND/luong; immutable, collected without browser clients."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.utils import timezone

from .models import GoldReferenceHourlyFixing
from . import price_world as W

VN = ZoneInfo('Asia/Ho_Chi_Minh')
WINDOW_SECONDS = 60
POLICY = 'domestic-9999-chp:v2'
STATE_KEY = 'gold-reference:hourly:v2-domestic'


def hour_slot(now):
    return now.astimezone(VN).replace(minute=0, second=0, microsecond=0)


def record(board, now=None):
    now = (now or timezone.now()).astimezone(VN)
    slot = hour_slot(now)
    # Never label a late quote as the price at an earlier hour.
    if not 0 <= (now-slot).total_seconds() < WINDOW_SECONDS:
        return False
    seen_key = STATE_KEY + ':saved:' + slot.isoformat()
    if cache.get(seen_key):
        return False
    quote, fx = board.get('quote', {}), board.get('fx', {})
    if (board.get('stale') or not quote.get('ok') or W.quote_is_stale(quote)
            or not fx.get('usable', fx.get('ok', False) and not fx.get('stale', True))):
        return False
    try:
        at = datetime.fromisoformat(quote['published_at'])
        if at.tzinfo is None or not slot <= at <= now or now-at > timedelta(seconds=30):
            return False
        ask = W.positive(quote['ask'], Decimal('100000'))
        rate = W.positive(fx.get('rate'), Decimal('1000000'))
        coefficient, status = W.adaptive_coefficient(quote)
        if status != 'ready':
            return False
        pure_amount = W.conversion(ask, rate, Decimal('1'))*10
        amount = (pure_amount*(1+coefficient)).quantize(Decimal('.000001'))
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return False
    _, created = GoldReferenceHourlyFixing.objects.get_or_create(slot_at=slot, defaults={
        'quote_at': at, 'recorded_at': now, 'usd': ask, 'fx': rate, 'vnd_luong': amount,
        'basis': {'source': quote.get('source') or 'OANDA', 'side': 'ask',
                  'bid': quote.get('bid'), 'ask': str(ask), 'chart_at': quote.get('chart_at'),
                  'timestamp_basis': quote.get('timestamp_basis', 'bid_ask_observed'),
                  'fx_at': fx.get('published_at'), 'fx_basis': fx.get('basis'),
                  'fx_field': fx.get('rate_field'), 'conversion_policy': POLICY,
                  'base_vnd_luong': str(pure_amount), 'chp': quote.get('chp'),
                  'coefficient': str(coefficient), 'base_coefficient': str(W.DEFAULT_COEFFICIENT),
                  'coefficient_policy': W.COEFFICIENT_POLICY,
                  'last': quote.get('last'), 'previous_close': quote.get('previous_close'),
                  'ch': quote.get('ch'), 'window_seconds': WINDOW_SECONDS}})
    cache.set(seen_key, True, WINDOW_SECONDS*2)
    if created:
        cache.delete(STATE_KEY)
    return created


def serialize(item):
    adjusted = item.basis.get('conversion_policy') == POLICY and item.basis.get('coefficient') is not None
    return {'slot_at': item.slot_at.isoformat(), 'quote_at': item.quote_at.isoformat(),
            'recorded_at': item.recorded_at.isoformat(), 'usd': str(item.usd),
            'fx': str(item.fx), 'vnd_luong': str(item.vnd_luong),
            'vnd_display': W.round_luong(item.vnd_luong), 'basis': item.basis,
            'price_kind': 'domestic' if adjusted else 'pure',
            'coefficient': item.basis.get('coefficient') if adjusted else None,
            'chp': item.basis.get('chp') if adjusted else None}


def public_state(now=None):
    now = (now or timezone.now()).astimezone(VN)
    slot = hour_slot(now)
    recent = cache.get(STATE_KEY)
    if recent is None:
        recent = [serialize(item) for item in GoldReferenceHourlyFixing.objects.filter(
            slot_at__lte=slot).order_by('-slot_at')[:2]]
        cache.set(STATE_KEY, recent, 5)
    # Cached records are immutable; never expose a future slot for this request.
    recent = [item for item in recent if datetime.fromisoformat(item['slot_at']) <= slot]
    latest = recent[0] if recent else None
    previous = recent[1] if len(recent)>1 else None
    deltas = None
    if latest and previous:
        deltas = {}
        for field in ('usd', 'vnd_luong'):
            if field == 'vnd_luong' and (latest['price_kind'] != previous['price_kind'] or
                    latest['basis'].get('coefficient_policy') != previous['basis'].get('coefficient_policy')):
                deltas[field] = None
                continue
            difference = Decimal(latest[field])-Decimal(previous[field])
            deltas[field] = {'value': str(difference),
                             'direction': 'up' if difference>0 else 'down' if difference<0 else 'flat'}
    waiting = (now-slot).total_seconds() < WINDOW_SECONDS
    status = ('recorded' if latest and datetime.fromisoformat(latest['slot_at'])==slot
              else 'waiting' if waiting else 'missing' if latest else 'scheduled')
    return {'latest': latest, 'previous': previous, 'deltas': deltas, 'status': status,
            'slot_at': slot.isoformat(), 'next_slot_at': (slot+timedelta(hours=1)).isoformat(),
            'window_seconds': WINDOW_SECONDS}
