(function(){
'use strict';
if(window.KHBLPhotoCodes)return;
 function qrDecoder(){
  if(window.ZXingBrowser?.BrowserQRCodeReader)return Promise.resolve();
  if(window.KHBLPickupQRReady)return window.KHBLPickupQRReady;
  window.KHBLPickupQRReady=new Promise((resolve,reject)=>{
   const script=document.createElement('script'),timeout=setTimeout(()=>{script.remove();window.KHBLPickupQRReady=null;reject(new Error('QR decoder timeout'));},10000);
   script.src='/banle/mobile/camera/decoder.js';script.onload=()=>{clearTimeout(timeout);if(window.ZXingBrowser?.BrowserQRCodeReader)resolve();else{window.KHBLPickupQRReady=null;reject(new Error('QR decoder unavailable'));}};
   script.onerror=()=>{clearTimeout(timeout);window.KHBLPickupQRReady=null;reject(new Error('QR decoder unavailable'));};document.head.appendChild(script);
  });return window.KHBLPickupQRReady;
 }
 const photoTasks=new WeakMap();
 const enumFormats=['AZTEC','CODABAR','CODE_39','CODE_93','CODE_128','DATA_MATRIX','EAN_8','EAN_13','ITF','MAXICODE','PDF_417','QR_CODE','RSS_14','RSS_EXPANDED','UPC_A','UPC_E','UPC_EAN_EXTENSION'];
 function describeFormat(value){
  const raw=String(value),name=/^\d+$/.test(raw)?enumFormats[Number(raw)]||raw:raw.split('.').pop(),key=name.toLowerCase().replace(/[^a-z0-9]/g,'');
  const qr={qrcode:'QR',qr:'QR',microqrcode:'Micro QR',rmqrcode:'rMQR'},matrix={datamatrix:'Data Matrix',aztec:'Aztec',azteccode:'Aztec',pdf417:'PDF417',micropdf417:'Micro PDF417',maxicode:'MaxiCode'},linear={code39:'Code 39',code39extended:'Code 39 Extended',code93:'Code 93',code128:'Code 128',codabar:'Codabar',ean8:'EAN-8',ean13:'EAN-13',upca:'UPC-A',upce:'UPC-E',upceanextension:'UPC/EAN Extension',itf:'ITF',itf14:'ITF-14',databar:'GS1 DataBar',databarexpanded:'GS1 DataBar Expanded',databarlimited:'GS1 DataBar Limited',rss14:'GS1 DataBar',rssexpanded:'GS1 DataBar Expanded',code32:'Code 32',dxfilmedge:'DX Film Edge',dxfilmedgecode:'DX Film Edge'};
  return qr[key]?{kind:'qr',format_label:qr[key]}:matrix[key]?{kind:'2d',format_label:matrix[key]}:linear[key]?{kind:'barcode',format_label:linear[key]}:{kind:'unknown',format_label:name};
 }
 const normalize=code=>({...code,...describeFormat(code.format),...(code.kind?{kind:code.kind}:{}),...(code.format_label?{format_label:code.format_label}:{})});
 function browserPhoto(blob,report,finished=()=>false){
  return (async()=>{
   const src=URL.createObjectURL(blob),img=new Image();
   try{
    await new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=reject;img.src=src;});
    if(finished())return;
    if(window.BarcodeDetector){
     try{const formats=await BarcodeDetector.getSupportedFormats();if(formats.length){const found=await new BarcodeDetector({formats}).detect(img);if(found.some(x=>x.rawValue)){report(found.filter(x=>x.rawValue).map(x=>({text:x.rawValue,format:x.format})));return;}}}catch{}
    }
    await qrDecoder();
    if(finished())return;
    const qr=new ZXingBrowser.BrowserQRCodeReader(new Map([[3,true]]));
    const all=new ZXingBrowser.BrowserMultiFormatReader(new Map([[3,true]]));
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true});
    const w=img.naturalWidth,h=img.naturalHeight,start=performance.now();
    // Bound phone work; the server keeps the original pixels for tiny codes.
    const regions=[[0,0,w,h],[w*.2,h*.2,w*.6,h*.6],
     [0,0,w*.6,h*.6],[w*.4,0,w*.6,h*.6],[0,h*.4,w*.6,h*.6],[w*.4,h*.4,w*.6,h*.6]];
    for(const [x,y,rw,rh] of regions){
     if(finished()||performance.now()-start>2500)break;
     const scale=Math.min(1,1600/Math.max(rw,rh));canvas.width=Math.round(rw*scale)+32;canvas.height=Math.round(rh*scale)+32;
     ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,x,y,rw,rh,16,16,canvas.width-32,canvas.height-32);
     for(const reader of [qr,all]){
      try{const result=reader.decodeFromCanvas(canvas);if(result.getText()){report([{text:result.getText(),format:reader===qr?'QRCode':String(result.getBarcodeFormat())}]);return;}}catch{}
      await new Promise(resolve=>setTimeout(resolve,0));
      if(performance.now()-start>2500)break;
     }
     // Contrast stretching preserves actual modules without inventing contents.
     const pixels=ctx.getImageData(0,0,canvas.width,canvas.height),data=pixels.data;
     let lo=255,hi=0;for(let i=0;i<data.length;i+=4){const g=(data[i]*299+data[i+1]*587+data[i+2]*114)/1000;lo=Math.min(lo,g);hi=Math.max(hi,g);}
     if(hi-lo>15){for(let i=0;i<data.length;i+=4){const g=((data[i]*299+data[i+1]*587+data[i+2]*114)/1000-lo)*255/(hi-lo);data[i]=data[i+1]=data[i+2]=g;}ctx.putImageData(pixels,0,0);
      try{const result=qr.decodeFromCanvas(canvas);if(result.getText()){report([{text:result.getText(),format:'QRCode'}]);return;}}catch{}
     }
     await new Promise(resolve=>setTimeout(resolve,0));
    }
   }finally{URL.revokeObjectURL(src);}
  })();
 }
 async function serverPhoto(blob,options){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),20000);
  const abort=()=>controller.abort();
  if(options.signal?.aborted)abort();else options.signal?.addEventListener('abort',abort,{once:true});
  try{
   const data=new FormData();data.append('photo',blob,'photo.jpg');
   if(options.action)data.append('action',options.action);
   const response=await fetch(options.url,{method:'POST',body:data,credentials:'same-origin',headers:options.headers||{},signal:controller.signal});
   if(!response.ok)throw new Error('Photo decoder unavailable');
   const result=await response.json();if(!Array.isArray(result.codes))throw new Error('Invalid decoder response');return result;
  }finally{clearTimeout(timer);options.signal?.removeEventListener('abort',abort);}
 }
 function scanPhoto(blob,options){
  if(options.force)photoTasks.delete(blob);
  if(photoTasks.has(blob))return photoTasks.get(blob);
  const task={codes:[],serverCodes:[],listeners:new Set(),done:false,available:false,prepared:'',multiple:false};photoTasks.set(blob,task);
  const report=codes=>{for(const candidate of codes){const code=normalize(candidate);if(code.text&&!task.codes.some(x=>x.text===code.text&&x.format_label===code.format_label))task.codes.push(code);}for(const listener of task.listeners)listener();};
  const notify=()=>{for(const listener of task.listeners)listener();};
  // Let a fast native-server result win before starting CPU-heavy phone decoding.
  task.serverReady=serverPhoto(blob,options).then(result=>{
   task.serverCodes=result.codes.map(normalize);task.prepared=result.prepared||'';
   task.multiple=!!result.multiple||Number(result.detected_count)>1||task.serverCodes.length>1;
   task.available=!result.decode_error;task.done=true;report(result.codes);return result;
  }).catch(()=>null);
  const browser=options.browserFallback===false?Promise.resolve():new Promise(resolve=>setTimeout(resolve,350)).then(()=>{
   if(!task.done)return browserPhoto(blob,report,()=>task.done);
  }).catch(()=>{});
  task.promise=(async()=>{
   const result=await task.serverReady;
   if(!result)await browser;
   task.done=true;notify();task.listeners.clear();
   if(!task.available&&!task.codes.length)photoTasks.delete(blob);
  })();return task;
 }
 window.KHBLPhotoCodes={scan:scanPhoto,describeFormat};
})();
