"""One source collector in scheduler, fast shared snapshots for all web clients."""
import logging
import threading
import time
from django.db import close_old_connections
from . import price_world as W,price_exim as E,price_intraday as DAY,price_hourly as HOUR

logger=logging.getLogger(__name__)
_started=False


def quote_loop(stop):
    failures=0
    try:
        while not stop.is_set():
            started=time.monotonic()
            try:
                data=W.snapshot(force=True)
                failures=0 if data.get('quote',{}).get('ok') else failures+1
            except Exception:
                failures+=1
                if failures==1:logger.exception('Bộ thu XAU đang tự khôi phục')
            wait=min(15,2**min(failures,4)) if failures else 1
            stop.wait(max(.05,wait-(time.monotonic()-started)))
    finally:
        W.close_transport()


def fx_loop(stop):
    while not stop.is_set():
        try:E.snapshot()
        except Exception:logger.exception('Bộ thu Eximbank đang tự khôi phục')
        stop.wait(30)


def day_loop(stop):
    failures=0
    while not stop.is_set():
        started=time.monotonic()
        try:
            close_old_connections()
            board=W.snapshot(refresh=False)
            HOUR.record(board)
            DAY.record(board)
            DAY.record_actual(board)
            failures=0
        except Exception:
            failures+=1;close_old_connections()
            if failures==1:logger.exception('Thống kê giá trong ngày đang tự khôi phục')
        stop.wait(max(.05,1-(time.monotonic()-started)))


def start():
    global _started
    if _started:return
    _started=True
    stop=threading.Event()
    for name,target in [('gold-xau',quote_loop),('gold-fx',fx_loop),('gold-intraday',day_loop)]:
        threading.Thread(target=target,args=(stop,),name=name,daemon=True).start()
