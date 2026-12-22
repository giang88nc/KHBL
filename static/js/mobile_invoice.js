(function(){
 const f=document.getElementById('mobile-invoice-form');if(!f||f.dataset.bound)return;f.dataset.bound='1';
 const save=document.getElementById('invoice-save-button'),label=save&&save.textContent;
 function feedback(text){const box=document.getElementById('invoice-feedback');if(!box)return;box.replaceChildren();const p=document.createElement('p');p.className='invoice-error';p.setAttribute('role','alert');p.textContent=text;box.append(p);}
 f.addEventListener('htmx:beforeRequest',()=>{
   f.setAttribute('aria-busy','true');if(save){save.disabled=true;save.textContent='Đang lưu…';}
   const box=document.getElementById('invoice-feedback');if(box){const p=document.createElement('p');p.id='invoice-saving';p.setAttribute('role','status');p.textContent='Đang lưu thông tin hóa đơn…';box.replaceChildren(p);}
 });
 f.addEventListener('htmx:afterRequest',event=>{
   f.removeAttribute('aria-busy');if(save){save.disabled=false;save.textContent=label;}
   const loading=document.getElementById('invoice-saving');if(loading)loading.remove();
   const xhr=event.detail.xhr;if(xhr&&xhr.status>=400)feedback('Chưa lưu được thông tin (HTTP '+xhr.status+'). Vui lòng kiểm tra và thử lại.');
 });
 ['htmx:sendError','htmx:timeout'].forEach(name=>f.addEventListener(name,()=>{
   f.removeAttribute('aria-busy');if(save){save.disabled=false;save.textContent=label;}
   feedback('Chưa nhận được kết quả từ máy chủ. Kiểm tra lại hóa đơn trước khi gửi lại.');
 }));
 const cash=Number(f.dataset.cash),input=f.querySelector('[data-tender]'),hidden=f.elements.tender;
 const fmt=n=>n.toLocaleString('vi-VN');
 function update(){
   if(!/^[\d.\s]*$/.test(input.value)){input.setCustomValidity('Chỉ nhập số tiền nguyên, không âm.');return;}
   const n=Number(input.value.replace(/[.\s]/g,'')||0);
   if(!Number.isSafeInteger(n)||n<0){input.setCustomValidity('Số tiền không hợp lệ.');return;}
   input.setCustomValidity('');hidden.value=String(n);input.value=fmt(n);
   f.querySelector('[data-change-label]').textContent=n<cash?'Còn thiếu':'Tiền trả lại';
   f.querySelector('[data-change]').textContent=fmt(Math.abs(n-cash))+'đ';
   f.querySelectorAll('[data-quick-tender]').forEach(button=>{
     const selected=Number(button.dataset.quickTender)===n;
     button.classList.toggle('is-selected',selected);button.setAttribute('aria-pressed',String(selected));
   });
 }
 input.addEventListener('input',update);
 if(cash>0){
   f.querySelector('[data-tender-exact]').addEventListener('click',()=>{input.value=String(cash);update();});
   f.querySelector('[data-tender-clear]').addEventListener('click',()=>{input.value='';update();input.value='';input.focus();});
   // Examine seven change bands, then discard repeated rounding and amounts
   // finer than a previously chosen thousands/tens/hundreds pattern.
   const notes=[500000,200000,100000,50000,20000,10000,5000,2000,1000];
   const bands=[[0,5000],[5000,10000],[10000,20000],[20000,50000],
                [50000,100000],[100000,200000],[200000,499999]];
   const values=[];
   let minimumScale=1000;
   if(Number.isSafeInteger(cash))for(const [lower,upper] of bands){
     const start=cash+lower+1;
     if(!Number.isSafeInteger(start))continue;
     const candidates=notes.map(step=>({step,tender:Math.ceil(start/step)*step}))
       .filter(({step,tender})=>Number.isSafeInteger(tender)&&tender-cash>lower&&tender-cash<=upper
         &&step>=minimumScale&&tender===Math.ceil(cash/step)*step);
     // notes are descending: first candidate is the simplest rounded amount.
     if(candidates.length){
       const chosen=candidates[0];values.push(chosen.tender);
       minimumScale=Math.max(minimumScale,10**Math.floor(Math.log10(chosen.step)));
     }
   }
   function badge(root,n,text,title){
     const b=document.createElement('button');b.type='button';b.textContent=text;b.title=title;
     b.dataset.quickTender=String(n);b.setAttribute('aria-pressed','false');b.setAttribute('aria-label',title);
     b.addEventListener('click',()=>{input.value=String(n);update();});root.append(b);
   }
   const receive=f.querySelector('[data-quick]'),change=f.querySelector('[data-quick-change]');
   for(const n of values)badge(receive,n,fmt(n),'Khách đưa '+fmt(n)+'đ · thối '+fmt(n-cash)+'đ');
   if(change)for(const amount of [10000,20000,50000,100000,200000,300000,400000]){
     const tender=cash+amount;
     if(Number.isSafeInteger(tender))badge(change,tender,fmt(amount),'Thối '+fmt(amount)+'đ · khách đưa '+fmt(tender)+'đ');
   }
   update();
 }else input.value=fmt(Number(hidden.value)||0);
})();
