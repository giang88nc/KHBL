"""Ảnh cũ trong gold_bill, các ô mở rộng dùng kho ảnh riêng của ĐẶT-CỌC."""
import re
import uuid
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse, Http404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

SLOTS={'sample1':'Hình mẫu 1','sample2':'Hình mẫu 2','finished1':'Thành phẩm 1','finished2':'Thành phẩm 2'}
FINISHED={'finished1':'Thành phẩm 1','finished2':'Thành phẩm 2','finished3':'Thành phẩm 3'}
SAMPLE_SLOT=re.compile(r'sample_[a-f0-9]{32}_[12]')
FINISHED_SLOT=re.compile(r'finished_[a-f0-9]{32}_[12]')


def finished_slots(uid):
    return {f'finished_{uid}_{n}':f'Ảnh thành phẩm {n}' for n in (1,2)}


def valid_slot(key):
    return key in SLOTS or key in FINISHED or SAMPLE_SLOT.fullmatch(key) or FINISHED_SLOT.fullmatch(key)


def sample_slots(uid):
    return {f'sample_{uid}_{n}':f'Ảnh mẫu {n}' for n in (1,2)}


def photo_keys(photos):
    return [key for key in ('sample1','sample2',*(k for k in photos if SAMPLE_SLOT.fullmatch(k)),*FINISHED,
                            *(k for k in photos if FINISHED_SLOT.fullmatch(k)))
            if photos.get(key)]


def removed(post):
    return [key for name,value in post.items() if name.startswith('remove_photo_') and value=='1'
            for key in [name[13:]] if valid_slot(key)]


def storage():
    return FileSystemStorage(location=Path(settings.BASE_DIR)/'media'/'datcoc')


def context(state,pk,route='pos:dat_coc_photo',*,slots=None):
    if slots is None:
        slots={**SLOTS, 'finished3':FINISHED['finished3']}
        if state:
            slots.update({k:'Ảnh mẫu' for k in photo_keys(state.photos) if SAMPLE_SLOT.fullmatch(k)})
            slots.update({k:'Ảnh thành phẩm' for k in photo_keys(state.photos) if FINISHED_SLOT.fullmatch(k)})
    return [{'key':key,'label':label,'url':reverse(route,args=[pk,key]) if pk and state and state.photos.get(key) else ''}
            for key,label in slots.items()]


def prepare(files, sample_ids=(), *, finished_ids=()):
    result={}
    slots={**SLOTS,**FINISHED}
    for uid in sample_ids:
        slots.update(sample_slots(uid))
    for uid in finished_ids:
        slots.update(finished_slots(uid))
    for slot,label in slots.items():
        upload=files.get('photo_'+slot)
        if not upload: continue
        if upload.size>10*1024*1024: raise ValueError(label+': tối đa 10 MB mỗi ảnh.')
        try:
            img=Image.open(upload)
            if img.width*img.height>25000000: raise ValueError(label+': ảnh quá lớn, chọn ảnh dưới 25 megapixel.')
            img.load(); img=ImageOps.exif_transpose(img)
            rgba=img.convert('RGBA'); img=Image.new('RGB',rgba.size,'white'); img.paste(rgba,mask=rgba.getchannel('A'))
            out=BytesIO(); img.save(out,format='JPEG',quality=88,optimize=True)
            result[slot]=out.getvalue()
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
            raise ValueError(label+': chọn ảnh JPEG, PNG hoặc WebP hợp lệ.') from exc
    return result


def retire_file(target,path):
    if path and path.startswith(target+'/orders/'):
        transaction.on_commit(lambda: storage().delete(path),robust=True)


def save(state,prepared,post,*,sync_samples=False,sync_finished=False):
    photos=dict(state.photos)
    remove={key for key in removed(post) if key in FINISHED or key in SLOTS}
    live=set()
    if sync_samples:
        live={key for line in state.pricing.get('lines',[]) for sample in line.get('samples',[])
              if sample.get('uid') for key in sample_slots(sample['uid'])}
        remove.update(live.intersection(removed(post)))
        remove.update(key for key in photos if SAMPLE_SLOT.fullmatch(key) and key not in live)
    if sync_finished:
        finished={key for line in state.pricing.get('lines',[]) for item in line.get('finished',[])
                  for key in finished_slots(item['uid'])}
        live.update(finished)
        remove.update(finished.intersection(removed(post)))
        remove.update(key for key in photos if FINISHED_SLOT.fullmatch(key) and key not in finished)
    if any(key not in SLOTS and key not in FINISHED and key not in live for key in prepared):
        raise ValueError('Ảnh không thuộc dòng mẫu trên phiếu.')
    for slot in sorted(remove | prepared.keys()):
        if not valid_slot(slot):
            raise ValueError('Ô ảnh phiếu không hợp lệ.')
        if slot in SLOTS:
            if slot in prepared:
                setattr(state, 'dc_photo_'+slot, prepared[slot])
                photos[slot]='db'
            else:
                photos.pop(slot,None)
                setattr(state, 'dc_photo_'+slot, None)
        else:
            old=photos.pop(slot,None)
            if slot in prepared:
                name=f'{state.target}/orders/{uuid.uuid4().hex}.jpg'
                photos[slot]=storage().save(name,ContentFile(prepared[slot]))
            retire_file(state.target,old)
    state.photos=photos
    state.save()


def photo_response(target,pk,slot):
    """Serve one photo after the caller has checked its own module permissions."""
    from .deposit_models import DepositOrderState
    if not valid_slot(slot): raise Http404
    fields=['photos','dc_photo_'+slot] if slot in SLOTS else ['photos']
    state=DepositOrderState.objects.filter(target=target,trn_id=pk).only(*fields).first()
    name=(state.photos if state else {}).get(slot)
    if name=='db' and slot in SLOTS:
        data=getattr(state,'dc_photo_'+slot)
        if not data: raise Http404
        response=FileResponse(BytesIO(bytes(data)),content_type='image/jpeg')
    else:
        if not name or not name.startswith(target+'/') or not storage().exists(name): raise Http404
        response=FileResponse(storage().open(name,'rb'),content_type='image/jpeg')
    response['Cache-Control']='private, no-store'
    response['X-Content-Type-Options']='nosniff'
    return response


@require_GET
def photo(request,pk,slot):
    from . import deposits as D
    from apps.pmv.client import PmvClient
    D.authorize(request)
    return photo_response(PmvClient(tag='datcoc-photo').target,pk,slot)


@require_http_methods(['GET','POST'])
def edit(request,pk):
    from django.core import signing
    from django.db import transaction
    from django.shortcuts import render
    from apps.pmv.client import PmvClient
    from . import deposits as D, deposit_operations as O
    from .deposit_application import assert_unlinked
    from .deposit_models import DepositOrderState
    D.authorize(request,'can_edit')
    c=PmvClient(tag='datcoc-photos'); h=D.header(c,pk)
    if not h: raise Http404
    state=DepositOrderState.objects.filter(target=c.target,trn_id=pk).first()
    try:
        assert_unlinked(c,pk,header=h,state=state)
    except ValueError as exc:
        return render(request,'pos/_dat_coc_action.html',{'pk':pk,'title':'Hình thành phẩm','error':str(exc)})
    stamp={'target':c.target,'id':pk,'version':state.version if state else 0}
    ctx={'pk':pk,'photos':context(state,pk,slots=FINISHED),'form':True,'title':'Hình thành phẩm',
         'token':request.POST.get('token') if request.method=='POST' else signing.dumps(stamp,salt='dc-photos')}
    if request.method=='POST':
        try:
            if signing.loads(ctx['token'] or '',salt='dc-photos',max_age=7200)!=stamp: raise ValueError('Phiếu đã đổi. Mở lại hình ảnh trước khi lưu.')
            prepared=prepare(request.FILES)
            with transaction.atomic():
                locked=DepositOrderState.objects.select_for_update().filter(target=c.target,trn_id=pk).first()
                if (locked.version if locked else 0)!=stamp['version']: raise ValueError('Phiếu vừa được cập nhật. Mở lại để lưu ảnh.')
                assert_unlinked(c,pk,state=locked)
                locked=locked or O.base_state(c,h,[D.O.item_info(r) for r in D.lines(c,pk)])
                locked.version+=1; save(locked,prepared,request.POST)
            from .deposit_messages import saved
            return saved('Đã lưu hình thành phẩm.')
        except signing.BadSignature: ctx['error']='Phiên ảnh đã hết hạn. Mở lại popup.'
        except ValueError as exc: ctx['error']=str(exc)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Không lưu được ảnh phiếu %s',pk)
            ctx['error']='Chưa lưu được hình ảnh. Kiểm tra kết nối và thử lại.'
    return render(request,'pos/_dat_coc_photo_popup.html',ctx)
