"""Snapshot sold lines for classified retail orders; reporting reads MySQL only."""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Sum

from apps.pmv import gateway
from .models import MobileOrderItem, MobileOrderMetadata


SOURCE_SQL = (
    'SELECT s.TrnID,s.ProductID,s.ProductCode,s.ProductDesc,s.GoldCode,'
    "s.SectionID,ISNULL(t.SectionName,'') AS SectionName,"
    "s.GroupID,ISNULL(pg.GroupName,'') AS GroupName,s.PriceUnit,s.SL,s.TotalWeight,s.GoldReal,"
    's.DiamondWeight,s.SellAmount '
    'FROM TRN_RT_BUYSELL_SELL s '
    'LEFT JOIN T_SECTION t ON t.SectionID=s.SectionID '
    'LEFT JOIN I_PRODUCT_GROUP pg ON pg.GroupID=s.GroupID '
    'WHERE s.TrnID IN ({ids}) '
    'ORDER BY s.TrnID,s.ProductID,s.ProductCode'
)

GOLD_NAMES={'18K':'610','D18K':'610','610':'610',
            '24K':'980','D24K':'980','980':'980',
            'N9999':'9999','D9999':'9999','9999':'9999'}


def gold_name(code):
    key=str(code or '').strip().upper()
    return GOLD_NAMES.get(key,key)


def _dec(value):
    return Decimal(str(value or 0))


def sync_items(trn_ids, *, target='kk'):
    """Replace source line snapshots by TrnID. Never called while rendering the order page."""
    ids=list(dict.fromkeys(str(x) for x in trn_ids if x))
    total=0
    for offset in range(0,len(ids),200):
        batch=ids[offset:offset+200]
        orders={o.trn_id:o for o in MobileOrderMetadata.objects.filter(trn_id__in=batch)}
        if not orders:continue
        keys=list(orders)
        sql=SOURCE_SQL.format(ids=','.join('?' for _ in keys))
        found=gateway.pmv_read(sql,tuple(keys),target=target,tag='mobile-order-items',audit=False,query_timeout=10)
        lines=defaultdict(list)
        for raw in found:
            tid=str(raw['TrnID'])
            if tid not in orders:continue
            lines[tid].append(raw)
        # A bill no longer present on live KK may already have moved to HIST.
        # Preserve its last MySQL snapshot instead of silently erasing it.
        active_keys=[tid for tid in orders if lines[tid]]
        objects=[]
        for tid in active_keys:
            order=orders[tid]
            for line_no,raw in enumerate(lines[tid],1):
                objects.append(MobileOrderItem(
                    order=order,line_no=line_no,bill_code=order.bill_code,
                    product_id=str(raw.get('ProductID') or '').strip(),
                    product_code=str(raw.get('ProductCode') or '').strip(),
                    product_name=str(raw.get('ProductDesc') or '').strip()[:500],
                    gold_code=str(raw.get('GoldCode') or '').strip(),
                    gold_name=gold_name(raw.get('GoldCode')),
                    section_id=str(raw.get('SectionID') or '').strip(),
                    section_name=str(raw.get('SectionName') or '').strip()[:500],
                    group_id=str(raw.get('GroupID') or '').strip(),
                    group_name=str(raw.get('GroupName') or '').strip()[:300],
                    price_unit=str(raw.get('PriceUnit') or 'L').strip().upper()[:3],
                    quantity=_dec(raw.get('SL')),
                    total_weight_ly=_dec(raw.get('TotalWeight')),
                    gold_real_ly=_dec(raw.get('GoldReal')) if raw.get('GoldReal') is not None
                                 else _dec(raw.get('TotalWeight'))-_dec(raw.get('DiamondWeight')),
                    diamond_weight_ly=_dec(raw.get('DiamondWeight')),
                    sell_amount=_dec(raw.get('SellAmount')),
                ))
        with transaction.atomic():
            MobileOrderItem.objects.filter(order_id__in=active_keys).delete()
            if objects:MobileOrderItem.objects.bulk_create(objects,batch_size=500)
            MobileOrderMetadata.objects.filter(pk__in=active_keys).update(items_sync_pending=False)
        total+=len(objects)
    return total


def sync_pending_items():
    """Durable MySQL flag for new bills; never delay the HTTP save."""
    ids=list(MobileOrderMetadata.objects.filter(items_sync_pending=True).order_by('updated_at').values_list('trn_id',flat=True)[:50])
    if ids:
        sync_items(ids)


def bill_summary(order):
    """Gold and section totals on one bill, without querying KK or HIST."""
    rows=order.items.all()
    sums={'quantity':Sum('quantity'),'weight':Sum('total_weight_ly'),
          'gold_real':Sum('gold_real_ly'),'amount':Sum('sell_amount')}
    gold=list(rows.values('gold_code','gold_name','price_unit').annotate(**sums).order_by('gold_code','price_unit'))
    sections=list(rows.values('gold_name','section_name','price_unit')
                  .annotate(**sums).order_by('gold_name','section_name'))
    totals=rows.aggregate(lines=Count('id'),**sums)
    return {'gold':gold,'sections':sections,'totals':totals}


def area_summary(orders=None):
    """One bill contributes once to its saved region and two-level address."""
    orders=orders if orders is not None else MobileOrderMetadata.objects.all()
    return list(orders.values('region_name','address2','address')
                .annotate(bills=Count('trn_id'),amount=Sum('total'))
                .order_by('-bills','region_name','address2','address'))


def tab_matrices(orders):
    """Four matrices from the same filtered order set; bill totals are counted once."""
    items=MobileOrderItem.objects.filter(order__in=orders)
    measures={'quantity':Sum('quantity'),'weight':Sum('total_weight_ly'),'amount':Sum('sell_amount')}
    gold={name:{'name':name,'quantity':Decimal(0),'weight_chi':Decimal(0),
                'weight_g':Decimal(0),'amount':Decimal(0)} for name in ('610','980','9999')}
    sections={}

    def add(target, source):
        target['quantity']+=_dec(source['quantity'])
        target['amount']+=_dec(source['amount'])
        if source['price_unit'] in ('G','K'):
            target['weight_g']+=_dec(source['weight'])
        else:
            target['weight_chi']+=_dec(source['weight'])/100

    for row in items.values('gold_name','price_unit').annotate(**measures):
        name=row['gold_name'] or 'Khác'
        target=gold.setdefault(name,{'name':name,'quantity':Decimal(0),'weight_chi':Decimal(0),
                                     'weight_g':Decimal(0),'amount':Decimal(0)})
        add(target,row)
    for row in items.values('gold_name','section_name','price_unit').annotate(**measures):
        gold_name=row['gold_name'] or 'Khác'
        section_name=row['section_name'] or 'Chưa rõ nhóm'
        target=sections.setdefault((gold_name,section_name),
                                   {'gold_name':gold_name,'name':section_name,'quantity':Decimal(0),
                                         'weight_chi':Decimal(0),'weight_g':Decimal(0),'amount':Decimal(0)})
        add(target,row)

    product_qty={str(r['order_id']):_dec(r['quantity']) for r in
                 items.values('order_id').annotate(quantity=Sum('quantity'))}
    areas={};socials={};bill_count=0;quantity=Decimal(0);total=Decimal(0)
    for order in orders.values('trn_id','total','channel','social','address2','region_name'):
        bill_count+=1
        qty=product_qty.get(str(order['trn_id']),Decimal(0));money=_dec(order['total'])
        quantity+=qty;total+=money
        region=(order['region_name'] or '').strip() or '-'
        address2=(order['address2'] or '').strip() or '-'
        area=areas.setdefault((region,address2),{'region':region,'address2':address2,
                                                 'bills':0,'quantity':Decimal(0),'amount':Decimal(0)})
        area['bills']+=1;area['quantity']+=qty;area['amount']+=money
        social=(order['social'] or 'Online khác') if order['channel']=='online' else 'Tại tiệm'
        group=socials.setdefault(social,{'name':social,'bills':0,'quantity':Decimal(0),'amount':Decimal(0)})
        group['bills']+=1;group['quantity']+=qty;group['amount']+=money
    return {'bill_count':bill_count,'product_count':quantity,'bill_total':total,
            'by_gold':list(gold.values()),
            'by_section':sorted(sections.values(),key=lambda x:({'610':0,'980':1,'9999':2}.get(x['gold_name'],3),x['gold_name'],x['name'].casefold())),
            'by_area':sorted(areas.values(),key=lambda x:(x['region'],x['address2'])),
            'by_social':sorted(socials.values(),key=lambda x:(-x['bills'],x['name']))}
