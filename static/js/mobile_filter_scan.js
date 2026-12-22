(function(){
 if(window.KHBLFilterScan)return;
 let loading;
 // Enum values verified in the bundled ZXing Browser 0.1.5 build (not exported).
 const CODE_39=2,QR_CODE=11,POSSIBLE_FORMATS=2,TRY_HARDER=3;
 function scanHints(){return new Map([[POSSIBLE_FORMATS,[CODE_39,QR_CODE]],[TRY_HARDER,true]]);}
 function decoder(){if(window.ZXingBrowser)return Promise.resolve();return loading||(loading=new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/banle/mobile/camera/decoder.js';script.onload=resolve;script.onerror=()=>{loading=null;reject(new Error('Chưa tải được bộ quét.'));};document.head.appendChild(script);}));}
 function multiReader(){
  const reader=new ZXingBrowser.BrowserMultiFormatReader(scanHints(),{delayBetweenScanAttempts:120,delayBetweenScanSuccess:120});
  const decode=reader.decodeFromCanvas.bind(reader),crop=document.createElement('canvas'),ctx=crop.getContext('2d',{willReadFrequently:true});let n=0;
  reader.decodeFromCanvas=canvas=>{
   n++;if(!ctx||n%4===1)return decode(canvas);
   if(n%4===3){crop.width=canvas.height;crop.height=canvas.width;ctx.save();ctx.translate(crop.width,0);ctx.rotate(Math.PI/2);ctx.drawImage(canvas,0,0);ctx.restore();return decode(crop);}
   const square=n%4===0,side=Math.round(Math.min(canvas.width,canvas.height)*.65);
   // A Code 39 scan needs both start/stop symbols and the blank margins.
   // Keep the entire width instead of clipping the ends of a long invoice code.
   crop.width=square?side:canvas.width;crop.height=square?side:Math.max(64,Math.round(canvas.height*.3));
   ctx.drawImage(canvas,(canvas.width-crop.width)/2,(canvas.height-crop.height)/2,crop.width,crop.height,0,0,crop.width,crop.height);return decode(crop);
  };
  return reader;
 }
 function open(onCode,onClose,source){
  const box=document.createElement('div');box.className='mo-filter-scanner';box.setAttribute('role','dialog');box.setAttribute('aria-modal','true');box.setAttribute('aria-label','Quét QR hoặc barcode trực tiếp');
  box.innerHTML='<button type="button" class="mo-scan-close" aria-label="Đóng camera">×</button><div class="mo-scan-video"><video autoplay muted playsinline></video><div class="mo-scan-guide"></div></div><label class="mo-scan-zoom" hidden>Zoom <input type="range" aria-label="Zoom camera"><span></span></label><div class="mo-scan-tools"><button type="button" data-retry hidden>Mở lại camera</button><label>📁 Chọn ảnh<input type="file" accept="image/*"></label></div><p role="status">Đang mở camera…</p>';
  document.body.appendChild(box);const video=box.querySelector('video'),status=box.querySelector('p'),area=box.querySelector('.mo-scan-video'),zoomRow=box.querySelector('.mo-scan-zoom'),zoom=zoomRow.querySelector('input');let stream,controls,closed=false,attempt=0,caps={},focusTimer,lastBarcode='',barcodeAt=0,pickingPhoto=false;
  const session=window.KHBLCameraSession?.create({owner:source||box,active:()=>!closed&&box.isConnected,onStop:()=>pickingPhoto&&box.isConnected?pause():close()});
  const oldOverflow=document.body.style.overflow;document.body.style.overflow='hidden';
  function stop(){session?.stop();controls?.stop();controls=null;stream?.getTracks().forEach(t=>t.stop());stream=null;const attached=video.srcObject;attached?.getTracks?.().forEach(t=>t.stop());video.pause();video.srcObject=null;zoomRow.hidden=true;}
  function pause(){attempt++;stop();box.querySelector('[data-retry]').hidden=false;status.textContent='Camera đã tắt. Bấm Mở lại camera để tiếp tục.';}
  function hidden(){if(document.hidden){if(pickingPhoto)pause();else close();}}
  function close(){if(closed)return;closed=true;attempt++;stop();session?.dispose();clearTimeout(focusTimer);box.remove();document.body.style.overflow=oldOverflow;window.removeEventListener('pagehide',close);document.removeEventListener('visibilitychange',hidden);}
  function accepted(text,format,fromPhoto=false){
   const code=String(text||'').trim();if(!code||code.length>100){status.textContent='Mã quá dài cho bộ lọc. Quét mã HĐ hoặc mã QR ngắn.';return;}if(closed)return;
   if(format===CODE_39){
    if(!/^(?:[0-9]{9}|[0-9]{12}|[0-9]{2}-[0-9]{2}-[0-9]{2}-[0-9]{6})$/.test(code)){status.textContent='Barcode chưa khớp dạng mã HĐ. Giữ trọn mã trong khung.';return;}
    if(!fromPhoto){const now=Date.now();if(code!==lastBarcode||now-barcodeAt>2500){lastBarcode=code;barcodeAt=now;status.textContent='Đã thấy barcode · Giữ máy để xác nhận mã.';return;}if(now-barcodeAt<80)return;}
   }
   navigator.vibrate?.(80);close();onCode(code);
  }
  async function constrain(value){const track=stream?.getVideoTracks()[0];if(!track||track.readyState!=='live')return;try{await track.applyConstraints({advanced:[value]});}catch{}}
  async function tune(){const track=stream.getVideoTracks()[0];caps=track.getCapabilities?.()||{};if(caps.focusMode?.includes('continuous'))await constrain({focusMode:'continuous'});if(caps.zoom){zoom.min=caps.zoom.min;zoom.max=caps.zoom.max;zoom.step=caps.zoom.step||.1;zoom.value=Math.max(caps.zoom.min,Math.min(caps.zoom.max,1));zoomRow.querySelector('span').textContent=Number(zoom.value).toFixed(1)+'×';await constrain({zoom:Number(zoom.value)});if(!closed)zoomRow.hidden=false;}}
  zoom.oninput=()=>{zoomRow.querySelector('span').textContent=Number(zoom.value).toFixed(1)+'×';constrain({zoom:Number(zoom.value)});};
  area.onpointerdown=event=>{if(!stream)return;const rect=area.getBoundingClientRect(),x=(event.clientX-rect.left)/rect.width,y=(event.clientY-rect.top)/rect.height;area.querySelector('.mo-scan-focus')?.remove();const ring=document.createElement('div');ring.className='mo-scan-focus';ring.style.left=(x*100)+'%';ring.style.top=(y*100)+'%';area.appendChild(ring);clearTimeout(focusTimer);focusTimer=setTimeout(()=>ring.remove(),750);const constraints={};if(caps.focusMode?.includes('single-shot'))constraints.focusMode='single-shot';else if(caps.focusMode?.includes('continuous'))constraints.focusMode='continuous';if('pointsOfInterest' in caps){const scale=Math.min(rect.width/(video.videoWidth||rect.width),rect.height/(video.videoHeight||rect.height)),w=(video.videoWidth||rect.width)*scale,h=(video.videoHeight||rect.height)*scale;constraints.pointsOfInterest=[{x:Math.max(0,Math.min(1,(event.clientX-rect.left-(rect.width-w)/2)/w)),y:Math.max(0,Math.min(1,(event.clientY-rect.top-(rect.height-h)/2)/h))}];}if(Object.keys(constraints).length)constrain(constraints);};
  async function start(){if(closed||document.hidden)return;const current=++attempt;stop();box.querySelector('[data-retry]').hidden=true;status.textContent='Đang mở camera…';try{if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw new Error('Camera quét trực tiếp cần HTTPS.');await decoder();if(closed||current!==attempt||document.hidden)return;const constraints={audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1920},height:{ideal:1080}}};const opened=await (session?session.request(constraints):navigator.mediaDevices.getUserMedia(constraints));if(closed||current!==attempt||document.hidden){opened.getTracks().forEach(t=>t.stop());return;}stream=opened;video.srcObject=stream;await video.play();await tune();if(closed||current!==attempt||document.hidden)return;const active=await multiReader().decodeFromStream(stream,video,result=>{if(result&&current===attempt&&!closed&&!document.hidden)accepted(result.getText(),result.getBarcodeFormat());});if(closed||current!==attempt||document.hidden)active.stop();else controls=active;if(!closed)status.textContent='QR hoặc Code 39 · Giữ trọn barcode và khoảng trắng hai đầu; chạm lấy nét.';}catch(e){if(!closed&&current===attempt){stop();box.querySelector('[data-retry]').hidden=false;status.textContent='Chưa mở được camera. Cho phép camera trong Safari/Chrome rồi thử lại, hoặc chọn ảnh.';}}}
  box.querySelector('.mo-scan-close').onclick=()=>{close();onClose?.();};box.querySelector('[data-retry]').onclick=start;
  const photoInput=box.querySelector('input[type=file]');photoInput.onclick=()=>{pickingPhoto=true;pause();};photoInput.addEventListener('cancel',()=>{pickingPhoto=false;});
  photoInput.onchange=async event=>{const file=event.target.files[0];if(!file){pickingPhoto=false;return;}const url=URL.createObjectURL(file);try{await decoder();const result=await new ZXingBrowser.BrowserMultiFormatReader(scanHints()).decodeFromImageUrl(url);if(!source||source.isConnected)accepted(result.getText(),result.getBarcodeFormat(),true);}catch{if(!closed)status.textContent='Không đọc được mã trong ảnh. Chọn ảnh rõ hơn.';}finally{pickingPhoto=false;URL.revokeObjectURL(url);event.target.value='';}};
  window.addEventListener('pagehide',close,{once:true});document.addEventListener('visibilitychange',hidden);start();return close;
 }
 window.KHBLFilterScan={open};
 let cancelScan;
 document.addEventListener('click',event=>{
  const button=event.target.closest('[data-order-filter-scan]');if(!button)return;const form=button.closest('form'),input=form.querySelector('[name=q]');cancelScan?.();
  function status(message){let el=form.querySelector('[data-filter-scan-status]');if(!el){el=document.createElement('p');el.className='mo-muted';el.dataset.filterScanStatus='1';el.setAttribute('role','status');form.appendChild(el);}el.textContent=message;}
  const fill=code=>{if(input.isConnected){input.value=code;input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));input.focus();status('Đã quét mã. Bấm LỌC để tìm phiếu.');}};
  const policy=document.permissionsPolicy||document.featurePolicy,external=document.querySelector('meta[name="khbl-camera-live"]')?.content==='external'||policy?.allowsFeature?.('camera')===false;
  if(window.isSecureContext&&navigator.mediaDevices?.getUserMedia&&!external){cancelScan=open(fill,undefined,form);return;}
  const origin='https://unopposable-parheliacal-waylon.ngrok-free.dev',requestId=Date.now().toString(36)+'_'+Math.random().toString(36).slice(2)+'_'+Math.random().toString(36).slice(2);
  const url=new URL('/banle/mobile/camera/',origin);url.searchParams.set('mode','filter');url.searchParams.set('token',button.dataset.scanToken);url.searchParams.set('origin',location.origin);url.searchParams.set('request_id',requestId);
  const popup=window.open(url.href,'khbl-filter-scan','popup,width='+screen.width+',height='+screen.height);if(!popup){status('Cho phép mở cửa sổ camera HTTPS rồi bấm QR lại.');return;}
  status('Camera HTTPS đang quét QR/barcode.');let timer,done=false,polling=false;const started=Date.now();
  function cleanup(){done=true;window.removeEventListener('message',receive);clearInterval(timer);window.removeEventListener('pagehide',cleanup);}
  function accept(code){code=String(code||'').trim();if(done||!code||code.length>100)return;cleanup();fill(code);try{popup.close();}catch{}}
  function receive(event){if(event.origin===origin&&event.source===popup&&event.data?.type==='khbl-filter-scan'&&event.data.nonce===button.dataset.scanNonce&&event.data.request_id===requestId)accept(event.data.code);}
  const resultUrl=new URL('/banle/mobile/camera/',location.origin);resultUrl.searchParams.set('mode','filter-result');resultUrl.searchParams.set('token',button.dataset.scanToken);resultUrl.searchParams.set('request_id',requestId);
  async function poll(){if(done||polling)return;if(!input.isConnected||Date.now()-started>180000){cleanup();return;}polling=true;const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),6000);try{const response=await fetch(resultUrl,{cache:'no-store',signal:controller.signal});if(response.ok){const data=await response.json();if(data.code)accept(data.code);}else if(response.status===400){cleanup();status('Phiên quét hết hạn. Tải lại trang và quét lại.');}}catch{}finally{clearTimeout(timeout);polling=false;}}
  window.addEventListener('message',receive);window.addEventListener('pagehide',cleanup,{once:true});timer=setInterval(poll,1200);window.addEventListener('focus',poll,{once:true});cancelScan=()=>{cleanup();try{popup.close();}catch{}};
 });
})();
