(() => {
  'use strict';
  const states = new WeakMap();
  function stateFor(box) {
    if (!states.has(box)) states.set(box, {rows:new Map(), receipts:new Set(), chain:Promise.resolve(), pending:0, loading:false});
    return states.get(box);
  }
  function feedback(box, text, tone) {
    const p = box.querySelector('[data-dc-check-feedback]');
    p.textContent = text;
    p.dataset.tone = tone;
  }
  function controls(box) {
    const s = stateFor(box);
    box.closest('.khbl-modal').querySelector('[data-dc-check-clear]').disabled =
      !!s.pending || s.loading || !s.receipts.size || !s.canCheck;
    const stock = new Set(), checked = new Set();
    for (const row of s.rows.values()) {
      if (!row.checkable) continue;
      stock.add(row.code.toLowerCase());
      if (row.checked) checked.add(row.code.toLowerCase());
    }
    box.querySelector('[data-dc-check-count]').textContent =
      s.receipts.size + ' phiếu · ' + checked.size + '/' + stock.size + ' mã KK đã kiểm';
    box.querySelector('[data-dc-check-pending]').textContent = s.pending ? 'Đang xử lý ' + s.pending + ' lượt' : '';
  }
  function cell(tr, text) {
    const td = document.createElement('td');
    td.textContent = text;
    tr.append(td);
    return td;
  }
  function setChecked(row, checked) {
    row.checked = checked;
    row.tr.classList.toggle('dc-check-row--checked', checked);
    row.badge.className = 'dc-status ' + (checked ? 'dc-inventory--I' : 'dc-inventory--O');
    row.badge.textContent = !row.checkable ? 'Không có mã KK' : checked ? '✓ Đã kiểm' : 'Chưa kiểm';
    row.remove.disabled = !checked || !row.canCheck;
  }
  function addRow(s, fragment, receipt, item) {
    const key = receipt.id + ':' + item.key;
    const tr = document.createElement('tr'), product = cell(tr,'');
    const code = document.createElement('b'), name = document.createElement('small');
    code.className = name.className = 'dc-row-line';
    code.textContent = item.code;
    name.textContent = item.name;
    product.append(code, name);
    cell(tr, [item.gold,item.size].filter(v=>v!=='' && v!=null).join(' · ') || '—');
    const badge = document.createElement('span');
    cell(tr,'').append(badge);
    cell(tr,receipt.id + ' · ' + receipt.customer);
    const remove = document.createElement('button');
    remove.type='button';
    remove.className='dc-btn dc-btn--small';
    remove.dataset.dcCheckRemove=key;
    remove.textContent='×';
    remove.setAttribute('aria-label','Bỏ kiểm ' + item.code);
    cell(tr,'').append(remove);
    const row = {...item, receipt:receipt.id, tr, badge, remove, canCheck:s.canCheck};
    setChecked(row, item.checked);
    s.rows.set(key, row);
    fragment.append(tr);
  }
  function display(box, receipts, restored=false) {
    const s=stateFor(box), body=box.querySelector('[data-dc-check-rows]');
    if (!restored) {
      // Khi quét lại chỉ thay các dòng của phiếu này và dấu kiểm trùng mã.
      const receipt=receipts[0];
      const shared = new Set(receipt.items.filter(i=>i.checkable && i.checked).map(i=>i.code.toLowerCase()));
      for (const [key,row] of s.rows) {
        if (row.receipt===receipt.id) { row.tr.remove(); s.rows.delete(key); }
        else if (row.checkable && shared.has(row.code.toLowerCase())) setChecked(row,true);
      }
    }
    const fragment=document.createDocumentFragment();
    for (const receipt of receipts) {
      s.receipts.add(receipt.id);
      for (const item of receipt.items) addRow(s,fragment,receipt,item);
    }
    body.querySelector('[data-dc-check-empty]').hidden=!!s.rows.size;
    body.prepend(fragment);
    if (!restored) box.querySelector('.dc-check-scroll').scrollTop=0;
  }
  async function request(url, options={}) {
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),15000);
    try {
      const response=await fetch(url,{...options,signal:controller.signal});
      const data=await response.json();
      if (!response.ok) throw new Error(data.error || 'Không lưu được trạng thái kiểm hàng.');
      return data;
    } finally {
      clearTimeout(timer);
    }
  }
  async function post(box, values) {
    const form=box.querySelector('[data-dc-check-form]');
    const headers={'X-CSRFToken':form.querySelector('[name=csrfmiddlewaretoken]').value, Accept:'application/json'};
    const data=await request(form.dataset.updateUrl, {method:'POST', headers, body:new URLSearchParams(values)});
    box.dataset.changed='1';
    return data;
  }
  function enqueue(box, label, work, loading=false) {
    const s=stateFor(box);
    if(loading) s.loading=true; else s.pending++;
    controls(box);
    s.chain=s.chain.then(async()=>{
      try {
        if (box.isConnected) await work();
      } catch(error) {
        if (!box.isConnected) return;
        const message=error.name==='AbortError' ? 'Quá thời gian. Kiểm tra lại kết quả trước khi tiếp tục.' : error.message;
        feedback(box,label+' · '+message,'error');
        window.dcToast?.(label+' · '+message,'error');
      } finally {
        if(loading) s.loading=false; else s.pending--;
        if (box.isConnected) {
          controls(box);
          box.querySelector('[name=code]').focus();
        }
      }
    });
  }
  window.dcCanCloseScan = box => {
    const s=stateFor(box);
    if (!s.pending) return true;
    feedback(box,'Còn '+s.pending+' lượt đang xử lý. Đợi kết quả trước khi đóng.','pending');
    return false;
  };
  document.addEventListener('submit', event => {
    const form=event.target.closest('[data-dc-check-form]');
    if (!form) return;
    event.preventDefault();
    const box=form.closest('[data-dc-stock-check]'), code=form.elements.code.value.trim();
    if (!code || !stateFor(box).canCheck) return;
    form.elements.code.value='';
    feedback(box,'Đã nhận phiếu '+code+' · đang kiểm…','pending');
    enqueue(box,code,async()=>{
      const {receipt}=await post(box,{action:'check',code});
      display(box,[receipt]);
      const n=receipt.items.filter(i=>i.checked).length;
      feedback(box,receipt.id+(n ? ' · Đã kiểm '+n+' món trên KK.' : ' · Đã quét phiếu, không có mã KK.'),'success');
    });
  });
  document.addEventListener('click', event => {
    const remove=event.target.closest('[data-dc-check-remove]'), clear=event.target.closest('[data-dc-check-clear]');
    if (!remove && !clear) return;
    const box=event.target.closest('.khbl-modal').querySelector('[data-dc-stock-check]'), s=stateFor(box);
    if (!s.canCheck) return;
    if (remove) {
      const row=s.rows.get(remove.dataset.dcCheckRemove);
      if (!row?.checked) return;
      enqueue(box,row.code,async()=>{
        await post(box,{action:'remove',code:row.receipt,item:row.key});
        for (const current of s.rows.values()) {
          if (current.checkable && current.code.toLowerCase()===row.code.toLowerCase()) setChecked(current,false);
        }
        feedback(box,'Đã bỏ kiểm '+row.code+'.','warning');
      });
    } else {
      enqueue(box,'Clear All',async()=>{
        const items=[...s.rows.values()].filter(r=>r.checkable).map(r=>({receipt:r.receipt,code:r.code}));
        await post(box,{action:'clear',receipts:JSON.stringify([...s.receipts]),items:JSON.stringify(items)});
        for (const row of s.rows.values()) row.tr.remove();
        s.rows.clear();
        s.receipts.clear();
        box.querySelector('[data-dc-check-empty]').hidden=false;
        feedback(box,'Đã bỏ kiểm toàn bộ danh sách. Quét phiếu để kiểm lại.','success');
      });
    }
  });
  function initialize() {
    const box=document.querySelector('[data-dc-stock-check]');
    if (!box || states.has(box)) return;
    const form=box.querySelector('[data-dc-check-form]');
    stateFor(box).canCheck=form.dataset.canCheck==='1';
    form.elements.code.focus();
    feedback(box,'Đang tải danh sách đã kiểm…','pending');
    enqueue(box,'Tải danh sách',async()=>{
      const data=await request(form.dataset.restoreUrl,{headers:{Accept:'application/json'}});
      if(!box.isConnected) return;
      display(box,data.receipts,true);
      feedback(box,'Đã tải danh sách. Quét mã phiếu để tiếp tục.','success');
    },true);
  }
  document.body.addEventListener('htmx:afterSwap',initialize);
  initialize();
})();
