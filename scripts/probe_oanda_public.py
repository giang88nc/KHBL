"""Read-only anonymous OANDA:XAUUSD quote probe through TradingView's website stream.
Not a supported TradingView data API. Does not read credentials, cookies, Django or databases.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import statistics
import time
import uuid
import websocket

URL = 'wss://data.tradingview.com/socket.io/websocket?from=symbols/OANDA-XAUUSD/'
FIELDS = ['bid', 'ask', 'lp', 'lp_time', 'prev_close_price', 'open_price', 'high_price',
          'low_price', 'ch', 'chp', 'current_session', 'update_mode', 'pricescale', 'currency_code']
REQUIRED = ['bid', 'ask', 'prev_close_price', 'open_price', 'high_price', 'low_price', 'ch', 'chp']


def send(socket, method, params):
    message = json.dumps({'m': method, 'p': params}, separators=(',', ':'))
    socket.send('~m~' + str(len(message)) + '~m~' + message)


def messages(raw):
    while raw.startswith('~m~'):
        split = raw.find('~m~', 3)
        length = int(raw[3:split])
        yield raw[split+3:split+3+length]
        raw = raw[split+3+length:]


def gaps(times):
    values = [b-a for a, b in zip(times, times[1:])]
    return {'count': len(times), 'median_gap_s': round(statistics.median(values), 3) if values else None,
            'max_gap_s': round(max(values), 3) if values else None}


def probe(seconds):
    start = time.monotonic()
    state, events, bid_times, lp_times = {}, [], [], []
    with closing(websocket.create_connection(URL, origin='https://www.tradingview.com', timeout=3)) as socket:
        socket.recv()  # Public connection hello; no authentication command is sent.
        session = 'qs_' + uuid.uuid4().hex[:12]
        send(socket, 'quote_create_session', [session])
        send(socket, 'quote_set_fields', [session, *FIELDS])
        send(socket, 'quote_add_symbols', [session, 'OANDA:XAUUSD'])
        while time.monotonic()-start < seconds:
            try:
                raw = socket.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not raw:
                raise ConnectionError('Public quote stream closed')
            for message in messages(raw):
                if message.startswith('~h~'):
                    socket.send('~m~'+str(len(message))+'~m~'+message)
                    continue
                data = json.loads(message)
                if data.get('m') in ('critical_error', 'protocol_error', 'error', 'quote_error'):
                    raise ValueError('Public quote stream returned ' + data['m'])
                if data.get('m') != 'qsd':
                    continue
                quote = data['p'][1]
                if quote.get('n') != 'OANDA:XAUUSD' or quote.get('s') != 'ok':
                    raise ValueError('Wrong symbol or quote unavailable')
                values = quote.get('v', {})
                state.update(values)
                elapsed = time.monotonic()-start
                events.append({'elapsed_s': round(elapsed, 3), 'received_at': datetime.now(timezone.utc).isoformat(), 'values': values})
                if 'bid' in values or 'ask' in values:
                    bid_times.append(elapsed)
                if 'lp' in values:
                    lp_times.append(elapsed)
    close_error = None
    if all(state.get(key) is not None for key in ['lp', 'ch', 'prev_close_price']):
        close_error = str(Decimal(str(state['lp']))-Decimal(str(state['ch']))-Decimal(str(state['prev_close_price'])))
    return {'captured_at': datetime.now(timezone.utc).isoformat(), 'elapsed_s': round(time.monotonic()-start, 3),
            'missing': [key for key in REQUIRED if state.get(key) is None], 'snapshot': state,
            'bid_ask_updates': gaps(bid_times), 'chart_updates': gaps(lp_times),
            'lp_minus_ch_minus_previous_close': close_error, 'events': events}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--connections', type=int, default=2)
    parser.add_argument('--output', default='runtime/oanda-public-verification.json')
    args = parser.parse_args()
    if not 5 <= args.seconds <= 120 or not 1 <= args.connections <= 3:
        parser.error('seconds must be 5..120; connections must be 1..3')
    result = {'source': 'TradingView anonymous website stream / OANDA:XAUUSD', 'url': URL,
              'account_used': False, 'token_used': False, 'cookies_used': False, 'runs': []}
    for _ in range(args.connections):
        run = probe(args.seconds)
        result['runs'].append(run)
        print(json.dumps({k: v for k, v in run.items() if k != 'events'}, ensure_ascii=False), flush=True)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if any(run['missing'] for run in result['runs']):
        raise SystemExit('Missing required data')
