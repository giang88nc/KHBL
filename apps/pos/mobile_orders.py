"""Read-only mobile deposits using the shared KK and operational progress projection."""
import datetime as dt
import logging
from decimal import Decimal
from urllib.parse import urlencode
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from apps.pmv import gateway
from . import deposit_orders as O
from .bill_code_search import bill_code_variants

TABS=[('stock','Cọc mẫu'),('ordering','Hàng đặt'),('crafting','Thợ làm'),('stats','Thống kê')]
KINDS=dict(TABS[:3])
PROGRESS=[('new','Phiếu mới'),('ordering','Đang đặt hàng'),('crafting','Thợ đang làm'),
          ('ready','Sẵn sàng'),('partial','Giao một phần'),('shipping','Đang giao'),
          ('delivered','Hoàn thành'),('cancelled','Hủy'),('unknown','Cần xác nhận tiến độ')]
LIST_PROGRESS={'stock':'ready','ordering':'ordering','crafting':'crafting'}
STATS_PROGRESS=PROGRESS[:4]
STATS_CODES=frozenset(value for value,label in STATS_PROGRESS)


def read(sql,params=()):
    return gateway.pmv_read(sql,params,target='kk',tag='mobile-orders-read',audit=False)

def authorize(request):
    from .quyen import chan
    # Existing Face ID mobile scope can view this read-only module, not desktop writes.
    if request.session.get('mobile_employee'):
        chan(request,'CHUYEN_KHOAN')
    else:chan(request,'DAT_COC')

def decorate(row):
    row=O.enrich(dict(row));status=row.get('Status')
    row['BillCode']=row.get('BillCode') or row['TrnID']
    mobile=O.is_mobile_order(row)
    row['state_label']=({'W':'Đang chờ','R':'Có hàng','C':'Đã giao','D':'Đã hủy','P':'Đã thanh toán'} if mobile else
        {'W':'Lưu tạm','R':'Có hàng','C':'Đã sử dụng cọc','D':'Đã hủy','P':'Đã thanh toán'}).get(status,'Chưa rõ trạng thái')
    row['delivered']=mobile and status=='C'
    row['active']=status not in ('C','D')
    row['overdue']=bool(row['active'] and row['promise_date'] and row['promise_date']<timezone.localdate())
    row['split_ok']=all(row.get(k) is not None for k in ('TienCoc','CashPay','CardPay')) and (
        Decimal(row['TienCoc'])==Decimal(row['CashPay'])+Decimal(row['CardPay']) and
        min(Decimal(row['CashPay']),Decimal(row['CardPay']))>=0)
    row['source_label']='appMobile' if mobile else 'PMV'
    return row

def item_view(item):
    result=O.item_info(item)
    result['ProductDesc']=result.get('ProductDesc') or result.get('Notes') or 'Chưa có tên món'
    if result.get('SL') is None:result['SL']='—'
    return result

def _progress(row):
    if row.get('application_applied'):
        return 'delivered'
    return {'waiting':'new','applied':'delivered'}.get(row['fulfilment'],row['fulfilment'])


def _prepared_rows(client, refresh=False):
    from . import deposit_workspace as W
    from .deposit_operations import overlay
    snapshot=W.read_snapshot(client,refresh=refresh)
    rows=overlay(W.prepare(snapshot),client.target)
    for row in rows:
        # A deleted KK deposit is cancelled, including legacy PMV receipts without local state.
        if row.get('source_status')=='D':
            row.update(fulfilment='cancelled',state_name='Hủy',progress_name='Hủy')
    return W.classify(rows),snapshot['as_of']


def _presentation(row):
    row=dict(row)
    row['BillCode']=row.get('BillCode') or row['TrnID']
    row['progress_code']=_progress(row)
    row['state_label']=dict(PROGRESS).get(row['progress_code'],'Cần xác nhận tiến độ')
    row['kind_label']=KINDS[row['order_kind']]
    row['employee_label']=row.get('responsible') or row.get('EmpName') or 'Chưa có NV'
    row['item_count']=len(row['items'])
    row['split_ok']=all(row.get(k) is not None for k in ('TienCoc','CashPay','CardPay')) and (
        Decimal(row['TienCoc'])==Decimal(row['CashPay'])+Decimal(row['CardPay']) and
        min(Decimal(row['CashPay']),Decimal(row['CardPay']))>=0)
    return row


def _employee_id(request):
    employee=request.session.get('mobile_employee')
    if employee:
        return str(employee.get('employee_pmv') or '').strip()
    from apps.pmv.models import pmv_user_for_web_user
    mapping=pmv_user_for_web_user(request.user)
    return str(getattr(mapping,'emp_id','') or '').strip()


def _scope(rows, key, mine, employee, due, progress):
    needle=key.casefold()
    variants={v.casefold() for v in bill_code_variants(key)} if key else set()
    result=[]
    for row in rows:
        if mine and (not employee or str(row.get('EmpID') or '').strip()!=employee):continue
        if progress and _progress(row)!=progress:continue
        if due=='overdue' and not row['overdue']:continue
        if due=='today' and not row['today_due']:continue
        if key:
            bill=str(row.get('BillCode') or row['TrnID']).casefold()
            search=' '.join(str(row.get(k) or '') for k in
                ('TrnID','BillCode','CustName','Phone','responsible','EmpName','application_codes'))
            search+=' '+' '.join(str(item.get(k) or '') for item in row['items'] for k in ('ProductCode','ProductDesc'))
            if (needle not in search.casefold() and bill not in variants and
                    needle.replace('-','') not in bill.replace('-','')):continue
        result.append(row)
    return result


def _statistics(rows, client):
    from . import deposit_stock as S
    rows=[row for row in rows if _progress(row) in STATS_CODES]
    progress={value:{'code':value,'name':label,'total':0} for value,label in STATS_PROGRESS}
    for row in rows:
        progress[_progress(row)]['total']+=1
    # Both receipt and product statistics use the same four allowed progress states.
    active=[row for row in rows if row['active']]
    products=S.prepare(active,{'tab':'scope'},client) if active else []
    fallback_gold={}
    for row in active:
        for item in row['items']:
            code=str(item.get('ProductCode') or '').strip().casefold()
            if code and item.get('GoldCode'):fallback_gold.setdefault(code,str(item['GoldCode']).strip())
    grouped={}
    all_receipts=set()
    for product in products:
        gold=(product.get('gold') or fallback_gold.get(product['code'].casefold()) or '-').strip().upper()
        section=(product.get('section_name') or '').strip() or '-'
        group=grouped.setdefault((gold,section.casefold()),
            {'gold_code':gold,'section_name':section,'products':[],'receipt_ids':set()})
        status=str(product.get('status') or '?').strip().upper()
        group['products'].append({'code':product['code'],'name':product.get('name') or '',
            'status':status,'status_name':product.get('status_name') or 'Chưa xác định',
            'stock_warning':status!='I'})
        ids={receipt['id'] for receipt in product['receipts'] if receipt['active']}
        group['receipt_ids'].update(ids);all_receipts.update(ids)
    details=[]
    for group in grouped.values():
        group['product_count']=len(group['products'])
        group['bill_count']=len(group.pop('receipt_ids'))
        group['warning_count']=sum(product['stock_warning'] for product in group['products'])
        group['products'].sort(key=lambda product:(not product['stock_warning'],product['code'].casefold()))
        details.append(group)
    details.sort(key=lambda group:(group['gold_code'].casefold(),group['section_name'].casefold()))
    return {'progress_rows':list(progress.values()),'product_groups':details,
            'stats_total':len(rows),'stats_active':len(active),'stats_products':len(products),
            'stats_product_bills':len(all_receipts),
            'stats_stock_warning_count':sum(group['warning_count'] for group in details)}


@require_GET
def index(request):
    authorize(request)
    key=request.GET.get('q','').strip()[:100];tab=request.GET.get('tab','stock')
    if tab not in dict(TABS):tab='stock'
    mine=request.GET.get('mine')=='1'
    due=request.GET.get('due','')
    if due not in ('overdue','today'):due=''
    progress=request.GET.get('progress','') if tab=='stats' else ''
    if progress not in STATS_CODES:progress=''
    ctx={'q':key,'tab':tab,'mine':mine,'due':due,'progress':progress,
         'progress_choices':STATS_PROGRESS,'mobile_section':'orders',
         'list_progress_label':dict(PROGRESS).get(LIST_PROGRESS.get(tab,''),''),
         'tabs':[{'value':value,'label':label} for value,label in TABS]}
    try:
        from apps.pmv.client import PmvClient
        client=PmvClient(target='kk',tag='mobile-orders-read')
        rows,as_of=_prepared_rows(client,refresh=request.GET.get('refresh')=='1')
        rows=_scope(rows,key,mine,_employee_id(request) if mine else '',due,'')
        counts={name:sum(_progress(row)==stage for row in rows) for name,stage in LIST_PROGRESS.items()}
        stats_rows=[row for row in rows if _progress(row) in STATS_CODES and (not progress or _progress(row)==progress)]
        for button in ctx['tabs']:
            button['count']=len(stats_rows) if button['value']=='stats' else counts[button['value']]
        selected=stats_rows if tab=='stats' else [row for row in rows if _progress(row)==LIST_PROGRESS[tab]]
        ctx.update(total=len(selected),overdue_count=sum(row['overdue'] for row in selected),
                   today_count=sum(row['today_due'] for row in selected),as_of=timezone.localtime(as_of),
                   query=urlencode({'q':key,'tab':tab,'mine':int(mine),'due':due,'progress':progress}))
        if tab=='stats':
            ctx.update(_statistics(selected,client))
        else:
            selected.sort(key=lambda row:(not row['active'],not row['overdue'],row['promise_date'] or dt.date.max))
            page=Paginator(selected,20).get_page(request.GET.get('page'))
            page.object_list=[_presentation(row) for row in page.object_list]
            ctx['page']=page
    except Exception as exc:
        logging.getLogger(__name__).exception('Mobile order list unavailable')
        ctx['error']=str(exc) if isinstance(exc,ValueError) else 'Chưa đọc được dữ liệu đặt hàng. Vui lòng thử lại.'
    return render(request,'pos/_mobile_orders.html' if request.headers.get('HX-Request') else 'pos/mobile_orders.html',ctx)


def _detail_lines(client, items, state, mobile):
    from . import deposit_editor as E
    pricing,_=E.price_context(client,mobile,state.pricing if state else None)
    result=[]
    for original in items:
        item=dict(original)
        meta=pricing['rates'].get(item.get('GoldCode'))
        item.update(unit=meta['unit'] if meta else '',weights_available=bool(meta),amount=None)
        if meta:
            scale=Decimal(meta.get('native_per_display',1))
            for key in ('TotalWeight','DiamondWeight','GoldWeight'):
                item[key]=Decimal(item[key])/scale if item.get(key) is not None else None
        result.append(item)
    totals=E.calculate(result,pricing['rates']) if result and all(
        item['weights_available'] and item.get('GoldWeight') is not None for item in result) else None
    if totals:
        for item,amount in zip(result,totals['lines']): item['amount']=amount['amount']
    return result,totals


@require_GET
def detail(request,pk):
    authorize(request)
    ctx={}
    try:
        from apps.pmv.client import PmvClient
        from . import deposits as D, deposit_editing as X, deposit_photos as P
        from .deposit_models import DepositOrderState
        from .deposit_requirements import clean
        client=PmvClient(target='kk',tag='mobile-orders-detail')
        rows,_=_prepared_rows(client)
        found=[row for row in rows if str(row['TrnID'])==str(pk)]
        if not found:raise Http404('Không tìm thấy phiếu')
        if len(found)!=1:raise ValueError('Mã phiếu không duy nhất.')
        header=D.header(client,pk)
        if not header:raise Http404('Không tìm thấy phiếu')
        items=[item_view(item) for item in D.lines(client,pk)]
        work=dict(found[0],items=items)
        for key in ('BillCode','CustID','CustName','Phone','CMND','Address','TrnDate','TrnTime',
                    'TienCoc','CashPay','CardPay'):
            work[key]=header.get(key)
        row=_presentation(work)
        row['quantity']=sum(item.get('SL') if isinstance(item.get('SL'),(int,float,Decimal)) else 1 for item in items)
        # Metadata only here; each image endpoint reads just its requested BLOB.
        state=DepositOrderState.objects.filter(target=client.target,trn_id=pk).only(
            'requirements_html','photos','extra_notes','payment_plan','pricing','note',
            'quote_status','quote_amount','quote_terms').first()
        if state:
            row.update(quote_state=state.quote_status,quote_terms=state.quote_terms)
            if state.quote_amount is not None: row['estimate']=state.quote_amount
        try:
            items,totals=_detail_lines(client,items,state,row['mobile_order'])
        except Exception:
            logging.getLogger(__name__).exception('Mobile order pricing unavailable for %s',pk)
            items=[dict(item,weights_available=False,amount=None) for item in items]
            totals=None
            ctx['pricing_error']='Chưa tải được đơn vị trọng lượng và báo giá. Đóng rồi mở lại phiếu.'
        notes=[]
        for entry in X.entries(header,state):
            entry=dict(entry)
            entry['display_date']=dt.date.fromisoformat(entry['date']) if entry.get('date') else None
            notes.append(entry)
        links=read("SELECT b.BillCode,b.Status,b.TrnID FROM TRN_RT_BUYSELL_DatCoc l JOIN TRN_RT_BUYSELL b ON b.TrnID=l.TrnID WHERE l.DatCocID=? AND b.IsDel='0'",(pk,))
        changes=read('SELECT TrnID FROM TRN_RT_CHANGE_DatCoc WHERE DatCocID=?',(pk,))
        ctx.update(row=row,items=items,view_totals=totals,links=links,changes=changes,notes=notes,
                   requirements_html=clean(state.requirements_html if state else ''),
                   work_note=state.note if state else row.get('work_note',''),
                   photos=P.context(state,pk,route='pos:mobile_order_photo'))
    except Http404:raise
    except Exception:
        logging.getLogger(__name__).exception('Mobile order detail unavailable')
        ctx={'error':'Chưa đọc được chi tiết đặt hàng. Đóng và thử lại.'}
    return render(request,'pos/_mobile_order_detail.html',ctx)


@require_GET
def photo(request,pk,slot):
    authorize(request)
    from . import deposit_photos as P
    return P.photo_response('kk',pk,slot)
