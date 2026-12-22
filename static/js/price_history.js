(() => {
  const desk=document.querySelector('.price-desk');if(!desk)return;
  const $=id=>document.getElementById(id),dialog=$('price-history-dialog'),money=new Intl.NumberFormat('vi-VN');
  let page=1,more=false,loading=false;
  const buttons=()=>{$('price-history-prev').disabled=loading||page<=1;$('price-history-next').disabled=loading||!more;};
  const load=async target=>{
    if(loading)return;loading=true;buttons();$('price-history-status').textContent='Đang đọc lịch sử giá…';
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
    try{
      const url=new URL(desk.dataset.historyUrl,location.href);url.searchParams.set('page',target);
      const response=await fetch(url,{headers:{Accept:'application/json'},signal:controller.signal});if(!response.ok)throw Error();
      const data=await response.json();if(!Array.isArray(data.rows))throw Error();
      page=data.page;more=data.has_more;const body=$('price-history-rows');body.replaceChildren();
      data.rows.forEach(row=>{
        const tr=document.createElement('tr');tr.classList.toggle('history-row--current',!!row.current);
        const values=[new Date(row.at).toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}),row.code,money.format(row.buy),money.format(row.sell),row.unit?'đ/'+row.unit:'Chưa rõ',row.current?'Hiện hành':'Đã thay thế'];
        values.forEach((value,index)=>{
          const td=document.createElement('td');td.textContent=value;
          if(index===2||index===3){
            td.className='right num history-price';const delta=row[index===2?'buy_delta':'sell_delta'];
            if(row.current&&delta!==null&&delta!==undefined){
              const direction=delta>0?'up':delta<0?'down':'flat';td.classList.add('history-price--'+direction);
              const icon=document.createElement('span');icon.className='history-trend';icon.textContent=delta>0?'↑':delta<0?'↓':'→';icon.setAttribute('aria-hidden','true');td.prepend(icon);
              td.title=(delta>0?'Tăng ':delta<0?'Giảm ':'Không đổi ')+(delta?money.format(Math.abs(delta))+' '+(row.unit?'đ/'+row.unit:'')+' ':'')+'so với phiên trước';
            }
          }
          if(index===1)td.title=row.name||row.code;if(index===5)td.className=row.current?'history-current':'history-old';tr.append(td);
        });body.append(tr);
      });
      if(!data.rows.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=6;td.className='pg-gia__empty';td.textContent='Chưa có lịch sử giá.';tr.append(td);body.append(tr);}
      $('price-history-page').textContent='Trang '+page;
      $('price-history-status').textContent='Giá hiện hành ở đầu · '+data.rows.length+' bản ghi trên trang này.';
      $('price-history-status').classList.remove('is-warning');
    }catch(_){$('price-history-status').textContent='Chưa tải được lịch sử. Đóng và mở lại để thử lại.';$('price-history-status').classList.add('is-warning');}
    finally{clearTimeout(timeout);loading=false;buttons();}
  };
  $('price-history-open').addEventListener('click',()=>{dialog.showModal();load(1);});
  $('price-history-close').addEventListener('click',()=>dialog.close());
  $('price-history-prev').addEventListener('click',()=>load(page-1));$('price-history-next').addEventListener('click',()=>load(page+1));
  dialog.addEventListener('click',event=>{if(event.target!==dialog)return;const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();});
  window.addEventListener('gia:saved',()=>{if(dialog.open)load(1);});
})();
