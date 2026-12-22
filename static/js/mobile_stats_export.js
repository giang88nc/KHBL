(function(){
 const XLSX='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
 document.querySelectorAll('[data-stats-excel]:not([data-excel-bound])').forEach(trigger=>{
  trigger.dataset.excelBound='1';
  const modal=trigger.closest('.khbl-modal'),panel=modal.querySelector('[data-excel-actions]'),download=panel.querySelector('[data-excel-download]'),share=panel.querySelector('[data-excel-share]'),status=panel.querySelector('[data-excel-status]');
  const source=download.href;
  let prepared,pending,objectUrl,controller,closed=false;
  function say(message){if(!closed&&modal.isConnected)status.textContent=message;}
  function canShare(){try{return !!(window.isSecureContext&&navigator.share&&navigator.canShare&&prepared&&navigator.canShare({files:[prepared]}));}catch{return false;}}
  function cleanup(){closed=true;controller?.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);objectUrl=null;prepared=null;observer.disconnect();}
  const observer=new MutationObserver(()=>{if(!modal.isConnected)cleanup();});
  observer.observe(document.body,{childList:true,subtree:true});
  async function prepare(){
   if(prepared||closed)return;
   if(pending)return pending;
   share.disabled=true;say('Đang chuẩn bị Excel…');
   pending=(async()=>{
    controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),45000);
    try{
     const response=await fetch(source,{credentials:'same-origin',cache:'no-store',signal:controller.signal});
     const type=response.headers.get('Content-Type')||'';
     if(!response.ok||!type.toLowerCase().startsWith(XLSX)){
      if(response.status===401||response.status===403||response.redirected)throw new Error('Phiên đăng nhập hoặc quyền đã thay đổi. Mở lại trang để xuất Excel.');
      let message='Chưa tải được Excel. Bấm Tải về máy hoặc thử mở Excel lại.';
      if(type.includes('application/json')){const data=await response.json();message=data.error||message;}
      throw new Error(message);
     }
     const blob=await response.blob();if(closed||!modal.isConnected)return;
     const disposition=response.headers.get('Content-Disposition')||'';
     const filename=(disposition.match(/filename="([^"\r\n]+)"/i)?.[1]||'KH2_ThongKe.xlsx').replace(/[\\/:*?"<>|]/g,'_');
     prepared=new File([blob],filename,{type:XLSX});
     objectUrl=URL.createObjectURL(prepared);download.href=objectUrl;download.download=filename;share.disabled=false;
     say(canShare()?'Excel đã sẵn sàng. Chọn Chia sẻ rồi chọn Zalo.':'Excel đã sẵn sàng. Sau khi tải, có thể chia sẻ qua Tệp/Downloads.');
    }catch(error){
     if(closed)return;
     say(error.name==='AbortError'?'Tạo Excel mất quá lâu. Bấm Tải về máy hoặc mở Excel lại.':error.message);
     share.disabled=false;
    }finally{clearTimeout(timeout);controller=null;pending=null;}
   })();
   return pending;
  }
  trigger.onclick=()=>{
   panel.hidden=!panel.hidden;trigger.setAttribute('aria-expanded',String(!panel.hidden));
   if(!panel.hidden)prepare();
  };
  share.onclick=()=>{
   if(!prepared){prepare();return;}
   if(!canShare()){
    download.click();say('Mở file trong Tệp/Downloads → Chia sẻ → Zalo.');return;
   }
   // The file is ready before this tap, preserving iPhone's required user gesture.
   share.disabled=true;
   navigator.share({files:[prepared],title:'Thống kê đơn hàng Kim Hạnh 2'}).then(()=>{
    say('Đã mở menu chia sẻ.');
   }).catch(error=>{
    if(error.name!=='AbortError')say('Chưa chia sẻ được. Bấm Tải về máy rồi chia sẻ từ Tệp/Downloads.');
   }).finally(()=>{if(!closed)share.disabled=false;});
  };
 });
})();
