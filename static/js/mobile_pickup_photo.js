(function(){
 document.querySelectorAll('[data-pickup-photo]:not([data-bound])').forEach(root=>{
  root.dataset.bound='1';
  const form=root.closest('form'),file=root.querySelector('[data-pickup-file]'),native=root.querySelector('[data-pickup-native]'),keep=root.querySelector('[name=pickup_image_keep]'),preview=root.querySelector('[data-pickup-preview]'),empty=root.querySelector('[data-pickup-empty]'),error=root.querySelector('[data-pickup-photo-error]');
  let url;
  const changed=()=>form.dispatchEvent(new Event('change',{bubbles:true}));
  function select(selected){
   if(!selected||!root.isConnected)return;
   if(selected.size>15*1024*1024){
    error.textContent='Ảnh tối đa 15 MB.';
    if(file.files[0]===selected)file.value='';
    changed();return;
   }
   // The native camera's accepted photo becomes the form attachment immediately.
   if(file.files[0]!==selected){const transfer=new DataTransfer();transfer.items.add(selected);file.files=transfer.files;}
   keep.value='0';
   if(url)URL.revokeObjectURL(url);
   url=URL.createObjectURL(selected);preview.src=url;preview.hidden=false;empty.hidden=true;error.textContent='';changed();
  }
  file.addEventListener('change',()=>select(file.files[0]));
  native.addEventListener('change',()=>{const captured=native.files[0];native.value='';select(captured);});
  root.querySelector('[data-pickup-gallery]').onclick=()=>file.click();
  root.querySelector('[data-pickup-camera]').onclick=()=>{native.value='';native.click();};
  root.querySelector('[data-pickup-clear]').onclick=()=>{
   file.value='';native.value='';keep.value='0';
   if(url)URL.revokeObjectURL(url);url=null;
   preview.removeAttribute('src');preview.hidden=true;empty.hidden=false;error.textContent='';changed();
  };
  function release(){if(url)URL.revokeObjectURL(url);url=null;native.value='';}
  const observer=new MutationObserver(()=>{if(!root.isConnected){release();observer.disconnect();}});
  observer.observe(document.body,{childList:true,subtree:true});
  changed();
 });
})();
