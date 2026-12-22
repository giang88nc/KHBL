/* Một khung dùng chung cho bảng phiếu, kể cả sau khi đổi tab hoặc phân trang qua HTMX. */
(() => {
  'use strict';
  const gallery=document.getElementById('dc-receipt-gallery');
  if(!gallery) return;
  const trigger='.dc-receipt-photos';
  const groups=[...gallery.querySelectorAll('[data-group]')];
  const position=gallery.querySelector('.dc-gallery-position');
  let owner, pending, timer, tiles=[], index=0, dismissed;
  const large=()=>gallery.classList.contains('is-large');

  function reset() {
    clearTimeout(timer);
    pending=null;
    // Khi Esc đóng ảnh lớn, chuột có thể vẫn ở ngay vị trí biểu tượng vừa bấm.
    if(large()&&owner) dismissed=owner;
    if(large()&&gallery.open) gallery.close();
    else gallery.open=false;
    gallery.classList.remove('is-large','is-fitted');
    gallery.removeAttribute('data-khbl-lop-con');
    gallery.style.removeProperty('left');
    gallery.style.removeProperty('top');
    groups.forEach(group=>group.querySelector('div').replaceChildren());
    tiles=[];
    owner=null;
  }
  function populate(button) {
    if(owner===button) return;
    reset();
    owner=button;
    gallery.querySelector('#dc-gallery-title').textContent=button.dataset.receipt;
    for(const group of groups) {
      const box=group.querySelector('div');
      const keys=Object.keys(button.dataset).filter(k=>k.startsWith(group.dataset.group));
      for(const [i,key] of keys.entries()) {
        const src=button.dataset[key];
        const tile=document.createElement('button'), img=new Image(), message=document.createElement('span');
        tile.type='button';
        tile.className='dc-gallery-tile';
        img.alt=group.querySelector('h3').textContent+' '+(key.includes('_')?i+1:key.slice(-1));
        img.loading='lazy';
        img.decoding='async';
        message.textContent='Đang tải…';
        img.onload=()=>{message.remove();tile.classList.add('is-ready');};
        img.onerror=()=>{message.textContent='Không tải được ảnh';};
        tile.append(img,message);
        box.append(tile);
        tiles.push(tile);
        img.src=src;
      }
      if(!box.childElementCount) box.textContent='Chưa có ảnh';
    }
  }
  function preview(button) {
    if(!button.isConnected||large()) return;
    populate(button);
    // Hiện khung nổi không lấy focus của danh sách. Chỉ dùng showModal khi phóng lớn.
    gallery.open=true;
    const rect=button.getBoundingClientRect();
    const clamp=(value,limit)=>Math.max(5,Math.min(value,limit-5));
    const width=gallery.offsetWidth, height=gallery.offsetHeight;
    const right=button.closest('td').getBoundingClientRect().right;
    const x=right+width+10<=innerWidth?right+2:rect.left-width-4;
    gallery.style.left=clamp(x,innerWidth-width)+'px';
    gallery.style.top=clamp(rect.top+(rect.height-height)/2,innerHeight-height)+'px';
  }
  function select(i) {
    index=(i+tiles.length)%tiles.length;
    tiles.forEach((tile,k)=>tile.hidden=k!==index);
    position.textContent=tiles[index].querySelector('img').alt+' · '+(index+1)+'/'+tiles.length+(gallery.classList.contains('is-fitted')?'':' · 100%');
    gallery.querySelector('[data-gallery-fit]').textContent=gallery.classList.contains('is-fitted')?'100%':'Vừa khung';
    tiles[index].scrollTo(0,0);
  }
  function enlarge(button,i=0) {
    clearTimeout(timer);
    populate(button);
    if(!tiles.length) return;
    gallery.open=false;
    gallery.style.removeProperty('left');
    gallery.style.removeProperty('top');
    gallery.classList.add('is-large');
    gallery.dataset.khblLopCon='';
    gallery.querySelectorAll('[data-gallery-prev],[data-gallery-next]').forEach(b=>b.hidden=tiles.length===1);
    select(i);
    gallery.showModal();
  }
  function hideSoon() {
    clearTimeout(timer);
    pending=null;
    if(!large()) timer=setTimeout(reset,180);
  }
  document.addEventListener('pointerover',event=>{
    const button=event.target.closest(trigger);
    if(large()||event.pointerType==='touch') return;
    if(dismissed&&button===dismissed) return;
    dismissed=null;
    if(!button) return;
    clearTimeout(timer);
    if(owner===button) return;
    reset();
    pending=button;
    timer=setTimeout(()=>preview(button),180);
  });
  document.addEventListener('pointerout',event=>{
    if(event.target===dismissed) dismissed=null;
    if(event.target===owner||event.target===pending) hideSoon();
  });
  gallery.addEventListener('pointerenter',()=>clearTimeout(timer));
  gallery.addEventListener('pointerleave',hideSoon);
  document.addEventListener('click',event=>{
    const button=event.target.closest(trigger);
    if(button) {enlarge(button);return;}
    if(!gallery.open) return;
    const tile=event.target.closest('.dc-gallery-tile');
    if(!large()) {
      if(tile) enlarge(owner,tiles.indexOf(tile));
      else if(!gallery.contains(event.target)) reset();
      return;
    }
    if(event.target.matches('[data-gallery-prev]')) select(index-1);
    if(event.target.matches('[data-gallery-next]')) select(index+1);
    if(event.target.matches('[data-gallery-fit]')||tile) {gallery.classList.toggle('is-fitted');select(index);}
    if(event.target.matches('[data-gallery-close]')||event.target===gallery) reset();
  });
  document.addEventListener('keydown',event=>{
    if(!owner&&!pending) return;
    if(event.key==='Escape') {event.preventDefault();reset();return;}
    if(large()&&['ArrowLeft','ArrowRight'].includes(event.key)) {
      event.preventDefault();
      select(index+(event.key==='ArrowRight'?1:-1));
    }
  });
  gallery.addEventListener('close',()=>{if(!gallery.open&&large()) reset();});
  function dismissPreview() {if((owner||pending)&&!large()) reset();}
  document.addEventListener('scroll',dismissPreview,true);
  window.addEventListener('resize',dismissPreview);
  document.addEventListener('htmx:beforeSwap',event=>{
    if(event.detail.target.id==='dc-content') {reset();dismissed=null;}
  });
})();
