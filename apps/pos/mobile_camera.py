"""Public, read-only product price scanner. Employee hints are not credentials."""
import logging
import re
import io
import json
import uuid
import hashlib
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_not_required, login_required
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_http_methods
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.utils.text import slugify
from django.shortcuts import redirect
from urllib.parse import urlencode
from PIL import Image, ImageOps, UnidentifiedImageError
from .models import MobileCameraPhoto


def photo_qr_text(photo):
    """Legacy API name; qr_text now contains one decoded code of any symbology."""
    if photo.qr_state=='multiple_qr':
        raise RuntimeError('Hơn 1 mã trên hình')
    return photo.qr_text or ''


def _code_fields(result):
    """One decoded instance -> RAW for all types; multiple -> no arbitrary choice."""
    from .photo_codes import classify_format
    codes=[code for code in (result or {}).get('codes',[]) if code.get('text')]
    if (result or {}).get('multiple') or (result or {}).get('detected_count',0)>1 or len(codes)>1:
        return 'multiple_qr',''
    if not codes:return 'not_detected',''
    code=codes[0];kind=code.get('kind') or classify_format(code['format'])['kind']
    state={'qr':'readable','barcode':'barcode_readable','2d':'matrix_readable'}.get(kind,'code_readable')
    return state,code['text'][:8192]


def _prepare_photo(owner,data):
    """Upload/decode/encode once. Store only JPEG/thumbnail and trusted code result."""
    from .photo_codes import decode_photo,load_photo_image
    digest=hashlib.sha256(owner['key'].encode()+b'\0'+data).hexdigest()
    key='camera-prepared:'+digest
    prepared=cache.get(key)
    if prepared is None:
        image=load_photo_image(data)
        started=time.perf_counter()
        try:result=decode_photo(image)
        except Exception:
            logger.exception('Camera photo code decoding unavailable')
            result={'codes':[],'detected_count':0,'multiple':False,'decode_error':True}
        decode_ms=(time.perf_counter()-started)*1000
        started=time.perf_counter();image.thumbnail((1920,1920))
        full=io.BytesIO();image.save(full,format='JPEG',quality=88)
        image.thumbnail((300,300));thumb=io.BytesIO();image.save(thumb,format='JPEG',quality=78)
        prepared={'owner':owner['key'],'jpeg':full.getvalue(),'thumbnail':thumb.getvalue(),
                  'result':result,'decode_ms':decode_ms,'encode_ms':(time.perf_counter()-started)*1000}
        cache.set(key,prepared,300)
    token=signing.dumps({'owner':owner['key'],'digest':digest},salt='camera-prepared')
    return prepared,token


def _prepared_from_token(owner,token):
    grant=signing.loads(token,salt='camera-prepared',max_age=300)
    if grant.get('owner')!=owner['key']:raise signing.BadSignature('Owner mismatch')
    prepared=cache.get('camera-prepared:'+str(grant.get('digest','')))
    if not prepared or prepared.get('owner')!=owner['key']:return None
    return prepared

from . import services

logger = logging.getLogger(__name__)


@login_not_required
@csrf_exempt
@require_http_methods(['GET','POST'])
def page(request):
    if request.GET.get('mode')=='filter-result':
        return filter_scan_result(request)
    if request.method!='GET':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['GET'])
    if request.GET.get('mode')=='filter':
        return filter_scan(request)
    token = request.GET.get('owner', '')
    try:
        identity = signing.loads(token, salt='camera-owner', max_age=86400)
    except signing.BadSignature:
        identity = {'key': 'guest:' + uuid.uuid4().hex, 'name': 'khach', 'employee_id': None}
        token = signing.dumps(identity, salt='camera-owner')
    response = HttpResponse(render_to_string('pos/mobile_camera.html', {
        'camera_identity': {'token': token, 'name': identity['name'], 'employee_id': identity['employee_id'], 'scope': identity['key'], 'guest': identity['key'].startswith('guest:')},
        # The public camera proxy permits this route but not arbitrary /static files.
        'capture_css':(Path(settings.BASE_DIR)/'static/css/mobile_camera_capture.css').read_text(encoding='utf-8'),
        'studio_css':(Path(settings.BASE_DIR)/'static/css/mobile_camera_studio.css').read_text(encoding='utf-8'),
        'photo_codes_js':(Path(settings.BASE_DIR)/'static/js/photo_code_image.js').read_text(encoding='utf-8'),
        'capture_js':(Path(settings.BASE_DIR)/'static/js/mobile_camera_capture.js').read_text(encoding='utf-8'),
        'live_scan_js':(Path(settings.BASE_DIR)/'static/js/mobile_camera_live.js').read_text(encoding='utf-8'),
        'camera_session_js':(Path(settings.BASE_DIR)/'static/js/camera_session.js').read_text(encoding='utf-8'),
    }))
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['Permissions-Policy'] = 'camera=(self), microphone=()'
    return response


@login_required(login_url='/banle/mobile/')
@require_GET
def launch(request):
    employee = request.session.get('mobile_employee') or {}
    employee_id = employee.get('id')
    identity = {'key': 'employee:' + str(employee_id) if employee_id else 'web:' + str(request.user.pk),
                'employee_id': employee_id, 'name': employee.get('full_name') or request.user.get_full_name() or request.user.username}
    params = {'owner': signing.dumps(identity, salt='camera-owner')}
    if request.GET.get('tab') == 'scan':
        params['tab'] = 'scan'
    return redirect('https://unopposable-parheliacal-waylon.ngrok-free.dev/banle/mobile/camera/?' + urlencode(params))


def photo_owner(request):
    token = request.headers.get('X-Camera-Owner') or request.GET.get('owner', '')
    if token:
        return signing.loads(token, salt='camera-owner', max_age=86400)
    if request.method == 'GET':
        employee = request.session.get('mobile_employee') or {}
        eid = employee.get('id')
        if eid:
            return {'key': 'employee:' + str(eid), 'employee_id': eid,
                    'name': employee.get('full_name') or request.user.get_full_name() or 'khach'}
        if request.user.is_authenticated:
            return {'key': 'web:' + str(request.user.pk), 'employee_id': None,
                    'name': request.user.get_full_name() or request.user.get_username()}
    raise signing.BadSignature('Missing owner')


PHOTO_LIFETIME = timedelta(hours=1)


def available_photos(now=None):
    now = now or timezone.now()
    return MobileCameraPhoto.objects.filter(expires_at__gt=now, created_at__gt=now-PHOTO_LIFETIME)


def purge_photos():
    return MobileCameraPhoto.objects.filter(expires_at__lte=timezone.now()).delete()[0]


def web_gallery_authorized(request, token):
    if not request.user.is_authenticated:
        return False
    try:
        grant = signing.loads(token, salt='camera-web-gallery', max_age=86400)
    except signing.BadSignature:
        return False
    module = grant.get('module')
    if grant.get('user_id') != request.user.pk or module not in {'KHACH_HANG', 'BAN_HANG', 'THAU_VAO', 'DAT_COC'}:
        return False
    from .quyen import duoc
    return duoc(request.user, module)


@login_not_required
@csrf_exempt
@require_http_methods(['GET', 'POST', 'DELETE'])
def photos(request, photo_id=None):
    gallery_token = request.headers.get('X-Camera-Gallery', '')
    web_gallery = request.method == 'GET' and bool(gallery_token)
    if web_gallery and not web_gallery_authorized(request, gallery_token):
        return JsonResponse({'error': 'Phiên web hết hạn hoặc tài khoản chưa được cấp quyền xem ảnh.'}, status=403)
    try:
        owner = None if web_gallery else photo_owner(request)
    except signing.BadSignature:
        return JsonResponse({'error': 'Phiên ảnh hết hạn. Mở Camera từ app để tiếp tục.'}, status=403)
    # The scheduler purges expired photos once per minute; reads only need the expiry filter.
    rows = available_photos()
    if not web_gallery:
        rows = rows.filter(owner_key=owner['key'])
    if photo_id:
        fields=('qr_state','qr_text') if request.GET.get('qr')=='1' else ('filename','thumbnail' if request.GET.get('thumb')=='1' else 'jpeg')
        photo = rows.only('id',*fields).filter(pk=photo_id).first()
        if photo is None:
            return JsonResponse({'error': 'Ảnh đã xóa hoặc hết hạn.'}, status=404)
        if request.method == 'GET' and request.GET.get('qr') == '1':
            if not web_gallery:
                return JsonResponse({'error': 'Không được phép đọc dữ liệu QR.'}, status=403)
            try:
                grant = signing.loads(gallery_token, salt='camera-web-gallery', max_age=86400)
            except signing.BadSignature:
                return JsonResponse({'error': 'Phiên thư viện hết hạn.'}, status=403)
            # The gallery token belongs to the page that opened the shared
            # customer form (KHACH_HANG, BAN_HANG, THAU_VAO or DAT_COC), not
            # necessarily the form's own URL. web_gallery_authorized() above
            # has already checked that module's access for this user.
            if grant.get('user_id') != request.user.pk or grant.get('module') not in {'KHACH_HANG', 'BAN_HANG', 'THAU_VAO', 'DAT_COC'}:
                return JsonResponse({'error': 'Phiên thư viện không được phép đọc QR CCCD.'}, status=403)
            try:
                raw = photo_qr_text(photo)
            except RuntimeError as exc:
                return JsonResponse({'error': str(exc)}, status=422)
            response = JsonResponse({'qr_text': raw})
            response['Cache-Control'] = 'private, no-store'
            return response
        if request.method == 'DELETE':
            photo.delete()
            return JsonResponse({'ok': True})
        if request.method != 'GET':
            return JsonResponse({'error': 'Không hỗ trợ.'}, status=405)
        response = HttpResponse(bytes(photo.thumbnail if request.GET.get('thumb') == '1' else photo.jpeg), content_type='image/jpeg')
        response['Content-Disposition'] = 'inline; filename="' + photo.filename + '"'
        response['Cache-Control'] = 'no-store'
        return response
    if request.method == 'GET':
        photo_rows = rows.only('id','filename','created_at','expires_at','qr_state','employee_name').order_by('-created_at')
        if not web_gallery:
            photo_rows = photo_rows[:40]
        photo_list = []
        for photo in photo_rows:
            item = {'id': str(photo.pk), 'filename': photo.filename, 'created_at': photo.created_at.isoformat(),
                    'expires_at': min(photo.expires_at, photo.created_at+PHOTO_LIFETIME).isoformat(), 'qr_state': photo.qr_state}
            if web_gallery:
                item['employee_name'] = photo.employee_name
            photo_list.append(item)
        response = JsonResponse({'photos': photo_list, 'total': rows.count()})
        response['Cache-Control'] = 'no-store'
        return response
    if request.method != 'POST':
        return JsonResponse({'error': 'Không hỗ trợ.'}, status=405)
    if request.POST.get('action')=='scan':
        # Sparse live-frame fallback only: no prepared JPEG/cache or database writes.
        ip_key='camera-live-ip-rate:'+request.META.get('REMOTE_ADDR','')
        if cache.add(ip_key,1,60):ip_count=1
        else:
            try:ip_count=cache.incr(ip_key)
            except ValueError:cache.set(ip_key,1,60);ip_count=1
        if ip_count>120:return JsonResponse({'error':'Quét quá nhanh. Thử lại sau một phút.'},status=429)
        key='camera-live-rate:'+owner['key']
        if cache.add(key,1,60):count=1
        else:
            try:count=cache.incr(key)
            except ValueError:cache.set(key,1,60);count=1
        if count>8:return JsonResponse({'error':'Giữ mã trong khung hoặc chọn ảnh để quét.'},status=429)
        upload=request.FILES.get('photo')
        if not upload or upload.size>2*1024*1024:
            return JsonResponse({'error':'Khung quét tối đa 2 MB.'},status=400)
        started=time.perf_counter()
        try:
            from .photo_codes import load_photo_image,decode_photo
            image=load_photo_image(upload.read())
            if max(image.size)>2000 or image.width*image.height>4_000_000:
                return JsonResponse({'error':'Khung quét quá lớn.'},status=400)
            result=decode_photo(image,budget_seconds=1.5)
        except (ValueError,UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
            return JsonResponse({'error':str(exc) or 'Không đọc được khung quét.'},status=400)
        except Exception:
            logger.exception('Live camera code decoding unavailable')
            return JsonResponse({'error':'Bộ đọc ảnh chưa sẵn sàng.'},status=503)
        response=JsonResponse(result)
        response['Cache-Control']='private, no-store'
        response['Server-Timing']=f"decode;dur={(time.perf_counter()-started)*1000:.1f}"
        return response
    started=time.perf_counter()
    try:
        token=request.POST.get('prepared','')
        if token:
            try:prepared=_prepared_from_token(owner,token)
            except signing.SignatureExpired:
                return JsonResponse({'error':'Ảnh chuẩn bị đã hết hạn.','code':'prepared_expired'},status=409)
            except signing.BadSignature:return JsonResponse({'error':'Phiên ảnh không hợp lệ. Chụp lại để tiếp tục.'},status=403)
            if prepared is None:
                return JsonResponse({'error':'Ảnh chuẩn bị đã hết hạn.','code':'prepared_expired'},status=409)
        else:
            upload=request.FILES.get('photo')
            if not upload or upload.size>15*1024*1024:
                return JsonResponse({'error':'Ảnh tối đa 15 MB.'},status=400)
            prepared,token=_prepare_photo(owner,upload.read())
    except (ValueError,UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
        return JsonResponse({'error':str(exc) or 'Không đọc được ảnh.'},status=400)
    if request.POST.get('action') in {'check','prepare'}:
        response=JsonResponse({**prepared['result'],'prepared':token})
        response['Cache-Control']='private, no-store'
        response['Server-Timing']=f"decode;dur={prepared['decode_ms']:.1f}, encode;dur={prepared['encode_ms']:.1f}"
        return response
    capture_id=request.POST.get('capture_id','')
    try:capture_id=uuid.UUID(capture_id) if capture_id else uuid.uuid4()
    except (ValueError,AttributeError):return JsonResponse({'error':'Mã ảnh không hợp lệ.'},status=400)
    if rows.count()>=40 and not rows.filter(pk=capture_id).exists():
        return JsonResponse({'error': 'Tối đa 40 ảnh trong 1 giờ. Xóa ảnh cũ để chụp tiếp.'}, status=400)
    now = timezone.now()
    name = (slugify(owner['name']).replace('-', '_') or 'khach')[:120]
    qr_state,raw=_code_fields(prepared['result'])
    db_started=time.perf_counter()
    # One capture UUID survives retries. Lock and validate ownership again at write time.
    with transaction.atomic():
        values={
            'owner_key':owner['key'],'employee_id':owner['employee_id'],'employee_name':owner['name'],
            'filename':name+timezone.localtime(now).strftime('_%H_%M_%S.jpg'),
            'jpeg':prepared['jpeg'],'thumbnail':prepared['thumbnail'],'byte_size':len(prepared['jpeg']),
            'expires_at':now+PHOTO_LIFETIME,'qr_state':qr_state,'qr_text':raw}
        photo,created=MobileCameraPhoto.objects.select_for_update().only('owner_key','filename').get_or_create(pk=capture_id,defaults=values)
        if not created:
            if photo.owner_key!=owner['key']:
                return JsonResponse({'error':'Không được phép lưu ảnh này.'},status=403)
            values['filename']=photo.filename
            for field,value in values.items():setattr(photo,field,value)
            photo.save(update_fields=list(values))
    response=JsonResponse({'ok':True,'id':str(photo.pk),'filename':photo.filename,'qr_state':qr_state})
    response['Cache-Control']='private, no-store'
    response['Server-Timing']=f"db;dur={(time.perf_counter()-db_started)*1000:.1f}, total;dur={(time.perf_counter()-started)*1000:.1f}"
    return response


@login_not_required
@require_GET
def decoder(request):
    return FileResponse(open(Path(settings.BASE_DIR) / 'static/vendor/zxing-browser-0.1.5.min.js', 'rb'), content_type='application/javascript')


@login_not_required
@require_GET
def filter_scan(request):
    from urllib.parse import urlsplit
    from django.http import HttpResponseForbidden
    try:
        grant=signing.loads(request.GET.get('token',''),salt='mobile-filter-scan',max_age=1800)
        request_id=request.GET.get('request_id','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{16,64}',request_id):raise ValueError('Invalid scan request')
        origin=request.GET.get('origin','')
        parsed=urlsplit(origin)
        if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.path or len(origin)>200:
            raise ValueError('Invalid origin')
    except (signing.BadSignature,ValueError):
        return HttpResponseForbidden('Phiên quét đã hết hạn. Mở lại bộ lọc để quét.')
    response=HttpResponse(render_to_string('pos/mobile_filter_scan.html',{
        'scanner_css':(Path(settings.BASE_DIR)/'static/css/mobile_filter_scan.css').read_text(encoding='utf-8'),
        'scanner_js':(Path(settings.BASE_DIR)/'static/js/mobile_filter_scan.js').read_text(encoding='utf-8'),
        'camera_session_js':(Path(settings.BASE_DIR)/'static/js/camera_session.js').read_text(encoding='utf-8'),
        'scan_grant':{'nonce':grant['nonce'],'origin':origin,'token':request.GET['token'],'request_id':request_id}}))
    response['Cross-Origin-Opener-Policy']='unsafe-none'
    response['Cache-Control']='no-store'
    response['Referrer-Policy']='no-referrer'
    response['Permissions-Policy']='camera=(self), microphone=()'
    return response


@login_not_required
@csrf_exempt
@require_http_methods(['GET','POST'])
def filter_scan_result(request):
    """Short-lived scan result only; the signed grant cannot read or edit orders."""
    try:
        token=request.headers.get('X-Filter-Scan-Token') or request.GET.get('token','')
        grant=signing.loads(token,salt='mobile-filter-scan',max_age=1800)
        request_id=request.GET.get('request_id','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{16,64}',request_id):raise ValueError('Invalid scan request')
        key='mobile-filter-scan:'+grant['nonce']+':'+request_id
        if request.method=='POST':
            if len(request.body)>2048:raise ValueError('Mã quá dài.')
            code=json.loads(request.body).get('code','')
            if not isinstance(code,str) or not code.strip() or len(code.strip())>100:
                raise ValueError('Mã không phù hợp bộ lọc.')
            cache.set(key,code.strip(),timeout=180)
            result={'ok':True}
        else:result={'code':cache.get(key,'')}
    except (signing.BadSignature,ValueError,TypeError,AttributeError):
        return JsonResponse({'error':'Phiên quét không hợp lệ hoặc đã hết hạn.'},status=400)
    response=JsonResponse(result);response['Cache-Control']='no-store'
    return response


@login_not_required
@require_GET
def lookup(request):
    code = request.GET.get('code', '').strip().upper()
    if not re.fullmatch(r'[A-Z0-9._-]{1,64}', code):
        return JsonResponse({'ok': False, 'error': 'Mã sản phẩm không hợp lệ.'}, status=400)
    # Limit public queries; do not use user= to authorize or write ERP data.
    key = 'camera-rate:' + request.META.get('REMOTE_ADDR', '')
    if cache.add(key, 1, 60):
        count = 1
    else:
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, 60)
            count = 1
    if count > 120:
        return JsonResponse({'ok': False, 'error': 'Tra cứu quá nhanh. Thử lại sau một phút.'}, status=429)
    try:
        result = services.quet_ma(code)
        if not result['ok']:
            response = JsonResponse({'ok': False, 'error': result['err']['desc']}, status=404)
        else:
            item = result['item']
            fields = ('code', 'name', 'gold_desc', 'section', 'tw', 'dw', 'gr', 'task', 'amount', 'unit', 'rate')
            response = JsonResponse({'ok': True, 'item': {k: item[k] for k in fields}})
    except Exception:
        logger.exception('Public camera price lookup failed')
        response = JsonResponse({'ok': False, 'error': 'Chưa kết nối được bảng giá. Vui lòng thử lại.'}, status=503)
    response['Cache-Control'] = 'no-store'
    return response
