"""Thành phẩm theo dòng đặt, giữ nguyên thông tin đặt ban đầu trên PMV."""
import re
from decimal import Decimal

from . import deposit_editor as E, deposit_photos as P


def product(c, code):
    if not code or len(code)>80:
        raise ValueError('Nhập mã thành phẩm hợp lệ hoặc gỡ dòng trống.')
    rows=c.query("SELECT TOP 2 p.ProductCode,p.ProductDesc,p.GoldCode,p.TotalWeight,p.DiamondWeight,"
                 "p.RingSize,p.TaskPrice,g.WeightUnit FROM T_PRODUCT p "
                 "LEFT JOIN I_GOLD g ON g.GoldCode=p.GoldCode WHERE p.Status='I' AND p.ProductCode=?", (code,))
    if len(rows)!=1:
        raise ValueError(f'{code} không đúng hoặc không còn trong kho.')
    r=rows[0]
    unit=r.get('WeightUnit')
    weight=Decimal(str(r.get('TotalWeight') or 0))-Decimal(str(r.get('DiamondWeight') or 0))
    task=Decimal(str(r.get('TaskPrice') or 0))*1000
    if unit not in ('G','L') or weight<=0 or not r.get('GoldCode') or task<0:
        raise ValueError(f'{code} thiếu loại vàng, trọng lượng hoặc công hợp lệ.')
    return dict(ProductCode=r['ProductCode'].strip(),ProductDesc=r.get('ProductDesc') or '—',
                GoldCode=r['GoldCode'].strip(),GoldWeight=format(weight/(100 if unit=='L' else 1),'f'),
                unit='chỉ' if unit=='L' else 'g',TaskPrice=format(task,'f'),Size=str(r.get('RingSize') or ''))


def context(item,state,pk):
    return {**item,'photos':P.context(state,pk,slots=P.finished_slots(item['uid']))}


def bind(c,forms,initial,state,pk,post,progress):
    """Lấy lại dữ liệu từ kho. Trình duyệt chỉ được gửi mã và khóa dòng ảnh."""
    used=set()
    seen={str(row.get('ProductCode') or '').strip().casefold()
          for row in (f.cleaned_data if f.is_bound else f.initial for f in forms)
          if row.get('Mode')=='stock' and not row.get('DELETE')}
    errors=[]
    ready=progress=='ready' and post.get('finished_version')=='1'
    for i,f in enumerate(forms):
        old=initial[i].get('finished',[]) if i<len(initial) else []
        data=f.cleaned_data if f.is_bound else initial[i]
        if not data or data.get('DELETE'): continue
        if data.get('Mode')=='stock':
            continue
        if not ready:
            if old:data['finished']=old
            f.finished_rows=[context(p,state,pk) for p in old]
            continue
        prefix=f'finish-{i}-'
        ids=post.getlist(prefix+'id')
        codes=post.getlist(prefix+'code')
        if old and not ids and post.get(prefix+'present')!='1':
            raise ValueError('Thiếu danh sách thành phẩm. Mở lại phiếu để kiểm tra.')
        if len(ids)!=len(codes) or len(used)+len(ids)>50:
            raise ValueError('Dữ liệu thành phẩm thiếu hoặc vượt 50 mã trên phiếu.')
        f.finished_rows=[]
        items=[]
        for uid,raw in zip(ids,codes):
            if not re.fullmatch('[a-f0-9]{32}',uid) or uid in used:
                raise ValueError('Khóa dòng thành phẩm trùng hoặc không hợp lệ.')
            used.add(uid)
            code=raw.strip()
            try:
                p=dict(product(c,code),uid=uid)
                key=p['ProductCode'].casefold()
                if key in seen:raise ValueError(f'Mã {code} đã có trong phiếu.')
                seen.add(key)
                items.append(p)
            except ValueError as exc:
                p={'ProductCode':code,'uid':uid,'error':str(exc)}
                errors.append(str(exc))
            f.finished_rows.append(context(p,state,pk))
        data['finished']=items
    if errors:raise ValueError(errors[0])
    return used


def quote(items,pricing):
    result=E.calculate(items,pricing['rates'])
    if result['missing']:
        raise ValueError('Chưa có giá bán hiện tại cho '+', '.join(result['missing'])+'. Kiểm tra bảng giá trước khi lưu.')
    if result['total']>=10**15:
        raise ValueError('Tổng tạm tính vượt giới hạn của phiếu.')
    return result


def confirm_return(pricing,post,progress):
    if post.get('return_samples')!='yes' or progress not in ('ready','cancel_keep','cancel_refund','delivered'):
        return []
    samples=E.held_samples(pricing)
    for sample in samples:
        sample['status']='returned'
    E.index_samples(pricing)
    return [s['code'] for s in samples]


def save_notice(request,progress):
    if request.POST.get('return_samples') in ('no','yes'):
        return ''
    return progress
