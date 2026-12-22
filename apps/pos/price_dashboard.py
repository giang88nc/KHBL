"""Thống kê và chuỗi giá niêm yết thực trên MySQL chính."""
import uuid
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, timedelta
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET
from . import prices, quyen as Q
from .models import PriceBatch
from .price_actual import measure as actual_market_coefficient


def local_iso(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return timezone.localtime(value).isoformat()


def local_dashboard(data=None):
    data = data or prices.page_data()
    series = {}
    for current in data['prices']:
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT id,buy,sell,effective_at,source FROM gold_prices WHERE gold_type=%s '
                'AND effective_at<=%s ORDER BY effective_at DESC,id DESC LIMIT 300',
                [current['gold_type'], timezone.localtime().replace(tzinfo=None)])
            historical = cursor.fetchall()
        batch_ids = []
        for _, _, _, _, source in historical:
            if (source or '').startswith('khbl:'):
                try:
                    batch_ids.append(uuid.UUID(source[5:]))
                except ValueError:
                    pass
        units = {p['id']: p.get('unit') for batch in PriceBatch.objects.filter(pk__in=batch_ids) for p in batch.payload}
        points = []
        for id_, buy, sell, date, source in reversed(historical):
            unit = units.get(id_, '' if current['gold_type'] in ('BK', 'VT') else 'chỉ')
            if id_ == current['id']:
                unit = current['unit']
            if unit != current['unit']:
                continue
            points.append({'id': id_, 'buy': int(buy), 'sell': int(sell), 'at': local_iso(date)})
        series[current['gold_type']] = {'name': current['gold_name'], 'unit': current['unit'], 'points': points,
                                      'buy': int(current['buy']), 'sell': int(current['sell']),
                                      'spread': int(current['sell'] - current['buy']), 'pinned': current['pinned'],
                                      'effective_at': local_iso(current['effective_at'])}
    focus = '9999' if '9999' in series else next(iter(series), '')
    return {'series': series, 'focus': focus, 'updated_at': local_iso(data['price_updated_at']) if data['price_updated_at'] else None,
            'count': len(series), 'pinned_count': sum(r['pinned'] for r in data['prices']),
            'checked_at': timezone.now().isoformat()}


@require_GET
def local_data(request):
    Q.chan(request, 'BANG_GIA')
    return JsonResponse(local_dashboard())


@require_GET
def market_data(request):
    Q.chan(request, 'BANG_GIA')
    from .price_market import market_snapshot
    return JsonResponse(market_snapshot())


@require_GET
def fx_data(request):
    Q.chan(request, 'BANG_GIA')
    from .price_fx import snapshot
    return JsonResponse(snapshot())


@require_GET
def world_data(request):
    Q.chan(request, 'BANG_GIA')
    from .price_world import snapshot, make_board, reference_coefficient, DEFAULT_COEFFICIENT
    try:
        coefficient=reference_coefficient(request.GET.get('coefficient',str(DEFAULT_COEFFICIENT)))
        mode=request.GET.get('mode','manual')
        if mode not in ('manual','auto'):
            raise ValueError('Chế độ hệ số không hợp lệ.')
    except ValueError as exc:
        return JsonResponse({'error':str(exc)},status=400)
    data=snapshot(refresh=False)
    if ('coefficient' in request.GET or 'mode' in request.GET) and not data.get('stale'):
        result=make_board(data['quote'],data['fx'],data.get('baseline'),coefficient,mode,data.get('points'))
        data={**data,**result,'stale':bool(data['stale'] or result['stale'])}
    from .price_fixing import public_state
    from .price_intraday import public_state as daily_state
    state=public_state();market=state.get('market')
    reference=next((r.get('sell') for r in data.get('rows',[]) if r.get('code')=='9999'),None)
    world=data.get('base_sell')
    def delta(left,right):
        if left is None or not right or data.get('stale'):
            return None
        amount=Decimal(str(left))-Decimal(str(right))
        return {'thousand':int((amount/1000).to_integral_value(rounding=ROUND_HALF_UP)),
                'percent':str((amount/Decimal(str(right))*100).quantize(Decimal('.0001')))}
    differences={'reference_world':delta(reference,world),
                 'local_reference':delta(market['sell_luong'] if market else None,reference)}
    from .price_hourly import public_state as hourly_state
    data={**data,'intraday':daily_state(),'hourly':hourly_state(),'differences':differences,
          'local_market':market,'actual_coefficient':actual_market_coefficient(data,market)}
    return JsonResponse(data)


@require_GET
def exim_fx_data(request):
    Q.chan(request, 'BANG_GIA')
    from .price_exim import snapshot
    return JsonResponse(snapshot())


@require_GET
def history_data(request):
    Q.chan(request, 'BANG_GIA')
    try:
        page=max(1,min(10000,int(request.GET.get('page','1'))))
    except ValueError:
        return JsonResponse({'error':'Trang không hợp lệ.'},status=400)
    size=30
    with connection.cursor() as cursor:
        cursor.execute('SELECT id,gold_type,gold_name,buy,sell,effective_at,source,is_current '
                       'FROM gold_prices ORDER BY is_current DESC,effective_at DESC,id DESC LIMIT %s OFFSET %s',
                       [size+1,(page-1)*size])
        records=cursor.fetchall()
    more=len(records)>size
    previous={}
    with connection.cursor() as cursor:
        for id_,code,name,buy,sell,at,source,current in records[:size]:
            if not current:continue
            cursor.execute('SELECT id,buy,sell,source FROM gold_prices WHERE gold_type=%s '
                           'AND (effective_at<%s OR (effective_at=%s AND id<%s)) '
                           'ORDER BY effective_at DESC,id DESC LIMIT 1',[code,at,at,id_])
            previous[id_]=cursor.fetchone()
    # Đơn vị thuộc bản ghi/batch cũ, không suy từ đơn vị hiện tại của BK/VT.
    ids=[]
    for *_,source,current in records[:size]:
        if (source or '').startswith('khbl:'):
            try:ids.append(uuid.UUID(source[5:]))
            except ValueError:pass
    for prior in previous.values():
        if prior and (prior[3] or '').startswith('khbl:'):
            try:ids.append(uuid.UUID(prior[3][5:]))
            except ValueError:pass
    units={str(p['id']):p.get('unit','') for batch in PriceBatch.objects.filter(pk__in=ids) for p in batch.payload}
    rows=[]
    for id_,code,name,buy,sell,at,source,current in records[:size]:
        unit=units.get(str(id_),'' if code in ('BK','VT') else 'chỉ')
        prior=previous.get(id_)
        prior_unit=units.get(str(prior[0]),'' if code in ('BK','VT') else 'chỉ') if prior else None
        comparable=bool(current and prior and unit and unit==prior_unit)
        rows.append({'buy_delta':int(buy)-int(prior[1]) if comparable else None,
                     'sell_delta':int(sell)-int(prior[2]) if comparable else None,'id':id_,'code':code,'name':name,'buy':int(buy),'sell':int(sell),
                     'unit':unit,'at':local_iso(at),'current':bool(current)})
    return JsonResponse({'rows':rows,'page':page,'has_more':more})


@require_GET
def intraday_history_data(request):
    Q.chan(request, 'BANG_GIA')
    from .price_intraday import VN, history
    try:
        today = timezone.now().astimezone(VN).date()
        end_text = request.GET.get('d2', today.isoformat())
        end = date.fromisoformat(end_text)
        start_text = request.GET['d1'] if 'd1' in request.GET else (end - timedelta(days=29)).isoformat()
        start = date.fromisoformat(start_text)
        if start.isoformat() != start_text or end.isoformat() != end_text:
            raise ValueError
    except (ValueError, OverflowError):
        return JsonResponse({'error': 'Ngày không hợp lệ. Vui lòng chọn đủ ngày bắt đầu và kết thúc.'}, status=400)
    if start > end:
        return JsonResponse({'error': 'Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.'}, status=400)
    try:
        page = int(request.GET.get('page', '1'))
        if not 1 <= page <= 10000:
            raise ValueError
    except ValueError:
        return JsonResponse({'error': 'Trang không hợp lệ.'}, status=400)
    metric = request.GET.get('metric', 'reference')
    if metric not in ('reference', 'actual'):
        return JsonResponse({'error': 'Chỉ tiêu lịch sử không hợp lệ.'}, status=400)
    return JsonResponse(history(start, end, page, metric=metric))
