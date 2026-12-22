/* Popup đặt cọc: tính tiền số nguyên cố định, khách hàng và popup khách lồng. */
(() => {
  'use strict';
  const SCALE=100000000n, fmt=new Intl.NumberFormat('vi-VN');
  const field=(row,key)=>row.querySelector(`[name$="-${key}"]`);
  const form=()=>document.getElementById('dc-save');
  function notes() {try {const n=JSON.parse(form()?.elements.NoteEntries?.value||'[]');return Array.isArray(n)?n:[];}catch(_){return [];}}
  function renderNotes(entries=notes()) {
    const root=document.getElementById('dc-note-list'); if(!root) return;
    form().elements.NoteEntries.value=JSON.stringify(entries);root.replaceChildren();
    entries.forEach((entry,index)=>{
      const row=document.createElement('div');row.className='dc-note-entry';
      const text=document.createElement('span'), date=document.createElement('b'), content=document.createElement('span');
      date.textContent=entry.date?entry.date.split('-').reverse().join('/')+': ':'Ghi chú cũ: ';
      content.textContent=entry.text;text.append(date,content);
      const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.title='Bỏ dòng ghi chú khi lưu';remove.setAttribute('aria-label','Bỏ ghi chú '+(index+1));
      remove.onclick=()=>{const current=notes();current.splice(index,1);form().dataset.dirty='1';renderNotes(current);};row.append(text);
      if(index>=Number(form().dataset.savedNotes||0)) row.append(remove);root.append(row);
    });
    if(!entries.length){const empty=document.createElement('small');empty.textContent='Chưa có ghi chú.';root.append(empty);}
  }
  function addNote() {
    const input=form()?.elements.NoteText, text=input?.value.trim();if(!text) return;
    const entries=notes();entries.push({date:document.getElementById('dc-today').value,text});renderNotes(entries);input.value='';input.focus();
  }
  function hidePromise() {const menu=document.querySelector('.dc-promise-menu');if(menu) menu.hidden=true;document.querySelector('[data-dc-promise-toggle]')?.setAttribute('aria-expanded','false');}
  function unlockEditor() {
    const f=form(); if(!f||document.querySelector('.dc-passcode')) return;
    const dialog=document.createElement('dialog');dialog.className='dc-passcode';dialog.dataset.khblLopCon='';
    dialog.innerHTML='<form><h3>Xác nhận Passcode</h3><p>Dùng PASSCODE riêng để sửa toàn phiếu và thu bổ sung cọc.</p><label>Passcode<input type="password" name="passcode" autocomplete="off" required maxlength="128"></label><p role="alert" data-dc-passcode-error></p><div><button type="button" data-close>Đóng</button><button type="submit">Xác nhận</button></div></form>';
    document.body.append(dialog);dialog.showModal();
    const close=()=>{dialog.close();dialog.remove();};dialog.querySelector('[data-close]').onclick=close;dialog.addEventListener('cancel',close);
    dialog.querySelector('form').onsubmit=async event=>{
      event.preventDefault();const button=dialog.querySelector('[type=submit]');button.disabled=true;
      const data=new FormData();data.set('csrfmiddlewaretoken',f.elements.csrfmiddlewaretoken.value);data.set('token',f.elements.token.value);data.set('passcode',dialog.querySelector('input').value);
      try {
        const response=await fetch(f.dataset.unlockUrl,{method:'POST',body:data});const result=await response.json();
        if(!response.ok||!result.grant) throw Error(result.error||'Không xác nhận được Passcode.');
        if(form()!==f) {close();return;}
        f.elements.edit_grant.value=result.grant;f.dataset.editLocked='0';
        f.querySelectorAll('[data-dc-protected]').forEach(el=>el.disabled=false);
        ['CustID','DocumentPhone','CashDeposit','BankDeposit','TienCoc','Requirements'].forEach(key=>{if(f.elements[key])f.elements[key].disabled=false;});
        (f.elements.deposit_mode?['TienCoc']:['CashDeposit','BankDeposit']).forEach(key=>f.elements[key].readOnly=false);
        f.querySelectorAll('[data-dc-add-line]').forEach(el=>el.disabled=false);
        const rich=f.querySelector('[data-dc-rich-editor]');if(rich)window.dcRefreshRequirements?.(f);
        f.querySelectorAll('[name=RequirementsEnabled]').forEach(el=>el.disabled=false);
        f.querySelector('[data-dc-unlock]').hidden=true;
        close();window.dcToast?.('Đã mở sửa phiếu. Ghi chú cũ vẫn được giữ nguyên.');
      } catch(error) {dialog.querySelector('[data-dc-passcode-error]').textContent=error.message;dialog.querySelector('input').value='';dialog.querySelector('input').focus();}
      finally {button.disabled=false;}
    };
  }
  function addDeposit(){
    const f=form();if(!f||f.dataset.editLocked==='1'||document.querySelector('.dc-add-deposit'))return;
    const dialog=document.createElement('dialog');dialog.className='dc-passcode dc-add-deposit';dialog.dataset.khblLopCon='';
    if(f.elements.deposit_mode) {
      dialog.innerHTML='<form><h3>Thu thêm tiền cọc</h3><label>Số tiền bổ sung (₫)<input required inputmode="decimal" autocomplete="off"></label><p role="status"></p><div><button type="button" data-close>Đóng</button><button type="submit">Cộng vào phiếu</button></div></form>';
      const input=dialog.querySelector('input'), current=readMoney(f.elements.TienCoc);
      const close=()=>dialog.close();
      dialog.addEventListener('close',()=>dialog.remove(),{once:true});
      dialog.querySelector('[data-close]').onclick=close;
      input.oninput=()=>{
        formatInput(input);
        input.setCustomValidity(readMoney(input)>0n?'':'Nhập khoản thu bổ sung lớn hơn 0.');
        dialog.querySelector('p').textContent='Tổng cọc mới '+money(current+readMoney(input));
      };
      dialog.querySelector('form').onsubmit=e=>{
        e.preventDefault();
        if(form()===f&&readMoney(input)>0n){
          window.dcSetMoneyValue(f.elements.TienCoc,decimal(current+readMoney(input)));
          f.dataset.dirty='1';recalculate();
          window.dcToast?.('Đã cộng khoản bổ sung. Bấm Lưu phiếu để cập nhật.');
        }
        close();
      };
      document.body.append(dialog);dialog.showModal();input.focus();return;
    }
    dialog.innerHTML='<form><h3>Thu bổ sung vào phiếu cọc</h3><label>Tiền mặt thêm (₫)<input name="cash" value="0" inputmode="decimal" autocomplete="off"></label><label>Chuyển khoản thêm (₫)<input name="bank" value="0" inputmode="decimal" autocomplete="off"></label><p role="alert"></p><div><button type="button" data-close>Đóng</button><button type="submit">Cộng vào phiếu</button></div></form>';
    const close=()=>{dialog.close();dialog.remove();};dialog.querySelector('[data-close]').onclick=close;dialog.addEventListener('cancel',close);document.body.append(dialog);dialog.showModal();dialog.querySelector('input').focus();
    const units=value=>{const raw=value.replace(/[.\s₫]/g,'').replace(',','.');if(!/^\d+(?:\.\d{1,3})?$/.test(raw))throw Error('Nhập số tiền hợp lệ, lớn hơn hoặc bằng 0.');const [a,b='']=raw.split('.');return BigInt(a)*1000n+BigInt(b.padEnd(3,'0'));};
    const legacyDecimal=value=>(value/1000n).toString()+'.'+(value%1000n).toString().padStart(3,'0');
    dialog.querySelector('form').onsubmit=event=>{event.preventDefault();try{
      if(form()!==f){close();return;}const cash=units(dialog.querySelector('[name=cash]').value),bank=units(dialog.querySelector('[name=bank]').value);if(cash+bank<=0)throw Error('Nhập khoản thu bổ sung lớn hơn 0.');
      window.dcSetMoneyValue(f.elements.CashDeposit,legacyDecimal(units(f.elements.CashDeposit.value)+cash));window.dcSetMoneyValue(f.elements.BankDeposit,legacyDecimal(units(f.elements.BankDeposit.value)+bank));f.dataset.dirty='1';recalculate();close();window.dcToast?.('Đã cộng khoản bổ sung. Bấm Lưu phiếu để cập nhật.');
    }catch(error){dialog.querySelector('p').textContent=error.message;}};
  }
  // Hai nhóm chia sẻ thao tác chọn ảnh, mỗi vị trí vẫn là một trường riêng trên phiếu.
  const photoPreview=slot=>slot.querySelector('[data-dc-photo-preview]');
  const freeSlots=group=>[...group.querySelectorAll('[data-photo-slot]')].filter(slot=>photoPreview(slot).hidden);
  function setPhoto(slot, file, remove=false) {
    const group=slot.closest('.dc-photo-group'), image=photoPreview(slot);
    const input=slot.querySelector('input[type=file]'), button=slot.querySelector('.dc-photo-preview');
    if(file) {
      const transfer=new DataTransfer();
      transfer.items.add(file);
      input.files=transfer.files;
    } else input.value='';
    if(image.dataset.objectUrl) {
      URL.revokeObjectURL(image.dataset.objectUrl);
      delete image.dataset.objectUrl;
    }
    if(file) image.dataset.objectUrl=URL.createObjectURL(file);
    const src=remove?'':image.dataset.objectUrl||image.dataset.original;
    if(src) image.src=src;
    else image.removeAttribute('src');
    image.hidden=!src;
    slot.querySelector('[name^=remove_photo_]').value=remove?'1':'0';
    button.classList.toggle('is-removed',remove);
    button.querySelector('.dc-photo-empty').textContent=remove?'↶':'＋';
    button.title=(remove?'Khôi phục ':src?'Xem ':'Chọn ')+image.alt.toLowerCase();
    const capacity=group.querySelectorAll('[data-photo-slot]').length;
    group.querySelector('.dc-photo-label span').textContent=(capacity-freeSlots(group).length)+'/'+capacity;
    input.form.dataset.dirty='1';
  }
  async function addPhotos(group,files,target) {
    if(!files.length||!group?.isConnected||group.closest('[aria-busy=true]')||!group.querySelector('[data-dc-photo-input]:enabled')) return;
    const slots=target?[target]:freeSlots(group);
    let error;
    if(!slots.length) error='Đã đủ ảnh. Bấm vào ảnh muốn thay.';
    else if(files.length>slots.length) error=group.dataset.label+' còn '+slots.length+' ô trống. Vui lòng chọn lại.';
    else if(files.some(file=>!file.size||!['image/jpeg','image/png','image/webp'].includes(file.type))) error='Chọn ảnh JPEG, PNG hoặc WebP.';
    else if(files.some(file=>file.size>10*1024*1024)) error='Mỗi ảnh tối đa 10 MB.';
    if(error) {window.dcToast?.(error,'warning');return;}
    // Kiểm tra cả lượt trước khi thay bất kỳ ảnh nào trên phiếu.
    group.setAttribute('aria-busy','true');
    group.inert=true;
    try {
      await Promise.all(files.map(async file=>{
        const image=new Image();
        image.src=URL.createObjectURL(file);
        try {
          await image.decode();
          if(image.naturalWidth*image.naturalHeight>25000000) throw new RangeError();
        } finally {URL.revokeObjectURL(image.src);}
      }));
      if(!group.isConnected) return;
      files.forEach((file,index)=>setPhoto(slots[index],file));
    } catch(e) {
      window.dcToast?.(e instanceof RangeError?'Ảnh quá lớn. Tối đa 25 megapixel mỗi ảnh.':'Không đọc được ảnh. Vui lòng chọn ảnh khác.','warning');
      return;
    } finally {
      group.removeAttribute('aria-busy');
      group.inert=false;
    }
    slots[0].querySelector('button').focus({preventScroll:true});
  }
  const returnStage=value=>['ready','cancel_keep','cancel_refund','delivered'].includes(value);
  function askReturn(f,submitter,codes) {
    if(document.querySelector('.dc-return-samples')) return;
    const dialog=document.createElement('dialog');
    dialog.className='dc-passcode dc-return-samples';
    dialog.dataset.khblLopCon='';
    dialog.innerHTML='<form method="dialog"><h3>Trả hàng mẫu về KHO?</h3><p></p><p>Chỉ chọn Có khi đã nhận lại đủ mẫu. Cả hai lựa chọn đều lưu phiếu.</p><div><button value="no" autofocus>Không · Vẫn giữ mẫu</button><button value="yes">Có · Trả kho</button></div></form>';
    dialog.querySelector('p').textContent='Đang giữ '+codes.length+' mẫu · '+codes.join(', ');
    dialog.addEventListener('close',()=>{
      dialog.remove();
      if(!f.isConnected||!['yes','no'].includes(dialog.returnValue)) return;
      const decision=f.elements.return_samples;
      decision.value=dialog.returnValue;
      try { f.requestSubmit(submitter||undefined); }
      finally { decision.value=''; }
    },{once:true});
    document.body.append(dialog);
    dialog.showModal();
  }
  document.addEventListener('submit',event=>{
    if(!['dc-save','dc-photo-save'].includes(event.target.id)) return;
    if(event.target.querySelector('.dc-photo-group[aria-busy=true]')) {
      event.preventDefault();
      event.stopPropagation();
      window.dcToast?.('Đang kiểm tra ảnh, vui lòng đợi rồi lưu lại.','warning');
      return;
    }
    const f=event.target, decision=f.elements?.return_samples;
    if(decision&&!decision.value&&returnStage(f.elements.Progress.value)) {
      const codes=[...f.querySelectorAll('.dc-line:not([hidden]) .dc-sample-state')]
        .filter(select=>select.value==='held')
        .map(select=>field(select.closest('.dc-sample-row'),'SampleCode').value.trim()).filter(Boolean);
      if(codes.length) {
        event.preventDefault();
        event.stopPropagation();
        askReturn(f,event.submitter,codes);
      }
    }
  },true);
  function pickPhoto(slot) {
    // Dùng ô chọn tạm để hủy hoặc chọn tệp sai vẫn giữ nguyên ảnh đã có.
    const picker=document.createElement('input');
    picker.type='file';
    picker.accept=slot.querySelector('input[type=file]').accept;
    picker.onchange=()=>addPhotos(slot.closest('.dc-photo-group'),[...picker.files],slot);
    picker.click();
  }
  function viewPhoto(slot) {
    const image=photoPreview(slot), input=slot.querySelector('input[type=file]:enabled');
    if(image.hidden) {
      if(!input) return;
      if(slot.querySelector('[name^=remove_photo_]').value==='1') setPhoto(slot,null);
      else pickPhoto(slot);
      return;
    }
    const dialog=document.createElement('dialog');
    dialog.className='dc-photo-zoom';dialog.dataset.khblLopCon='';
    dialog.setAttribute('aria-label',image.alt);
    dialog.innerHTML='<header><b></b><span>100%</span><button type="button" data-fit>Vừa khung</button><button type="button" data-close autofocus>Đóng</button></header><div class="dc-photo-canvas"><img></div>';
    dialog.querySelector('b').textContent=image.alt;
    dialog.querySelector('img').src=image.src;
    dialog.querySelector('img').alt=image.alt;
    dialog.querySelector('[data-close]').onclick=()=>dialog.close();
    const fit=dialog.querySelector('[data-fit]');
    fit.onclick=()=>{
      const fitted=dialog.classList.toggle('is-fitted');
      fit.textContent=fitted?'100%':'Vừa khung';
      dialog.querySelector('header span').textContent=fitted?'Vừa khung':'100%';
    };
    dialog.querySelector('img').onclick=fit.onclick;
    if(input) {
      const actions=document.createElement('footer');
      actions.innerHTML='<button type="button" data-retake>Chụp lại</button><button type="button" data-replace>Thay ảnh</button><button type="button" data-dc-photo-remove>Gỡ ảnh</button>';
      actions.querySelector('[data-retake]').onclick=()=>{dialog.close();openCamera(input);};
      actions.querySelector('[data-replace]').onclick=()=>{dialog.close();pickPhoto(slot);};
      const phone=document.createElement('input');
      phone.type='file';phone.hidden=true;phone.accept=input.accept;
      phone.dataset.photoInput='';
      phone.onchange=()=>{
        const files=phone._capturedFile?[phone._capturedFile]:[...phone.files];
        dialog.close();
        addPhotos(slot.closest('.dc-photo-group'),files,slot);
      };
      actions.querySelector('[data-replace]').after(phone);
      const remove=actions.querySelector('[data-dc-photo-remove]');
      if(image.dataset.original&&image.dataset.objectUrl) remove.textContent='Khôi phục ảnh gốc';
      remove.onclick=()=>{
        dialog.close();
        const clearOriginal=!!image.dataset.original&&!image.dataset.objectUrl;
        setPhoto(slot,null,clearOriginal);
        if(clearOriginal) window.dcToast?.('Sẽ gỡ ảnh khi lưu. Bấm ↶ để khôi phục.');
      };
      dialog.append(actions);
    }
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    document.body.append(dialog);dialog.showModal();
    if(input) dialog.dispatchEvent(new CustomEvent('khbl:photoInputsAdded',{bubbles:true}));
  }
  for(const type of ['dragover','dragleave','drop']) {
    document.addEventListener(type,event=>{
      const group=event.target.closest('form .dc-photo-group');
      if(!group||!event.dataTransfer.types.includes('Files')) return;
      event.preventDefault();
      if(!group.querySelector('[data-dc-photo-input]:enabled')) return;
      if(type==='dragleave'&&group.contains(event.relatedTarget)) return;
      group.classList.toggle('is-dragging',type==='dragover');
      if(type==='drop') addPhotos(group,[...event.dataTransfer.files]);
    });
  }
  let cameraStream, cameraDialog, cameraScope;
  function closeCamera() {
    const scope=cameraScope;cameraScope=null;scope?.dispose();
    cameraStream?.getTracks().forEach(t=>t.stop()); cameraStream=null;
    const video=cameraDialog?.querySelector('video');if(video){video.srcObject?.getTracks?.().forEach(t=>t.stop());video.pause();video.srcObject=null;}
    cameraDialog?.close(); cameraDialog?.remove(); cameraDialog=null;
  }
  async function openCamera(input) {
    if(cameraDialog||document.hidden) return;
    const dialog=document.createElement('dialog'); cameraDialog=dialog;
    dialog.className='dc-camera'; dialog.dataset.khblLopCon='';
    dialog.innerHTML='<h3>Chụp hình phiếu</h3><video autoplay playsinline muted></video><p>Cho phép dùng camera khi trình duyệt hỏi.</p><div><button type="button" data-camera-close>Đóng</button><button type="button" data-camera-shoot disabled>Chụp hình</button></div>';
    const slot=input.closest('[data-photo-slot]');
    dialog.querySelector('h3').textContent='Chụp · '+photoPreview(slot).alt;
    document.body.append(dialog); dialog.showModal();
    const scope=window.KHBLCameraSession?.create({owner:input,active:()=>cameraDialog===dialog&&dialog.open,onStop:closeCamera});cameraScope=scope;
    dialog.querySelector('[data-camera-close]').onclick=closeCamera; dialog.addEventListener('cancel',closeCamera);
    try {
      const constraints={video:{facingMode:{ideal:'environment'}},audio:false};
      const stream=await (scope?scope.request(constraints):navigator.mediaDevices.getUserMedia(constraints));
      if(cameraDialog!==dialog||document.hidden||!input.isConnected) {stream.getTracks().forEach(t=>t.stop());return;}
      cameraStream=stream; const video=dialog.querySelector('video'); video.srcObject=stream;
      video.onloadedmetadata=()=>{dialog.querySelector('[data-camera-shoot]').disabled=false;dialog.querySelector('p').textContent='Đặt sản phẩm trong khung rồi bấm Chụp hình.';};
      dialog.querySelector('[data-camera-shoot]').onclick=()=>{
        const canvas=document.createElement('canvas');canvas.width=video.videoWidth;canvas.height=video.videoHeight;
        if(!canvas.width) return;
        canvas.getContext('2d').drawImage(video,0,0); canvas.toBlob(blob=>{
          if(!blob||!input.isConnected||cameraDialog!==dialog) return;
          closeCamera();
          addPhotos(slot.closest('.dc-photo-group'),[new File([blob],'hinh-chup.jpg',{type:'image/jpeg'})],slot);
        },'image/jpeg',.9);
      };
    } catch(_) {if(cameraDialog===dialog){closeCamera();window.dcToast?.('Không mở được camera. Cho phép camera hoặc dùng nút Chọn để tải ảnh.','warning');}}
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden)closeCamera();});window.addEventListener('pagehide',closeCamera);
  function number(value) {
    const m=String(value ?? '').trim().replace(',','.').replace(/^\./,'0.').match(/^(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?$/i);
    if (!m) return 0n;
    const exponent=Number(m[3]||0), fraction=m[2]||'', shift=8+exponent-fraction.length;
    if (Math.abs(shift)>40) return 0n;
    const n=BigInt(m[1]+fraction); return shift>=0 ? n*10n**BigInt(shift) : n/10n**BigInt(-shift);
  }
  function decimal(n) { return `${n/SCALE}.${String(n%SCALE).padStart(8,'0')}`.replace(/\.?0+$/,'') || '0'; }
  function money(n) { const whole=n/SCALE, part=String(n%SCALE).padStart(8,'0').replace(/0+$/,''); return fmt.format(whole)+(part?','+part:'')+' ₫'; }
  const readMoney=input=>number(input.value.replaceAll('.','').replace(',','.'));
  window.dcSetMoneyValue=(input,value)=>{input.value=money(number(value)).replace(' ₫','');};
  function formatInput(input) {
    const before=input.value.slice(0,input.selectionStart??input.value.length).replaceAll('.','').length;
    const raw=input.value.replace(/[^\d,]/g,''), parts=raw.split(',');
    input.value=parts[0] ? fmt.format(BigInt(parts[0]))+(parts.length>1?','+parts[1].slice(0,3):'') : '';
    let seen=0,caret=0; for(;caret<input.value.length&&seen<before;caret++) if(input.value[caret]!=='.') seen++;
    input.setSelectionRange(caret,caret);
  }
  function weight(n) { const rounded=(n+50000n)/100000n;return `${rounded/1000n},${String(rounded%1000n).padStart(3,'0')}`; }
  const readWeight=input=>number(input.dataset.weightExact!==undefined && input.value===input.dataset.weightDisplay ? input.dataset.weightExact : input.value);
  window.dcSetWeightValue=(input,value)=>{input.dataset.weightExact=String(value);input.value=weight(number(value));input.dataset.weightDisplay=input.value;};
  function rates() { return JSON.parse(document.getElementById('dc-editor-rates')?.textContent || '{}'); }
  function updateStatus(f, deposit, bank) {
    const value=f.elements.Progress.value;
    const situation=f.querySelector('.dc-situation');
    situation.dataset.progress=value;
    const hint=f.querySelector('#dc-progress-hint');
    hint.textContent=value.startsWith('cancel_') ? 'Thêm ghi chú mới nêu lý do hủy.'
      : value==='delivered' ? 'Hoàn thành được tính là đã sử dụng. Không thể áp dụng lại vào hóa đơn.'
      : value==='applied' ? 'Đã áp dụng vào hóa đơn.'
      : value==='ready' ? 'Kiểm tra cọc và hàng trên hóa đơn trước khi áp dụng.' : '';
    const badge=situation.querySelector('[data-dc-payment-status]');
    if (!badge.dataset.initialLabel) {
      badge.dataset.initialLabel=badge.textContent;
      badge.dataset.initialClass=badge.className;
    }
    const bankHint=f.querySelector('#dc-bank-hint'), verified=number(bankHint.dataset.verified);
    if(f.elements.deposit_mode) {
      const allocated=number(bankHint.dataset.allocated), due=number(bankHint.dataset.due);
      const amount=f.elements.TienCoc;
      f.querySelector('[data-dc-cash]').textContent=deposit>=allocated?money(deposit-allocated):'—';
      f.querySelector('[data-dc-bank]').textContent=money(allocated);
      bankHint.hidden=!due&&verified===allocated;
      bankHint.textContent=due?'Chờ đối soát CK '+money(due):'Kiểm tra chứng từ CK trước khi sửa.';
      const unchanged=f.dataset.unlockUrl&&amount.value===amount.defaultValue;
      badge.textContent=unchanged?badge.dataset.initialLabel:due?'Chờ đối soát CK':allocated>0n?(deposit>allocated?'TM + CK':'CK'):deposit>0n?'Thu TM khi lưu':'Chưa thu';
      badge.className=unchanged?badge.dataset.initialClass:'dc-lifecycle dc-lifecycle--'+(due?'pending':'draft');
      return;
    }
    const declared=readMoney(bank), pending=declared-verified;
    document.querySelectorAll('[data-dc-confirm-receipt]').forEach(button=>{
      button.textContent=pending>0n?'Lưu · chờ đối soát CK':'Lưu & xác nhận đã thu';
    });
    bankHint.hidden=declared===0n && verified===0n;
    bankHint.textContent=pending<0n ? 'Không giảm CK đã đối soát '+money(verified)+'.'
      : [verified>0n?'CK đã xác minh '+money(verified):'',pending>0n?'Chờ đối soát CK '+money(pending):''].filter(Boolean).join(' · ');
    const unchanged=[f.elements.CashDeposit,bank].every(input=>input.value===input.defaultValue);
    if (f.dataset.unlockUrl && unchanged) {
      badge.textContent=badge.dataset.initialLabel;
      badge.className=badge.dataset.initialClass;
    } else {
      badge.textContent=pending>0n?'Chờ đối soát CK':pending<0n?'Kiểm tra CK':verified>0n?'CK đã xác minh':deposit>0n?'Thu TM khi lưu':'Chưa thu';
      badge.className='dc-lifecycle dc-lifecycle--'+(pending?'pending':'draft');
    }
  }
  const finishRequests=new WeakMap();
  function lookupFinished(input, immediate=false) {
    const previous=finishRequests.get(input);
    clearTimeout(previous?.timer);
    previous?.controller.abort();
    const row=input.closest('.dc-finished-row'), code=input.value.trim();
    const info=row.querySelector('[data-sample-info]'), message=row.querySelector('[data-sample-message]');
    row.dataset.gold='';
    info.hidden=true;
    row.classList.remove('is-error');
    input.removeAttribute('aria-invalid');
    message.textContent=code?'Đang kiểm tra thành phẩm…':'';
    input.setCustomValidity(message.textContent);
    recalculate();
    if(!code) return;
    const controller=new AbortController();
    const timer=setTimeout(async()=>{
      if(!input.isConnected) return;
      const fields=input.form.elements, url=new URL(input.form.dataset.productsUrl,location.origin);
      url.searchParams.set('finished','1');
      url.searchParams.set('q',code);
      const options={signal:controller.signal,headers:{Accept:'application/json'}};
      if(fields.edit_grant?.value) {
        options.method='POST';
        options.body=new URLSearchParams({receipt:row.dataset.receipt,token:fields.token.value,
          edit_grant:fields.edit_grant.value,csrfmiddlewaretoken:fields.csrfmiddlewaretoken.value});
      }
      try {
        const response=await fetch(url,options);
        const data=await response.json();
        if(controller.signal.aborted||!input.isConnected||input.value.trim()!==code) return;
        const p=data.product;
        if(!response.ok||!p) throw Error(data.error||'Chưa xác minh được mã thành phẩm.');
        input.value=p.ProductCode;
        input.setCustomValidity('');
        message.textContent='';
        info.hidden=false;
        const title=info.querySelector('strong');
        title.title=title.textContent=p.ProductDesc;
        Object.assign(row.dataset,{gold:p.GoldCode,weight:p.GoldWeight,task:p.TaskPrice});
        document.getElementById('dc-live-rates').textContent=JSON.stringify(data.rates);
        recalculate();
      } catch(error) {
        if(controller.signal.aborted||!input.isConnected) return;
        message.textContent=error instanceof TypeError||error instanceof SyntaxError?'Không tra được mã. Nhấn Enter để thử lại.':error.message;
        input.setCustomValidity(message.textContent);
        input.setAttribute('aria-invalid','true');
        row.classList.add('is-error');
        if(document.activeElement===input) input.select();
      }
    },immediate?0:300);
    finishRequests.set(input,{timer,controller});
  }
  document.addEventListener('click',event=>{
    const button=event.target.closest('.dc-ready-toggle,.dc-finished-clear');
    if(!button) return;
    const line=button.closest('.dc-line'), box=line.querySelector('.dc-finished');
    if(button.matches('.dc-ready-toggle')) {
      const uid=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
      const template=document.getElementById('dc-empty-finished');
      box.insertAdjacentHTML('beforeend',template.innerHTML.replaceAll('__index__',box.dataset.index).replaceAll('__finished__',uid));
      const panel=box.lastElementChild;
      panel.dispatchEvent(new CustomEvent('khbl:photoInputsAdded',{bubbles:true}));
      panel.querySelector('[data-finish-code]').focus();
      panel.scrollIntoView({block:'nearest'});
    } else {
      const panel=button.closest('.dc-finished-row');
      if(panel.querySelector('img:not([hidden])')&&!window.confirm('Gỡ thành phẩm và ảnh đi kèm khi lưu?'))return;
      const lookup=finishRequests.get(panel.querySelector('[data-finish-code]'));
      clearTimeout(lookup?.timer);lookup?.controller.abort();
      panel.querySelectorAll('[data-object-url]').forEach(img=>URL.revokeObjectURL(img.dataset.objectUrl));
      panel.remove();
      line.querySelector('.dc-ready-toggle').focus();
    }
    form().dataset.dirty='1';
    recalculate();
  });
  function recalculate() {
    const f=form(); if (!f?.classList.contains('dc-editor')) return;
    const ready=f.elements.Progress?.value==='ready' && !!f.elements.finished_version;
    const actual=ready && (f.querySelector('.dc-line:not([hidden]) .dc-finished-row')||f.elements.finished_version.dataset.saved==='1');
    const prices=actual ? JSON.parse(document.getElementById('dc-live-rates').textContent) : rates();
    const groups=new Map(); let total=0n, tasks=0n, unknown=false, count=0,quantity=0n;
    function addPart(code,w,task) {
      const meta=prices[code], rate=number(meta?.rate);
      const known=!!meta && (rate>0n || w===0n), quantum=BigInt(meta?.round_unit||'1');
      const rounded=n=>(n+SCALE*SCALE*quantum/2n)/(SCALE*SCALE*quantum)*quantum*SCALE;
      const amount=known ? rounded(w*rate) : 0n, subtotal=known ? rounded(w*rate+task*SCALE) : 0n;
      const group=groups.get(code)||{w:0n,amount:0n,known:true,meta};
      group.w+=w; group.amount+=amount; group.known&&=known; groups.set(code,group);
      total+=subtotal; tasks+=known?subtotal-amount:task; unknown ||= !known;
      return known ? subtotal : null;
    }
    document.querySelectorAll('#dc-lines .dc-line').forEach(row=>{
      if (field(row,'DELETE').checked) {
        row.querySelectorAll('input,select,textarea').forEach(input=>{if(input!==field(row,'DELETE')) input.disabled=true;});
        return;
      }
      count++;
      const code=field(row,'GoldCode').value, meta=prices[code], q=number(field(row,'SL').value)/SCALE;
      const box=row.querySelector('.dc-finished'), show=ready&&field(row,'Mode').value==='new';
      if(box) {
        box.hidden=box.disabled=!show;
        row.querySelector('.dc-ready-toggle').hidden=!show;
        row.classList.toggle('is-ready',show);
      }
      const parts=show&&box ? box.querySelectorAll('.dc-finished-row') : [];
      quantity+=parts.length?BigInt(parts.length):q;
      row.querySelector('[data-dc-quantity]').textContent=q>1n?'× '+q+' món':'';
      const gold=readWeight(field(row,'GoldWeight')), stone=number(field(row,'DiamondWeight').value);
      field(row,'GoldWeight').setCustomValidity(field(row,'Mode').value==='new' && gold<=0n ? 'Nhập TL vàng lớn hơn 0 cho hàng đặt.' : '');
      field(row,'ProductCode').setCustomValidity(field(row,'Mode').value==='stock' && !field(row,'ProductCode').value.trim() ? 'Quét hoặc nhập mã sản phẩm có sẵn.' : '');
      field(row,'TotalWeight').value=decimal(gold+stone);
      row.querySelectorAll('[data-dc-unit]').forEach(el=>el.textContent=meta?.unit || 'chỉ');
      let subtotal=0n, known=true;
      if(parts.length) {
        for(const part of parts) {
          const {gold:key,weight:w,task}=part.dataset;
          const output=part.querySelector('output');
          if(!key) {output.textContent='—';known=false;unknown=true;continue;}
          const amount=addPart(key,number(w),number(task));
          part.querySelector('[data-finish-gold]').textContent=key;
          part.querySelector('[data-finish-weight]').textContent=weight(number(w))+' '+(prices[key]?.unit||'chỉ');
          part.querySelector('[data-finish-task]').textContent=money(number(task));
          output.textContent=amount===null?'Chưa có giá':money(amount);
          if(amount===null) known=false;
          else subtotal+=amount;
        }
      } else {
        subtotal=addPart(code,gold*q,readMoney(field(row,'TaskPrice'))*q);
        known=subtotal!==null;
      }
      const output=row.querySelector('[data-dc-row-total]');
      output.textContent=known ? money(subtotal) : parts.length?'Chưa đủ dữ liệu':'Chưa có giá';
      output.classList.toggle('dc-price-missing',!known);
    });
    if(!f.dataset.unlockUrl && f.elements.Progress){
      const active=[...f.querySelectorAll('#dc-lines .dc-line')].filter(row=>!field(row,'DELETE').checked);
      const allStock=!f.elements.RequirementsEnabled?.checked && active.length>0 && active.every(row=>field(row,'Mode').value==='stock');
      if(allStock){if(!f.dataset.autoReady)f.dataset.autoReady=f.elements.Progress.value;f.elements.Progress.value='ready';}
      else if(f.dataset.autoReady){f.elements.Progress.value=f.dataset.autoReady;delete f.dataset.autoReady;}
    }
    const reminder=f.querySelector('.dc-sample-reminder');
    if(reminder) reminder.hidden=!f.querySelector('.dc-line:not([hidden]) .dc-sample-state [value=held]:checked')||
      !returnStage(f.elements.Progress?.value);
    const kindLabel=f.querySelector('[data-dc-document-kind]');
    if(kindLabel){const hasOrder=[...f.querySelectorAll('#dc-lines .dc-line')].some(row=>!field(row,'DELETE').checked&&field(row,'Mode').value==='new');kindLabel.textContent=f.elements.RequirementsEnabled?.checked||hasOrder?'Phiếu đặt hàng':'Phiếu cọc';}
    document.getElementById('dc-row-count').textContent=`· ${count} dòng`;
    const root=document.getElementById('dc-gold-totals'); root.replaceChildren();
    groups.forEach((g,code)=>{
      const row=document.createElement('div'); row.className='dc-gold-summary';
      const detail=document.createElement('span'), title=document.createElement('b'), formula=document.createElement('small'), amount=document.createElement('b');
      title.textContent=code||'Chưa chọn loại'; formula.textContent=`${weight(g.w)} ${g.meta?.unit||'chỉ'} × ${g.meta?.rate ? money(number(g.meta.rate)) : 'chưa có giá'}`;
      amount.textContent=g.known ? money(g.amount) : 'Chưa có giá'; detail.append(title,formula); row.append(detail,amount); root.append(row);
    });
    document.getElementById('dc-task-total').textContent=money(tasks);
    document.getElementById('dc-estimate-total').textContent=unknown ? 'Chưa đủ giá' : money(total);
    const cash=f.elements.CashDeposit, bank=f.elements.BankDeposit, amount=f.elements.TienCoc;
    const totalEntry=!!f.elements.deposit_mode;
    const deposit=totalEntry?readMoney(amount):readMoney(cash)+readMoney(bank);
    updateStatus(f,deposit,bank);
    let error=deposit<=100000n*SCALE?'Tiền cọc phải lớn hơn 100.000 ₫.':'';
    if(totalEntry) {
      const min=number(f.querySelector('#dc-bank-hint').dataset.allocated);
      if(deposit<min)error='Tiền cọc không thể thấp hơn CK đã nhận.';
      amount.required=true;amount.setCustomValidity(error);
    } else {
      cash.required=true;bank.required=true;
      bank.setCustomValidity(error);
      amount.value=cash.value!==''&&bank.value!==''?money(deposit).replace(' ₫',''):'';
    }
    document.getElementById('dc-customer-search').setCustomValidity(f.elements.CustID.value.trim() ? '' : 'Chọn khách hàng từ danh sách trước khi lưu.');
    const statusCount=document.getElementById('dc-status-count'),statusDeposit=document.getElementById('dc-status-deposit');
    if(statusCount) statusCount.textContent=String(quantity);
    if(statusDeposit) statusDeposit.textContent=money(deposit);
    const note=document.getElementById('dc-deposit-summary');
    note.textContent=error||(unknown?'Bổ sung loại / giá vàng để đối chiếu tổng cọc.':deposit>total?'Cọc vượt tạm tính '+money(deposit-total):'Còn lại dự kiến '+money(total-deposit));
    note.classList.toggle('dc-price-missing',!!error||unknown||deposit>total);
  }
  function hideCustomers() {
    clearTimeout(customerTimer);
    controller?.abort();
    const r=document.getElementById('dc-customer-results');
    if (r) r.hidden=true;
    document.getElementById('dc-customer-search')?.setAttribute('aria-expanded','false');
  }
  function selectCustomer(c) {
    if (!form()) return;
    const same=form().elements.CustID.value===c.CustID;
    form().elements.CustID.value=c.CustID;
    document.getElementById('dc-customer-search').value=c.CustName||c.CustID;
    const choices=document.getElementById('dc-phone-options');if(choices){choices.replaceChildren();for(const value of new Set([c.Phone,c.GhiChu2,c.GhiChu3].filter(Boolean))){const option=document.createElement('option');option.value=value;choices.append(option);}}
    if(form().elements.DocumentPhone && (c.selected_phone!==undefined || !same || !form().elements.DocumentPhone.value))form().elements.DocumentPhone.value=c.selected_phone??c.Phone??'';
    document.getElementById('dc-customer-contact').textContent=`${form().elements.DocumentPhone?.value||c.Phone||'Chưa có SĐT'} · CCCD ${c.CMND||'—'} · ${c.CustID}`;
    document.getElementById('dc-customer-address').textContent=c.Address||'Chưa có địa chỉ'; hideCustomers();
    document.getElementById('dc-customer-search').setCustomValidity('');
  }
  let customerTimer, controller;
  async function findCustomer(input) {
    hideCustomers();
    form().elements.CustID.value=''; document.getElementById('dc-customer-contact').textContent='Chọn khách từ danh sách kết quả'; document.getElementById('dc-customer-address').textContent='';
    input.setCustomValidity('Chọn khách hàng từ danh sách trước khi lưu.');
    const query=input.value.trim(); if(query.length<2) return;
    controller=new AbortController(); const signal=controller.signal;
    customerTimer=setTimeout(async()=>{
      const result=document.getElementById('dc-customer-results'); if (!result || !input.isConnected) return;
      result.hidden=false; input.setAttribute('aria-expanded','true'); result.textContent='Đang tìm khách…';
      try {
        const url=new URL(form().dataset.customersUrl,location.origin); url.searchParams.set('customer_q',query); url.searchParams.set('format','json');
        const response=await fetch(url,{signal}); if (!response.ok) throw Error('Không tải được khách. Vui lòng thử lại.');
        const data=await response.json(); if (!input.isConnected||input.value.trim()!==query) return;
        result.replaceChildren();
        if (!data.rows.length) result.textContent='Chưa tìm thấy khách. Bấm + để thêm khách hàng.';
        data.rows.forEach(c=>{
          const b=document.createElement('button'); b.type='button'; b.className='dc-customer-option'; b.setAttribute('role','option');
          const title=document.createElement('b'),detail=document.createElement('small'); title.textContent=c.CustName||c.CustID; detail.textContent=`${c.selected_phone||c.Phone||'—'} · ${c.Address||c.CMND||c.CustID}`;
          b.append(title,detail); b.addEventListener('click',()=>selectCustomer(c)); result.append(b);
        });
      } catch(e) { if(e.name!=='AbortError') result.textContent=e.message; }
    },250);
  }
  const closeOriginal=window.closeKhblModal;
  window.closeKhblModal=function(options) {
    if(cameraDialog) {closeCamera();return;}
    const child=document.getElementById('dc-customer-modal');
    if (child) {
      window.__khblStopCamera?.(); child.remove();
      const parent=form()?.closest('.khbl-modal'); if (parent) { parent.inert=false; parent.removeAttribute('aria-hidden'); }
      document.getElementById('dc-customer-search')?.focus(); return;
    }
    const checkBox=document.querySelector('[data-dc-stock-check]');
    if (checkBox && !window.dcCanCloseScan(checkBox)) return;
    const f=document.querySelector('#dc-save.dc-editor,#dc-photo-save');
    if (f && !options?.depositSaved) {
      if (f.getAttribute('aria-busy')==='true') {
        window.dcToast?.('Đang lưu phiếu, vui lòng đợi kết quả.','warning');
        return;
      }
      if (f.dataset.dirty && !window.confirm('Phiếu có thay đổi chưa lưu. Đóng và bỏ các thay đổi này?')) return;
    }
    if(f) {
      hideCustomers();
      f.querySelectorAll('[data-dc-photo-preview][data-object-url]').forEach(image=>URL.revokeObjectURL(image.dataset.objectUrl));
    }
    closeOriginal();
    if (checkBox?.dataset.changed) htmx.trigger(document.body,'depositRefresh');
  };
  async function addCustomer() {
    const f=form(); if (!f||document.getElementById('dc-customer-modal')) return;
    const query=document.getElementById('dc-customer-search').value.trim(); hideCustomers();
    const child=document.createElement('div'); child.id='dc-customer-modal'; child.dataset.khblLopCon='';
    const parent=f.closest('.khbl-modal'); parent.inert=true; parent.setAttribute('aria-hidden','true');
    document.getElementById('modal-root').append(child);
    try {
      const url=new URL(f.dataset.customerAddUrl,location.origin); url.searchParams.set('q',query);
      await htmx.ajax('GET',url.href,{target:child,swap:'innerHTML'});
      if (!child.querySelector('#kh-form')) throw Error('Không mở được popup khách hàng.');
      window.khblBind?.(child);
      if (query.includes('|')) { child.querySelector('#kh-qr-in').value=query; child.querySelector('#kh-qr-btn').click(); }
      else if (/^\d{12}$/.test(query)) child.querySelector('#f-cccd').value=query;
      else if (query && !/^[+\d\s().-]+$/.test(query)) child.querySelector('#f-ten').value=query;
      child.querySelector('#f-ten')?.focus();
    } catch(e) { window.closeKhblModal(); document.getElementById('dc-customer-contact').textContent='Không mở được popup khách. Kiểm tra kết nối và thử lại.'; }
  }
  window.dcEditorRecalculate=recalculate;
  window.dcEditorBind=()=>{
    const f=form(); if (!f?.classList.contains('dc-editor')) return;
    if(!f.dataset.notesBound) {f.dataset.notesBound='1';renderNotes();f.addEventListener('submit',()=>{if(f.elements.NoteText?.value.trim()) addNote();},true);}
    if (!f.dataset.customerBound) {
      f.dataset.customerBound='1';
      const initial=JSON.parse(document.getElementById('dc-customer-initial').textContent||'{}');
      if (initial.CustID===f.elements.CustID.value) selectCustomer(initial);
      else if (f.elements.CustID.value) loadSelected(f.elements.CustID.value);
    }
    recalculate();
  };
  async function loadSelected(id) {
    const f=form(); if (!f) return;
    try {
      const url=new URL(f.dataset.customersUrl,location.origin); url.searchParams.set('cust_id',id); url.searchParams.set('format','json');
      const response=await fetch(url); if (!response.ok) throw Error(); const data=await response.json();
      if (form()===f && data.rows[0]) selectCustomer(data.rows[0]);
    } catch(_) { if (form()===f) document.getElementById('dc-customer-contact').textContent='Khách '+id+' đã lưu; chưa tải được chi tiết.'; }
  }
  document.addEventListener('khachSaved',event=>{
    if (form()?.classList.contains('dc-editor') && event.detail?.custId) {
      form().dataset.dirty='1';
      loadSelected(event.detail.custId);
    }
  });
  function markChanged(event) {
    if(event.target.matches('[data-dc-photo-input]')) return;
    const f=event.target.closest('#dc-save.dc-editor,#dc-photo-save');
    if(f) f.dataset.dirty='1';
  }
  document.addEventListener('input',markChanged);
  document.addEventListener('change',markChanged);
  document.addEventListener('htmx:beforeSend',event=>{
    const f=event.detail.elt;
    if(!f.matches('#dc-save.dc-editor,#dc-photo-save')) return;
    const modal=f.closest('.khbl-modal'), status=modal.querySelector('.dc-save-feedback');
    f.setAttribute('aria-busy','true');
    f.inert=true;
    if(status) status.textContent='Đang lưu…';
    event.detail.xhr.addEventListener('loadend',()=>{
      f.inert=false;
      f.removeAttribute('aria-busy');
      if(status) status.textContent='';
    },{once:true});
  });
  document.addEventListener('input',event=>{
    if(event.target.matches('[data-finish-code]')) {lookupFinished(event.target);return;}
    if(event.target.matches('#dc-save [data-dc-weight]')) delete event.target.dataset.weightExact;
    if(event.target.matches('#dc-save [data-dc-money]')) formatInput(event.target);
    if (event.target.id==='dc-customer-search') findCustomer(event.target);
    else if (event.target.closest('#dc-lines,.dc-deposit-fields,#dc-save [name=TienCoc]') && !event.target.matches('[name$="-ProductCode"]')) recalculate();
  });
  document.addEventListener('focusout',event=>{
    const input=event.target;
    if(input.matches('#dc-save [data-dc-weight]') && /^\d+(?:[.,]\d+)?$/.test(input.value)) {
      if(input.dataset.weightExact===undefined || input.value!==input.dataset.weightDisplay) window.dcSetWeightValue(input,input.value.replace(',','.'));
      recalculate();
    }
  });
  document.addEventListener('htmx:configRequest',event=>{
    if(event.detail.elt!==form()) return;
    form().querySelectorAll('[data-dc-weight]').forEach(input=>{
      if(!input.matches(':disabled') && input.value===input.dataset.weightDisplay && input.dataset.weightExact!==undefined)
        event.detail.parameters[input.name]=input.dataset.weightExact;
    });
  });
  document.addEventListener('change',event=>{
    if(event.target.matches('.dc-sample-state')&&event.target.value==='returned') {
      const row=event.target.closest('.dc-sample-row'), code=row.querySelector('[name$="-SampleCode"]').value.trim();
      if(!code||!window.confirm('Xác nhận đã nhận lại mẫu '+code+' và trả vào kho?')) {
        event.target.value=row.dataset.held==='1'?'held':'reference';
        if(!code) window.dcToast?.('Nhập mã SP trước khi xác nhận trả kho.','warning');
      }
    }
    if(event.target.matches('[data-dc-photo-input]')) {
      const input=event.target, files=input._capturedFile?[input._capturedFile]:[...input.files];
      input.value='';input._capturedFile=null;
      addPhotos(input.closest('.dc-photo-group'),files);
    }
    if(event.target.matches('#dc-save [name=RequirementsEnabled],#dc-save [name=Progress],.dc-sample-state')) recalculate();
  });
  document.addEventListener('click',event=>{
    if(event.target.closest('[data-dc-deposit-add]')) addDeposit();
    if(event.target.closest('[data-dc-unlock]')) unlockEditor();
    if(event.target.closest('[data-dc-note-add]')) addNote();
    const promiseToggle=event.target.closest('[data-dc-promise-toggle]');
    if(promiseToggle) {const menu=document.querySelector('.dc-promise-menu');menu.hidden=!menu.hidden;menu.dataset.khblLopCon='';promiseToggle.setAttribute('aria-expanded',String(!menu.hidden));}
    const days=event.target.closest('[data-dc-promise-days]');
    if(days) {const date=new Date(document.getElementById('dc-today').value+'T12:00:00Z');date.setUTCDate(date.getUTCDate()+Number(days.dataset.dcPromiseDays));form().elements.PromiseDate.value=date.toISOString().slice(0,10);form().dataset.dirty='1';hidePromise();}
    if(!event.target.closest('.dc-promise-input')) hidePromise();
    const preview=event.target.closest('.dc-photo-preview')||event.target.closest('.dc-photo')?.querySelector('.dc-photo-preview:disabled');
    if(preview) viewPhoto(preview.closest('[data-photo-slot]'));
    if (event.target.closest('[data-dc-customer-add]')) addCustomer();
    const pick=event.target.closest('[data-dc-photo-pick]');
    if(pick) {
      const group=pick.closest('.dc-photo-group'), next=freeSlots(group)[0];
      if(!next) return;
      if(pick.dataset.dcPhotoPick==='camera') openCamera(next.querySelector('input[type=file]'));
      else group.querySelector('[data-dc-photo-input]').click();
    }
    const remove=event.target.closest('[data-dc-remove-line]');
    if (remove) {
      const row=remove.closest('.dc-line');
      if(row.querySelector('[data-held="1"]')) {window.dcToast?.('Còn mẫu đang giữ. Xác nhận đã trả và lưu trước khi xóa món.','warning');return;}
      field(row,'DELETE').checked=true; row.hidden=true; form().dataset.dirty='1';recalculate();
    }
    if (!event.target.closest('.dc-customer-picker')) hideCustomers();
  });
  document.addEventListener('keydown',event=>{
    if(event.key==='Enter' && event.target.matches('[data-finish-code]')) {event.preventDefault();lookupFinished(event.target,true);return;}
    if(event.key==='Enter' && event.target.name==='NoteText') {event.preventDefault();addNote();return;}
    if(event.key==='Escape' && document.querySelector('.dc-promise-menu:not([hidden])')) {hidePromise();return;}
    if (event.key==='Escape' && document.getElementById('dc-customer-modal') && !document.querySelector('#kh-cat-root .khbl-modal') && !document.querySelector('#dc-customer-modal [data-khbl-lop-con]:not([hidden])')) {event.stopPropagation(); window.closeKhblModal(); return;}
    const search=document.getElementById('dc-customer-search'), result=document.getElementById('dc-customer-results');
    if (!search||!result) return;
    if(event.key==='Escape' && !result.hidden) {event.preventDefault();hideCustomers();search.focus();return;}
    if(event.target===search && event.key==='Enter') {event.preventDefault(); if(!result.hidden) result.querySelector('button')?.click();}
    if((event.target===search||event.target.closest('#dc-customer-results')) && ['ArrowDown','ArrowUp','Escape'].includes(event.key)) {
      event.preventDefault(); if(event.key==='Escape') {hideCustomers(); search.focus(); return;}
      const options=[...result.querySelectorAll('button')], index=options.indexOf(event.target), step=event.key==='ArrowDown'?1:-1;
      if(options.length) options[(index+step+options.length)%options.length].focus();
    }
  });
  document.addEventListener('htmx:afterSwap',event=>{if(event.detail.target.id==='modal-root')window.dcEditorBind();});
  document.addEventListener('DOMContentLoaded',window.dcEditorBind);
})();
