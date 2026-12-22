"""Quét phiếu: checked lấy/ghi duy nhất T_PRODUCT.PCheck qua gateway."""
import hashlib
import json
import logging
import uuid
from django.db import transaction
from django.utils import timezone
from decimal import Decimal
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET,require_POST
from apps.pmv.client import PmvClient
from . import deposits as D, deposit_orders as O
from .deposit_models import DepositEvent, DepositStockCheck
from apps.pmv import gateway as G

log=logging.getLogger(__name__)

def valid_code(code):
    return 2<=len(code)<=20 and not any(c.isspace() for c in code)


def item_payload(item):
    fields=('TrnDTID','ProductDesc','GoldCode','SL','Size','Notes')
    identity={k:item.get(k) for k in fields}
    key=hashlib.sha256(json.dumps(identity,sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()
    info=O.item_info(item)
    return {'key':key,'code':info.get('ProductCode') or 'Khách đặt','name':info.get('ProductDesc') or '',
            'gold':info.get('GoldCode') or '', 'size':info.get('Size') or '', 'quantity':str(info.get('SL') or 1),
            'checkable':info.get('Mode')=='stock' and bool(info.get('ProductCode'))}


def receipt_signature(items):
    normalized=[]
    for raw in items:
        item=raw if 'checkable' in raw and 'code' in raw else item_payload(raw)
        normalized.append((item['code'].strip().casefold(),item['name'],item.get('gold',''),str(item.get('size') or ''),format(Decimal(item.get('quantity') or 1).normalize(),'f')))
    return hashlib.sha256(json.dumps(sorted(normalized),ensure_ascii=False).encode()).hexdigest()


def annotate_receipt_checks(rows,target):
    checks={s.trn_id:s.checks for s in DepositStockCheck.objects.filter(target=target,trn_id__in=[r['TrnID'] for r in rows])} if target=='kk' else {}
    for row in rows:
        saved=checks.get(row['TrnID'],{})
        row['receipt_checked']=bool(saved.get('receipt_checked') and saved.get('signature')==receipt_signature(row.get('items',[])))
    return rows


def invalidate_receipt_checks(ids,codes):
    changed={code.casefold() for code in codes}
    with transaction.atomic():
        invalidated=[]
        now=timezone.now()
        for record in DepositStockCheck.objects.select_for_update().filter(target='kk',checks__receipt_checked=True):
            if record.trn_id in ids or changed.intersection(str(code).casefold() for code in record.checks.get('codes',[])):
                record.checks={**record.checks,'receipt_checked':False}
                record.updated_at=now
                invalidated.append(record)
        if invalidated:
            DepositStockCheck.objects.bulk_update(invalidated,['checks','updated_at'],batch_size=200)


def checked_receipts(c):
    raw=c.query('SELECT TOP 100001 d.TrnID,d.TrnDTID,d.ProductDesc,d.GoldCode,d.SL,d.Size,d.Notes,k.CustName '
                'FROM TRN_DATCOC_DT d WITH (NOLOCK) JOIN TRN_DATCOC h WITH (NOLOCK) ON h.TrnID=d.TrnID '
                'LEFT JOIN I_CUSTOMER k WITH (NOLOCK) ON k.CustID=h.CustID ORDER BY h.TrnDate DESC,d.TrnID,d.TrnDTID')
    if len(raw)>100000:raise ValueError('Chi tiết vượt phạm vi tải trực tiếp; không trả danh sách thiếu.')
    prepared=[(r,item_payload(r)) for r in raw]
    codes=sorted({i['code'] for _,i in prepared if i['checkable']})
    checked=set()
    for start in range(0,len(codes),500):
        batch=codes[start:start+500]
        rows=c.query("SELECT ProductCode FROM T_PRODUCT WITH (NOLOCK) WHERE PCheck='X' AND ProductCode IN ("+','.join('?' for _ in batch)+')',tuple(batch))
        checked.update(str(p['ProductCode']).strip().casefold() for p in rows)
    grouped={}
    all_items={}
    for raw_item,item in prepared:
        all_items.setdefault(raw_item['TrnID'],[]).append(item)
        if not item['checkable'] or item['code'].casefold() not in checked:continue
        item['checked']=True
        row=grouped.setdefault(raw_item['TrnID'],{'id':raw_item['TrnID'],'customer':raw_item.get('CustName') or '', 'items':[]})
        row['items'].append(item)
    # Món đặt không có PCheck. Chỉ phục hồi nếu lần quét vẫn đúng nội dung phiếu.
    custom_ids={r['TrnID']:r.get('CustName') or '' for r,item in prepared if not item['checkable']}
    for marker in DepositStockCheck.objects.filter(target='kk',trn_id__in=custom_ids,checks__receipt_checked=True):
        items = all_items[marker.trn_id]
        if marker.checks.get('signature') != receipt_signature(items):
            continue
        if any(i['checkable'] and not i.get('checked') for i in items):
            continue
        grouped[marker.trn_id] = {'id':marker.trn_id,'customer':custom_ids[marker.trn_id],'items':items}
    return list(grouped.values())

@require_GET
def restore(request):
    D.authorize(request)
    try:
        return JsonResponse({'receipts':checked_receipts(PmvClient('kk',tag='deposit-check-restore'))})
    except Exception:
        log.exception('Không tải lại được danh sách PCheck')
        return JsonResponse({'error':'Không tải lại được danh sách đã kiểm từ KK. Vui lòng mở lại popup.'},status=503)


def receipt(c,code,read_flags=True):
    h=D.header(c,code,contact=False)
    if not h:return None
    raw=c.query('SELECT TrnDTID,ProductDesc,GoldCode,SL,Size,Notes FROM TRN_DATCOC_DT WITH (NOLOCK) WHERE TrnID=? ORDER BY TrnDTID',(h['TrnID'],))
    items=[item_payload(item) for item in raw]
    codes=sorted({i['code'] for i in items if i['checkable']}) if read_flags else []
    actual={}
    for start in range(0,len(codes),500):
        batch=codes[start:start+500]
        for p in c.query('SELECT ProductCode,PCheck FROM T_PRODUCT WITH (NOLOCK) WHERE ProductCode IN ('+','.join('?' for _ in batch)+')',tuple(batch)):
            actual[str(p['ProductCode']).strip().casefold()]=p.get('PCheck')
    for item in items:item['checked']=item['checkable'] and actual.get(item['code'].casefold())=='X'
    return {'id':h['TrnID'],'customer':h.get('CustName') or '', 'items':items}

def audit(request,trn_id,action,data):
    DepositEvent.objects.create(target='kk',trn_id=trn_id,action=action,username=request.user.username,data=data,token=uuid.uuid4().hex)

@require_GET
def popup(request):
    D.authorize(request)
    from .deposit_editor import held_products
    samples=sorted(held_products('kk'),key=lambda s:(not s['due'],s['code']))
    return render(request,'pos/_dat_coc_stock_check.html',{'can_check':D.allowed(request.user,'can_edit'),'sample_inventory':samples})

@require_GET
def lookup(request):
    D.authorize(request)
    code=request.GET.get('code','').strip()
    if not valid_code(code):return JsonResponse({'error':'Quét hoặc nhập mã phiếu đặt hợp lệ.'},status=400)
    try:
        row=receipt(PmvClient('kk',tag='deposit-check-read'),code)
        if not row:return JsonResponse({'error':'Không tìm thấy mã phiếu đặt.'},status=404)
        return JsonResponse({'receipt':row})
    except Exception:
        log.exception('Không đọc được phiếu kiểm hàng')
        return JsonResponse({'error':'Không tải được phiếu. Vui lòng thử lại.'},status=503)

@require_POST
def update(request):
    D.authorize(request,'can_edit')
    action=request.POST.get('action','check')
    code=request.POST.get('code','').strip()
    try:
        if action=='check':
            if not valid_code(code):return JsonResponse({'error':'Quét hoặc nhập mã phiếu đặt hợp lệ.'},status=400)
            row=receipt(PmvClient('kk',tag='deposit-check-receipt'),code,False)
            if not row:return JsonResponse({'error':'Không tìm thấy mã phiếu đặt.'},status=404)
            if not row['items']:return JsonResponse({'error':'Phiếu chưa có món để kiểm.'},status=400)
            codes=[i['code'] for i in row['items'] if i['checkable']]
            actual=G.pmv_product_pcheck(codes,'X',target='kk')
            actual={code.casefold():value for code,value in actual.items()}
            for item in row['items']:item['checked']=item['checkable'] and actual.get(item['code'].casefold())=='X'
            if any(i['checkable'] and not i['checked'] for i in row['items']):raise ValueError('Chưa xác minh đủ mã hàng trên KK; chưa đánh dấu phiếu đã kiểm.')
            with transaction.atomic():
                audit(request,row['id'],'stock_check',{'codes':codes,'source':'KK.PCheck','receipt_checked':True})
                DepositStockCheck.objects.update_or_create(target='kk',trn_id=row['id'],defaults={'checks':{'receipt_checked':True,'signature':receipt_signature(row['items']),'codes':codes,'checked_at':timezone.now().isoformat()}})
            return JsonResponse({'receipt':row})
        if action not in ('remove','clear'):return JsonResponse({'error':'Thao tác không hợp lệ.'},status=400)
        selected=[]
        if action=='clear':
            if 'items' not in request.POST:return JsonResponse({'error':'Tải lại trang rồi mở Kiểm hàng để cập nhật Clear All.'},status=409)
            try:selected=json.loads(request.POST.get('items','[]'))
            except (ValueError,TypeError):return JsonResponse({'error':'Danh sách mã kiểm không hợp lệ.'},status=400)
            if not isinstance(selected,list) or len(selected)>10000 or any(not isinstance(i,dict) or not isinstance(i.get('receipt'),str) or not valid_code(i['receipt']) or not isinstance(i.get('code'),str) or not i['code'].strip() or len(i['code'])>100 for i in selected):
                return JsonResponse({'error':'Danh sách mã kiểm không hợp lệ.'},status=400)
            ids=sorted({i['receipt'] for i in selected})
        else:ids=[code]
        if any(not valid_code(i) for i in ids):return JsonResponse({'error':'Danh sách phiếu không hợp lệ.'},status=400)
        c=PmvClient('kk',tag='deposit-check-clear')
        if action=='remove':
            row=receipt(c,code,False)
            if not row:return JsonResponse({'error':'Không tìm thấy phiếu.'},status=404)
            item=next((i for i in row['items'] if i['key']==request.POST.get('item','') and i['checkable']),None)
            if not item:return JsonResponse({'error':'Món không có mã KK hoặc đã thay đổi. Quét lại phiếu.'},status=409)
            codes=[item['code']]
        else:
            # Chỉ kiểm chứng các cặp phiếu/mã đang hiển thị; không lấy thêm mã ngoài DS.
            allowed=set()
            for start in range(0,len(ids),500):
                batch=ids[start:start+500]
                raw=c.query('SELECT TrnID,ProductDesc,Notes FROM TRN_DATCOC_DT WITH (NOLOCK) WHERE TrnID IN ('+','.join('?' for _ in batch)+')',tuple(batch))
                for raw_item in raw:
                    info=O.item_info(raw_item)
                    if info.get('Mode')=='stock' and info.get('ProductCode'):allowed.add((str(raw_item['TrnID']),info['ProductCode'].casefold()))
            if any((i['receipt'],i['code'].strip().casefold()) not in allowed for i in selected):
                return JsonResponse({'error':'Danh sách phiếu đã thay đổi. Mở lại popup để tải mã hiện tại.'},status=409)
            codes=[i['code'].strip() for i in selected]
        marker_ids=set(ids)
        if action=='clear' and 'receipts' in request.POST:
            try:extra=json.loads(request.POST['receipts'])
            except (ValueError,TypeError):return JsonResponse({'error':'Danh sách phiếu không hợp lệ.'},status=400)
            if not isinstance(extra,list) or len(extra)>10000 or any(not isinstance(pk,str) or not valid_code(pk) for pk in extra):return JsonResponse({'error':'Danh sách phiếu không hợp lệ.'},status=400)
            marker_ids.update(extra)
        G.pmv_product_pcheck(codes,None,target='kk')
        with transaction.atomic():
            invalidate_receipt_checks(marker_ids,codes)
            data={'codes':codes,'source':'KK.PCheck'} if action=='remove' else {'code_count':len(set(codes)),'source':'KK.PCheck'}
            DepositEvent.objects.bulk_create([DepositEvent(target='kk',trn_id=pk,
                action='stock_uncheck' if action=='remove' else 'stock_clear',username=request.user.username,
                data=data,token=uuid.uuid4().hex) for pk in sorted(marker_ids)],batch_size=200)
        return JsonResponse({'ok':True})
    except ValueError as exc:
        return JsonResponse({'error':str(exc)},status=409)
    except G.PmvBlocked as exc:
        return JsonResponse({'error':str(exc)},status=409)
    except Exception:
        log.exception('Không lưu được dấu kiểm hàng')
        return JsonResponse({'error':'Không lưu được trạng thái kiểm. Vui lòng thử lại.'},status=503)
