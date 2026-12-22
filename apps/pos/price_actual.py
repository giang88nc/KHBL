"""Read-only measured KH2/world premium shared by API and background recorder."""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.utils import timezone


def measure(board, market):
    """Measured KH2 9999 sell premium over raw Ask conversion, independent of trend k."""
    from . import price_world as W
    quote, fx = board.get('quote', {}), board.get('fx', {})
    result = {'value': None, 'percent': None, 'status': 'missing_local',
              'local_sell': None, 'world_sell': None,
              'local_sell_display': None, 'world_sell_display': None,
              'local_at': None, 'quote_at': quote.get('published_at'), 'fx_at': fx.get('published_at')}
    if not market:
        return result
    try:
        local = Decimal(str(market.get('sell_luong')))
        if not local.is_finite() or local <= 0:
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        return {**result, 'status': 'invalid_local'}
    result.update(local_sell=str(local), local_sell_display=W.round_luong(local) // 1000)
    if market.get('updated_at'):
        try:
            at = market['updated_at']
            if isinstance(at, str):
                at = datetime.fromisoformat(at)
            if timezone.is_naive(at):
                at = timezone.make_aware(at, timezone.get_current_timezone())
            result['local_at'] = timezone.localtime(at).isoformat()
        except (TypeError, ValueError):
            pass
    if board.get('stale') or W.quote_is_stale(quote) or not fx.get('usable', fx.get('ok') and not fx.get('stale', True)):
        return {**result, 'status': 'stale_world'}
    try:
        world = W.conversion(quote['ask'], fx['rate'], Decimal('1')) * 10
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return {**result, 'status': 'stale_world'}
    # Compare unrounded VND/luong. Never divide by the trend-adjusted reference price.
    value = (local / world - 1).quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
    if not value:
        value = abs(value)  # Avoid a negative zero when the measured spread rounds to zero.
    result.update(value=str(value), percent=str((value * 100).quantize(Decimal('.0001'))),
                  world_sell=str(world), world_sell_display=W.round_luong(world) // 1000, status='ready')
    return result

