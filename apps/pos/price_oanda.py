"""Anonymous TradingView OANDA:XAUUSD stream, merged deltas and separate quote clocks."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
import threading
import time
import uuid
import websocket
from django.utils import timezone

WS_URL = 'wss://data.tradingview.com/socket.io/websocket?from=symbols/OANDA-XAUUSD/'
SOURCE_URL = 'https://www.tradingview.com/symbols/XAUUSD/?exchange=OANDA'
SYMBOL = 'OANDA:XAUUSD'
FIELDS = ['bid', 'ask', 'lp', 'lp_time', 'prev_close_price', 'open_price', 'high_price',
          'low_price', 'ch', 'chp', 'current_session', 'update_mode', 'pricescale', 'currency_code']
REQUIRED = ['bid', 'ask', 'lp', 'lp_time', 'prev_close_price', 'open_price', 'high_price', 'low_price', 'ch', 'chp']
CLOSED = {'closed', 'out_of_session'}
_local = threading.local()


def close_transport():
    socket = getattr(_local, 'socket', None)
    _local.socket = None
    _local.values = {}
    _local.last_body = None
    _local.bid_ask_at = None
    _local.buffer = ''
    if socket is not None:
        try:
            socket.close()
        except (OSError, websocket.WebSocketException):
            pass


def send(socket, method, params):
    message = json.dumps({'m': method, 'p': params}, separators=(',', ':'))
    socket.send('~m~' + str(len(message)) + '~m~' + message)


def connect():
    close_transport()
    try:
        socket = websocket.create_connection(WS_URL, timeout=4, origin='https://www.tradingview.com')
        _local.socket = socket
        _local.session = 'qs_' + uuid.uuid4().hex[:12]
        _local.last_frame = _local.last_valid = time.monotonic()
        # The website's public quote session accepts these without an auth token or cookie.
        send(socket, 'quote_create_session', [_local.session])
        send(socket, 'quote_set_fields', [_local.session, *FIELDS])
        send(socket, 'quote_add_symbols', [_local.session, SYMBOL])
        socket.settimeout(.2)
        return socket
    except (OSError, websocket.WebSocketException):
        close_transport()
        raise ConnectionError('OANDA public stream connection unavailable') from None


def messages(frame):
    if isinstance(frame, bytes):
        frame = frame.decode('utf-8')
    if not isinstance(frame, str) or len(frame) > 128000:
        raise ValueError('Invalid OANDA frame')
    _local.buffer = getattr(_local, 'buffer', '') + frame
    if len(_local.buffer) > 128000:
        raise ValueError('OANDA frame exceeds limit')
    while _local.buffer:
        raw = _local.buffer
        if not raw.startswith('~m~'):
            raise ValueError('OANDA frame protocol changed')
        split = raw.find('~m~', 3)
        if split < 0:
            return
        try:
            size = int(raw[3:split])
        except ValueError:
            raise ValueError('Invalid OANDA frame length')
        if not 0 < size <= 128000:
            raise ValueError('Invalid OANDA frame length')
        end = split + 3 + size
        if len(raw) < end:
            return
        _local.buffer = raw[end:]
        yield raw[split+3:end]


def apply_message(socket, message):
    if message.startswith('~h~'):
        socket.send('~m~' + str(len(message)) + '~m~' + message)
        return False
    data = json.loads(message, parse_float=Decimal)
    if not isinstance(data, dict):
        raise ValueError('Invalid OANDA message')
    method = data.get('m')
    if method in ('critical_error', 'protocol_error', 'error', 'quote_error'):
        raise ValueError('OANDA quote subscription unavailable')
    if method != 'qsd':
        return False  # Connection hello, quote_completed and other protocol metadata.
    params = data.get('p')
    if not isinstance(params, list) or len(params) != 2:
        raise ValueError('OANDA quote schema changed')
    if params[0] != _local.session:
        return False
    quote = params[1]
    if not isinstance(quote, dict) or quote.get('n') != SYMBOL or quote.get('s') != 'ok':
        raise ValueError('OANDA symbol unavailable')
    values = quote.get('v')
    if not isinstance(values, dict):
        raise ValueError('Invalid OANDA quote values')
    if 'lp_time' in values and 'lp_time' in _local.values:
        try:
            if Decimal(str(values['lp_time'])) < Decimal(str(_local.values['lp_time'])):
                return False
        except InvalidOperation:
            raise ValueError('Invalid OANDA source time')
    _local.values.update({key: value for key, value in values.items() if key in FIELDS})
    # Bid/Ask deltas do not contain exchange timestamps. Preserve actual receipt time;
    # chart-only updates and heartbeat frames must never refresh the Bid/Ask clock.
    if 'bid' in values or 'ask' in values:
        _local.bid_ask_at = timezone.now().isoformat()
    return True


def body_from_state():
    if _local.bid_ask_at is None or any(_local.values.get(key) is None for key in REQUIRED):
        return None
    body = json.dumps({'values': _local.values, 'bid_ask_observed_at': _local.bid_ask_at}, default=str).encode()
    parse_quote(body.decode())
    return body


def read_quote_body():
    fresh = getattr(_local, 'socket', None) is None
    socket = connect() if fresh else _local.socket
    deadline = time.monotonic() + (4 if fresh else .8)
    try:
        while time.monotonic() < deadline:
            try:
                frame = socket.recv()
            except websocket.WebSocketTimeoutException:
                if _local.last_body is not None:
                    break
                continue
            if not frame:
                raise ConnectionError('OANDA stream closed')
            _local.last_frame = time.monotonic()
            changed = False
            for message in messages(frame):
                changed = apply_message(socket, message) or changed
            if changed:
                try:
                    body = body_from_state()
                except ValueError:
                    # Session fields can arrive in separate deltas at rollover. Retain
                    # the last coherent snapshot until a complete set agrees again.
                    body = None
                if body is not None:
                    _local.last_body = body
                    _local.last_valid = time.monotonic()
        now = time.monotonic()
        closed = _local.values.get('current_session') in CLOSED
        if (now-_local.last_frame > 45 or (not closed and now-_local.last_valid > 45)):
            raise ConnectionError('OANDA quote stream inactive')
        if _local.last_body is None:
            raise ConnectionError('OANDA full quote not received')
        return _local.last_body
    except Exception:
        close_transport()
        raise


def parse_quote(raw):
    data = json.loads(raw, parse_float=Decimal)
    if not isinstance(data, dict) or not isinstance(data.get('values'), dict):
        raise ValueError('Invalid OANDA snapshot')
    values = data['values']
    try:
        prices = {key: Decimal(str(values[key])) for key in REQUIRED if key != 'lp_time'}
        if not all(value.is_finite() for value in prices.values()):
            raise ValueError
        stamp = Decimal(str(values['lp_time']))
        if not stamp.is_finite() or stamp != int(stamp) or isinstance(values['lp_time'], bool):
            raise ValueError
        chart_at = datetime.fromtimestamp(int(stamp), tz=timezone.get_current_timezone())
        observed = datetime.fromisoformat(data['bid_ask_observed_at'])
        if observed.tzinfo is None:
            raise ValueError
    except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError):
        raise ValueError('OANDA snapshot missing valid prices or timestamps')
    for key in ('bid', 'ask', 'lp', 'prev_close_price', 'open_price', 'high_price', 'low_price'):
        if not 0 < prices[key] < 100000:
            raise ValueError('OANDA price outside limits')
    if not 0 <= prices['ask']-prices['bid'] <= 50 or prices['high_price'] < prices['low_price']:
        raise ValueError('OANDA spread or range invalid')
    if max(observed, chart_at) > timezone.now()+timedelta(seconds=30):
        raise ValueError('OANDA quote is in the future')
    # Keep source ch/chp untouched. TradingView defines these against lp, not Bid/Ask.
    if abs(prices['lp']-prices['prev_close_price']-prices['ch']) > Decimal('.005'):
        raise ValueError('OANDA daily change inconsistent')
    if abs(prices['ch']/prices['prev_close_price']*100-prices['chp']) > Decimal('.011'):
        raise ValueError('OANDA daily percent inconsistent')
    if values.get('update_mode') != 'streaming' or values.get('currency_code') != 'USD':
        raise ValueError('OANDA realtime feed unavailable')
    return {'price': str(prices['ask']), 'bid': str(prices['bid']), 'ask': str(prices['ask']),
            'spread': str(prices['ask']-prices['bid']), 'last': str(prices['lp']),
            'previous_close': str(prices['prev_close_price']), 'open': str(prices['open_price']),
            'high': str(prices['high_price']), 'low': str(prices['low_price']),
            'ch': str(prices['ch']), 'chp': str(prices['chp']), 'change_basis': 'last',
            'published_at': observed.isoformat(), 'bid_ask_observed_at': observed.isoformat(),
            'chart_at': chart_at.isoformat(), 'timestamp_basis': 'bid_ask_observed',
            'market_session': values.get('current_session'), 'market_closed': values.get('current_session') in CLOSED,
            'symbol': SYMBOL, 'unit': 'USD / troy oz', 'platform': 'OANDA', 'profile': 'spot',
            'source': 'OANDA', 'price_basis': 'OANDA:XAUUSD via TradingView; Bid/Ask; ch/chp theo giá chart',
            'update_mode': values.get('update_mode', 'streaming')}
