"""Popup đặt hàng: trọng lượng chỉ/gram, giá được ký và tổng tiền tính lại bằng Decimal."""
import re
import uuid
from decimal import Decimal
from apps.pmv import money as M
from django.core import signing
from django.utils import timezone
from django.core.validators import DecimalValidator
from . import services as S


def sample_product(c, code):
    """Mã ngoài kho vẫn có thể tham khảo. Chỉ mã I được giữ mới cho thợ."""
    if not code or len(code)>80:
        return None
    rows=c.query(
        "SELECT TOP 2 p.ProductCode,p.ProductDesc,p.GoldCode,p.TotalWeight,p.DiamondWeight,g.WeightUnit,p.Status "
        "FROM T_PRODUCT p LEFT JOIN I_GOLD g ON g.GoldCode=p.GoldCode WHERE p.ProductCode=?", (code,))
    if len(rows)!=1:
        return None
    row=rows[0]
    unit=row.get('WeightUnit')
    if unit not in ('L','G') or row.get('TotalWeight') is None:
        return None
    weight=Decimal(str(row['TotalWeight']))-Decimal(str(row.get('DiamondWeight') or 0))
    if unit=='L':
        weight/=100
    return {'code':str(row['ProductCode']).strip(),'name':row.get('ProductDesc') or '—',
            'in_stock':str(row.get('Status') or '').strip()=='I',
            'gold':row.get('GoldCode') or '—','weight':format(weight,'.3f').replace('.',','),
            'unit':'chỉ' if unit=='L' else 'g'}


def line_samples(line):
    if 'samples' in line:
        return line['samples']
    return [line['sample']] if line.get('sample') else []


def held_samples(pricing):
    return [s for line in (pricing or {}).get('lines',[]) for s in line_samples(line)
            if s.get('status')=='held' and s.get('code')]


def index_samples(pricing):
    """Chỉ mục tạm theo mã SP của phiếu. PCheck vẫn dành riêng cho kiểm kê."""
    codes=[s['code'] for s in held_samples(pricing)]
    if codes:
        pricing['held_codes']=codes
    else:
        pricing.pop('held_codes',None)
    return pricing


def held_products(target):
    from .deposit_models import DepositOrderState
    states=DepositOrderState.objects.filter(target=target,pricing__has_key='held_codes')
    for pk,stage,pricing in states.order_by().values_list('trn_id','fulfilment','pricing').iterator():
        for sample in held_samples(pricing):
            yield {**sample,'id':pk,'due':stage in ('ready','shipping','delivered','applied','cancelled')}


def check_sample_conflicts(target,pk,lines):
    codes={s['code'].casefold() for s in held_samples({'lines':lines})}
    if not codes: return
    for sample in held_products(target):
        if sample['id']!=pk and sample['code'].casefold() in codes:
            raise ValueError(f"Mã {sample['code']} đang giữ mẫu cho phiếu {sample['id']}. Kiểm tra trước khi giao thợ.")


def restore_samples(items, pricing):
    for item, quote in zip(items, (pricing or {}).get('lines') or []):
        if (item.get('Mode')=='new' and
                quote.get('ordered_name')==item.get('ProductDesc') and quote.get('code')==item.get('GoldCode')):
            if quote.get('finished'):item['finished']=quote['finished']
            if not line_samples(quote):continue
            item['samples']=line_samples(quote)
            item['sample']=item['samples'][0]
            item['SampleCode']=item['sample'].get('code','')


def sample_context(sample,state,pk):
    from . import deposit_photos as P
    uid=sample.get('uid') or uuid.uuid4().hex
    return {**sample,'uid':uid,'held_saved':sample.get('status')=='held',
            'photos':P.context(state,pk,slots=P.sample_slots(uid))}


def validate_samples(c, forms, state=None, pk=None):
    """Xác minh từng mẫu riêng. Mã mẫu không tham gia giá, giữ hàng bán hoặc PCheck."""
    checked={}
    used=set()
    held=set()
    saved={s['uid']:s for line in (state.pricing if state else {}).get('lines',[])
           for s in line_samples(line) if s.get('uid')}
    for form in forms:
        if 'SampleCode' in form.errors:
            continue
        data=form.cleaned_data
        if not data or data.get('DELETE') or data.get('Mode')!='new':
            continue
        post=form.data
        ids=post.getlist(form.add_prefix('SampleId'))
        codes=post.getlist(form.add_prefix('SampleCode'))
        statuses=post.getlist(form.add_prefix('SampleStatus'))
        existing=form.initial.get('samples',[])
        if not ids and not post.get('samples_version'):
            if len(existing)>1 or any(s.get('uid') for s in existing):
                data['samples']=existing
                used.update(s['uid'] for s in existing if s.get('uid'))
                form.samples=[sample_context(s,state,pk) for s in existing]
                continue
            codes=codes or [s['code'] for s in existing]
            ids=[uuid.uuid4().hex for _ in codes]
            statuses=['reference']*len(ids)
        if len(ids)!=len(codes) or len(ids)!=len(statuses):
            form.add_error('SampleCode','Thiếu dữ liệu hàng mẫu. Mở lại phiếu để kiểm tra.')
            continue
        form.samples=[]
        result=[]
        for uid,raw,status in zip(ids,codes,statuses):
            if not re.fullmatch('[a-f0-9]{32}',uid) or uid in used:
                form.add_error('SampleCode','Dòng mẫu trùng hoặc không hợp lệ.')
                continue
            used.add(uid)
            code=raw.strip()
            old=saved.get(uid,{})
            error=''
            if not code:
                product={}
            elif old.get('code')==code and (status!='held' or old.get('status')=='held'):
                product=old
            else:
                if code not in checked:
                    checked[code]=sample_product(c,code)
                product=checked[code]
                if not product:
                    error='Không xác minh được mã mẫu. Quét lại hoặc gỡ mẫu.'
            if status not in ('reference','held','returned') or (status!='reference' and not code):
                error='Nhập mã SP để ghi nhận giữ hoặc trả mẫu.'
            if len(code)>80:
                error='Mã hàng mẫu không được vượt quá 80 ký tự.'
            if old.get('status')=='held' and (status=='reference' or code!=old.get('code')):
                error='Cần xác nhận đã trả mẫu trước khi đổi mã.'
            product=product or {'code':code}
            if status=='held' and code:
                if not error and old.get('status')!='held' and not product.get('in_stock'):
                    error='Mã mẫu không còn trong kho. Chọn Tham khảo hoặc quét mã khác.'
                key=product['code'].casefold()
                if key in held: error='Mã này đã được giữ trên một dòng khác của phiếu.'
                held.add(key)
            sample={**product,'uid':uid,'status':status}
            form.samples.append({**sample_context(sample,state,pk),'held_saved':old.get('status')=='held','error':error})
            if error:
                form.add_error('SampleCode',error)
            else:
                result.append(sample)
        data['samples']=result
        if result:
            data['sample']={k:v for k,v in result[0].items() if k not in ('uid','status')}
    return used


def sample_changes(state, items, post, files):
    """Không cho xóa dấu giữ bằng cách xóa dòng hoặc đổi mã."""
    samples=[s for item in items if item and not item.get('DELETE') and item.get('Mode')=='new'
             for s in item.get('samples',[])]
    by_uid={s['uid']:s for s in samples if s.get('uid')}
    for old in held_samples(state.pricing if state else {}):
        new=by_uid.get(old['uid'])
        if not new or new['code']!=old['code'] or new['status'] not in ('held','returned'):
            raise ValueError(f"Mẫu {old['code']} đang giữ. Xác nhận Đã trả và lưu trước khi xóa.")
    from .deposit_photos import sample_slots
    for uid,sample in by_uid.items():
        if sample.get('code'): continue
        if not any('photo_'+k in files or (state and state.photos.get(k) and post.get('remove_photo_'+k)!='1')
                   for k in sample_slots(uid)):
            raise ValueError('Dòng mẫu trống. Nhập mã, thêm ảnh hoặc gỡ dòng mẫu.')
    return set(by_uid)


def keep_weight_precision(data,initial):
    data=data.copy()
    for index,old in enumerate(initial):
        prefix=f'items-{index}-'
        if data.get(prefix+'Mode')=='stock': continue
        if data.get(prefix+'GoldCode')!=old.get('GoldCode') or data.get(prefix+'Mode')!=old.get('Mode'): continue
        try:
            shown=Decimal(data.get(prefix+'GoldWeight','').replace(',','.'))
            if shown==old['GoldWeight'].quantize(Decimal('.001')):
                data[prefix+'GoldWeight']=str(old['GoldWeight'])
        except Exception: pass
    return data


def compact_data(c,post,old_lines):
    """Hàng sẵn luôn dùng thông tin kho; trường ẩn không được sửa lịch sử món cũ."""
    from . import deposit_orders as O
    data=post.copy(); errors={}
    try: count=min(max(int(post.get('items-TOTAL_FORMS',0)),0),60)
    except ValueError: count=0
    for i in range(count):
        prefix=f'items-{i}-'
        if post.get(prefix+'DELETE'): continue
        old=O.item_info(old_lines[i]) if i<len(old_lines) else {}
        data[prefix+'Notes']=old.get('Notes') or ''
        data[prefix+'SL']=str(old.get('SL') or 1)
        if post.get(prefix+'Mode')!='stock':
            data[prefix+'ProductCode']='Khách đặt'
            data[prefix+'DiamondWeight']=post.get(prefix+'DiamondWeight','0') if old else '0'
            continue
        code=post.get(prefix+'ProductCode','').strip()[:80]
        rows=c.query("SELECT p.ProductCode,p.ProductDesc,p.GoldCode,p.TotalWeight,p.DiamondWeight,p.RingSize,p.TaskPrice,g.WeightUnit "
            "FROM T_PRODUCT p WITH (NOLOCK) LEFT JOIN I_GOLD g WITH (NOLOCK) ON g.GoldCode=p.GoldCode WHERE p.Status='I' AND p.ProductCode=?",(code,))
        if len(rows)!=1:
            errors[i]='Mã không đúng hoặc hàng không còn sẵn trong kho. Quét/nhập lại mã.'; continue
        row=rows[0]; scale=Decimal(100) if row['WeightUnit']=='L' else Decimal(1)
        values={k:row[k] for k in ('ProductCode','ProductDesc','GoldCode')}
        values.update(TotalWeight=Decimal(row.get('TotalWeight') or 0)/scale,DiamondWeight=Decimal(row.get('DiamondWeight') or 0)/scale,
                      TaskPrice=Decimal(row.get('TaskPrice') or 0)*1000,Size=row.get('RingSize') or '')
        values['GoldWeight']=values['TotalWeight']-values['DiamondWeight']
        for key in ('TotalWeight','DiamondWeight','GoldWeight'): values[key]=values[key].quantize(Decimal('.00000001'))
        values['TaskPrice']=values['TaskPrice'].quantize(Decimal('.001'))
        # MoneyInput đọc chuỗi Việt ở phiên form mới.
        if post.get('money_format')=='vi': values['TaskPrice']=format(values['TaskPrice'],'f').replace('.',',')
        for key,value in values.items(): data[prefix+key]=str(value)
    return data,errors


def price_context(c,mobile=False,stored=None,*,live=None):
    gold=c.query('SELECT GoldCode,GoldDesc,WeightUnit,PriceUnit FROM I_GOLD WITH (NOLOCK) ORDER BY GoldCode')
    factor_rows=c.query('SELECT dbo.fun_GetHS() factor')
    factor=Decimal(str(factor_rows[0]['factor'])) if factor_rows and factor_rows[0].get('factor') else Decimal(1)
    mysql=S.gia_mysql()
    rounding='1000' if str(c.sys_param('QuyCachLamTronVND')).startswith('3@') else '1'
    result={}
    saved=(stored or {}).get('rates',{})
    current={}
    for g in gold:
        code=g['GoldCode']; unit='g' if g.get('WeightUnit')=='G' else 'chỉ'
        price_unit='g' if g.get('PriceUnit')=='G' else 'chỉ'
        price=mysql.get(code,{}).get('SellRate')
        rate=Decimal(str(price))*1000 if price is not None else None
        if price_unit!=unit: rate=None
        result[code]={'rate':format(rate,'f') if rate is not None else None,'unit':unit,'round_unit':rounding,
            'native_per_display':str(Decimal(1) if mobile or unit=='g' else Decimal(100)/factor),
            'name':g.get('GoldDesc') or code}
        current[code]=result[code]
        old=saved.get(code,{})
        if old.get('unit')==unit:
            rate=old.get('rate') if price_unit==unit else None
            result[code]={**result[code],'rate':format(Decimal(rate),'f') if rate is not None else None,'round_unit':old.get('round_unit',rounding)}
    now=timezone.now().isoformat()
    if live is not None:
        live.update(target=c.target,mobile=mobile,rates=current,at=now)
    payload={'target':c.target,'mobile':mobile,'rates':result,'at':(stored or {}).get('at') or now}
    return payload,signing.dumps(payload,salt='dc-pricing')


def calculate(items,rates):
    if not any(row and row.get('finished') and not row.get('DELETE') for row in items):
        return _calculate(items,rates)
    # Một dòng đặt có thể thành nhiều món thực tế, thậm chí khác loại vàng.
    # Tính từng mã đúng một lần, rồi gộp lại theo dòng gốc để giữ mẫu và ảnh.
    flat=[]
    parents=[]
    for index,row in enumerate(items):
        if not row or row.get('DELETE'): continue
        parents.append((index,row,len(flat)))
        flat.extend(row.get('finished') or [row])
    result=_calculate(flat,rates)
    details=result['lines']
    result['lines']=[]
    for index,row,start in parents:
        products=row.get('finished')
        if not products:
            result['lines'].append({**details[start],'index':index})
            continue
        parts=details[start:start+len(products)]
        def subtotal(key):
            if all(p[key] is not None for p in parts):
                return str(sum(Decimal(p[key]) for p in parts))
        line={'index':index,'code':row['GoldCode'],'ordered_name':row['ProductDesc'],'quantity':len(products),
              'finished':[{**p,'amount':d['amount']} for p,d in zip(products,parts)],
              'amount':subtotal('amount'),'gold_amount':subtotal('gold_amount'),'task':subtotal('task'),
              'gold_weight':subtotal('gold_weight') if len({p['GoldCode'] for p in products})==1 else None}
        if line_samples(row):line['samples']=line_samples(row)
        if row.get('sample'):line['sample']=row['sample']
        result['lines'].append(line)
    return result


def _calculate(items,rates):
    grouped={}; lines=[]; total=Decimal(0); gold_total=Decimal(0); tasks=Decimal(0); missing=[]
    for index,row in enumerate(items):
        if not row or row.get('DELETE'): continue
        code=row['GoldCode']; meta=rates.get(code)
        if not meta: raise ValueError('Loại vàng không còn trong bảng giá của phiên này. Mở lại phiếu.')
        quantity=Decimal(row.get('SL') or 1); weight=Decimal(row['GoldWeight'])*quantity
        task=Decimal(row.get('TaskPrice') or 0)*quantity
        rate=Decimal(meta['rate']) if meta.get('rate') is not None else None
        known=rate is not None and rate>0 or weight==0
        amount=M.round_vnd(weight*(rate or 0),quantum=meta.get('round_unit','1')) if known else None
        if not known: missing.append(code)
        subtotal=M.round_vnd(weight*(rate or 0)+task,quantum=meta.get('round_unit','1')) if known else None
        group=grouped.setdefault(code,{'code':code,'unit':meta['unit'],'weight':Decimal(0),'rate':rate,'amount':Decimal(0),'known':True})
        group['weight']+=weight; group['amount']+=amount or 0; group['known']=group['known'] and known
        tasks+=(subtotal-amount) if known else task; gold_total+=amount or 0; total+=subtotal or 0
        lines.append({'index':index,'code':code,'quantity':int(quantity),'gold_weight':str(weight),'gold_amount':str(amount) if amount is not None else None,
                      'amount':str(subtotal) if subtotal is not None else None,'task':str(task)})
        if row.get('Mode')=='new' and line_samples(row):
            lines[-1].update(samples=line_samples(row),ordered_name=row['ProductDesc'])
            if row.get('sample'):
                lines[-1]['sample']=row['sample']
    return {'total':None if missing else total,'gold_total':None if missing else gold_total,'tasks':tasks,'missing':sorted(set(missing)),
            'groups':list(grouped.values()),'lines':lines}


def native_lines(items,rates):
    converted=[]
    for row in items:
        row=dict(row)
        if row and not row.get('DELETE'):
            scale=Decimal(rates[row['GoldCode']]['native_per_display'])
            for key in ('GoldWeight','DiamondWeight','TotalWeight'):
                row[key]=(row[key]*scale).quantize(Decimal('0.00000001'))
                try: DecimalValidator(19,8)(row[key])
                except Exception as exc: raise ValueError('Trọng lượng vượt giới hạn lưu của PMV.') from exc
        converted.append(row)
    return converted


GOLD_PICKER = (('18K','610'),('24K','980'),('N9999','9999'))


def gold_choices(rates, current='', *, stock=False):
    labels=dict(GOLD_PICKER)
    options=[(code,label) for code,label in GOLD_PICKER if code in rates]
    # Mã kho/phiếu cũ giữ nguyên; không đổi thành loại khác để vừa bộ chọn.
    extras=[code for code in rates if code not in labels and (stock or code==current)]
    return [('', 'Loại vàng'),*options,*[(code,code) for code in extras]]
