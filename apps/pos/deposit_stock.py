"""Mã hàng trong phiếu đặt; trạng thái tồn kho đọc trực tiếp KK, không đổi hàng."""
from django.core.paginator import Paginator
from apps.pmv.client import PmvClient
from . import deposit_workspace as W

DEFAULT_PROGRESS={'waiting','new','ordering','crafting','ready'}
PROGRESS_LABEL='Phiếu mới / Đang đặt / Thợ làm / Sẵn sàng'

STATUS={'I':'Trong kho','O':'Đã xuất','S':'Đã bán'}


def sample_inventory(rows,data,c,products):
    """Mẫu giao thợ theo dõi riêng, kể cả phiếu đã đóng còn chờ nhận lại."""
    from .deposit_review import read_stock
    pending=[(row,s) for row in rows for s in row.get('held_samples',[])]
    missing={s['code'].casefold() for _,s in pending}-products.keys()
    products.update(read_stock(c,missing,details=data.get('tab')!='samples'))
    q=(data.get('q') or '').strip().casefold()
    result=[]
    for row,s in pending:
        if not W.matches(row,{**data,'tab':'scope','progress':'' if data.get('progress')=='open' else data.get('progress'),
                              'q':'','source':''},data.get('emp_id','')): continue
        product=products.get(s['code'].casefold(),{})
        status=(product.get('Status') or '?').strip()
        if data.get('inventory') and data['inventory']!=status: continue
        if q and q not in ' '.join([s['code'],s.get('name',''),row['TrnID'],row.get('CustName') or '',row.get('Phone') or '']).casefold(): continue
        result.append({**s,'id':row['TrnID'],'status_kk':status,'due':row.get('sample_due'),
                       'alert':row['fulfilment'] in W.SAMPLE_ALERT_STAGES,
                       'version':row.get('sample_version'),'customer':row.get('CustName'),'phone':row.get('Phone'),
                       'employee':row.get('responsible'),'promise':row.get('promise_date'),
                       'progress':row.get('progress_name') or row.get('state_name'),'stage':row['fulfilment']})
    return sorted(result,key=lambda s:(not s['alert'],not s['due'],s['code']))


def prepare(rows,data,c, *, products=None):
    grouped={}
    # Đối chiếu mọi phiếu trước khi lọc để không bỏ sót mã vẫn được giữ.
    active_by_code={}
    held={s['code'].casefold():row['TrnID'] for row in rows for s in row.get('held_samples',[])}
    for row in rows:
        if not row['active']: continue
        for code in {str(i.get('ProductCode') or '').strip().casefold() for i in row['items'] if i.get('Mode')=='stock'}:
            if code and code!='khách đặt': active_by_code.setdefault(code,set()).add(row['TrnID'])
    progress=data.get('progress','open')
    for row in rows:
        if progress=='open' and (row['fulfilment'] not in DEFAULT_PROGRESS or row.get('application_applied')):continue
        if not W.matches(row,{**data,'progress':'' if progress=='open' else progress,'tab':'scope','q':''}, data.get('emp_id','')): continue
        for item in row['items']:
            code=str(item.get('ProductCode') or '').strip()
            if item.get('Mode')!='stock' or not code or code=='Khách đặt': continue
            key=code.casefold()
            if data.get('check_code') and key!=data['check_code'].casefold(): continue
            result=grouped.setdefault(key,{'code':code,'name':item.get('ProductDesc') or '', 'receipts':[], 'active_count':len(active_by_code.get(key,()))})
            if row['TrnID'] not in {r['id'] for r in result['receipts']}:
                result['receipts'].append({'id':row['TrnID'],'customer':row.get('CustName') or '', 'phone':row.get('Phone') or '', 'progress_key':{'waiting':'new'}.get(row['fulfilment'],row['fulfilment']), 'progress':row.get('progress_name') or row.get('state_name') or '', 'promise':row['promise_date'], 'active':bool(row['active']), 'completed':row['fulfilment'] in ('delivered','applied') or bool(row.get('application_applied'))})
    from .deposit_review import read_stock
    actual = products if products is not None else {}
    missing = [r['code'] for key,r in grouped.items() if key not in actual]
    actual.update(read_stock(c, missing, details=True))
    q=str(data.get('q') or '').strip().casefold()
    results=[]
    for key,row in grouped.items():
        product=actual.get(key)
        row.update(status=(product.get('Status') or '').strip() if product else '?',name=product.get('ProductDesc') or row['name'] if product else row['name'],gold=product.get('GoldCode') or '' if product else '')
        row['checked']=bool(product and product.get('PCheck')=='X')
        row['sample_holder']=held.get(key)
        row['group']=(product.get('GroupName') or '').strip() if product else ''
        row['section_id']=str(product.get('SectionID') or '').strip() if product else ''
        row['section_name']=str(product.get('SectionName') or '').strip() if product else ''
        row['status_name']=STATUS.get(row['status'],'Không có mã trên KK' if not product else 'Trạng thái khác')
        for receipt in row['receipts']:
            receipt['released']=row['status']=='I' and receipt['completed']
        row['released']=any(r['released'] for r in row['receipts']) and not row['active_count']
        row['receipts'].sort(key=lambda r:not r['active'])
        if data.get('inventory') and row['status']!=data['inventory']: continue
        search=' '.join([row['code'],row['name'],*(str(r[k]) for r in row['receipts'] for k in ('id','customer','phone'))]).casefold()
        if q and q not in search: continue
        results.append(row)
    return sorted(results,key=lambda r:r['code'])


def summarize(rows):
    def counts(items):
        return {'count':len(items),'reserved':sum(bool(r['active_count']) for r in items),
                'released':sum(bool(r['released']) for r in items)}
    def by(field):
        groups={}
        for row in rows:
            name=row[field] or 'Chưa phân loại'
            groups.setdefault(name,[]).append(row)
        return [dict(name=name,**counts(items)) for name,items in sorted(groups.items())]
    sections={}
    for row in rows:
        sections.setdefault(((row.get('gold') or '').strip(),row.get('section_id') or ''),[]).append(row)
    detail=[]
    for (gold,section_id),items in sections.items():
        name=next((r.get('section_name') for r in items if r.get('section_name')),None) or section_id or 'Chưa phân khu'
        detail.append(dict(id=section_id,name=name,gold_code=gold,**counts(items)))
    detail.sort(key=lambda r:(r['gold_code'].casefold(),r['name'].casefold(),r['id']))
    return {'gold':by('gold'),'groups':by('group'),'sections':detail,'total':counts(rows)}


def listing(c,data,page):
    snapshot=W.read_snapshot(c,refresh=data.get('refresh',False))
    samples_only=data.get('tab')=='samples'
    receipts, products = W.workspace_rows(c, snapshot, stock_details=True)
    # Trạng thái hàng luôn lấy KK, kể cả app đang chọn đích thử nghiệm.
    stock_client=c if c.target=='kk' else PmvClient('kk',tag='deposit-stock-live')
    samples=sample_inventory(receipts,data,stock_client,products)
    from .deposit_tab_badges import counts
    badges=counts(c,receipts,refresh=True)
    scope = W.kpi_scope(receipts,data,data.get('emp_id',''))
    if samples_only:
        pager=Paginator(samples,50).get_page(page)
        return {'tab_badges':badges,'pager':pager,'sample_inventory':list(pager),'as_of':snapshot['as_of'],
                'kpis':W.summarize(scope),'sample_due_count':sum(bool(s['due']) for s in samples)}
    result=prepare(receipts,data,stock_client,products=products)
    pager=Paginator(result,50).get_page(page)
    return {'tab_badges':badges,'stock_stats':summarize(result),'stock_rows':list(pager),'pager':pager,'stock_count':len(result),'as_of':snapshot['as_of'],'kpis':W.summarize(scope),'sample_inventory':samples}
