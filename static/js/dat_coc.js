/* Phiếu đặt hàng: tab trạng thái, popup và tra cứu hàng tồn. */
(() => {
  'use strict';
  function toast(message, tone = 'success') {
    const root = document.getElementById('toast-root');
    if (!root) return;
    const item = document.createElement('div');
    item.className = tone;
    item.setAttribute('role', tone === 'error' ? 'alert' : 'status');
    item.textContent = message; root.append(item);
    item.addEventListener('click', () => item.remove());
    setTimeout(() => item.remove(), tone === 'error' ? 12000 : 5000);
  }
  // Chỉ đổi tham số gửi đi, giữ bộ lọc khớp với danh sách đang xem nếu tải lỗi.
  const requests = new WeakMap();
  function filter(form, params = {}) {
    // Với LIVE_EDIT, template và JS có thể được nạp trước khi dịch vụ Python khởi động lại.
    if (form.dataset?.filterVersion === '1') {
      if (params.sort === 'used') params.sort = 'newest';
      if (params.quick === 'pending') params.quick = '';
    }
    requests.set(form, params);
    try { form.requestSubmit(); }
    finally { requests.delete(form); }
  }
  function defaultSort(tab) {
    if (tab === 'applied') return 'used';
    return ['ready', 'ordering'].includes(tab) ? 'priority' : 'newest';
  }
  document.addEventListener('htmx:configRequest', event => {
    const overrides = requests.get(event.detail.elt);
    if (overrides) Object.assign(event.detail.parameters, overrides);
  });
  window.dcToast=toast;
  function field(line, key) { return line.querySelector(`[name$="-${key}"]`); }
  function mode(line) {
    const stock = field(line, 'Mode')?.value === 'stock';
    line.classList.toggle('is-stock', stock);
    ['ProductDesc','GoldWeight','Size','TaskPrice'].forEach(key=>{field(line,key).readOnly=stock;});
    if(stock){
      const select=field(line,'GoldCode'),rates=JSON.parse(document.getElementById('dc-editor-rates')?.textContent||'{}');
      Object.keys(rates).forEach(code=>{if(![...select.options].some(o=>o.value===code))select.add(new Option(code,code));});
    }
    field(line,'GoldCode').disabled=stock;
    field(line,'ProductCode').readOnly=!stock;
    if (!stock) field(line,'ProductCode').value='Khách đặt';
    field(line,'ProductCode').placeholder='Quét / nhập mã SP';
    if (field(line, 'DELETE')?.checked) line.hidden = true;
    if (!stock) line.querySelector('.dc-stock-results').replaceChildren();
  }
  function bindLines() { document.querySelectorAll('#dc-lines .dc-line').forEach(mode); }
  const samples=new WeakMap();
  function lookupSample(input, immediate=false) {
    const panel=input.closest('.dc-sample-row');
    const previous=samples.get(input);
    clearTimeout(previous?.timer);
    previous?.controller.abort();
    const code=input.value.trim(), message=panel.querySelector('[data-sample-message]');
    const info=panel.querySelector('[data-sample-info]');
    const status=panel.querySelector('.dc-sample-state');
    if(input.readOnly) return;
    status.value='reference';
    window.dcEditorRecalculate?.();
    info.hidden=true;
    panel.classList.remove('is-error');
    input.removeAttribute('aria-invalid');
    message.textContent=code?'Đang kiểm tra mã mẫu…':'';
    input.setCustomValidity(code?'Đang kiểm tra mã mẫu.':'');
    if(!code) return;
    const controller=new AbortController();
    const timer=setTimeout(async()=>{
      const url=new URL(input.form.dataset.productsUrl,location.origin);
      url.searchParams.set('sample','1');
      url.searchParams.set('q',code);
      try {
        const options={signal:controller.signal,headers:{Accept:'application/json'}};
        const fields=input.form.elements;
        if(fields.edit_grant?.value) {
          options.method='POST';
          options.body=new URLSearchParams({receipt:panel.dataset.receipt,token:fields.token.value,
            edit_grant:fields.edit_grant.value,csrfmiddlewaretoken:fields.csrfmiddlewaretoken.value});
        }
        const response=await fetch(url,options);
        if(response.status===403) throw Error('Cần mở lại phiếu và xác nhận quyền sửa để tra mẫu.');
        if(!response.ok) throw Error('Không tra được hàng mẫu. Nhấn Enter để thử lại.');
        const {sample,held_by}=await response.json();
        if(controller.signal.aborted||!input.isConnected||input.value.trim()!==code) return;
        if(!sample) throw Error('Không xác minh được mã mẫu. Quét lại hoặc gỡ mẫu.');
        input.value=sample.code;
        input.setCustomValidity('');
        const reserved=held_by&&held_by!==panel.dataset.receipt;
        status.value=sample.in_stock&&!reserved?'held':'reference';
        message.textContent=reserved?'Giữ mẫu · '+held_by:sample.in_stock?'':'Không còn trong kho';
        window.dcEditorRecalculate?.();
        const name=info.querySelector('[data-sample-name]');
        name.textContent=sample.name;
        name.title=sample.name;
        info.querySelector('[data-sample-gold]').textContent=sample.gold;
        info.querySelector('[data-sample-weight]').textContent=sample.weight+' '+sample.unit;
        info.hidden=false;
        if(document.activeElement===input) input.select();
      } catch(error) {
        if(controller.signal.aborted||!input.isConnected||input.value.trim()!==code) return;
        const text=error instanceof TypeError||error instanceof SyntaxError?'Chưa tra được mã mẫu. Nhấn Enter để thử lại.':error.message;
        message.textContent=text;
        input.setCustomValidity(text);
        input.setAttribute('aria-invalid','true');
        panel.classList.add('is-error');
        if(document.activeElement===input) input.select();
      }
    },immediate?0:300);
    samples.set(input,{timer,controller});
  }
  document.addEventListener('click',event=>{
    const control=event.target.closest('.dc-sample-toggle,.dc-sample-clear');
    if(!control) return;
    const line=control.closest('.dc-line'), box=line.querySelector('.dc-samples');
    const toggle=line.querySelector('.dc-sample-toggle');
    if(control===toggle) {
      const uid=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
      const template=document.getElementById('dc-empty-sample');
      box.insertAdjacentHTML('beforeend',template.innerHTML.replaceAll('__item__',box.dataset.prefix).replaceAll('__sample__',uid));
      const panel=box.lastElementChild;
      panel.dispatchEvent(new CustomEvent('khbl:photoInputsAdded',{bubbles:true}));
      field(panel,'SampleCode').focus();
      panel.scrollIntoView({block:'nearest'});
    } else {
      const panel=control.closest('.dc-sample-row');
      if(panel.dataset.held==='1') {
        toast('Xác nhận Đã trả và lưu phiếu trước khi gỡ mẫu.','warning');return;
      }
      if(panel.querySelector('img:not([hidden])')&&!window.confirm('Gỡ dòng mẫu và các ảnh đi kèm khi lưu?'))return;
      const lookup=samples.get(field(panel,'SampleCode'));
      clearTimeout(lookup?.timer);lookup?.controller.abort();
      panel.querySelectorAll('[data-object-url]').forEach(img=>URL.revokeObjectURL(img.dataset.objectUrl));
      panel.remove();
      window.dcEditorRecalculate?.();
      toggle.focus();
    }
    toggle.form.dataset.dirty='1';
  });
  document.addEventListener('click', event => {
    const form = document.getElementById('dc-filter');
    const tab = event.target.closest('[data-dc-tab]');
    if (tab && (!form || tab.dataset.dcTab === 'notifications')) return;
    const messagePage = event.target.closest('[data-dc-message-page]');
    if (messagePage) filter(document.getElementById('dc-message-filter'), {page:messagePage.dataset.dcMessagePage});
    const copy = event.target.closest('[data-dc-copy]');
    if (copy) navigator.clipboard.writeText(copy.dataset.dcCopy).then(()=>toast('Đã chép nội dung tin.')).catch(()=>toast('Không chép được. Hãy chọn và sao chép nội dung tin.','error'));
    if (tab && form) {
      const key = tab.dataset.dcTab;
      if (form.elements.tab.value === key && !document.querySelector('#dc-content .htmx-request')) return;
      filter(form, {tab:key, page:'1', due:'', quick:'', progress:key === 'stock' ? 'open' : '',
        inventory:'', sort:defaultSort(key), ...(['stock','samples'].includes(key) ? {source:''} : {})});
    }
    const work = event.target.closest('[data-dc-work]');
    if (work && form) {
      filter(form, {tab:'all', page:'1', quick:work.getAttribute('aria-pressed') === 'true' ? '' : work.dataset.dcWork,
        progress:'', inventory:'', sort:'priority'});
    }
    if (event.target.closest('[data-dc-clear-work]') && form) filter(form, {quick:'', page:'1'});
    if (event.target.closest('[data-dc-refresh]') && form) filter(form, {refresh:'1'});
    const page = event.target.closest('[data-dc-page]');
    if (page && form) filter(form, {page:page.dataset.dcPage});
    if (event.target.closest('[data-dc-retry]') && form) filter(form, {refresh:'1'});
    if (event.target.closest('[data-dc-reset]') && form) {
      ['q', 'start', 'end', 'due', 'quick', 'progress', 'inventory', 'source'].forEach(name => { if(form.elements[name]) form.elements[name].value = ''; });
      if(form.elements.tab.value==='stock'){if(form.elements.inventory)form.elements.inventory.value='';form.elements.progress.value='open';}
      form.elements.mine.checked = false;
      filter(form, {page:'1', sort:defaultSort(form.elements.tab.value)});
    }
    if (event.target.closest('[data-dc-print]')) window.print();
    const customer = event.target.closest('[data-dc-customer]');
    if (customer) {
      document.querySelector('#dc-save [name=CustID]').value = customer.dataset.dcCustomer;
      document.getElementById('dc-customer-results').textContent = 'Đã chọn: ' + customer.dataset.name;
    }
    const add = event.target.closest('[data-dc-add-line]');
    if (add) {
      const total = document.getElementById('id_items-TOTAL_FORMS');
      const n = Number(total.value);
      if (n >= 50) { toast('Mỗi phiếu tối đa 50 món.', 'warning'); return; }
      const template = document.getElementById('dc-empty-line');
      document.getElementById('dc-lines').insertAdjacentHTML('beforeend', template.innerHTML.replaceAll('__prefix__', String(n)));
      total.value = n + 1;
      total.form.dataset.dirty='1';
      const line = document.querySelector('#dc-lines .dc-line:last-child');
      field(line, 'Mode').value = add.dataset.dcAddLine || 'new'; mode(line);
      field(line, add.dataset.dcAddLine === 'stock' ? 'ProductCode' : 'ProductDesc').focus();
      window.dcEditorRecalculate?.();
    }
  });
  document.addEventListener('change', event => {
    if(event.target.closest('#dc-filter') && event.target.name!=='page') document.getElementById('dc-filter').elements.page.value='1';
    const selection=document.getElementById('dc-reminder-selection');
    if (selection && event.target.closest('#dc-reminder-selection')) {
      const boxes=[...selection.querySelectorAll('input[name=orders]')];
      if(event.target.matches('[data-dc-select-all]')) boxes.forEach(box=>box.checked=event.target.checked);
      const count=boxes.filter(box=>box.checked).length, all=selection.querySelector('[data-dc-select-all]');
      if(all) {all.checked=count>0 && count===boxes.length; all.indeterminate=count>0 && count<boxes.length;}
      selection.querySelector('[data-dc-selected-count]').textContent=`${count} phiếu đã chọn`;
      selection.querySelector('[data-dc-bulk-compose]').disabled=count===0 || count>200;
      if(count>200) toast('Mỗi lượt tối đa 200 phiếu.','warning');
    }
    if (event.target.closest('#dc-message-filter') && event.target.name !== 'page') document.getElementById('dc-message-filter').elements.page.value = '1';
    if (event.target.matches('#dc-lines [name$="-Mode"]')) mode(event.target.closest('.dc-line'));
  });
  const searches = new WeakMap();
  document.addEventListener('input', event => {
    const filters=event.target.closest('#dc-filter,#dc-message-filter');
    if (filters && event.target.name!=='page') filters.elements.page.value='1';
    if(event.target.matches('#dc-lines [name$="-SampleCode"]')) {lookupSample(event.target);return;}
    if (!event.target.matches('#dc-lines [name$="-ProductCode"]')) return;
    const input = event.target, line = input.closest('.dc-line'), results = line.querySelector('.dc-stock-results');
    const previous = searches.get(input);
    if (previous) { clearTimeout(previous.timer); previous.controller.abort(); }
    const query = input.value.trim(), controller = new AbortController();
    results.replaceChildren();
    if (field(line,'Mode').value==='stock') {
      ['ProductDesc','GoldCode','GoldWeight','DiamondWeight','TotalWeight','Size','TaskPrice'].forEach(key=>{field(line,key).value='';});
      line.classList.remove('is-verified'); window.dcEditorRecalculate?.();
    }
    if (query.length < 2 || field(line,'Mode').value !== 'stock') return;
    const timer = setTimeout(async () => {
      results.textContent = 'Đang tìm hàng trong kho…';
      try {
        const form = document.getElementById('dc-save');
        const url = new URL(form.dataset.productsUrl, location.origin);
        url.searchParams.set('q', query); url.searchParams.set('units', form.dataset.units); url.searchParams.set('exact','1');
        const response = await fetch(url, {signal:controller.signal, headers:{'Accept':'application/json'}});
        if (!response.ok) throw new Error('Không tải được hàng trong kho. Vui lòng thử lại.');
        const data = await response.json();
        if (!input.isConnected || input.value.trim() !== query || field(line,'Mode').value !== 'stock') return;
        results.replaceChildren();
        if (data.rows.length!==1) {results.textContent='Mã chưa đúng hoặc hàng không còn sẵn. Quét/nhập lại mã.'; return;}
        const row=data.rows[0];
        if(row.sample_holder) results.textContent='Đang giữ mẫu cho phiếu '+row.sample_holder+' · Kiểm tra hàng trước khi giao.';
        ['ProductCode','ProductDesc','GoldCode','TotalWeight','DiamondWeight','GoldWeight'].forEach(key=>{field(line,key).value=row[key]??'';});
        window.dcSetWeightValue?.(field(line,'GoldWeight'),row.GoldWeight||'0');
        field(line,'Size').value=row.RingSize||'';
        window.dcSetMoneyValue?.(field(line,'TaskPrice'),row.TaskPrice||'0');
        line.classList.add('is-verified');
        window.dcEditorRecalculate?.();
      } catch (error) { if (error.name !== 'AbortError' && input.isConnected) results.textContent = error.message; }
    }, 300);
    searches.set(input, {timer,controller});
  });
  document.addEventListener('keydown', event => {
    if(event.key==='Enter' && event.target.matches('#dc-lines [name$="-SampleCode"]')) {
      event.preventDefault();lookupSample(event.target,true);return;
    }
    if (event.key==='Enter' && event.target.matches('#dc-lines [name$="-ProductCode"]')) {
      event.preventDefault(); event.target.dispatchEvent(new Event('input',{bubbles:true})); return;
    }
    const tab = event.target.closest('[data-dc-tab]');
    if (tab && ['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
      event.preventDefault();
      const tabs = [...document.querySelectorAll('[data-dc-tab]')], index = tabs.indexOf(tab);
      const next = event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs.at(-1) : tabs[(index + (event.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
      next.focus(); next.click();
    }
  });
  document.body.addEventListener('depositSaved', event => {
    window.closeKhblModal({depositSaved:true}); toast(event.detail.message,event.detail.tone || 'success'); htmx.trigger(document.body, 'depositRefresh');
    if(event.detail.open_url) htmx.ajax('GET',event.detail.open_url,{target:'#modal-root'});
  });
  document.body.addEventListener('htmx:afterSwap', event => {
    if (event.detail.target.id === 'modal-root') {
      document.querySelector('#modal-root .dc-popup')?.classList.add('dc-purple');
      bindLines();
      const error = document.querySelector('[data-dc-error]');
      if (error) {
        toast(error.textContent, 'error');
        const invalid=document.querySelector('#modal-root [aria-invalid=true]:not(:disabled):not([type=hidden])');
        invalid?.focus();
      }
    }
  });
  ['htmx:responseError','htmx:sendError'].forEach(name => document.body.addEventListener(name, () => toast('Không hoàn tất yêu cầu. Kiểm tra kết nối / quyền truy cập rồi tải lại danh sách.', 'error')));
})();
