(function(){
 'use strict';
 if(window.KHBLCameraCapture)return;
 const endpoint='/banle/mobile/camera/photos/';
 const icons={qr:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3h6v6H3zM15 3h6v6h-6zM3 15h6v6H3zM15 15h3v3h-3zM21 15v6h-6"/></svg>',barcode:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4v16M6 4v16M8 4v16M12 4v16M15 4v16M17 4v16M21 4v16"/></svg>',matrix:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3v18h18M7 3h2M13 3h2M19 3h2M21 7v2M21 13v2M7 7h3v3H7zM14 7h3v3h-3zM7 14h3v3H7zM14 14h3v3h-3z"/></svg>',warning:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 10 18H2zM12 8v6"/><circle cx="12" cy="17" r=".6"/></svg>'};
 let current;
 function toast(text){const node=document.createElement('div');node.className='mcc-toast';node.setAttribute('role','status');node.textContent=text;document.body.append(node);setTimeout(()=>node.remove(),4500);}
 function captureId(){if(crypto.randomUUID)return crypto.randomUUID();const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;const s=Array.from(b,x=>x.toString(16).padStart(2,'0')).join('');return s.slice(0,8)+'-'+s.slice(8,12)+'-'+s.slice(12,16)+'-'+s.slice(16,20)+'-'+s.slice(20);}
 function create(options={}){
  // Do not even create a native capture control while the dashboard is idle.
  let native=null;
  let dialog,blob,url,id,saving=false,task,listener,scanEpoch=0,oldOverflow,checked=false;
  const owner=()=>typeof options.owner==='function'?options.owner():options.owner;
  function releaseNative(){if(!native)return;native.value='';native.remove();native=null;}
  function openNative(){
   if(saving||document.hidden)return;options.stop?.();releaseNative();
   const input=document.createElement('input');native=input;input.type='file';input.accept='image/*';input.setAttribute('capture','environment');input.hidden=true;document.body.append(input);
   input.onchange=()=>{options.stop?.();if(native!==input)return;const selected=input.files[0];releaseNative();if(selected)preview(selected);};
   input.addEventListener('cancel',()=>{options.stop?.();if(native===input)releaseNative();});input.click();
  }
  function detach(){scanEpoch++;if(task&&listener)task.listeners.delete(listener);task=null;listener=null;}
  function close(){if(saving)return;options.stop?.();detach();if(dialog){dialog.close();dialog.remove();dialog=null;}if(url)URL.revokeObjectURL(url);url=null;blob=null;if(oldOverflow!==undefined){document.body.style.overflow=oldOverflow;oldOverflow=undefined;}if(current===controller)current=null;}
  function capture(){if(saving)return;current?.close();openNative();}
  function state(kind,caption,icon='qr'){
   if(!dialog)return;const button=dialog.querySelector('[data-mcc-check]');button.classList.remove('is-readable','is-warning','is-loading');button.classList.toggle('is-mixed',icon==='mixed');if(kind)button.classList.add('is-'+kind);button.innerHTML=icon==='mixed'?icons.qr+icons.barcode:icons[icon];button.setAttribute('aria-label',caption||'Kiểm tra mã trên ảnh');button.setAttribute('aria-busy',String(kind==='loading'));dialog.querySelector('[data-mcc-caption]').textContent=caption;
  }
  function check(){
   if(!blob||!dialog||saving)return;detach();checked=true;const epoch=scanEpoch;state('loading','');
   task=window.KHBLPhotoCodes.scan(blob,{url:endpoint,action:'prepare',headers:{'X-Camera-Owner':owner()||''}});
   listener=()=>{if(!dialog||scanEpoch!==epoch||!task.done)return;
    if(task.multiple){state('warning','Hơn 1 mã trên hình','warning');return;}
    const codes=task.serverCodes;
    if(codes.length){
     const qr=codes.some(c=>c.kind==='qr'),barcode=codes.some(c=>c.kind==='barcode'),matrix=codes.some(c=>c.kind==='2d');
     const labels=[...new Set(codes.map(c=>(c.kind==='qr'?'QR':c.kind==='barcode'?'Barcode':c.kind==='2d'?'2D code':'Mã')+(c.format_label==='QR'?'':' · '+c.format_label)))];
     state('readable',labels.join(' | '),qr&&barcode?'mixed':qr?'qr':barcode?'barcode':matrix?'matrix':'warning');
    }else state(task.available?'warning':'',task.available?'Chưa đọc được mã trên ảnh':'Chưa xác minh được mã. Chạm để thử lại.','warning');
   };listener();if(!task.done)task.listeners.add(listener);
  }
  async function save(){
   if(!blob||saving||!dialog)return;saving=true;options.stop?.();const box=dialog,error=box.querySelector('[data-mcc-error]'),button=box.querySelector('[data-mcc-save]');
   error.textContent='';button.textContent='Đang lưu…';box.querySelectorAll('button').forEach(b=>b.disabled=true);
   // Reuse the in-flight check before saving, so the server decodes this image once.
   if(checked&&task&&!task.done){button.textContent='Đang kiểm tra…';await task.promise;button.textContent='Đang lưu…';}
   const data=new FormData();data.append('capture_id',id);if(task?.prepared)data.append('prepared',task.prepared);else data.append('photo',blob,'capture.jpg');
   const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),25000);
   try{let response=await fetch(endpoint,{method:'POST',body:data,headers:{'X-Camera-Owner':owner()||''},credentials:'same-origin',cache:'no-store',signal:abort.signal});let result=await response.json();
    if(response.status===409&&result.code==='prepared_expired'){data.delete('prepared');data.append('photo',blob,'capture.jpg');response=await fetch(endpoint,{method:'POST',body:data,headers:{'X-Camera-Owner':owner()||''},credentials:'same-origin',cache:'no-store',signal:abort.signal});result=await response.json();}
    if(!response.ok||!result.ok)throw new Error(result.error||'Không lưu được ảnh.');
    saving=false;close();toast('Đã lưu '+result.filename);options.saved?.(result);document.dispatchEvent(new CustomEvent('khbl:camera-photo-saved',{detail:result}));
   }catch(e){error.textContent=e.name==='AbortError'?'Lưu quá lâu. Bấm Lưu ảnh để thử lại; cùng ảnh sẽ không tạo bản trùng.':e.message;}
   finally{clearTimeout(timer);saving=false;if(dialog===box){button.textContent='Lưu ảnh';box.querySelectorAll('button').forEach(b=>b.disabled=false);}}
  }
  function preview(selected){
   options.stop?.();if(!selected)return;if(selected.size>15*1024*1024){toast('Ảnh tối đa 15 MB. Vui lòng chụp lại.');return;}
   close();current=controller;blob=selected;checked=false;id=captureId();url=URL.createObjectURL(blob);dialog=document.createElement('dialog');dialog.className='mcc-preview';dialog.setAttribute('aria-label','Xem trước ảnh');
   dialog.innerHTML='<div class="mcc-layout"><div class="mcc-head"><button type="button" class="mcc-close" aria-label="Đóng xem trước">×</button>Xem trước ảnh</div><div class="mcc-image"><img alt="Ảnh vừa chụp"></div><div class="mcc-footer"><button type="button" class="mcc-check" data-mcc-check aria-label="Kiểm tra QR và barcode">'+icons.qr+'</button><p class="mcc-check-caption" data-mcc-caption role="status" aria-live="polite"></p><div class="mcc-actions"><button type="button" data-mcc-retake>Chụp lại</button><button type="button" data-mcc-save>Lưu ảnh</button></div><p class="mcc-error" data-mcc-error role="alert"></p></div></div>';
   document.body.append(dialog);dialog.querySelector('img').src=url;oldOverflow=document.body.style.overflow;document.body.style.overflow='hidden';dialog.showModal();
   dialog.querySelector('.mcc-close').onclick=close;dialog.querySelector('[data-mcc-retake]').onclick=openNative;dialog.querySelector('[data-mcc-check]').onclick=check;dialog.querySelector('[data-mcc-save]').onclick=save;
   dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
   check();
  }
  const controller={capture,preview,close,get open(){return !!dialog;}};
  window.addEventListener('pagehide',()=>{options.stop?.();releaseNative();close();});return controller;
 }
 window.KHBLCameraCapture={create};
 const nav=document.querySelector('[data-mobile-native-camera]');if(nav){const controller=create({owner:()=>document.querySelector('meta[name=khbl-camera-owner]')?.content});nav.addEventListener('click',e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;e.preventDefault();controller.capture();});}
})();
