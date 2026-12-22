"""OANDA public stream: source fields, partial deltas, separate clocks and recovery."""
from datetime import timedelta
from decimal import Decimal
import json
from unittest.mock import MagicMock, patch
import websocket
from django.test import SimpleTestCase
from django.utils import timezone
from apps.pos import price_oanda as O, price_world as W


def values(last='4154.225', previous='4170.695'):
    ch=Decimal(last)-Decimal(previous)
    return {'bid':'4154.010','ask':'4154.360','lp':last,'lp_time':int(timezone.now().timestamp()),
            'prev_close_price':previous,'open_price':'4170.220','high_price':'4172.600','low_price':'4151.785',
            'ch':str(ch),'chp':str((ch/Decimal(previous)*100).quantize(Decimal('.01'))),
            'update_mode':'streaming','currency_code':'USD','current_session':'market'}


def snapshot(changes=None, observed=None):
    return json.dumps({'values':{**values(),**(changes or {})},'bid_ask_observed_at':observed or timezone.now().isoformat()})


def qsd(values, session='qs_test', symbol='OANDA:XAUUSD', status='ok'):
    return json.dumps({'m':'qsd','p':[session,{'n':symbol,'s':status,'v':values}]})


def frame(message):
    return '~m~'+str(len(message))+'~m~'+message


class OandaTests(SimpleTestCase):
    def setUp(self):
        O.close_transport();self.addCleanup(O.close_transport)
        O._local.session='qs_test'
        O._local.last_frame=O._local.last_valid=100

    def test_preserves_all_source_fields_and_last_price_change_basis(self):
        q=O.parse_quote(snapshot())
        self.assertEqual(q['source'],'OANDA');self.assertEqual(q['symbol'],'OANDA:XAUUSD')
        self.assertEqual([q[k] for k in ['bid','ask','previous_close','open','high','low']],
            ['4154.010','4154.360','4170.695','4170.220','4172.600','4151.785'])
        self.assertEqual(q['change_basis'],'last');self.assertEqual(q['chp'],'-0.39')
        self.assertEqual(Decimal(q['last'])-Decimal(q['ch']),Decimal(q['previous_close']))
        self.assertNotEqual(Decimal(q['bid'])-Decimal(q['ch']),Decimal(q['previous_close']))
        self.assertNotEqual(Decimal(q['ask'])-Decimal(q['ch']),Decimal(q['previous_close']))

    def test_zero_and_positive_changes_are_not_replaced_or_normalized(self):
        for last in ('4170.695','4180.123'):
            v=values(last)
            q=O.parse_quote(snapshot(v))
            self.assertEqual(q['ch'],v['ch']);self.assertEqual(q['chp'],v['chp'])

    def test_invalid_or_missing_fields_are_rejected(self):
        cases=[{'ask':'NaN'},{'bid':'Infinity'},{'ch':None},{'prev_close_price':'0'},
               {'bid':'4200'},{'high_price':'4100'},{'ch':'100'},{'chp':'5'},
               {'lp_time':True},{'lp_time':int(timezone.now().timestamp())+100},
               {'lp_time':'1.5'},{'update_mode':'delayed_streaming_900'},{'currency_code':'EUR'}]
        for changed in cases:
            with self.subTest(changed=changed),self.assertRaises(ValueError):O.parse_quote(snapshot(changed))
        for body in ('[]','{}',snapshot(observed='2026-10-16T10:00:00'),snapshot(observed=(timezone.now()+timedelta(seconds=100)).isoformat())):
            with self.subTest(body=body),self.assertRaises(ValueError):O.parse_quote(body)

    def test_partial_deltas_preserve_session_fields_and_independent_quote_clocks(self):
        socket=MagicMock();now=timezone.now()
        with patch.object(O.timezone,'now',return_value=now):
            O.apply_message(socket,qsd(values()))
        first=O.parse_quote(O.body_from_state().decode())
        later=values('4154.325');lp={key:later[key] for key in ['lp','lp_time','ch','chp']}
        lp['lp_time']+=1
        with patch.object(O.timezone,'now',return_value=now+timedelta(seconds=2)):
            O.apply_message(socket,qsd(lp))
            O.apply_message(socket,'~h~123')
        second=O.parse_quote(O.body_from_state().decode())
        self.assertEqual(second['published_at'],first['published_at'])
        self.assertEqual(second['previous_close'],first['previous_close'])
        self.assertNotEqual(second['chart_at'],first['chart_at'])
        with patch.object(O.timezone,'now',return_value=now+timedelta(seconds=3)):
            O.apply_message(socket,qsd({'ask':'4154.460'}))
        third=O.parse_quote(O.body_from_state().decode())
        self.assertEqual(third['bid'],first['bid']);self.assertEqual(third['ask'],'4154.460')
        self.assertNotEqual(third['published_at'],second['published_at'])
        socket.send.assert_called_with(frame('~h~123'))

    def test_late_source_delta_does_not_rewind_chart_or_other_fields(self):
        socket=MagicMock();O.apply_message(socket,qsd(values()))
        before=O.body_from_state()
        O.apply_message(socket,qsd({'lp_time':values()['lp_time']-10,'bid':'4100'}))
        self.assertEqual(O.body_from_state(),before)

    def test_framing_handles_fragmented_and_batched_messages(self):
        a=qsd(values());b='~h~123';encoded=frame(a)+frame(b)
        self.assertEqual(list(O.messages(encoded[:10])),[])
        self.assertEqual(list(O.messages(encoded[10:])),[a,b])
        for raw in ('plain','~m~bad~m~x','~m~-1~m~x','~m~128001~m~x'):
            O._local.buffer=''
            with self.subTest(raw=raw),self.assertRaises(ValueError):list(O.messages(raw))

    def test_connect_uses_no_token_cookie_or_account(self):
        socket=MagicMock()
        with patch.object(O.websocket,'create_connection',return_value=socket) as factory:
            O.connect()
        methods=[json.loads(list(O.messages(call.args[0]))[0]) for call in socket.send.call_args_list]
        self.assertEqual([m['m'] for m in methods],['quote_create_session','quote_set_fields','quote_add_symbols'])
        self.assertEqual(methods[-1]['p'],[O._local.session,'OANDA:XAUUSD'])
        self.assertNotIn('cookie',factory.call_args.kwargs)
        self.assertNotIn('header',factory.call_args.kwargs)

    def test_read_merges_initial_split_snapshot_and_keeps_socket(self):
        socket=MagicMock();O._local.socket=socket
        v=values();quotes={k:v.pop(k) for k in ['bid','ask']}
        socket.recv.side_effect=[frame(qsd(v)),frame(qsd(quotes)),websocket.WebSocketTimeoutException(),websocket.WebSocketTimeoutException()]
        first=O.read_quote_body();second=O.read_quote_body()
        self.assertEqual(first,second)
        self.assertEqual(O.parse_quote(first.decode())['ask'],'4154.360')
        socket.close.assert_not_called()

    def test_partial_rollover_waits_for_consistent_change_without_losing_prior_close(self):
        socket=MagicMock();O._local.socket=socket
        socket.recv.side_effect=[frame(qsd(values())),websocket.WebSocketTimeoutException()]
        prior=O.read_quote_body()
        socket.recv.side_effect=[frame(qsd({'prev_close_price':'4160'})),websocket.WebSocketTimeoutException()]
        self.assertEqual(O.read_quote_body(),prior)
        changed=values(previous='4160')
        socket.recv.side_effect=[frame(qsd({'ch':changed['ch'],'chp':changed['chp']})),websocket.WebSocketTimeoutException()]
        self.assertEqual(O.parse_quote(O.read_quote_body().decode())['previous_close'],'4160')

    def test_heartbeat_does_not_keep_stale_bid_ask_prices_fresh(self):
        socket=MagicMock();O._local.socket=socket
        socket.recv.side_effect=[frame(qsd(values())),websocket.WebSocketTimeoutException()]
        prior=O.read_quote_body()
        old=(timezone.now()-timedelta(seconds=31)).isoformat()
        data=json.loads(prior);data['bid_ask_observed_at']=old
        O._local.last_body=json.dumps(data).encode()
        socket.recv.side_effect=[frame('~h~123'),websocket.WebSocketTimeoutException()]
        kept=O.parse_quote(O.read_quote_body().decode())
        self.assertTrue(W.quote_is_stale(kept));self.assertEqual(kept['published_at'],old)

    def test_dead_or_rejected_socket_is_closed_so_next_read_reconnects(self):
        for response in ('',frame(json.dumps({'m':'critical_error','p':['private message']})),frame(qsd(values(),status='error')),frame(qsd(values(),symbol='OTHER:XAUUSD'))):
            socket=MagicMock();O._local.socket=socket;socket.recv.return_value=response
            with self.subTest(response=response),self.assertRaises((ConnectionError,ValueError)):O.read_quote_body()
            self.assertIsNone(O._local.socket);socket.close.assert_called_once()

    def test_closed_session_is_explicitly_stale_and_not_recorded_as_live(self):
        q=O.parse_quote(snapshot({'current_session':'out_of_session'}))
        self.assertTrue(q['market_closed']);self.assertTrue(W.quote_is_stale(q))

    def test_connection_failure_is_sanitized_and_discards_socket(self):
        with patch.object(O.websocket,'create_connection',side_effect=websocket.WebSocketException('private response')):
            with self.assertRaisesRegex(ConnectionError,'^OANDA public stream connection unavailable$'):O.connect()
        self.assertIsNone(O._local.socket)

    def test_inactive_open_stream_reconnects_but_closed_market_keeps_healthy_socket(self):
        for closed in (False,True):
            socket=MagicMock();O._local.socket=socket
            O._local.values={**values(),'current_session':'out_of_session' if closed else 'market'}
            O._local.last_body=snapshot(O._local.values).encode()
            O._local.last_frame=145 if closed else 100;O._local.last_valid=100
            socket.recv.side_effect=websocket.WebSocketTimeoutException()
            with patch.object(O.time,'monotonic',return_value=146):
                if closed:
                    self.assertEqual(O.read_quote_body(),O._local.last_body)
                    socket.close.assert_not_called()
                else:
                    with self.assertRaises(ConnectionError):O.read_quote_body()
                    socket.close.assert_called_once()
            O.close_transport()
