"""Đối soát và thực hiện thu/hoàn cọc qua proc PMV, không phát lại bước có kết quả không rõ."""
import datetime as dt
import hashlib
import json
import re
import uuid
from decimal import Decimal

from django import forms
from django.core import signing
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.pmv.client import PmvClient
from apps.pmv.models import pmv_user_for_web_user
from . import deposits as D, deposit_workspace as W
from .deposit_models import DepositMoneyOperation as Operation, DepositOrderState, DepositEvent

STATES={'queued':'Chờ đối soát ngân hàng','running':'Đang ghi PMV','linked':'Đã liên kết · chờ chốt','done':'Đã xác minh',
        'blocked':'Cần kiểm tra','uncertain':'Chưa rõ kết quả · không ghi lại','cancelled':'Đã hủy yêu cầu'}


def safe_data(value):
    return json.loads(json.dumps(value,default=str))


def bank_payment_pending(state, bank, *, direct_valid=None):
    """Check the current declaration before linking a new invoice, even for a mixed payment."""
    from .deposit_lifecycle import bank_proof
    from .models import MoneyFlowSourceWrite
    plan=getattr(state,'payment_plan',None) or {}
    if plan.get('bank_status')=='review' or bank_proof(plan,bank,direct_valid=direct_valid)[1]:
        return True
    if getattr(state,'target',None)!='kk':
        return False
    return MoneyFlowSourceWrite.objects.filter(flow__source_system='KHBL',flow__source_type='gold_bill_deposit',
            flow__source_id=state.trn_id,flow__direction='IN',status='pending').exists()


def direct_settlement_valid(pk, amount, cash, bank):
    """Tiền cọc do money_flow IN v2 xác nhận không phụ thuộc chứng từ KÉT PMV.

    Chỉ tin khi bản chiếu, ý định ghi nguồn và tổng bằng chứng ngân hàng đã cùng
    trạng thái ``applied`` và khớp tuyệt đối phân bổ hiện có trên TRN_DATCOC.
    """
    from django.db.models import Sum
    from .models import MoneyFlow, MoneyFlowBankReceipt, MoneyFlowSourceWrite
    flow = MoneyFlow.objects.filter(
        source_system='KHBL', source_type='gold_bill_deposit', source_id=pk,
        direction='IN', is_void=False, expected_amount=amount,
        cash_amount=cash, bank_amount=bank,
    ).first()
    if not flow or min(cash,bank)<0 or cash+bank!=amount:
        return False
    write_ok = MoneyFlowSourceWrite.objects.filter(
        flow=flow, status='applied', total=amount, cash=cash, bank=bank,
    ).exists()
    if not write_ok:
        return False
    received = MoneyFlowBankReceipt.objects.filter(
        flow=flow, status='applied', direction='IN',
    ).aggregate(total=Sum('amount'))['total'] or Decimal(0)
    return received == bank



def batch_direct_settlements(headers,target):
    """Bằng chứng IN v2 theo lô; cùng điều kiện với direct_settlement_valid."""
    if target!='kk': return set()
    from django.db.models import Sum
    from .models import MoneyFlow, MoneyFlowBankReceipt, MoneyFlowSourceWrite
    expected={h['TrnID']:tuple(Decimal(h.get(k) or 0) for k in ('TienCoc','CashPay','CardPay')) for h in headers if h.get('Status') in ('W','R','P','C')}
    if not expected: return set()
    flows=list(MoneyFlow.objects.filter(source_system='KHBL',source_type='gold_bill_deposit',source_id__in=expected,direction='IN',is_void=False)
               .values('id','source_id','expected_amount','cash_amount','bank_amount'))
    ids=[f['id'] for f in flows]
    writes={(x['flow_id'],x['total'],x['cash'],x['bank']) for x in MoneyFlowSourceWrite.objects.filter(flow_id__in=ids,status='applied').values('flow_id','total','cash','bank')}
    receipts={x['flow_id']:x['total'] for x in MoneyFlowBankReceipt.objects.filter(flow_id__in=ids,status='applied',direction='IN').values('flow_id').annotate(total=Sum('amount'))}
    valid=set()
    for f in flows:
        amount,cash,bank=expected[f['source_id']]
        if cash>=0 and bank>=0 and cash+bank==amount and (f['expected_amount'],f['cash_amount'],f['bank_amount'])==(amount,cash,bank) and (f['id'],amount,cash,bank) in writes and receipts.get(f['id'],Decimal(0))==bank:
            valid.add(f['source_id'])
    return valid


def financial(c, pk, *, header=None):
    h=header if header is not None else D.header(c,pk)
    if not h: raise ValueError('Phiếu không còn tồn tại.')
    tx=c.query('SELECT TillTxnID,TillID,Status,TrnTotalAmount FROM T_TILL_TXN WITH (NOLOCK) WHERE TrnRefID=?',(pk,))
    links=c.query('SELECT d.TrnID,b.BillCode invoice_bill_code,b.Status,b.TienCoc,b.CustID,b.TrnDate invoice_date,b.TrnTime invoice_time FROM TRN_RT_BUYSELL_DatCoc d WITH (NOLOCK) '
                  'LEFT JOIN TRN_RT_BUYSELL b WITH (NOLOCK) ON b.TrnID=d.TrnID AND b.IsDel=\'0\' WHERE d.DatCocID=?',(pk,))
    changes=c.query('SELECT TrnID FROM TRN_RT_CHANGE_DatCoc WITH (NOLOCK) WHERE DatCocID=?',(pk,))
    amount=Decimal(h.get('TienCoc') or 0); cash=Decimal(h.get('CashPay') or 0); bank=Decimal(h.get('CardPay') or 0)
    posted=len(tx)==1 and tx[0]['Status']=='P' and bool(tx[0]['TillID']) and tx[0]['TrnTotalAmount'] is not None
    valid=posted and cash>=0 and bank>=0 and cash+bank==amount and Decimal(tx[0]['TrnTotalAmount'])==cash
    if valid:
        detail=c.query('SELECT Amount,CrDr,GoldCcy FROM T_TILL_TXN_DETAIL WITH (NOLOCK) WHERE TillTxnID=?',(tx[0]['TillTxnID'],))
        valid=len(detail)==1 and detail[0]['Amount'] is not None and detail[0]['Amount']==cash and detail[0]['CrDr']=='+' and detail[0]['GoldCcy']=='VND'
    direct_valid=c.target=='kk' and direct_settlement_valid(pk,amount,cash,bank)
    settlement_valid=valid or direct_valid
    # 11/09/2026: MỘT hóa đơn cấn được NHIỀU phiếu cọc (GĐ chốt) → so Tiền cọc hóa đơn với TỔNG các
    # phiếu gắn vào nó. Phải khớp chứng từ quỹ hoặc bộ bằng chứng IN và quỹ hóa đơn đã chốt.
    tong_lk=Decimal(0)
    if links:
        r=c.query('SELECT ISNULL(SUM(d.TienCoc),0) t FROM TRN_RT_BUYSELL_DatCoc l WITH (NOLOCK) '
                  'JOIN TRN_DATCOC d WITH (NOLOCK) ON d.TrnID=l.DatCocID WHERE l.TrnID=?',(links[0]['TrnID'],))
        tong_lk=Decimal(r[0]['t'] or 0) if r else Decimal(0)
    applied=settlement_valid and h['Status']=='C' and len(links)==1 and not changes and links[0]['Status']=='C' and links[0]['TienCoc']==tong_lk and links[0]['CustID']==h['CustID']
    if applied:
        invoice_tx=c.query('SELECT Status,TillID FROM T_TILL_TXN WITH (NOLOCK) WHERE TrnRefID=?',(links[0]['TrnID'],))
        applied=len(invoice_tx)==1 and invoice_tx[0]['Status']=='P' and bool(invoice_tx[0]['TillID'])
    confirmed=settlement_valid and not changes and ((not links and h['Status']=='P') or applied)
    refunded=False
    if not tx and not links and not changes and h['Status']=='W' and cash==bank==0:
        latest=Operation.objects.filter(target=c.target,trn_id=pk,status='done').order_by('-id').first()
        refunded=bool(latest and latest.kind=='refund' and same_completed_money(c,latest.evidence.get('after',{}).get('h',{}),h))
        confirmed=confirmed or refunded
    return {'h':h,'tx':tx,'links':links,'changes':changes,'amount':amount,'cash':cash,'bank':bank,
            'valid':valid,'settlement_valid':settlement_valid,'direct_valid':direct_valid,
            'confirmed':confirmed,'applied':applied,'refunded':refunded,
            'balance':Decimal(0) if applied or refunded else amount if confirmed else None}



def same_completed_money(c,before,after):
    """So sánh kết quả đã hoàn tất; sửa metadata không làm mất dấu Đã hoàn."""
    a=money_stamp(c,before); b=money_stamp(c,after)
    if not a or not b: return False
    return {k:v for k,v in a.items() if k!='stamp'}=={k:v for k,v in b.items() if k!='stamp'}


def money_stamp(c,h):
    # Complete của vendor không luôn đổi TrnDateTime_Upd: ký thêm trạng thái/số tiền.
    if not h.get('TrnID'): return {}
    return {**D.version(c,h),**{k:str(h.get(k) or '') for k in ('Status','CustID')},
            **{k:format(Decimal(h.get(k) or 0).normalize(),'f') for k in ('TienCoc','CashPay','CardPay')}}


def validate_operation(op, f):
    if op.amount<=0 or op.amount!=f['amount'] or op.cash+op.bank!=op.amount:
        raise ValueError('Tiền thao tác phải bằng tiền cọc trên phiếu, TM + CK phải đủ tổng.')
    if f['links'] or f['changes']: raise ValueError('Cọc đang liên kết hóa đơn; kiểm tra hóa đơn trước khi thu/hoàn.')
    if op.kind=='receive':
        if D.O.is_mobile_order(f['h']): raise ValueError('Phiếu appMobile cũ chưa có chứng từ thu quỹ; cần xác minh nguồn tiền trước khi thu lại.')
        if f['h']['Status']!='W' or f['tx'] or f['cash'] or f['bank']:
            raise ValueError('Chỉ thu phiếu lưu tạm chưa có giao dịch quỹ hoặc phân bổ tiền.')
    elif op.kind=='refund':
        if not f['valid'] or f['h']['Status']!='P': raise ValueError('Chỉ hoàn cọc đã xác minh thu quỹ, chưa dùng trên hóa đơn.')
        if op.cash!=f['cash'] or op.bank!=f['bank']: raise ValueError('Hoàn toàn bộ theo đúng tiền mặt/chuyển khoản đã thu.')
        if f['tx'][0]['TillID']!=op.till_id: raise ValueError('Cần dùng đúng két đã thu để hoàn cọc.')
    else: raise ValueError('Loại thao tác tiền chưa được hỗ trợ.')


def matches_bank(row,op,codes):
    if row.get('direction')!=('in' if op.kind=='receive' else 'out') or Decimal(row.get('trans_amount') or 0)!=op.bank:
        return False
    text=str(row.get('description') or '')+' '+str(row.get('bill_code_raw') or '')
    return any(code and re.search(r'(?<![A-Za-z0-9])'+re.escape(code)+r'(?![A-Za-z0-9])',text,re.I) for code in codes)


def bank_evidence(op,h):
    """Chỉ khớp duy nhất mã phiếu + số tiền + chiều + ngày tạo yêu cầu; không ghép theo số tiền đơn lẻ."""
    if not op.bank: return None
    if op.target!='kk': raise ValueError('Bản thử không nhận chứng từ ngân hàng thật.')
    from .transfers import query
    start=timezone.localtime(op.created_at).replace(hour=0,minute=0,second=0,microsecond=0)
    rows=query('SELECT id,bank_number,transaction_time,trans_amount,direction,bill_code_raw,is_check,description '
               'FROM bank_notifications WHERE direction=%s AND trans_amount=%s AND transaction_time >= %s '
               'AND transaction_time < %s AND is_check=0 ORDER BY id',
               ['in' if op.kind=='receive' else 'out',op.bank,start, start+dt.timedelta(days=3)])
    candidates=[r for r in rows if matches_bank(r,op,[op.trn_id,h.get('BillCode')])]
    if len(candidates)!=1: raise ValueError('Chưa có duy nhất một giao dịch ngân hàng khớp mã phiếu và số tiền.')
    return candidates[0]


def log_event(op):
    DepositEvent.objects.create(target=op.target,trn_id=op.trn_id,action='money_'+op.kind,username=op.username,
        token=uuid.uuid4().hex,note=STATES.get(op.status,op.status)+' · '+op.message,
        data={'operation':op.pk,'amount':str(op.amount),'cash':str(op.cash),'bank':str(op.bank),'status':op.status})


def execute(op):
    """Claim in MySQL before any PMV write. A crash never causes a second debit/credit."""
    if op.status!='queued': return op
    c=PmvClient(op.target,tag='datcoc-money:'+op.username)
    try:
        f=financial(c,op.trn_id); validate_operation(op,f)
        from .deposit_application import lock_reason
        state=DepositOrderState.objects.filter(target=op.target,trn_id=op.trn_id).only('fulfilment','payment_plan').first()
        reason=lock_reason(f,state)
        if reason:raise ValueError(reason)
        if money_stamp(c,f['h'])!=op.evidence['stamp']: raise ValueError('Phiếu đã thay đổi từ khi lập yêu cầu.')
        bank=None if op.kind=='receive' and op.evidence.get('staff_confirmed') else bank_evidence(op,f['h'])
    except ValueError as exc:
        op.message=str(exc); op.save(update_fields=['message']); return op
    # Reserve evidence and operation in one local transaction; never reuse a bank notification.
    with transaction.atomic():
        locked=Operation.objects.select_for_update().get(pk=op.pk)
        if locked.status!='queued': return locked
        if bank:
            from .transfers import query
            from .models import BankReconcileState, ThauPaymentLink
            suffix=' FOR UPDATE' if connection.vendor=='mysql' else ''
            latest=query('SELECT id,bank_number,transaction_time,trans_amount,direction,bill_code_raw,is_check,description '
                         'FROM bank_notifications WHERE id=%s'+suffix,[bank['id']])
            if not latest or latest[0]!=bank: raise ValueError('Giao dịch ngân hàng vừa thay đổi; sẽ đối soát lại.')
            if BankReconcileState.objects.filter(notification_id=bank['id']).exclude(trn_id='').exists() or ThauPaymentLink.objects.filter(active_notification_id=bank['id']).exists():
                raise ValueError('Chứng từ ngân hàng đã liên kết nghiệp vụ khác; không sử dụng lại.')
            op.bank_key='bank:'+str(bank['id'])
            with connection.cursor() as cur:
                cur.execute('UPDATE bank_notifications SET is_check=1 WHERE id=%s AND is_check=0',[bank['id']])
                if cur.rowcount!=1: raise ValueError('Giao dịch ngân hàng đã được sử dụng.')
        op.evidence.update(before=safe_data(f),bank=safe_data(bank))
        op.status='running'; op.message=''; op.save()
    try:
        # Re-read immediately before proc; user approval binds the complete financial snapshot.
        fresh=financial(c,op.trn_id); validate_operation(op,fresh)
        state=DepositOrderState.objects.filter(target=op.target,trn_id=op.trn_id).only('fulfilment','payment_plan').first()
        reason=lock_reason(fresh,state)
        if reason:raise ValueError(reason)
        if op.kind=='receive' and DepositOrderState.objects.filter(target=op.target,trn_id=op.trn_id,fulfilment='cancelled').exists():
            raise ValueError('Đặt hàng đã hủy trước khi ghi thu cọc.')
        if money_stamp(c,fresh['h'])!=op.evidence['stamp']: raise ValueError('Phiếu vừa đổi trước khi ghi PMV.')
        if op.kind=='receive':
            c.call('TRN_DATCOC_Complete',write=True,p_TrnID=op.trn_id,p_UserID=op.user_id)
            tx=c.query('SELECT TillTxnID,Status,TrnTotalAmount FROM T_TILL_TXN WITH (NOLOCK) WHERE TrnRefID=?',(op.trn_id,))
            if len(tx)!=1 or tx[0]['Status']!='U' or tx[0]['TrnTotalAmount']!=op.amount: raise ValueError('Quỹ chưa tạo đúng tổng cọc.')
            c.update_deposit_money(D.header(c,op.trn_id),op.cash,op.bank,till_id=op.till_id)
            detail=c.query('SELECT Amount,CrDr,GoldCcy FROM T_TILL_TXN_DETAIL WITH (NOLOCK) WHERE TillTxnID=?',(tx[0]['TillTxnID'],))
            if len(detail)!=1 or detail[0]['Amount'] is None or detail[0]['Amount']!=op.cash or detail[0]['CrDr']!='+' or detail[0]['GoldCcy']!='VND':
                raise ValueError('Chi tiết quỹ không khớp; dừng trước khi ghi số dư két.')
            c.call('T_TILL_TXN_Proc',write=True,p_TrnIDs=op.trn_id,p_TillID=op.till_id,p_UserID=op.user_id)
            after=financial(c,op.trn_id)
            if not after['valid'] or after['cash']!=op.cash or after['bank']!=op.bank or after['tx'][0]['TillID']!=op.till_id:
                raise ValueError('Chưa xác minh đủ chứng từ thu cọc sau khi ghi.')
        else:
            c.call('T_TILL_TXN_Del',write=True,day_du=True,p_TrnRefID=op.trn_id,pType='TDC',pCongNoBanLe=0,
                p_UserUpd=op.user_id,p_TrnDateTime_Upd=fresh['h']['TrnDateTime_Upd'],p_Type='0')
            after=financial(c,op.trn_id)
            if after['h']['Status']!='W' or after['tx'] or after['cash'] or after['bank']: raise ValueError('Chưa xác minh hoàn cọc trên PMV.')
        op.evidence['after']=safe_data(after)
        op.status='done'; op.active_key=None; op.completed_at=timezone.now(); op.message='PMV đã ghi và đọc lại khớp.'
    except Exception:
        D.log.exception('Thao tác tiền cọc chưa xác định kết quả')
        op.status='uncertain'; op.message='Dừng ghi lại. Kiểm tra chứng từ PMV theo mã phiếu và nhật ký thao tác.'
    op.save(); log_event(op); W.invalidate(op.target)
    if op.kind=='receive' and op.status=='done' and op.evidence.get('reconcile_later'):
        from .deposit_bank import enable_reconcile
        enable_reconcile(op)
    return op


class MoneyForm(forms.Form):
    cash=forms.DecimalField(label='Tiền mặt (₫)',min_value=0,max_digits=18,decimal_places=3,widget=D.MoneyInput)
    bank=forms.DecimalField(label='Chuyển khoản (₫)',min_value=0,max_digits=18,decimal_places=3,widget=D.MoneyInput)
    note=forms.CharField(label='Diễn giải chứng từ',max_length=500,widget=forms.Textarea(attrs={'rows':2}))
    confirm=forms.BooleanField(label='Xác nhận tiền mặt thực thu/hoàn; phần CK chỉ ghi PMV sau khi tự đối soát khớp ngân hàng')


@require_http_methods(['GET','POST'])
def action(request,pk,kind):
    if kind=='release': return release_action(request,pk)
    if kind not in ('receive','refund','history','cancel'): raise Http404
    D.authorize(request,'can_view' if kind=='history' else 'can_approve')
    c=PmvClient(tag='datcoc-money-view:'+request.user.username)
    ctx={'pk':pk,'title':{'receive':'Thu tiền cọc','refund':'Hoàn toàn bộ cọc','history':'Chứng từ & đối soát cọc','cancel':'Hủy yêu cầu chờ đối soát'}[kind]}
    try:
        f=financial(c,pk)
        operations=list(Operation.objects.filter(target=c.target,trn_id=pk).order_by('-id')[:30])
        for op in operations:
            op.state_name=STATES.get(op.status,op.status)
            op.kind_name='Đối soát CK / phân bổ cọc' if op.kind=='bank_reconcile' else op.kind
        ctx.update(financial=f,operations=operations,can_approve=D.allowed(request.user,'can_approve'))
        local=DepositOrderState.objects.filter(target=c.target,trn_id=pk).first()
        ctx['bank_reconcile_message']=local.payment_plan.get('bank_message','') if local else ''
        if len(f['links'])==1 and f['links'][0]['Status']=='W': ctx['can_release']=True
        if kind=='history': return render(request,'pos/_dat_coc_money.html',ctx)
        from .deposit_application import is_locked
        if is_locked(f,local):
            raise ValueError('Phiếu đã hoàn thành hoặc liên kết hóa đơn. Chỉ xem chứng từ cọc.')
        if kind=='cancel':
            form=forms.Form(request.POST or None)
        else:
            plan=local.payment_plan if local else {}
            form=MoneyForm(request.POST or None,initial={'cash':f['cash'] if kind=='refund' else plan.get('cash',f['amount']),
                           'bank':f['bank'] if kind=='refund' else plan.get('bank',0)})
        stamp={**money_stamp(c,f['h']),'kind':kind,'nonce':uuid.uuid4().hex}
        ctx.update(form=form,token=request.POST.get('token') or signing.dumps(stamp,salt='dc-money'))
        if request.method=='POST' and form.is_valid():
            submitted=signing.loads(ctx['token'],salt='dc-money',max_age=7200)
            submitted.pop('nonce',None)
            if submitted!={**money_stamp(c,f['h']),'kind':kind}: raise ValueError('Phiếu vừa thay đổi. Mở lại popup.')
            if kind=='cancel':
                with transaction.atomic():
                    op=Operation.objects.select_for_update().filter(target=c.target,trn_id=pk,status__in=['queued','blocked'],bank_key__isnull=True,active_key__isnull=False).first()
                    if not op: raise ValueError('Không có yêu cầu đang chờ có thể hủy.')
                    op.status='cancelled'; op.active_key=None; op.message='Người dùng hủy trước khi ghi PMV.'; op.save(); log_event(op)
            else:
                pu=pmv_user_for_web_user(request.user)
                if not pu or not pu.till_id: raise ValueError('Tài khoản chưa liên kết nhân viên/két PMV.')
                data=form.cleaned_data
                op=Operation(target=c.target,trn_id=pk,kind=kind,amount=f['amount'],cash=data['cash'],bank=data['bank'],
                    user_id=pu.user_id,till_id=pu.till_id,username=request.user.username,active_key=c.target+':'+pk,
                    token=hashlib.sha256(ctx['token'].encode()).hexdigest(),evidence={'stamp':money_stamp(c,f['h']),'note':data['note'],
                        **({'staff_confirmed':True,'reconcile_later':True,'money_policy':'fixed_total_v1'} if kind=='receive' else {})})
                validate_operation(op,f)
                from .deposit_operations import base_state
                with transaction.atomic():
                    op.save()
                    state=DepositOrderState.objects.select_for_update().filter(target=c.target,trn_id=pk).first()
                    if not state:
                        items=[D.O.item_info(i) for i in D.lines(c,pk)]; state=base_state(c,f['h'],items)
                        state.fulfilment=W.prepare({'headers':[f['h']],'items':{pk:items}})[0]['fulfilment']; state.save()
                    log_event(op)
                op=execute(op)
            from .deposit_messages import saved
            return saved(STATES[op.status]+': '+op.message,'success' if op.status in ('done','cancelled') else 'warning' if op.status=='queued' else 'error')
    except (ValueError,signing.BadSignature) as exc: ctx['error']=str(exc)
    except IntegrityError: ctx['error']='Phiếu đã có yêu cầu tiền đang xử lý hoặc chứng từ ngân hàng đã dùng. Xem lịch sử đối soát.'
    except Exception:
        D.log.exception('Đối soát tiền cọc'); ctx['error']='Không đọc/ghi được chứng từ. Xem lịch sử trước khi thử lại.'
    return render(request,'pos/_dat_coc_money.html',ctx)


def process_queue(target):
    from django.contrib.auth import get_user_model
    from . import deposit_application as A
    for pending in Operation.objects.filter(target=target,kind='apply',status__in=['linked','running','uncertain']).order_by('id')[:30]:
        if pending.created_at>timezone.now()-dt.timedelta(minutes=2): continue
        try: A.reconcile(PmvClient(target,tag='coc-reconcile'),pending)
        except Exception: D.log.exception('Đối soát liên kết cọc; không phát lại thao tác PMV')
    Operation.objects.filter(target=target,status='running',created_at__lt=timezone.now()-dt.timedelta(minutes=5)).update(status='uncertain',message='Tiến trình gián đoạn; cần kiểm tra PMV, không tự ghi lại.')
    count=0
    for op in Operation.objects.filter(target=target,kind__in=['receive','refund'],status='queued').order_by('id')[:30]:
        user=get_user_model().objects.filter(username=op.username,is_active=True).first()
        pu=pmv_user_for_web_user(user) if user else None
        permission = 'can_edit' if op.kind=='receive' and op.evidence.get('staff_confirmed') else 'can_approve'
        if not user or not D.allowed(user,permission) or not pu or pu.user_id!=op.user_id or pu.till_id!=op.till_id:
            op.status='blocked'; op.message='Quyền hoặc liên kết két của người lập đã thay đổi.'; op.save(); continue
        if op.created_at<timezone.now()-dt.timedelta(days=3):
            op.status='blocked'; op.message='Quá 3 ngày chưa đối soát; cần kiểm tra yêu cầu.'; op.save(); continue
        try: count+=execute(op).status=='done'
        except Exception: D.log.exception('Đối soát cọc tự động')
    from .deposit_bank import process_bank
    if target=='kk': count += process_bank()
    from .deposit_completion import process
    process(PmvClient(target,tag='dc-completion'))
    return count


def chung_tu_cu_du_dung(f):
    """Chỉ nhận diện cọc cũ để đối soát; KHÔNG dùng làm điều kiện cho phép chốt PMV."""
    return (not f['tx'] and f['amount']>0 and f['cash']+f['bank']==f['amount']
            and (f['h'].get('Status') or '').strip() in ('W','R'))


def invoice_deposit_guard(c,invoice_id,amount,cust_id):
    from . import deposit_application as A
    ids=A.linked_ids(c,invoice_id)
    if not ids: return
    h=A.invoice(c,invoice_id)
    A.check(c,ids,cust_id,invoice_id,amount,h['Status'])


@require_http_methods(['GET','POST'])
def apply_to_invoice(request,pk):
    D.authorize(request,'can_approve')
    from . import ban_coc as BC, deposit_application as A
    c=PmvClient(tag='datcoc-apply:'+request.user.username)
    class ApplyForm(forms.Form):
        invoice=forms.CharField(label='Mã hóa đơn bán lưu tạm',max_length=15)
        confirm=forms.BooleanField(label='Xác nhận liên kết cọc vào hóa đơn cùng khách, chưa thanh toán')
    form=ApplyForm(request.POST or None)
    ctx={'pk':pk,'title':'Liên kết cọc · chờ chốt hóa đơn','form':form}
    try:
        f=financial(c,pk)
        ctx['token']=request.POST.get('token') or signing.dumps(money_stamp(c,f['h']),salt='dc-apply')
        if request.method=='POST' and form.is_valid():
            if signing.loads(ctx['token'],salt='dc-apply',max_age=7200)!=money_stamp(c,f['h']):
                raise ValueError('Phiếu đã thay đổi; mở lại popup.')
            invoice=form.cleaned_data['invoice'];inv=A.invoice(c,invoice)
            ids=A.linked_ids(c,invoice)
            if pk not in ids: ids.append(pk)
            A.check(c,ids,inv['CustID'],invoice,inv['TienCoc'])
            _,error=BC.lien_ket(c,invoice,ids,inv['CustID'],request.user)
            if error: raise ValueError(error)
            from .deposit_messages import saved
            W.invalidate(c.target)
            return saved('Đã liên kết cọc. Chỉ ghi đã sử dụng khi hóa đơn chốt và chứng từ quỹ khớp.','success')
    except (ValueError,signing.BadSignature) as exc: ctx['error']=str(exc)
    except Exception:
        D.log.exception('Liên kết cọc');ctx['error']='Chưa xác định kết quả; xem Chứng từ cọc trước khi thử lại.'
    return render(request,'pos/_dat_coc_action.html',ctx)


def release_action(request,pk):
    D.authorize(request,'can_approve')
    from . import deposit_application as A
    c=PmvClient(tag='datcoc-release:'+request.user.username)
    class ReleaseForm(forms.Form):
        confirm=forms.BooleanField(label='Gỡ toàn bộ cọc khỏi hóa đơn nháp và tính lại tiền khách trả; không thu/hoàn tiền')
    form=ReleaseForm(request.POST or None)
    ctx={'pk':pk,'title':'Phục hồi liên kết hóa đơn nháp','form':form}
    try:
        f=financial(c,pk)
        if len(f['links'])!=1: raise ValueError('Cần đúng một hóa đơn liên kết để phục hồi.')
        invoice=f['links'][0]['TrnID'];snapshot=A.release_snapshot(c,invoice)
        ctx['title']='Gỡ cọc khỏi '+invoice
        ctx['token']=request.POST.get('token') or signing.dumps(snapshot,salt='dc-release')
        if request.method=='POST' and form.is_valid():
            expected=signing.loads(ctx['token'],salt='dc-release',max_age=1800)
            op=A.release(c,invoice,request.user,expected)
            from .deposit_messages import saved
            return saved(op.message+' Mở lại hóa đơn từ danh sách trước khi bán tiếp.','success')
    except (ValueError,signing.BadSignature) as exc: ctx['error']=str(exc)
    except Exception:
        D.log.exception('Phục hồi liên kết cọc');ctx['error']='Phục hồi chưa xác định kết quả; cần kiểm tra trước khi chốt hóa đơn.'
    return render(request,'pos/_dat_coc_action.html',ctx)
