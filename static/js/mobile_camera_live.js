(function(){
'use strict';
if(window.KHBLLiveScan)return;
// Same format labels and server pipeline as the shared still-photo decoder.
async function start(options){
 const {video,stream,frame}=options;
 const hints=new Map([[3,true]]),qr=new ZXingBrowser.BrowserQRCodeReader(hints),all=new ZXingBrowser.BrowserMultiFormatReader(hints);
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true});
 const snapshot=document.createElement('canvas'),snapshotCtx=snapshot.getContext('2d');
 let closed=false,timer,pass=0,detector=null,lastRead=Date.now(),nextServer=Date.now()+5000,serverBusy=false,serverAbort=null,revision=0,lastBarcode='',barcodeAt=0,multipleUntil=0;
 const active=()=>!closed&&!document.hidden&&options.isActive()&&stream.getVideoTracks().some(t=>t.readyState==='live');
 video.srcObject=stream;await video.play();
 // iOS may not expose BarcodeDetector; bundled ZXing always remains available.
 if(window.BarcodeDetector){
  BarcodeDetector.getSupportedFormats().then(formats=>{if(!closed&&formats.length)detector=new BarcodeDetector({formats});}).catch(()=>{});
 }
 function viewport(){
  const w=video.videoWidth,h=video.videoHeight,box=frame.getBoundingClientRect();
  if(!w||!h||!box.width||!box.height)return null;
  // Match object-fit:cover exactly, including portrait sensors on a landscape frame.
  const scale=Math.max(box.width/w,box.height/h),vw=box.width/scale,vh=box.height/scale;
  return {x:(w-vw)/2,y:(h-vh)/2,w:vw,h:vh};
 }
 function draw(target,context,region,rotate=false,limit=1440){
  const scale=Math.min(1,limit/Math.max(region.w,region.h)),w=Math.max(1,Math.round(region.w*scale)),h=Math.max(1,Math.round(region.h*scale)),pad=20;
  target.width=(rotate?h:w)+pad*2;target.height=(rotate?w:h)+pad*2;
  context.fillStyle='#fff';context.fillRect(0,0,target.width,target.height);context.save();
  context.translate(pad,pad);if(rotate){context.translate(h,0);context.rotate(Math.PI/2);}
  context.drawImage(video,region.x,region.y,region.w,region.h,0,0,w,h);context.restore();
 }
 function read(code,trusted=false){
  const text=String(code.text||'').trim();
  if(!/^[A-Za-z0-9._-]{1,64}$/.test(text))return;
  const info=window.KHBLPhotoCodes.describeFormat(code.format),kind=code.kind||info.kind,now=Date.now();
  if(now<multipleUntil)return;
  lastRead=now;revision++;
  // Linear codes lack QR's error correction: require agreement in two live frames.
  if(kind==='barcode'&&!trusted){
   if(text!==lastBarcode||now-barcodeAt>2000){lastBarcode=text;barcodeAt=now;return;}
   if(now-barcodeAt<100)return;
  }
  options.onRead({...code,text,kind,format_label:code.format_label||info.format_label});
 }
 function multiple(){multipleUntil=Date.now()+1800;revision++;options.onMultiple();}
 function contrast(){
  const pixels=ctx.getImageData(0,0,canvas.width,canvas.height),data=pixels.data;let lo=255,hi=0;
  // Exclude the added white margin when measuring the camera's contrast.
  for(let y=20;y<canvas.height-20;y+=3)for(let x=20;x<canvas.width-20;x+=3){const i=(y*canvas.width+x)*4,g=(data[i]*299+data[i+1]*587+data[i+2]*114)/1000;lo=Math.min(lo,g);hi=Math.max(hi,g);}
  if(hi-lo<=15)return;
  for(let i=0;i<data.length;i+=4){const g=((data[i]*299+data[i+1]*587+data[i+2]*114)/1000-lo)*255/(hi-lo);data[i]=data[i+1]=data[i+2]=g;}
  ctx.putImageData(pixels,0,0);
 }
 async function fallback(region){
  if(serverBusy||Date.now()<nextServer||Date.now()-lastRead<5000||!options.shouldFallback())return;
  serverBusy=true;nextServer=Date.now()+10000;const at=Date.now(),current=revision;
  try{
   draw(snapshot,snapshotCtx,region,false,1920);
   const blob=await new Promise(resolve=>snapshot.toBlob(resolve,'image/jpeg',.92));
   if(!blob||!active())return;
   serverAbort=new AbortController();
   const task=window.KHBLPhotoCodes.scan(blob,{url:'/banle/mobile/camera/photos/',action:'scan',browserFallback:false,signal:serverAbort.signal,headers:{'X-Camera-Owner':options.owner()}});
   await task.promise;
   // A newer local decode, hidden page or old snapshot must not update the form.
   if(!active()||revision!==current||Date.now()-at>6000)return;
   if(task.multiple){multiple();return;}
   if(task.serverCodes.length===1)read(task.serverCodes[0],true);
  }catch{}finally{serverBusy=false;serverAbort=null;}
 }
 async function tick(){
  if(!active())return;
  const region=viewport();
  if(region){
   try{
    const mode=pass++%7;let part={...region},rotate=false,reader=all;
    if(mode===1){part.y+=part.h*.3;part.h*=.4;} // Full width, both barcode ends retained.
    if(mode===2||mode===4){const side=Math.min(part.w,part.h)*(mode===2?.85:.55);part={x:part.x+(part.w-side)/2,y:part.y+(part.h-side)/2,w:side,h:side};reader=qr;}
    if(mode===3)rotate=true;
    draw(canvas,ctx,part,rotate);
    if(mode===5)contrast();
    if(mode===6&&detector){
     const found=(await detector.detect(canvas)).filter(x=>x.rawValue);
     if(active()){if(found.length>1)multiple();else if(found.length===1)read({text:found[0].rawValue,format:found[0].format});}
    }else{
     const result=reader.decodeFromCanvas(canvas);
     if(active()&&result)read({text:result.getText(),format:String(result.getBarcodeFormat())});
    }
   }catch{} // A frame with no readable code is expected; try the next view.
   if(active())void fallback(region);
  }
  // One synchronous decode per turn; keep gestures, focus and animations responsive.
  if(active())timer=setTimeout(tick,180);
 }
 timer=setTimeout(tick,0);
 return {stop(){closed=true;clearTimeout(timer);serverAbort?.abort();detector=null;}};
}
window.KHBLLiveScan={start};
})();
