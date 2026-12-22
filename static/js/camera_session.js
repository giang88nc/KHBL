(function(){
 'use strict';
 if(window.KHBLCameraSession)return;
 const sessions=new Set();let observer=null;
 function source(session){return typeof session.owner==='function'?session.owner():session.owner;}
 function permitted(session){const root=source(session);return !session.disposed&&!document.hidden&&!!root?.isConnected&&session.active();}
 function watch(){
  if(observer||!document.documentElement)return;
  observer=new MutationObserver(()=>{for(const session of [...sessions])if(!source(session)?.isConnected)session.dispose();});
  observer.observe(document.documentElement,{childList:true,subtree:true});
 }
 function unwatch(){if(observer&&![...sessions].some(s=>s.pending||s.stream)){observer.disconnect();observer=null;}}
 function create(options){
  const session={owner:options.owner,active:options.active||(()=>true),disposed:false,pending:0,epoch:0,stream:null};
  function stop(){session.epoch++;session.stream?.getTracks().forEach(track=>track.stop());session.stream=null;if(!session.pending)sessions.delete(session);unwatch();}
  function halt(){const running=!!session.stream||!!session.pending;stop();if(running)options.onStop?.();}
  function dispose(){if(session.disposed)return;session.disposed=true;sessions.delete(session);halt();unwatch();}
  async function request(constraints){
   if(!permitted(session))throw new DOMException('Camera chỉ mở trong màn đang sử dụng.','AbortError');
   // Never keep two camera owners alive inside the same document.
   for(const other of sessions)if(other!==session&&(other.stream||other.pending))other.halt();
   stop();const epoch=session.epoch;session.pending++;sessions.add(session);watch();
   try{
    const stream=await navigator.mediaDevices.getUserMedia(constraints);
    if(epoch!==session.epoch||!permitted(session)){stream.getTracks().forEach(track=>track.stop());throw new DOMException('Đã đóng camera.','AbortError');}
    session.stream=stream;return stream;
   }finally{session.pending--;if(!session.pending&&!session.stream)sessions.delete(session);unwatch();}
  }
  Object.assign(session,{stop,halt,dispose,request});return {request,stop,dispose};
 }
 function stopAll(){for(const session of [...sessions])session.halt();}
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stopAll();});
 window.addEventListener('pagehide',stopAll);document.addEventListener('freeze',stopAll);
 document.addEventListener('htmx:beforeSwap',event=>{
  if(event.detail?.shouldSwap===false)return;const target=event.detail?.target;
  if(!target)return;
  for(const session of [...sessions]){const root=source(session);if(root&&(target===root||target.contains(root)))session.halt();}
 });
 window.KHBLCameraSession={create,stopAll};
})();
