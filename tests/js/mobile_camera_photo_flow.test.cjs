const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const crypto=require('node:crypto').webcrypto;

function codeRuntime(result){
 let images=0,requests=0;const window={};
 const context={window,Blob,FormData,AbortController,WeakMap,Map,Set,Promise,performance,URL,
  Image:class{constructor(){images++;}},
  setTimeout:(fn,ms)=>ms===350?0:setTimeout(fn,ms),clearTimeout,
  fetch:async()=>{requests++;return{ok:true,json:async()=>result};},document:{}};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../../static/js/photo_code_image.js'),'utf8'),context);
 return{api:window.KHBLPhotoCodes,get images(){return images;},get requests(){return requests;}};
}

test('server result completes without waiting for phone decoder; task reused',async()=>{
 const runtime=codeRuntime({codes:[{text:'261007000121',format:'Code39'}],prepared:'prepared-ticket',detected_count:1});
 const file=new Blob(['photo']),task=runtime.api.scan(file,{url:'/photos',action:'prepare'});
 await task.promise;
 assert.equal(task.done,true);assert.equal(task.available,true);assert.equal(task.serverCodes[0].kind,'barcode');
 assert.equal(task.prepared,'prepared-ticket');assert.equal(runtime.images,0);
 assert.equal(runtime.api.scan(file,{url:'/photos'}),task);assert.equal(runtime.requests,1);
});

test('identical QR instances still flag multiple and formats are classified',async()=>{
 const runtime=codeRuntime({codes:[{text:'SP1',format:'QRCode'}],detected_count:2,multiple:true});
 const task=runtime.api.scan(new Blob(['photo']),{url:'/photos'});await task.promise;
 assert.equal(task.multiple,true);
 assert.equal(runtime.api.describeFormat('2').format_label,'Code 39');
 assert.equal(runtime.api.describeFormat('5').kind,'2d');
 assert.equal(runtime.api.describeFormat('11').kind,'qr');
});

class Element{
 constructor(){this.nodes=new Map();this.classNames=new Set();this.classList={add:x=>this.classNames.add(x),remove:(...x)=>x.forEach(v=>this.classNames.delete(v)),toggle:(x,on)=>on?this.classNames.add(x):this.classNames.delete(x)};}
 setAttribute(){}addEventListener(){}append(){}remove(){this.removed=true;}close(){this.open=false;}showModal(){this.open=true;}click(){this.clicked=true;}
 querySelector(selector){if(!this.nodes.has(selector))this.nodes.set(selector,new Element());return this.nodes.get(selector);}
 querySelectorAll(){return [...this.nodes.values()];}
}

function captureRuntime(multiple=false){
 const window={addEventListener(){}};let dialog,checks=0,stops=0;const requests=[],inputs=[];
 const task={done:false,available:true,prepared:'prepared-ticket',multiple,serverCodes:[{text:'SP1',format:'QRCode',format_label:'QR',kind:'qr'}],listeners:new Set()};
 task.promise=Promise.resolve().then(()=>{task.done=true;for(const listener of task.listeners)listener();});
 window.KHBLPhotoCodes={scan:()=>{checks++;return task;}};
 const document={body:{style:{overflow:''},append(node){if(node.className==='mcc-preview')dialog=node;}},createElement:tag=>{const el=new Element();if(tag==='input')inputs.push(el);return el;},querySelector:()=>null,dispatchEvent(){}};
 const context={window,document,Blob,FormData,AbortController,crypto,CustomEvent:class{},URL:{createObjectURL:()=>'/preview',revokeObjectURL(){}},setTimeout:()=>0,clearTimeout(){},fetch:async(url,options)=>{requests.push(options);return{ok:true,status:200,json:async()=>({ok:true,id:'1',filename:'test.jpg'})};}};
 vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../../static/js/mobile_camera_capture.js'),'utf8'),context);
 const controller=window.KHBLCameraCapture.create({owner:'signed-owner',stop:()=>stops++});
 return{controller,task,requests,inputs,get dialog(){return dialog;},get checks(){return checks;},get stops(){return stops;}};
}

test('dashboard does not create native capture input until user clicks; input removed after shot',()=>{
 const runtime=captureRuntime();assert.equal(runtime.inputs.length,0);assert.equal(runtime.checks,0);assert.equal(runtime.requests.length,0);
 runtime.controller.capture();assert.equal(runtime.inputs.length,1);const input=runtime.inputs[0];assert.equal(input.clicked,true);
 input.files=[new Blob(['photo'])];input.onchange();assert.equal(input.removed,true);assert.equal(runtime.controller.open,true);
});

test('preview auto checks; save sends prepared reference, no second image upload',async()=>{
 const runtime=captureRuntime();runtime.controller.preview(new Blob(['original photo']));
 await runtime.task.promise;assert.equal(runtime.checks,1);
 assert.equal(runtime.dialog.querySelector('[data-mcc-caption]').textContent,'QR');
 await runtime.dialog.querySelector('[data-mcc-save]').onclick();
 assert.equal(runtime.requests.length,1);
 assert.equal(runtime.requests[0].body.get('prepared'),'prepared-ticket');
 assert.equal(runtime.requests[0].body.has('photo'),false);
 assert.equal(runtime.requests[0].body.has('qr_text'),false);
 assert.equal(runtime.controller.open,false);assert.ok(runtime.stops>0);
});

test('multiple code preview displays required warning',async()=>{
 const runtime=captureRuntime(true);runtime.controller.preview(new Blob(['photo']));await runtime.task.promise;
 assert.equal(runtime.dialog.querySelector('[data-mcc-caption]').textContent,'Hơn 1 mã trên hình');
 assert.ok(runtime.dialog.querySelector('[data-mcc-check]').classNames.has('is-warning'));
});
