const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function runtime(open){
 const events=()=>({events:{},addEventListener(name,fn){(this.events[name]??=[]).push(fn);},emit(name,event={}){for(const fn of this.events[name]||[])fn(event);}});
 const document=Object.assign(events(),{hidden:false,documentElement:{}}),window=events();let calls=0,observe,observations=0;
 const navigator={mediaDevices:{getUserMedia:async c=>{calls++;return open(c);}}};
 vm.runInNewContext(fs.readFileSync('static/js/camera_session.js','utf8'),{window,document,navigator,DOMException,Set,MutationObserver:class{constructor(fn){observe=fn;}observe(){observations++;}disconnect(){}}});
 return {api:window.KHBLCameraSession,document,window,get calls(){return calls;},get observations(){return observations;},mutation(){observe();}};
}
function media(){const track={readyState:'live',stop(){this.readyState='ended';}};return {getTracks:()=>[track],track};}
test('idle dashboard registers no camera request and no background observer',()=>{
 const r=runtime(()=>media());r.api.create({owner:{isConnected:true}});
 assert.equal(r.calls,0);assert.equal(r.observations,0);
});
test('hiding/returning to the app stops tracks and never auto opens camera',async()=>{
 const stream=media(),r=runtime(()=>stream);let stopped=0;
 const camera=r.api.create({owner:{isConnected:true},onStop:()=>stopped++});await camera.request({video:true});
 r.document.hidden=true;r.document.emit('visibilitychange');
 assert.equal(stream.track.readyState,'ended');assert.equal(stopped,1);
 r.document.hidden=false;r.document.emit('visibilitychange');r.window.emit('pageshow');assert.equal(r.calls,1);
});
test('late permission result is stopped after the page becomes hidden',async()=>{
 let resolve;const stream=media(),r=runtime(()=>new Promise(done=>resolve=done)),camera=r.api.create({owner:{isConnected:true}});
 const pending=camera.request({video:true});r.document.hidden=true;r.document.emit('visibilitychange');resolve(stream);
 await assert.rejects(pending,{name:'AbortError'});assert.equal(stream.track.readyState,'ended');
});
test('HTMX swap/DOM removal closes camera even when popup video is detached',async()=>{
 const streams=[media(),media()],root={isConnected:true},r=runtime(()=>streams.shift()),camera=r.api.create({owner:root});
 const first=await camera.request({video:true});r.document.emit('htmx:beforeSwap',{detail:{target:{contains:x=>x===root},shouldSwap:true}});assert.equal(first.track.readyState,'ended');
 const second=await camera.request({video:true});root.isConnected=false;r.mutation();assert.equal(second.track.readyState,'ended');
 await assert.rejects(camera.request({video:true}),{name:'AbortError'});
});
test('pagehide closes capture, next camera owner releases prior camera',async()=>{
 const streams=[media(),media()],r=runtime(()=>streams.shift()),a=r.api.create({owner:{isConnected:true}}),b=r.api.create({owner:{isConnected:true}});
 const first=await a.request({video:true}),second=await b.request({video:true});assert.equal(first.track.readyState,'ended');
 r.window.emit('pagehide');assert.equal(second.track.readyState,'ended');
});
