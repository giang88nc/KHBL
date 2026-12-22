"""Invoice tender in PMV; mobile order classification in KHBL MySQL from 01/10/2026."""
import datetime as dt
import hashlib
import json
from decimal import Decimal, InvalidOperation
from django.core import signing
from django.db import connection,transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from apps.pmv import gateway
from .models import MoneyFlow

SPECS={'gold_bill_retail':('TRN_RT_BUYSELL','PayAmount','Desc3'),
       'gold_bill_deposit':('TRN_DATCOC','TienCoc','Description')}
TYPES=['Đơn cưới','Đơn online']
SOCIALS=['Zalo','Facebook','TikTok','Khác']
RETAIL_POST_KEYS=('channel','social','customer_hold','is_wedding','wedding','note','tender')

def attach_change(rows):
    """Read tender metadata in batches; never treat missing/invalid data as zero."""
    for row in rows:
        row.customer_change=None
        row.customer_tender=None        # tiền khách đưa (TienKhachTraThuc) — job nền ghi lại vào money_flow.cus_cash
        row.customer_received_exact=False
    for kind,(table,total_field,field) in SPECS.items():
        batch=[r for r in rows if r.source_system=='KHBL' and r.source_type==kind]
        for offset in range(0,len(batch),200):
            part=batch[offset:offset+200]
            try:
                value='TienTraLai,TienKhachTraThuc' if kind=='gold_bill_retail' else field
                found=gateway.pmv_read(f"SELECT TrnID,BillCode,CashPay,CardPay,{total_field},{value} FROM {table} WHERE TrnID IN ("+','.join('?' for _ in part)+')',
                    tuple(r.source_id for r in part),target='kk',tag='mobile-invoice-change',audit=False)
                from .mobile_projection import source_matches
                indexed={str(r['TrnID']).strip():r for r in found}
                for row in part:
                    source=indexed.get(row.source_id)
                    if source is None or not source_matches(row,source['TrnID'],source['BillCode']):continue
                    try:
                        data=source if kind=='gold_bill_retail' else document(source.get(field))
                        raw=data.get('TienTraLai')
                        if raw is not None and str(raw).strip():row.customer_change=money(raw)
                        amounts=[data.get('TienKhachTraThuc'),source.get('CashPay')]
                        if row.customer_change is not None and all(v is not None and str(v).strip() for v in amounts):
                            tender,cash=map(money,amounts)
                            row.customer_tender=tender
                            received=tender-row.customer_change
                            # Tiền thực giữ lại = tiền khách đưa - tiền trả khách.
                            # Cả hai cột bằng 0 vẫn là chưa xác nhận, kể cả CashPay = 0.
                            row.customer_received_exact=(tender>0 and row.customer_change<=tender
                                                         and received==cash)
                    except (ValueError,TypeError):pass
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Cannot read invoice change for mobile list')

def ghi_tien_khach(flow, tender, change):
    """GĐ chốt 23/09/2026: bấm "Xác nhận tiền mặt" là ghi LUÔN vào money_flow — cus_cash (tiền khách đưa) và
    cus_change (tiền thừa trả khách). Trước đây 2 số này chỉ nằm trong source_snapshot['tender'] (JSON) nên
    các bảng khác (CHECK GOLD, báo cáo) phải bóc JSON mới thấy."""
    from django.utils import timezone as _tz
    with transaction.atomic():
        current=MoneyFlow.objects.select_for_update().get(pk=flow.pk)
        tender=Decimal(str(tender or 0));change=Decimal(str(change or 0))
        snapshot={**(current.source_snapshot or {}),'tender':{
            'change':str(change),'exact':bool(tender>0 and tender-change==current.cash_amount),
            'expected_amount':str(current.expected_amount),'cash_amount':str(current.cash_amount),
            'at':_tz.now().isoformat()}}
        MoneyFlow.objects.filter(pk=flow.pk).update(cus_cash=tender,cus_change=change,
            source_snapshot=snapshot,synced_at=_tz.now())


def columns(kind):
    cols=['TrnID','BillCode','CustID','EmpID','Status','CashPay','CardPay',SPECS[kind][1],SPECS[kind][2]]
    if kind=='gold_bill_retail':cols+=['TrnDate','IsDel','TienKhachTraThuc','TienTraLai']
    return cols

def stamp(row):
    return hashlib.sha256(json.dumps(row,sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()

def document(raw):
    if not raw or not raw.strip():return {}
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):raise ValueError()
        return data
    except (ValueError,TypeError):
        raise ValueError('Ghi chú nguồn chưa phải JSON hợp lệ. Cần kiểm tra/chuyển đổi riêng; chưa ghi đè nội dung cũ.')

def money(value):
    try:n=Decimal(str(value or '0'))
    except InvalidOperation:raise ValueError('Số tiền không hợp lệ.')
    if not n.is_finite() or n<0 or n!=n.to_integral_value() or n>Decimal('999999999999999'):
        raise ValueError('Số tiền phải là đồng nguyên, không âm.')
    return n

def state(kind,row,*,parse_metadata=True):
    if row.get('Status') in ('D','VOID','CANCELLED') or str(row.get('IsDel','0'))!='0':
        raise ValueError('Phiếu đã hủy hoặc xóa; không được sửa.')
    total=Decimal(str(row[SPECS[kind][1]] or 0));bank=Decimal(str(row['CardPay'] or 0))
    if not total.is_finite() or not bank.is_finite() or total<0 or bank<0 or bank>total:
        raise ValueError('Tổng tiền hoặc chuyển khoản nguồn cần được kiểm tra.')
    data=document(row[SPECS[kind][2]]) if parse_metadata else {}
    tender=row.get('TienKhachTraThuc') if kind=='gold_bill_retail' else data.get('TienKhachTraThuc')
    change=row.get('TienTraLai') if kind=='gold_bill_retail' else data.get('TienTraLai')
    return dict(total=total,bank=bank,cash=total-bank,tender=Decimal(str(tender or 0)),
        change=Decimal(str(change or 0)),meta=data,types=data.get('type',[]),
        wedding=data.get('NgayCuoi') or '',note=data.get('note') or '',
        channel=data.get('channel') or ('online' if 'Đơn online' in (data.get('type') or []) else 'store'),
        social=data.get('social') or '',customer_hold=data.get('customer_hold') is True,
        wedding_selected=data.get('wedding') is True or 'Đơn cưới' in (data.get('type') or []))

def changes(kind,row,posted,*,bill_quantity=None):
    s=state(kind,row);data=dict(s['meta']);updates={}
    if s['cash']>0:
        tender=money(posted.get('tender','0'));change=max(Decimal(0),tender-s['cash'])
        if kind=='gold_bill_retail':updates.update(TienKhachTraThuc=tender,TienTraLai=change)
        else:data.update(TienKhachTraThuc=str(int(tender)),TienTraLai=str(int(change)))
    if kind=='gold_bill_retail':
        types=posted.getlist('types') if hasattr(posted,'getlist') else posted.get('types',[])
        if 'channel' in posted:
            channel=posted.get('channel');social=posted.get('social','') if channel=='online' else ''
            if channel not in ('store','online'):raise ValueError('Kênh giao dịch không hợp lệ.')
            if channel=='online' and social not in SOCIALS:raise ValueError('Chọn kênh social cho đơn Online.')
            selected=posted.get('is_wedding')=='1'
            types=(['Đơn online'] if channel=='online' else [])+(['Đơn cưới'] if selected else [])
            data.update(channel=channel,social=social or None,
                customer_hold=channel=='online' and posted.get('customer_hold')=='1',wedding=selected)
            if selected:
                if bill_quantity is None:raise ValueError('Chưa đọc được số lượng trên bill.')
                data.update(wedding_quantity=str(bill_quantity),wedding_bill_total=format(s['total'],'f'))
            else:
                data.pop('wedding_quantity',None);data.pop('wedding_bill_total',None)
        if not isinstance(types,list) or any(t not in TYPES for t in types):raise ValueError('Loại phiếu không hợp lệ.')
        wedding=posted.get('wedding','') if 'Đơn cưới' in types else ''
        if wedding:
            try:wedding=dt.date.fromisoformat(wedding).isoformat()
            except ValueError:raise ValueError('Ngày cưới không hợp lệ.')
        note=str(posted.get('note','')).strip()
        if len(note)>2000:raise ValueError('Ghi chú tối đa 2.000 ký tự.')
        data.update(type=list(dict.fromkeys(types)),NgayCuoi=wedding or None,note=note)
    if kind=='gold_bill_retail' or s['cash']>0:
        updates[SPECS[kind][2]]=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return updates

def load(flow):
    from .mobile_projection import source_matches
    kind=flow.source_type;cols=columns(kind);table=SPECS[kind][0]
    by_id=kind=='gold_bill_deposit'
    predicate='TrnID=?' if by_id else 'BillCode=?'
    rows=gateway.pmv_read(f"SELECT {','.join(cols)} FROM {table} WITH (NOLOCK) WHERE {predicate}",
        (flow.source_id if by_id else flow.source_bill_code,),target='kk',tag='mobile-invoice-read',audit=False,query_timeout=10)
    if len(rows)!=1 or not source_matches(flow,rows[0]['TrnID'],rows[0]['BillCode']):
        raise ValueError('Không xác định duy nhất phiếu nguồn.')
    return rows[0]


def load_retail(trn_id,bill_code,*,target='kk'):
    """Đọc đúng một hóa đơn bán; dùng chung cho popup desktop trước thanh toán."""
    cols=columns('gold_bill_retail')
    rows=gateway.pmv_read(f"SELECT {','.join(cols)} FROM TRN_RT_BUYSELL WITH (NOLOCK) WHERE BillCode=?",
        (bill_code,),target=target,tag='retail-invoice-read',audit=False)
    if len(rows)!=1 or str(rows[0]['TrnID'])!=str(trn_id):
        raise ValueError('Không xác định duy nhất phiếu bán đang mở.')
    return rows[0]


def retail_quantity(trn_id,*,target='kk'):
    rows=gateway.pmv_read('SELECT SUM(SL) quantity FROM TRN_RT_BUYSELL_SELL WITH (NOLOCK) WHERE TrnID=?',
        (trn_id,),target=target,tag='invoice-quantity',audit=False)
    return rows[0]['quantity'] if rows else None


def retail_post(posted):
    """Đưa QueryDict về dữ liệu session nhỏ, không giữ khóa lạ từ trình duyệt."""
    return {key:str(posted.get(key,'') or '') for key in RETAIL_POST_KEYS}


def staged_retail(row,posted,*,bill_quantity):
    """Kiểm tra bằng đúng thuật toán mobile và dựng bản xem trước chưa ghi PMV."""
    clean=retail_post(posted)
    return clean,{**row,**changes('gold_bill_retail',row,clean,bill_quantity=bill_quantity)}


def apply_staged_retail(g,*,target='kk'):
    """Sau khi vendor lưu nháp, ghi phân loại/tender vào bản PMV cuối cùng."""
    posted=g.get('invoice_info')
    if not posted:return False
    row=load_retail(g.get('trn_id'),g.get('bill_code'),target=target)
    gateway.pmv_invoice_update('gold_bill_retail',str(row['TrnID']),str(row['BillCode']).strip(),
        stamp(row),posted,target=target)
    return True


def pawn_load(flow, *, lock=False):
    suffix=' FOR UPDATE' if lock else ''
    with connection.cursor() as cur:
        cur.execute('SELECT p.id,p.amount,p.cashPay,p.cardPay,p.channel,p.reconciliation_state,'
                    'l.request_key,l.employee_id,n.phone,n.customer_snapshot '
                    'FROM khj_cd.cd_payments p JOIN khj_cd.cd_loan_logs l ON l.id=p.log_id '
                    'JOIN khj_cd.cd_loans n ON n.id=l.loan_id '
                    'WHERE p.log_id=%s AND l.loan_id=%s AND p.direction=%s ORDER BY p.id'+suffix,
                    [flow.source_id,flow.source_group_id,'IN'])
        names=[c[0] for c in cur.description];rows=[dict(zip(names,row)) for row in cur.fetchall()]
    if len(rows)!=1:raise ValueError('Phiên cầm đồ không có duy nhất một khoản thu.')
    row=rows[0]
    total=money(row['amount']);bank=money(row['cardPay']);cash=total-bank
    if row['cashPay'] is not None and money(row['cashPay'])!=cash:
        raise ValueError('Phân bổ tiền của phiên cầm đồ đang lệch.')
    return row,total,bank,cash


def pawn_save(flow, token, posted):
    with transaction.atomic():
        row,total,bank,cash=pawn_load(flow,lock=True)
        if token.get('stamp')!=stamp(row):raise ValueError('Phiên cầm đồ đã thay đổi. Đóng và mở lại.')
        tender=money(posted.get('tender','0'))
        if tender<cash:raise ValueError('Tiền khách đưa chưa đủ tiền mặt cần thu.')
        state='MATCHED' if bank==total else 'PARTIAL' if bank else 'RECORDED'
        channel='BANK' if cash==0 else 'CASH' if bank==0 else None
        with connection.cursor() as cur:
            cur.execute('UPDATE khj_cd.cd_payments SET cashPay=%s,cardPay=%s,channel=%s,reconciliation_state=%s WHERE id=%s',
                        [cash,bank,channel,state,row['id']])
            if cur.rowcount!=1:raise ValueError('Không cập nhật đúng một khoản thu cầm đồ.')
        locked=MoneyFlow.objects.select_for_update().get(pk=flow.pk)
        locked.cash_amount,locked.bank_amount=cash,bank
        locked.payment_status=MoneyFlow.CONFIRMED if bank==total else MoneyFlow.PARTIAL if bank else MoneyFlow.RECORDED
        locked.source_snapshot={**(locked.source_snapshot or {}),'tender':{
            'change':str(tender-cash),'exact':tender==cash,'at':timezone.now().isoformat()}}
        locked.cus_cash,locked.cus_change=tender,tender-cash
        locked.save(update_fields=['cash_amount','bank_amount','payment_status','source_snapshot','cus_cash','cus_change','synced_at'])

@require_http_methods(['GET','POST'])
def popup(request,pk):
    from .quyen import chan
    from .mobile_order_area import area_choices
    chan(request,'CHUYEN_KHOAN','can_edit' if request.method=='POST' else 'can_view')
    flow=get_object_or_404(MoneyFlow,pk=pk,direction='IN',is_void=False)
    pawn=flow.source_system=='KHCD' and flow.source_type=='cd_loan_log'
    if not pawn and (flow.source_system!='KHBL' or flow.source_type not in SPECS):raise Http404()
    ctx={'flow':flow,'party':{'CustName':flow.customer_name,'Phone':'','Address':''},'retail':not pawn and flow.source_type=='gold_bill_retail','pawn':pawn,**area_choices(),
         'invoice_post_url':request.path,
         'type_choices':TYPES,'social_choices':SOCIALS,'can_save':False}
    try:
        if pawn:
            row,total,bank,cash=pawn_load(flow)
            if request.method=='POST':
                token=signing.loads(request.POST.get('version',''),salt='mobile-invoice',max_age=1800)
                if token.get('flow')!=flow.pk or token.get('user')!=request.user.pk:raise ValueError('Phiên sửa không hợp lệ.')
                pawn_save(flow,token,request.POST)
                return saved_response(request,flow)
            raw_snapshot=row.get('customer_snapshot') or {}
            try:snapshot=raw_snapshot if isinstance(raw_snapshot,dict) else json.loads(raw_snapshot)
            except (TypeError,ValueError):snapshot={}
            # 25/09/2026: cột customer_snapshot bên KHCD có phiên lưu chuỗi "null" → json.loads ra None, dòng dựng
            # party bên dưới nổ AttributeError và popup HĐ chỉ hiện "Chưa đọc/lưu được nguồn PMV", KHÔNG cho lưu.
            if not isinstance(snapshot,dict):snapshot={}
            tender=(flow.source_snapshot or {}).get('tender') or {}
            entered=cash+Decimal(str(tender.get('change') or 0)) if tender else cash
            ctx.update(total=total,bank=bank,cash=cash,tender=entered,change=entered-cash,can_save=True,
                version=signing.dumps({'flow':flow.pk,'user':request.user.pk,'stamp':stamp(row)},salt='mobile-invoice'),
                party={'CustName':snapshot.get('name') or flow.customer_name,'Phone':row.get('phone') or '',
                       'Address':snapshot.get('address') or '',
                       'EmpName':row.get('employee_id') or '—'})
            return render(request,'pos/_mobile_invoice.html',ctx)
        row=load(flow)
        local_meta=None
        if ctx['retail'] and flow.business_date>=dt.date(2026,10,1):
            from .mobile_online import ensure_metadata
            local_meta=ensure_metadata(flow.source_id,flow.source_bill_code,sync_details=False)
        if request.method=='POST':
            token=signing.loads(request.POST.get('version',''),salt='mobile-invoice',max_age=1800)
            if token.get('flow')!=flow.pk or token.get('user')!=request.user.pk:raise ValueError('Phiên sửa không hợp lệ.')
            if local_meta:
                from .mobile_online import apply_order_fields, save_metadata, _actor, can_reverse_pickup
                from .models import MobileOrderMetadata
                if token.get('stamp')!=stamp(row):raise ValueError('Hóa đơn vừa thay đổi. Mở lại phiếu.')
                with transaction.atomic():
                    meta=MobileOrderMetadata.objects.select_for_update().filter(pk=local_meta.pk).first()
                    if token.get('metadata_at')!=(meta.updated_at.isoformat() if meta else None):
                        raise ValueError('Thông tin đơn vừa thay đổi. Mở lại phiếu.')
                    meta=meta or local_meta
                    clean={'channel':request.POST.get('channel',''), 'social':request.POST.get('social',''),
                           'customer_hold':request.POST.get('customer_hold',''),
                           'customer_hold_note':request.POST.get('customer_hold_note',''),
                           'wedding':request.POST.get('is_wedding',''),
                           'wedding_date':request.POST.get('wedding',''),
                           'wedding_note':request.POST.get('wedding_note','')}
                    clean.update({key:request.POST[key] for key in
                                  ('address','address2','province_name','ward_name','region_name')
                                  if key in request.POST})
                    apply_order_fields(meta,clean,_actor(request),allow_pickup_reverse=can_reverse_pickup(request))
                    current=money(row.get('TienKhachTraThuc'))
                    paid=money(request.POST.get('tender','0')) if money(row['PayAmount'])>money(row['CardPay']) else current
                    save_metadata(meta,sync_details=False)
                    if paid!=current:
                        received,change=gateway.pmv_retail_tender_update(flow.source_id,flow.source_bill_code,token['stamp'],paid)
                        ghi_tien_khach(flow,received,change)
                    else:
                        ghi_tien_khach(flow,current,money(row.get('TienTraLai')))
                return saved_response(request,flow)
            # The writer still verifies both actual BillCode and TrnID under its lock.
            bill_code=str(row['BillCode']).strip() if flow.source_type=='gold_bill_deposit' else flow.source_bill_code
            gateway.pmv_invoice_update(flow.source_type,flow.source_id,bill_code,token['stamp'],request.POST)
            s=state(flow.source_type,row)       # tiền khách đưa / tiền thừa của chính lần xác nhận này
            tien_dua=money(request.POST.get('tender','0')) if s['cash']>0 else Decimal(0)
            ghi_tien_khach(flow,tien_dua,max(Decimal(0),tien_dua-s['cash']) if s['cash']>0 else Decimal(0))
            try:                    # 21/09/2026: danh sách mobile đọc tiền thối từ money_flow — cập nhật ngay, không chờ job 5 phút
                from .mobile_projection import enrich_from_kk
                enrich_from_kk(trn_ids=[flow.source_id])
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Chưa cập nhật tiền thối vào money_flow: %s',flow.source_id)
            return saved_response(request,flow)
        ctx.update(state(flow.source_type,row,parse_metadata=not bool(local_meta)),can_save=True,
            version=signing.dumps({'flow':flow.pk,'user':request.user.pk,'stamp':stamp(row),
                                   'metadata_at':local_meta.updated_at.isoformat() if local_meta and local_meta.updated_at else None},salt='mobile-invoice'))
        if local_meta:
            ctx.update(local_metadata=True,channel=local_meta.channel,social=local_meta.social,
                       address_record=local_meta,
                       customer_hold=local_meta.customer_hold,customer_hold_note=local_meta.customer_hold_note,
                       wedding_selected=local_meta.wedding,wedding=local_meta.wedding_date.isoformat() if local_meta.wedding_date else '',
                       wedding_note=local_meta.wedding_note)
        names=gateway.pmv_read(
            'SELECT CustName,Phone,Address FROM I_CUSTOMER WITH (NOLOCK) WHERE CustID=?',(row['CustID'],),
            target='kk',tag='mobile-invoice-party',audit=False)
        ctx['party']=names[0] if names else {'CustName':flow.customer_name}
        if ctx['retail']:
            quantities=gateway.pmv_read('SELECT SUM(SL) quantity FROM TRN_RT_BUYSELL_SELL WHERE TrnID=?',
                (row['TrnID'],),target='kk',tag='invoice-quantity',audit=False)
            ctx['bill_quantity']=quantities[0]['quantity'] if quantities else None
    except signing.BadSignature:ctx['error']='Phiên chỉnh sửa hết hạn. Đóng và mở lại phiếu.'
    except ValueError as exc:ctx['error']=str(exc)
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Mobile invoice source unavailable')
        ctx['error']='Chưa đọc/lưu được nguồn PMV. Đóng và mở lại phiếu để kiểm tra trước khi thử lại.'
    if ctx.get('error'):
        if request.method=='POST':
            response=render(request,'pos/_mobile_invoice_error.html',ctx)
            response['HX-Reswap']='none'
            return response
        ctx['can_save']=False
    return render(request,'pos/_mobile_invoice.html',ctx)


@require_http_methods(['GET','POST'])
def retail_popup(request):
    """Popup 📝 lưu phân loại vào MySQL ngay cho hóa đơn mọi ngày, kể cả đã chốt."""
    from . import cart
    from .models import MobileOrderMetadata
    from .quyen import chan
    from .mobile_order_area import area_choices
    chan(request,'BAN_HANG','can_edit')
    g=cart.get(request);trn=str(g.get('trn_id') or '').strip();bill=str(g.get('bill_code') or '').strip()
    ctx={'flow':{'source_bill_code':bill,'customer_name':(g.get('cust') or {}).get('name','')},**area_choices(),
         'retail':True,'pawn':False,'invoice_title':'Phân loại HĐ & tiền khách',
         'invoice_save_label':'LƯU THÔNG TIN PHIẾU',
         'invoice_post_url':request.path,'type_choices':TYPES,'social_choices':SOCIALS,'can_save':False}
    try:
        if not trn or not bill:raise ValueError('Phiếu chưa được lưu vào PMV. Thêm món hàng rồi thử lại.')
        row=load_retail(trn,bill);quantity=retail_quantity(trn)
        from .mobile_online import ensure_metadata, apply_order_fields, save_metadata, can_reverse_pickup
        source_state=state('gold_bill_retail',row,parse_metadata=False)
        metadata=MobileOrderMetadata.objects.filter(pk=trn).first()
        if not metadata:
            metadata=ensure_metadata(trn,bill,allow_older=True,persist=False,sync_details=False)
        if request.method=='POST':
            token=signing.loads(request.POST.get('version',''),salt='retail-invoice',max_age=1800)
            if token.get('trn')!=trn or token.get('bill')!=bill or token.get('user')!=request.user.pk:
                raise ValueError('Phiên sửa không hợp lệ.')
            if token.get('stamp')!=stamp(row):
                raise ValueError('Phiếu vừa thay đổi. Đóng và mở lại để kiểm tra; chưa lưu thông tin.')
            posted=request.POST
            channel=posted.get('channel');social=posted.get('social','') if channel=='online' else ''
            if channel not in ('store','online'):raise ValueError('Chọn Tại tiệm hoặc Online.')
            if channel=='online' and social not in SOCIALS:raise ValueError('Chọn kênh social cho đơn Online.')
            wedding=posted.get('is_wedding')=='1'
            wedding_date=posted.get('wedding','') if wedding else ''
            if wedding_date:
                try:wedding_date=dt.date.fromisoformat(wedding_date)
                except ValueError:raise ValueError('Ngày cưới không hợp lệ.')
            note=str(posted.get('wedding_note',posted.get('note',''))).strip()
            if len(note)>2000:raise ValueError('Ghi chú tối đa 2.000 ký tự.')
            with transaction.atomic():
                clean={'channel':channel,'social':social,'customer_hold':posted.get('customer_hold',''),
                       'customer_hold_note':posted.get('customer_hold_note',''),
                       'wedding':'1' if wedding else '','wedding_date':str(wedding_date or ''),
                       'wedding_note':note}
                clean.update({key:posted[key] for key in
                              ('address','address2','province_name','ward_name','region_name')
                              if key in posted})
                if not clean.get('address'):clean['address']=metadata.address
                apply_order_fields(metadata,clean,request.user.get_username(),allow_pickup_reverse=can_reverse_pickup(request))
                save_metadata(metadata,keep_neutral=True)
            if channel=='online' or wedding or posted.get('customer_hold')=='1':
                g['mobile_order_info']={'channel':channel,'social':social,
                        'customer_hold':posted.get('customer_hold')=='1',
                        'customer_hold_note':str(posted.get('customer_hold_note','')).strip(),
                        'wedding':wedding,'wedding_date':wedding_date.isoformat() if wedding_date else '',
                        'wedding_note':note if wedding else '',
                        'address':metadata.address if metadata else posted.get('address','').strip(),
                        'address2':metadata.address2 if metadata else posted.get('address2','').strip(),
                        'province_name':metadata.province_name if metadata else posted.get('province_name','').strip(),
                        'ward_name':metadata.ward_name if metadata else posted.get('ward_name','').strip(),
                        'region_name':metadata.region_name if metadata else posted.get('region_name','').strip()}
            else:
                g.pop('mobile_order_info',None)
            g.pop('invoice_info',None)
            cart.save(request,g)
            return render(request,'pos/_ban_invoice_saved.html')
        ctx.update(source_state,can_save=True,bill_quantity=quantity,
            version=signing.dumps({'trn':trn,'bill':bill,'user':request.user.pk,'stamp':stamp(row)},salt='retail-invoice'))
        if metadata:
            ctx.update(local_metadata=True,channel=metadata.channel if metadata else 'store',
                address_record=metadata,
                social=metadata.social if metadata else '',customer_hold=metadata.customer_hold if metadata else False,
                customer_hold_note=metadata.customer_hold_note if metadata else '',
                wedding_selected=metadata.wedding if metadata else False,
                wedding=metadata.wedding_date.isoformat() if metadata and metadata.wedding_date else '',
                wedding_note=metadata.wedding_note if metadata else '')
        names=gateway.pmv_read(
            'SELECT CustName,Phone,Address FROM I_CUSTOMER WITH (NOLOCK) WHERE CustID=?',(row['CustID'],),
            target='kk',tag='retail-invoice-party',audit=False)
        ctx['party']=names[0] if names else {'CustName':ctx['flow']['customer_name']}
    except signing.BadSignature:ctx['error']='Phiên chỉnh sửa hết hạn. Đóng và mở lại phiếu.'
    except ValueError as exc:ctx['error']=str(exc)
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Retail invoice source unavailable')
        ctx['error']='Chưa đọc được phiếu PMV. Đóng và mở lại để thử lại.'
    if ctx.get('error'):ctx['can_save']=False
    return render(request,'pos/_mobile_invoice.html',ctx)


def saved_response(request,flow):
    from .models import MobileOrderMetadata
    from .mobile_projection import tender_of
    from .mobile_receipts import amounts_by_flow
    flow.refresh_from_db()
    flow.customer_change,flow.customer_received_exact=tender_of(flow)
    flow.is_deleted=bool(flow.is_void)
    flow.doi_ngang=not flow.is_void and flow.expected_amount==0 and bool((flow.source_snapshot or {}).get('doi_ngang'))
    flow.qr_paid=flow.expected_amount>0 and sum(amounts_by_flow([flow])[flow.pk],Decimal(0))==flow.expected_amount
    flow.order_metadata=MobileOrderMetadata.objects.filter(pk=flow.source_id).first() if flow.source_system=='KHBL' else None
    return render(request,'pos/_mobile_invoice_saved.html',{'row':flow})
