(() => {
  const desk=document.querySelector('.price-desk');if(!desk)return;
  const $=id=>document.getElementById(id),tabs=[...document.querySelectorAll('[data-market-tab]')];
  const format=new Intl.NumberFormat('vi-VN',{minimumFractionDigits:2,maximumFractionDigits:4});
  const time=v=>v?new Date(v).toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',hour:'2-digit',minute:'2-digit',day:'2-digit',month:'2-digit',year:'numeric'}):'—';
  const sources={fx:{panel:'fx-bank-vcb',name:'Vietcombank',url:desk.dataset.fxUrl,interval:300000,fields:['buy','transfer','sell'],data:null,loading:false,last:0},
    exim:{panel:'fx-bank-exim',name:'Eximbank',url:desk.dataset.eximUrl,interval:120000,fields:['buy','transfer','cash_sell','sell'],data:null,loading:false,last:0}};
  let active='gold';
  const render=key=>{
    const source=sources[key],data=source.data,body=$(key+'-rows');body.replaceChildren();
    const stale=data.stale||!data.ok||!data.published_at||(key!=='exim'&&Date.now()-new Date(data.published_at).getTime()>86400000);
    const carried=key==='exim'&&data.carry_forward;
    $(source.panel).classList.toggle('is-stale',!!stale);
    $(key+'-published').textContent='Nguồn: '+time(data.published_at);
    const status=$(key+'-status');status.classList.toggle('is-warning',!!stale||!!carried);
    status.textContent=!data.ok?(data.error||'Nguồn mất kết nối')+' · dữ liệu giữ lại có thể đã cũ.':stale?'Nguồn cũ hoặc chưa xác minh được phiên gần nhất · chỉ dùng tham khảo.':carried?'Ngân hàng chưa có phiên mới · đang dùng phiên '+time(data.published_at)+' đã kiểm tra lại.':
      '✓ '+source.name+(key==='exim'?' · Hội sở · phiên '+(data.quote_number||'—'):'')+' · đã đọc nguồn chính thức.';
    (data.rows||[]).forEach(row=>{
      const tr=document.createElement('tr'),name=document.createElement('th');name.scope='row';name.textContent=row.code;name.title=row.name||row.code;
      const small=document.createElement('small');small.textContent=key==='exim'&&row.variant!==row.code?row.variant:row.name||'';name.append(small);tr.append(name);
      source.fields.forEach(field=>{
        const td=document.createElement('td');td.className='right num fx-rate fx-rate--'+field;
        const valid=row[field]!==null&&row[field]!==undefined&&Number.isFinite(Number(row[field]))&&Number(row[field])>0;
        td.textContent=valid?format.format(Number(row[field])):'—';td.title=valid?'VND / 1 '+row.code:'Nguồn không niêm yết mức này';tr.append(td);
      });body.append(tr);
    });
    if(!data.rows?.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=source.fields.length+1;td.className='pg-gia__empty';td.textContent=data.error||'Chưa có ngoại tệ.';tr.append(td);body.append(tr);}
    $(key+'-check-time').textContent='Kiểm tra '+time(data.checked_at)+' · đã đọc '+time(data.fetched_at);
  };
  const refresh=async key=>{
    const source=sources[key];if(source.loading)return;source.loading=true;$(key+'-refresh').disabled=true;
    $(key+'-status').textContent='Đang kiểm tra tỷ giá '+source.name+'…';
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
    try{
      const response=await fetch(source.url,{headers:{Accept:'application/json'},signal:controller.signal});
      if(!response.ok)throw Error();const data=await response.json();if(!Array.isArray(data.rows))throw Error();
      source.data=data;source.last=Date.now();render(key);
    }catch(_){source.data={...(source.data||{rows:[],published_at:null,fetched_at:null}),ok:false,stale:true,error:'Không kết nối được webapp',checked_at:new Date().toISOString()};render(key);}
    finally{clearTimeout(timeout);source.loading=false;$(key+'-refresh').disabled=false;}
  };
  const select=tab=>{
    active=tab.dataset.marketTab;
    tabs.forEach(button=>{const chosen=button===tab;button.setAttribute('aria-selected',String(chosen));button.tabIndex=chosen?0:-1;$(button.getAttribute('aria-controls')).hidden=!chosen;});
    if(active==='fx')Object.keys(sources).forEach(key=>{const source=sources[key];if(!source.data||Date.now()-source.last>=source.interval)refresh(key);else render(key);});
    window.dispatchEvent(new CustomEvent('price:market-tab',{detail:{tab:active}}));
  };
  tabs.forEach((tab,index)=>{
    tab.addEventListener('click',()=>select(tab));
    tab.addEventListener('keydown',event=>{
      const next=event.key==='ArrowRight'?(index+1)%tabs.length:event.key==='ArrowLeft'?(index+tabs.length-1)%tabs.length:event.key==='Home'?0:event.key==='End'?tabs.length-1:undefined;
      if(next===undefined)return;event.preventDefault();tabs[next].focus();select(tabs[next]);
    });
  });
  Object.keys(sources).forEach(key=>$(key+'-refresh').addEventListener('click',()=>refresh(key)));
  const refreshVisible=()=>{if(!document.hidden&&active==='fx')Object.keys(sources).forEach(key=>{const source=sources[key];if(!source.data||Date.now()-source.last>=source.interval)refresh(key);});};
  setInterval(refreshVisible,10000);document.addEventListener('visibilitychange',refreshVisible);
})();
