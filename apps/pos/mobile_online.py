"""Mobile online, wedding and customer-hold order registry (MySQL projection)."""
import calendar
import datetime as dt
import logging
from decimal import Decimal

from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from apps.pmv import gateway
from .models import MobileOrderMetadata
from .mobile_order_area import REGIONS, area_choices
from .quyen import chan

START_DATE = dt.date(2026, 10, 1)
SOCIALS = ('Zalo', 'Facebook', 'TikTok', 'Khác')
PICKUP_METHODS = {'store':'Tại tiệm','ghtk':'GHTK','grab':'Grap','employee':'NV giao'}
SOURCE_COLS = ('TrnID','BillCode','TrnDate','TrnTime','Status','IsDel','PayAmount','CustID','EmpID','Desc3')


def dates(params, today=None):
    today = today or timezone.localdate()
    try:
        start=dt.date.fromisoformat(params.get('d1') or str(today))
        end=dt.date.fromisoformat(params.get('d2') or str(today))
    except (TypeError,ValueError):
        raise ValueError('Ngày lọc không hợp lệ.')
    if start>end:
        raise ValueError('Từ ngày phải nhỏ hơn hoặc bằng Đến ngày.')
    return start, end


def _desc(raw):
    from .mobile_invoice import document
    try:
        return document(raw)
    except ValueError:
        return {}


def is_tracked(row):
    """A delivered customer hold remains tracked for its handover history."""
    return row.channel == 'online' or row.wedding or row.customer_hold or row.pickup_confirmed


def save_metadata(row, *, sync_details=True, keep_neutral=False):
    # Popup desktop giữ cả lựa chọn Tại tiệm để không nạp lại phân loại cũ từ Desc3.
    if is_tracked(row) or keep_neutral:
        new=row._state.adding
        if new and not sync_details:
            row.items_sync_pending=True
        with transaction.atomic():
            row.save()
            if new and sync_details:
                from .mobile_order_items import sync_items
                sync_items([row.trn_id])
    elif row._state.adding is False:
        row.delete()


def _source_objects(rows, *, target='kk', include_neutral=False, allow_older=False):
    """Build source snapshots only for tracked orders, unless preparing one popup."""
    if not rows:
        return []
    ids = [str(r['TrnID']) for r in rows]
    existing = {r.trn_id: r for r in MobileOrderMetadata.objects.filter(trn_id__in=ids)}
    selected=[]
    for src in rows:
        prior=existing.get(str(src['TrnID']))
        data=_desc(src.get('Desc3'))
        types=data.get('type') if isinstance(data.get('type'),list) else []
        channel=data.get('channel') or ('online' if 'Đơn online' in types else 'store')
        wedding=data.get('wedding') is True or 'Đơn cưới' in types
        hold=data.get('customer_hold') is True
        delivered=isinstance(data.get('customer_pickup'),dict) and data['customer_pickup'].get('confirmed') is True
        if include_neutral or (prior and is_tracked(prior)) or channel=='online' or wedding or hold or delivered:
            selected.append((src,prior,data,channel,wedding,hold,delivered))
    if not selected:return []
    customers = {}; employees = {}
    cust_ids = list({str(r.get('CustID') or '') for r,*_ in selected if r.get('CustID')})
    emp_ids = list({str(r.get('EmpID') or '') for r,*_ in selected if r.get('EmpID')})
    if cust_ids:
        found = gateway.pmv_read('SELECT CustID,CustName,Phone,Address FROM I_CUSTOMER WHERE CustID IN (' + ','.join('?' for _ in cust_ids) + ')', tuple(cust_ids), target=target, tag='mobile-order-customer', audit=False)
        customers = {str(r['CustID']): r for r in found}
    if emp_ids:
        found = gateway.pmv_read('SELECT EmpID,EmpName FROM T_EMPLOYEE WHERE EmpID IN (' + ','.join('?' for _ in emp_ids) + ')', tuple(emp_ids), target=target, tag='mobile-order-employee', audit=False)
        employees = {str(r['EmpID']): r for r in found}
    objects = []
    for src,prior,data,channel,wedding,hold,delivered in selected:
        tid = str(src['TrnID'])
        if isinstance(src.get('TrnDate'), dt.datetime): day = src['TrnDate'].date()
        else: day = src['TrnDate']
        if not isinstance(day,dt.date) or (day < START_DATE and not allow_older): continue
        cust = customers.get(str(src.get('CustID') or ''), {}); emp = employees.get(str(src.get('EmpID') or ''), {})
        # Old source metadata is used only as an initial import; after insertion MySQL owns edits.
        obj=MobileOrderMetadata(
            trn_id=tid, bill_code=str(src.get('BillCode') or ''), trn_date=day,
            trn_time=str(src.get('TrnTime') or '')[:8],
            customer_id=str(src.get('CustID') or ''), customer_name=str(cust.get('CustName') or ''),
            phone=str(cust.get('Phone') or ''),
            address=prior.address if prior else str(cust.get('Address') or ''),
            address2=prior.address2 if prior else '',
            region_name=prior.region_name if prior else '',
            province_name=prior.province_name if prior else '',
            district_name=prior.district_name if prior else '',
            ward_name=prior.ward_name if prior else '',
            area_verified=prior.area_verified if prior else False,
            employee_id=str(src.get('EmpID') or ''), employee_name=str(emp.get('EmpName') or ''),
            total=Decimal(str(src.get('PayAmount') or 0)), channel=prior.channel if prior else channel,
            social=prior.social if prior else str(data.get('social') or ''),
            customer_hold=prior.customer_hold if prior else hold,
            customer_hold_note=prior.customer_hold_note if prior else str(data.get('customer_hold_note') or ''),
            pickup_confirmed=prior.pickup_confirmed if prior else delivered,
            pickup_reason=prior.pickup_reason if prior else '',
            pickup_image=prior.pickup_image if prior else None,
            pickup_method=prior.pickup_method if prior else 'store',
            pickup_fee_payer=prior.pickup_fee_payer if prior else 'shop',
            pickup_fee_shop=prior.pickup_fee_shop if prior else 0,
            pickup_fee_customer=prior.pickup_fee_customer if prior else 0,
            pickup_fee_total=prior.pickup_fee_total if prior else 0,
            pickup_receiver_name=prior.pickup_receiver_name if prior else '',
            pickup_receiver_phone=prior.pickup_receiver_phone if prior else '',
            pickup_receiver_address=prior.pickup_receiver_address if prior else '',
            pickup_employee_id=prior.pickup_employee_id if prior else '',
            pickup_employee_name=prior.pickup_employee_name if prior else '',
            pickup_confirmed_by=prior.pickup_confirmed_by if prior else '',
            pickup_confirmed_at=prior.pickup_confirmed_at if prior else None,
            wedding=prior.wedding if prior else wedding,
            wedding_date=prior.wedding_date if prior else _date(data.get('NgayCuoi')),
            wedding_note=prior.wedding_note if prior else str(data.get('note') or ''),
            wedding_photo_requested=prior.wedding_photo_requested if prior else None,
            wedding_photo_reason=prior.wedding_photo_reason if prior else '',
            source_status=str(src.get('Status') or ''), source_deleted=str(src.get('IsDel') or '0') != '0',
            updated_by=prior.updated_by if prior else 'import',
        )
        objects.append(obj)
    return objects


def _upsert_source(rows, target='kk'):
    """Refresh only classified source orders; never import ordinary store bills."""
    objects=_source_objects(rows,target=target)
    if objects:
        options={'update_conflicts':True,'update_fields':[
            'bill_code','trn_date','trn_time','customer_id','customer_name','phone','address','employee_id','employee_name','total','source_status','source_deleted']}
        if connection.features.supports_update_conflicts_with_target:options['unique_fields']=['trn_id']
        with transaction.atomic():
            MobileOrderMetadata.objects.bulk_create(objects,**options)
            from .mobile_order_items import sync_items
            sync_items([obj.trn_id for obj in objects],target=target)
    return len(objects)


def _date(value):
    try: return dt.date.fromisoformat(str(value or '')[:10])
    except (ValueError, TypeError): return None


def _sync_projection(start, end, *, target='kk'):
    """Import by day and bounded batches; repeat safely without changing local metadata."""
    start=max(start,START_DATE); total=0
    day=start
    while day<=end:
        next_day=day+dt.timedelta(days=1)
        last=''
        while True:
            sql=('SELECT TOP 500 '+','.join('b.'+c for c in SOURCE_COLS)+
                 ' FROM TRN_RT_BUYSELL b WHERE b.TrnDate>=? AND b.TrnDate<? AND b.TrnID>? ORDER BY b.TrnID')
            rows=gateway.pmv_read(sql,(str(day),str(next_day),last),target=target,tag='mobile-order-sync',audit=False)
            if not rows:break
            total+=_upsert_source(rows,target=target) or 0
            last=str(rows[-1]['TrnID'])
            if len(rows)<500:break
        day=next_day
    return total


def sync_range(start, end):
    """Public helper for the checked-out mobile retail order annotations."""
    return _sync_projection(start,end)


def _actor(request):
    employee = request.session.get('mobile_employee') or {}
    user=request.user
    return employee.get('full_name') or (user.get_full_name() or user.username if user.is_authenticated else 'mobile')


def _require_pickup_ack(request):
    if request.POST.get('pickup_ack') != '1':
        raise ValueError('Cần xác nhận tên nhân viên trước khi lưu thông tin khách gửi.')


def can_reverse_pickup(request):
    """Web logins and the verified MR GIANG mobile administrator may reopen pickup."""
    from .models import MobileEmployeeIdentity
    if not request.user.is_authenticated:return False
    if getattr(request,'khbl_mobile_admin',False):return True
    return not MobileEmployeeIdentity.objects.filter(user_id=request.user.pk,mobile_only=True).exists()


def _require_pickup_edit(request,row):
    if row.pickup_confirmed and not can_reverse_pickup(request):
        raise ValueError('Phiếu đã giao. Nhân viên không được cập nhật lại giao nhận; liên hệ tài khoản web hoặc MR GIANG.')


def _pickup_employees():
    from .models import MobileEmployeeIdentity
    return [{'id':str(identity.employee_id),'name':identity.user.get_full_name() or identity.user.username}
            for identity in MobileEmployeeIdentity.objects.filter(enabled=True,user__is_active=True)
            .select_related('user').order_by('user__first_name','employee_id')]


def _pickup_delivery_context(request,row):
    posted=request.POST if request.method=='POST' and 'confirmed' in request.POST else {}
    return {'pickup_methods':PICKUP_METHODS.items(),'pickup_employees':_pickup_employees(),
            'pickup_method_value':posted.get('pickup_method',row.pickup_method),
            'pickup_employee_value':posted.get('pickup_employee_id',row.pickup_employee_id),
            **{field+'_value':posted.get(field,getattr(row,field)) for field in
               ('pickup_fee_shop','pickup_fee_customer','pickup_receiver_name','pickup_receiver_phone','pickup_receiver_address')}}


def _shipping_money(value):
    import re
    raw=str(value or '0').strip()
    if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:[.,][0-9]{3})+)',raw):
        raise ValueError('Phí giao hàng phải là số tiền nguyên, không âm.')
    money=Decimal(raw.replace('.','').replace(',',''))
    if money>Decimal('999999999999999999'):raise ValueError('Phí giao hàng vượt giới hạn lưu trữ.')
    return money


def _apply_pickup_delivery(request,row,confirmed):
    if not confirmed:return
    method=request.POST.get('pickup_method','store')
    if method not in PICKUP_METHODS:raise ValueError('Chọn phương thức giao hàng hợp lệ.')
    shop_fee=_shipping_money(request.POST.get('pickup_fee_shop','0'))
    customer_fee=_shipping_money(request.POST.get('pickup_fee_customer','0'))
    total_fee=shop_fee+customer_fee
    if total_fee>Decimal('999999999999999999'):raise ValueError('Tổng phí giao hàng vượt giới hạn lưu trữ.')
    employee_id=employee_name=''
    if method=='employee':
        employee_id=request.POST.get('pickup_employee_id','')
        employee=next((entry for entry in _pickup_employees() if entry['id']==employee_id),None)
        if not employee:raise ValueError('Chọn nhân viên giao hàng đang hoạt động.')
        employee_name=employee['name']
    receiver_name=receiver_phone=receiver_address=''
    if method!='store':
        from .document_contacts import normalize_phone
        receiver_name=request.POST.get('pickup_receiver_name','').strip()
        receiver_phone=normalize_phone(request.POST.get('pickup_receiver_phone',''),required=True)
        receiver_address=request.POST.get('pickup_receiver_address','').strip()
        if not receiver_name or not receiver_address:raise ValueError('Nhập đủ tên, SĐT và địa chỉ người nhận.')
        if len(receiver_name)>255 or len(receiver_address)>500:raise ValueError('Thông tin người nhận quá dài.')
    row.pickup_method=method
    row.pickup_fee_shop=shop_fee;row.pickup_fee_customer=customer_fee;row.pickup_fee_total=total_fee
    row.pickup_receiver_name=receiver_name;row.pickup_receiver_phone=receiver_phone;row.pickup_receiver_address=receiver_address
    row.pickup_employee_id=employee_id;row.pickup_employee_name=employee_name


def _pickup_image(request, row):
    upload=request.FILES.get('pickup_image')
    if not upload:
        if request.POST.get('pickup_image_keep')=='1' and row.pickup_image:return bytes(row.pickup_image)
        raise ValueError('Cần chọn hoặc chụp ảnh chứng từ giao nhận trước khi xác nhận.')
    import io
    from PIL import Image, ImageOps, UnidentifiedImageError
    if upload.size>15*1024*1024:raise ValueError('Ảnh giao nhận tối đa 15 MB.')
    try:
        with Image.open(upload) as source:
            if source.width*source.height>25_000_000:raise ValueError('Ảnh giao nhận quá lớn.')
            image=ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((1920,1920))
            output=io.BytesIO();image.save(output,format='JPEG',quality=85)
            return output.getvalue()
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError):
        raise ValueError('Không đọc được ảnh. Vui lòng chọn ảnh JPEG, PNG hoặc chụp lại.') from None


@require_http_methods(['POST'])
def pickup_photo_codes(request):
    from django.http import JsonResponse
    chan(request,'CHUYEN_KHOAN','can_view')
    upload=request.FILES.get('photo')
    if not upload or upload.size>15*1024*1024:
        return JsonResponse({'error':'Ảnh tối đa 15 MB.'},status=400)
    try:
        from .photo_codes import decode_photo
        result=decode_photo(upload.read())
    except ValueError as exc:return JsonResponse({'error':str(exc)},status=400)
    except Exception:
        logging.getLogger(__name__).exception('Evidence photo code decoding unavailable')
        return JsonResponse({'error':'Chưa kiểm tra được mã trên ảnh. Vui lòng thử lại.'},status=503)
    response=JsonResponse(result);response['Cache-Control']='no-store'
    return response


@require_GET
def pickup_image(request,pk):
    from django.http import HttpResponse, Http404
    chan(request,'CHUYEN_KHOAN','can_view')
    row=get_object_or_404(MobileOrderMetadata,pk=pk,source_deleted=False)
    if not row.pickup_image:raise Http404('Chưa có ảnh giao nhận.')
    response=HttpResponse(bytes(row.pickup_image),content_type='image/jpeg')
    response['Cache-Control']='private, no-store'
    response['X-Content-Type-Options']='nosniff'
    return response


def _set_pickup_status(row, confirmed, reason, actor):
    was_confirmed=row.pickup_confirmed
    row.pickup_confirmed=confirmed
    row.customer_hold=not confirmed
    row.pickup_reason=reason
    if confirmed and not was_confirmed:
        row.pickup_confirmed_by=actor
        row.pickup_confirmed_at=timezone.now()
    elif not confirmed:
        row.pickup_confirmed_by=''
        row.pickup_confirmed_at=None


def ensure_metadata(trn_id,bill_code,*,target='kk',sync_details=True,allow_older=False,persist=True):
    """Return stored metadata or an unsaved source snapshot for the invoice popup."""
    # Desktop cho mọi ngày; các job/danh sách mobile vẫn dùng mốc ngày mặc định.
    existing=MobileOrderMetadata.objects.filter(pk=str(trn_id)).first()
    if existing:
        if existing.bill_code.strip()!=str(bill_code).strip():raise ValueError('Mã hóa đơn không khớp bản ghi MySQL.')
        return existing
    sql='SELECT '+','.join(SOURCE_COLS)+' FROM TRN_RT_BUYSELL WITH (NOLOCK) WHERE TrnID=? AND BillCode=?'
    found=gateway.pmv_read(sql,(str(trn_id),str(bill_code)),target=target,tag='mobile-order-one',audit=False,query_timeout=10)
    if len(found)!=1:raise ValueError('Không xác định được duy nhất hóa đơn nguồn.')
    objects=_source_objects(found,target=target,include_neutral=True,allow_older=allow_older)
    if not objects:raise ValueError('Chỉ quản lý thông tin đơn từ ngày 01/10/2026.')
    row=objects[0]
    if persist and is_tracked(row):save_metadata(row,sync_details=sync_details)
    return row


def apply_order_fields(row,posted,actor,*,allow_pickup_reverse=False):
    if row.pickup_confirmed and posted.get('customer_hold')=='1' and not allow_pickup_reverse:
        raise ValueError('Phiếu đã giao. Không được chuyển ngược về Đang gửi.')
    channel=posted.get('channel')
    if channel not in ('store','online'):raise ValueError('Chọn Tại tiệm hoặc Online.')
    social=posted.get('social','') if channel=='online' else ''
    if channel=='online' and social not in SOCIALS:raise ValueError('Chọn kênh social.')
    hold_note=posted.get('customer_hold_note','').strip()
    wedding_note=posted.get('wedding_note','').strip()
    if len(hold_note)>1000 or len(wedding_note)>2000:raise ValueError('Ghi chú quá dài.')
    wedding=posted.get('wedding')=='1'
    raw_date=posted.get('wedding_date','').strip()
    wedding_date=_date(raw_date) if wedding else None
    if wedding and raw_date and wedding_date is None:raise ValueError('Ngày cưới không hợp lệ.')
    row.channel=channel;row.social=social
    row.customer_hold=posted.get('customer_hold')=='1'
    row.customer_hold_note=hold_note if row.customer_hold or row.pickup_confirmed else ''
    if row.customer_hold:
        row.pickup_confirmed=False
        row.pickup_confirmed_by=''
        row.pickup_confirmed_at=None
    row.wedding=wedding;row.wedding_date=wedding_date;row.wedding_note=wedding_note if wedding else ''
    if not wedding_date:row.wedding_photo_requested=None;row.wedding_photo_reason=''
    if 'address' in posted:
        address=posted.get('address','').strip()
        if len(address)>500:raise ValueError('Địa chỉ tối đa 500 ký tự.')
        row.address=address
    if any(key in posted for key in ('address2','province_name','ward_name','region_name')):
        province=posted.get('province_name','').strip()
        ward=posted.get('ward_name','').strip()
        if bool(province)!=bool(ward):
            raise ValueError('Chọn đủ Tỉnh/TP và Xã/Phường cho địa chỉ 2 cấp.')
        address2=f'{ward}, {province}' if province and ward else posted.get('address2','').strip()
        region=posted.get('region_name','').strip()
        if len(province)>120 or len(ward)>120 or len(address2)>500:
            raise ValueError('Địa chỉ 2 cấp quá dài.')
        if region and region not in REGIONS:raise ValueError('Chọn khu vực Bắc, Trung hoặc Nam.')
        row.province_name=province;row.ward_name=ward;row.district_name=''
        row.address2=address2;row.region_name=region
        row.area_verified=bool(province and ward)
    row.updated_by=actor


def filtered_orders(params):
    """One MySQL-only selection shared by the cards and the ∑ matrices."""
    from django.db.models import Q
    tab=params.get('tab','online')
    if tab not in ('online','hold','wedding'):tab='online'
    q=params.get('q','').strip()[:100]
    # Read every saved MySQL date; START_DATE only governs source import, not filtering.
    base=MobileOrderMetadata.objects.filter(source_deleted=False).exclude(
        source_status__in=('D','VOID','CANCELLED'))
    today=timezone.localdate()
    ctx={'tab':tab,'q':q,'mobile_section':'online','social_choices':['Tất cả',*SOCIALS],
         'region_choices':REGIONS,'selected_region':params.get('region',''),
         'hold_state':'hold','wedding_filter':params.get('wedding_filter','all'),
         'selected_social':params.get('social',''),'today':today.isoformat(),
         'wedding_missing_date_count':0}
    if tab=='hold':
        # Only outstanding holds, across all dates. Ignore old all/delivered URLs.
        rows=base.filter(customer_hold=True,pickup_confirmed=False)
    else:
        start,end=dates(params)
        ctx.update(d1=start.isoformat(),d2=end.isoformat(),
                   d1_display=start.strftime('%d/%m/%Y'),d2_display=end.strftime('%d/%m/%Y'))
        rows=base.filter(trn_date__range=(start,end))
        if tab=='online':
            rows=rows.filter(channel='online')
            if ctx['selected_social'] in SOCIALS:rows=rows.filter(social=ctx['selected_social'])
        else:
            rows=rows.filter(wedding=True)
    if q:
        from .bill_code_search import bill_code_variants
        rows=rows.filter(Q(bill_code__icontains=q)|Q(bill_code__in=bill_code_variants(q))|
                         Q(phone__icontains=q)|Q(employee_name__icontains=q)|
                         Q(address__icontains=q)|Q(address2__icontains=q)|Q(province_name__icontains=q)|
                         Q(ward_name__icontains=q))
    if tab!='hold' and ctx['selected_region'] in REGIONS:rows=rows.filter(region_name=ctx['selected_region'])
    ctx['sort']='oldest' if params.get('sort')=='oldest' else 'newest'
    if tab=='wedding':
        ctx['wedding_missing_date_count']=rows.filter(wedding_date__isnull=True).count()
        if ctx['wedding_filter']=='photo':rows=rows.filter(wedding_date__isnull=False,wedding_photo_requested=True)
        elif ctx['wedding_filter']=='not_photo':rows=rows.filter(wedding_date__isnull=False,wedding_photo_requested=False)
    return rows,base,ctx


@require_GET
def index(request):
    chan(request,'CHUYEN_KHOAN')
    ctx={'tab':request.GET.get('tab','online'),'mobile_section':'online'}
    try:
        rows,base,ctx=filtered_orders(request.GET)
        ctx['can_reverse_pickup']=can_reverse_pickup(request)
        from django.core import signing
        import uuid
        ctx['filter_scan_nonce']=uuid.uuid4().hex
        ctx['filter_scan_token']=signing.dumps({'nonce':ctx['filter_scan_nonce']},salt='mobile-filter-scan')
        rows=rows.order_by('trn_date','trn_time','trn_id') if ctx['sort']=='oldest' else rows.order_by('-trn_date','-trn_time','-trn_id')
        ctx['online_count']=base.filter(channel='online').count()
        ctx['wedding_count']=base.filter(wedding=True).count()
        ctx['hold_count']=base.filter(customer_hold=True,pickup_confirmed=False).count()
        ctx['count']=rows.count();ctx['total']=rows.aggregate(value=Sum('total'))['value'] or Decimal(0)
        from django.db.models import BooleanField, Case, Value, When
        cards=rows.defer('pickup_image').annotate(has_pickup_image=Case(
            When(pickup_image__isnull=False,then=Value(True)),default=Value(False),output_field=BooleanField()))
        ctx['page']=Paginator(cards,100).get_page(request.GET.get('page'))
        ctx['query']=_filter_query(ctx)
    except Exception as exc:
        logging.getLogger(__name__).exception('Mobile order list unavailable')
        ctx['error']=str(exc) if isinstance(exc,ValueError) else 'Chưa đọc được dữ liệu đơn. Vui lòng thử lại.'
    return render(request,'pos/_mobile_online.html' if request.headers.get('HX-Request') else 'pos/mobile_online.html',ctx)


@require_GET
def pickup_image_popup(request,pk):
    chan(request,'CHUYEN_KHOAN','can_view')
    row=get_object_or_404(MobileOrderMetadata.objects.defer('pickup_image'),pk=pk,
                         source_deleted=False,pickup_image__isnull=False)
    return render(request,'pos/_mobile_pickup_image_popup.html',{'row':row})


@require_http_methods(['GET','POST'])
def detail(request, pk):
    chan(request,'CHUYEN_KHOAN','can_edit' if request.method=='POST' else 'can_view')
    order=get_object_or_404(MobileOrderMetadata,pk=pk,source_deleted=False)
    from django.core import signing
    from apps.pmv.client import PmvClient
    from . import customer as C, customer_bridge as bridge
    import uuid
    ctx={'order':order,'totals':order.items.aggregate(quantity=Sum('quantity'),amount=Sum('sell_amount')),
         'items':order.items.order_by('line_no'),
         'kk_address':order.address,'can_update_address':False,
         'pickup_method_label':PICKUP_METHODS.get(order.pickup_method,'Tại tiệm')}
    client=PmvClient(target='kk',tag='mobile-order-address:'+str(request.user.pk))
    salt='mobile-order-address'
    try:
        if request.method=='POST':
            if not bridge.mobile_order_address_allowed(request):
                raise PermissionError('Chưa có quyền cập nhật địa chỉ trên phiếu mobile.')
            signed=request.POST.get('address_token','')
            payload=signing.loads(signed,salt=salt,max_age=1800)
            if (payload['order_id'],payload['customer_id'],payload['address'])!=(
                    str(order.pk),order.customer_id,order.address2.strip()):
                raise ValueError('Khách hoặc địa chỉ mới đã thay đổi. Đóng và mở lại phiếu.')
            ctx['address_token']=signed
            if not _can_update_address(payload.get('source_address',''),payload['address']):
                raise ValueError('Địa chỉ KK đã có đầy đủ địa chỉ mới; không cần cập nhật.')
            result=bridge.save_mobile_order_address(request,order,signed)
            if result.get('complete') is not True:
                raise ValueError(' · '.join(result.get('errors') or ['Chưa xác nhận cập nhật hoàn tất.']))
            current=C._current(client,order.customer_id)
            if not current or (current.get('Address') or '').strip()!=payload['address']:
                raise ValueError('Chưa đọc lại được địa chỉ mới trên KK. Đóng và mở lại để kiểm tra.')
            MobileOrderMetadata.objects.filter(customer_id=order.customer_id).update(address=payload['address'])
            order.address=payload['address'];ctx['kk_address']=payload['address']
            ctx['message']='Đã cập nhật địa chỉ mới lên KK.'
        elif order.customer_id:
            current=C._current(client,order.customer_id)
            if not current:raise ValueError('Không tìm thấy hồ sơ khách trên KK.')
            order.customer_name=current.get('CustName') or order.customer_name
            order.phone=current.get('Phone') or order.phone
            ctx['kk_address']=current.get('Address') or ''
            if _can_update_address(ctx['kk_address'],order.address2) and bridge.mobile_order_address_allowed(request):
                ctx['address_token']=signing.dumps({'user_id':request.user.pk,'order_id':str(order.pk),
                    'customer_id':order.customer_id,'address':order.address2.strip(),
                    'source_address':ctx['kk_address'],
                    'token':uuid.uuid4().hex,'version':bridge.version(current)},salt=salt)
                ctx['can_update_address']=True
    except Exception as exc:
        logging.getLogger(__name__).exception('Mobile order address unavailable')
        ctx['error']=str(exc) if isinstance(exc,(ValueError,PermissionError)) else 'Chưa kết nối được KK. Đóng và mở lại phiếu để kiểm tra địa chỉ.'
    ctx['show_new_address']=bool(order.address2.strip()) and _can_update_address(ctx['kk_address'],order.address2)
    return render(request,'pos/_mobile_online_detail.html',ctx)


def _address_relation(address,address2):
    """Compare whole address words, ignoring casing, punctuation and extra spaces."""
    import re
    import unicodedata
    def normalize(value):
        value=unicodedata.normalize('NFC',str(value or '')).casefold()
        return ' '.join(re.sub(r'[^\w\s]|_', ' ',value).split())
    original,new=normalize(address),normalize(address2)
    if original==new:return 'same'
    if new and (' '+new+' ') in (' '+original+' '):return 'child'
    return 'different'


def _can_update_address(address,address2):
    """Keep a more detailed KK address; allow replacing missing or incomplete data."""
    if not str(address2 or '').strip():return False
    relation=_address_relation(address,address2)
    if relation=='same':return False
    if len(str(address or '').strip())<10:return True
    return relation=='different'


def _filter_query(filters):
    """Canonical filters shared by paging, popup statistics and Excel export."""
    from urllib.parse import urlencode
    query={'tab':filters['tab'],'sort':filters['sort'],'q':filters['q']}
    if filters['tab']=='hold':
        query['hold_state']=filters['hold_state']
    else:
        query.update(d1=filters['d1'],d2=filters['d2'],region=filters['selected_region'])
        if filters['tab']=='online':query['social']=filters['selected_social']
        else:query['wedding_filter']=filters['wedding_filter']
    return urlencode(query)


def _stats_month(params):
    value=str(params.get('month') or timezone.localdate().isoformat()[:7]).strip()
    try:
        if len(value)!=7 or value[4]!='-' or not (value[:4]+value[5:]).isascii() or not (value[:4]+value[5:]).isdigit():
            raise ValueError
        year,month=int(value[:4]),int(value[5:])
        start=dt.date(year,month,1)
        end=dt.date(year,month,calendar.monthrange(year,month)[1])
    except (TypeError,ValueError):
        raise ValueError('Tháng thống kê không hợp lệ. Chọn tháng theo dạng YYYY-MM.') from None
    previous=(start-dt.timedelta(days=1)).isoformat()[:7] if start>dt.date.min else ''
    following=(end+dt.timedelta(days=1)).isoformat()[:7] if end<dt.date.max else ''
    return value,start,end,previous,following


def _stats_context(params):
    from urllib.parse import parse_qsl, urlencode
    from .mobile_order_items import tab_matrices
    month,start,end,previous,following=_stats_month(params)
    # The popup has its own full-month scope; preserve the parent tab's other filters.
    selected={key:value for key,value in params.items()}
    selected.update(d1=start.isoformat(),d2=end.isoformat())
    orders,_,filters=filtered_orders(selected)
    if filters['tab']=='hold':
        # Only the report is monthly; the main outstanding-hold list remains all-time.
        orders=orders.filter(trn_date__range=(start,end))
    filters.update(d1=start.isoformat(),d2=end.isoformat(),
                   d1_display=start.strftime('%d/%m/%Y'),d2_display=end.strftime('%d/%m/%Y'))
    query=dict(parse_qsl(_filter_query(filters),keep_blank_values=True))
    query['month']=month
    hidden=[{'name':key,'value':value} for key,value in query.items() if key not in ('month','d1','d2')]
    return {**filters,**tab_matrices(orders),'period_start':start,'period_end':end,
            'stats_month':month,'stats_previous_month':previous,'stats_next_month':following,
            'stats_hidden_filters':hidden,'query':urlencode(query),
            'tab_name':{'online':'Đơn online','wedding':'Đơn cưới','hold':'Khách gửi'}[filters['tab']]}


@require_GET
def stats(request):
    chan(request,'CHUYEN_KHOAN','can_view')
    try:
        ctx=_stats_context(request.GET)
    except ValueError as exc:
        ctx={'error':str(exc),'tab_name':'Đơn online'}
    return render(request,'pos/_mobile_online_stats.html',ctx)


@require_GET
def stats_excel(request):
    from django.http import FileResponse, JsonResponse
    chan(request,'CHUYEN_KHOAN','can_view')
    try:
        from .mobile_order_export import statistics_xlsx, XLSX_TYPE
        report=_stats_context(request.GET)
        output,filename=statistics_xlsx(report,timezone.localtime())
    except ValueError as exc:
        return JsonResponse({'error':str(exc)},status=400)
    except Exception:
        logging.getLogger(__name__).exception('Mobile statistics Excel export unavailable')
        return JsonResponse({'error':'Chưa tạo được file Excel. Vui lòng thử lại.'},status=503)
    response=FileResponse(output,as_attachment=True,filename=filename,content_type=XLSX_TYPE)
    response['Cache-Control']='private, no-store'
    response['X-Content-Type-Options']='nosniff'
    return response


@require_http_methods(['GET','POST'])
def update(request, pk):
    chan(request,'CHUYEN_KHOAN','can_edit' if request.method=='POST' else 'can_view')
    row = get_object_or_404(MobileOrderMetadata,pk=pk,source_deleted=False)
    ctx={'row':row,'social_choices':SOCIALS,**area_choices(),'actor_name':_actor(request),
         'photo_only':request.GET.get('mode')=='wedding-photo',
         'pickup_only':request.GET.get('mode')=='pickup'}
    if request.method=='POST':
        try:
            mode=request.POST.get('mode','order')
            with transaction.atomic():
                row=MobileOrderMetadata.objects.select_for_update().get(pk=pk)
                if mode=='wedding-photo':
                    if row.wedding_date is None: raise ValueError('Phiếu chưa có ngày cưới nên không áp dụng xin hình cưới.')
                    value=request.POST.get('requested')
                    if value not in ('0','1'): raise ValueError('Chọn đã xin hoặc chưa xin hình cưới.')
                    row.wedding_photo_requested=value=='1'; row.wedding_photo_reason=request.POST.get('reason','').strip()[:500]
                elif mode=='pickup':
                    _require_pickup_edit(request,row)
                    if not (row.customer_hold or row.pickup_confirmed):
                        raise ValueError('Phiếu không thuộc danh sách khách gửi.')
                    value=request.POST.get('confirmed')
                    if value not in ('0','1'): raise ValueError('Chọn trạng thái giao nhận.')
                    _require_pickup_ack(request)
                    _apply_pickup_delivery(request,row,value=='1')
                    row.pickup_image=_pickup_image(request,row)
                    _set_pickup_status(row,value=='1',request.POST.get('reason','').strip()[:500],_actor(request))
                else:
                    if row.customer_hold or row.pickup_confirmed or request.POST.get('customer_hold')=='1':
                        _require_pickup_ack(request)
                    apply_order_fields(row,request.POST,_actor(request),allow_pickup_reverse=can_reverse_pickup(request))
                row.updated_by=_actor(request);save_metadata(row)
            return render(request,'pos/_mobile_online_saved.html')
        except ValueError as exc: ctx['error']=str(exc)
    ctx['pickup_locked']=row.pickup_confirmed and not can_reverse_pickup(request)
    ctx.update(_pickup_delivery_context(request,row))
    return render(request,'pos/_mobile_online_update.html',ctx)


@require_http_methods(['GET','POST'])
def pickup(request,pk):
    chan(request,'CHUYEN_KHOAN','can_edit' if request.method=='POST' else 'can_view')
    row=get_object_or_404(MobileOrderMetadata,pk=pk,source_deleted=False)
    ctx={'row':row,'social_choices':SOCIALS,**area_choices(),'pickup_only':True,
         'actor_name':_actor(request)}
    if request.method=='POST':
        try:
            value=request.POST.get('confirmed')
            if value not in ('0','1'):raise ValueError('Chọn trạng thái giao nhận.')
            _require_pickup_ack(request)
            with transaction.atomic():
                row=MobileOrderMetadata.objects.select_for_update().get(pk=pk)
                _require_pickup_edit(request,row)
                if not (row.customer_hold or row.pickup_confirmed):raise ValueError('Phiếu không thuộc danh sách khách gửi.')
                _apply_pickup_delivery(request,row,value=='1')
                row.pickup_image=_pickup_image(request,row)
                _set_pickup_status(row,value=='1',request.POST.get('reason','').strip()[:500],_actor(request))
                row.updated_by=_actor(request)
                row.save(update_fields=['pickup_confirmed','customer_hold','pickup_reason','pickup_image',
                                        'pickup_method','pickup_fee_payer','pickup_employee_id','pickup_employee_name',
                                        'pickup_fee_shop','pickup_fee_customer','pickup_fee_total',
                                        'pickup_receiver_name','pickup_receiver_phone','pickup_receiver_address',
                                        'pickup_confirmed_by','pickup_confirmed_at','updated_by','updated_at'])
            return render(request,'pos/_mobile_online_saved.html')
        except ValueError as exc:ctx['error']=str(exc)
    ctx['pickup_locked']=row.pickup_confirmed and not can_reverse_pickup(request)
    ctx.update(_pickup_delivery_context(request,row))
    return render(request,'pos/_mobile_online_update.html',ctx)


def save_checkout_metadata(g, trn_id, bill_code, *, target='kk'):
    """Attach cart-staged order info after successful invoice creation, MySQL only."""
    info=g.get('mobile_order_info')
    if not info:return
    if not (info.get('channel')=='online' or info.get('wedding') or info.get('customer_hold')):
        prior=MobileOrderMetadata.objects.filter(pk=str(trn_id)).first()
        if prior:
            prior.channel='store';prior.social='';prior.wedding=False;prior.wedding_date=None
            prior.wedding_note='';prior.customer_hold=False;prior.customer_hold_note=''
            save_metadata(prior)
        return
    cols=','.join(SOURCE_COLS)
    found=gateway.pmv_read(f'SELECT {cols} FROM TRN_RT_BUYSELL WHERE TrnID=? AND BillCode=?',(str(trn_id),str(bill_code)),target=target,tag='mobile-order-after-checkout',audit=False)
    if len(found)!=1:raise ValueError('Không tìm thấy hóa đơn mới để lưu thông tin đơn.')
    objects=_source_objects(found,target=target,include_neutral=True)
    if not objects:raise ValueError('Chỉ quản lý thông tin đơn từ ngày 01/10/2026.')
    row=objects[0]
    row.channel=info.get('channel','store');row.social=info.get('social','')
    row.customer_hold=bool(info.get('customer_hold'))
    row.customer_hold_note=info.get('customer_hold_note','') if row.customer_hold else ''
    row.wedding=bool(info.get('wedding'));row.wedding_date=_date(info.get('wedding_date'))
    row.wedding_note=info.get('wedding_note','');row.updated_by='checkout'
    for key in ('address','address2','region_name','province_name','ward_name'):
        if key in info:setattr(row,key,info[key])
    if any(key in info for key in ('address2','region_name','province_name','ward_name')):
        row.district_name='';row.area_verified=bool(row.province_name and row.ward_name)
    save_metadata(row)
