"""Three immutable reference fixes/day, collected by the KHBL scheduler."""
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from statistics import median
from zoneinfo import ZoneInfo
from django.core.cache import cache
from django.db import connection, DatabaseError
from django.utils import timezone
from .models import GoldReferenceSample, GoldReferenceFixing
from . import price_world as W

VN=ZoneInfo('Asia/Ho_Chi_Minh')
SLOTS=(8,13,18)
STATE_KEY='gold-reference:fixing-state:v1'
logger=logging.getLogger(__name__)


def local_now(now=None):
    return (now or timezone.now()).astimezone(VN)


def window(now):
    now=local_now(now)
    if now.hour not in SLOTS:
        return None
    start=datetime.combine(now.date(),time(now.hour),VN)
    return now.strftime('%H'),start,start+timedelta(hours=1)


def mix_candidate(samples,now,start,end):
    """Choose an actual coherent quote nearest a robust MIX, without future data."""
    samples=[s for s in samples if start<=s.quote_at.astimezone(VN)<=now and s.quote_at.astimezone(VN)<end]
    if not samples or now-samples[-1].quote_at.astimezone(VN)>timedelta(seconds=30):
        return None
    by_minute={}
    for s in samples:
        by_minute.setdefault(s.quote_at.replace(second=0,microsecond=0),[]).append(s.sell)
    minutes=[Decimal(median(values)) for values in by_minute.values()]
    late=now>=end-timedelta(minutes=1)
    if len(samples)<(10 if late else 45) or len(minutes)<(3 if late else 15):
        return None
    if not late and now-start<timedelta(minutes=20):
        return None
    center=Decimal(median(minutes))
    mad=Decimal(median([abs(v-center) for v in minutes]))
    tolerance=max(center*Decimal('.001'),mad*6)
    clean=[s for s in samples if abs(s.sell-center)<=tolerance]
    if len(clean)<10:
        return None
    latest=[s for s in clean if now-s.quote_at.astimezone(VN)<=timedelta(minutes=5)]
    if not latest:
        return None
    recent_minutes={s.quote_at.replace(second=0,microsecond=0) for s in latest}
    stable=(len(recent_minutes)>=3 and
            (max(s.sell for s in latest)-min(s.sell for s in latest))/Decimal(median([s.sell for s in latest]))<=Decimal('.0015') and
            max((s.ask-s.bid)/s.ask for s in latest)<=Decimal('.0005'))
    if not late and (not stable or samples[-1] not in clean):
        return None
    values=sorted(v for v in minutes if abs(v-center)<=tolerance)
    trim=len(values)//10
    trimmed=values[trim:len(values)-trim] if trim else values
    near=[s.sell for s in clean if now-s.quote_at.astimezone(VN)<=timedelta(minutes=10)]
    target=center*Decimal('.5')+(sum(trimmed)/len(trimmed))*Decimal('.3')+Decimal(median(near))*Decimal('.2')
    selected=min(clean,key=lambda s:(abs(s.sell-target),s.ask-s.bid,-s.quote_at.timestamp()))
    return selected,target,'stable_mix' if stable and not late else 'window_end',len(clean)


def collect_and_fix(now=None,board=None):
    supplied_clock=now is not None
    now=local_now(now);active=window(now)
    if not active:
        return None
    slot,start,end=active
    existing=GoldReferenceFixing.objects.filter(day=now.date(),slot=slot).first()
    if existing:
        return existing
    data=board if board is not None else W.snapshot()
    if not supplied_clock:
        now=local_now()
        if window(now)!=active:
            return None
    q=data.get('quote',{});fx=data.get('fx',{})
    if data.get('stale') or W.quote_is_stale(q) or not fx.get('ok') or fx.get('stale',True):
        return None
    stamp=datetime.fromisoformat(q['published_at']).astimezone(VN)
    if not start<=stamp<=now or stamp>=end or now-stamp>timedelta(seconds=30):
        return None
    # A fixed server policy; browser controls never change saved fixes.
    ref=W.make_board(q,fx,coefficient=W.DEFAULT_COEFFICIENT,mode='auto',points=data.get('points'))
    if ref['stale']:
        return None
    k=Decimal(ref['coefficient'])
    amount=W.conversion(q['ask'],fx['rate'],Decimal('1'))*10*(1+k)
    bucket=now.replace(second=(now.second//15)*15,microsecond=0)
    GoldReferenceSample.objects.get_or_create(day=now.date(),slot=slot,bucket=bucket,defaults={
        'quote_at':stamp,'bid':q['bid'],'ask':q['ask'],'fx':fx['rate'],'coefficient':k,'sell':amount})
    samples=list(GoldReferenceSample.objects.filter(day=now.date(),slot=slot).order_by('quote_at','id'))
    candidate=mix_candidate(samples,now,start,end)
    if not candidate:
        return None
    chosen,target,reason,count=candidate
    fixing,_=GoldReferenceFixing.objects.get_or_create(day=now.date(),slot=slot,defaults={
        'closed_at':now,'quote_at':chosen.quote_at,
        'usd':int(chosen.ask.to_integral_value(rounding=ROUND_CEILING)),
        'vnd_thousand':int((chosen.sell/1000).to_integral_value(rounding=ROUND_HALF_UP)),
        'reason':reason,'sample_count':count,'basis':{
            'algorithm':'mix-v1:median50-trimmedmean30-recentmedian20',
            'target_vnd':str(target),'ask':str(chosen.ask),'bid':str(chosen.bid),
            'fx':str(chosen.fx),'coefficient':str(chosen.coefficient),'sell_vnd':str(chosen.sell),
            'window_start':start.isoformat(),'window_end':end.isoformat(),
            'observed_count':len(samples),'accepted_count':count}})
    cache.delete(STATE_KEY)
    return fixing


def public_state(now=None):
    now=local_now(now)
    cached=cache.get(STATE_KEY)
    if cached and cached.get('day')==now.date().isoformat():
        return cached
    try:
        latest=GoldReferenceFixing.objects.order_by('-closed_at').first()
        today={f.slot:f for f in GoldReferenceFixing.objects.filter(day=now.date())}
        saved=None if latest is None else {'usd':latest.usd,'vnd_thousand':latest.vnd_thousand,
            'closed_at':latest.closed_at.isoformat(),'quote_at':latest.quote_at.isoformat(),
            'slot':latest.slot,'day':latest.day.isoformat(),'reason':latest.reason,'sample_count':latest.sample_count}
        # gold_type 9999 has the established chỉ unit; KH2 sell is read-only here.
        with connection.cursor() as cursor:
            cursor.execute("SELECT sell,effective_at FROM gold_prices WHERE gold_type=%s AND is_current=1 ORDER BY effective_at DESC,id DESC LIMIT 1",['9999'])
            row=cursor.fetchone()
        market=None if not row else {'sell_luong':str(Decimal(str(row[0]))*10),
            'updated_at':str(row[1]),'source':'Kim Hạnh 2 · 9999'}
        slots=[{'slot':f'{hour:02d}','label':f'{hour:02d}–{hour+1:02d}h',
                'status':'closed' if f'{hour:02d}' in today else 'collecting' if now.hour==hour else 'missing' if now.hour>hour else 'pending'} for hour in SLOTS]
        result={'day':now.date().isoformat(),'latest':saved,'slots':slots,'market':market}
        cache.set(STATE_KEY,result,5)
        return result
    except DatabaseError:
        logger.exception('Không đọc được giá chốt tham khảo')
        return {'day':now.date().isoformat(),'latest':None,'slots':[],'market':None,'error':'Chưa đọc được dữ liệu chốt'}
