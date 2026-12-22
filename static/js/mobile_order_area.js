(function(){
  document.querySelectorAll('[data-mobile-order-area]:not([data-bound])').forEach(function(root){
    root.dataset.bound='1';
    const province=root.querySelector('[name=province_name]');
    const ward=root.querySelector('[name=ward_name]');
    const address2=root.querySelector('[name=address2]');
    const region=root.querySelector('[name=region_name]');
    const provinces=[...root.querySelectorAll('#mo-provinces option')].map(option=>({name:option.value,region:option.dataset.region}));
    const menu=document.createElement('div');
    menu.className='mo-combo-menu';menu.hidden=true;menu.setAttribute('role','listbox');
    menu.id='mo-combo-menu-'+Math.random().toString(36).slice(2);
    const modalBody=root.closest('.khbl-modal__body');
    const clean=s=>(s||'').normalize('NFC').replace(/\s+/g,' ').trim();
    const exact=s=>clean(s).toLocaleLowerCase('vi-VN');
    const normalize=s=>clean(s).toLocaleLowerCase('vi-VN').normalize('NFD')
      .replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'d');
    const selectedProvince=()=>provinces.find(item=>normalize(item.name)===normalize(province.value));
    const updateAddress=()=>{address2.value=ward.value.trim()&&province.value.trim()?ward.value.trim()+', '+province.value.trim():'';};
    let wards={},wardNames=[],wardProvinces=new Map(),provinceCandidates=null;
    let wardLoadError=false,active=null,activeIndex=-1,lastProvince=province.value,showAll=false;
    for(const input of [province,ward])input.setAttribute('aria-controls',menu.id);

    function choices(input){
      if(input===province)return provinceCandidates||provinces.map(item=>item.name);
      const selected=selectedProvince();
      return selected?(wards[selected.name]||[]):wardNames;
    }
    function close(){
      if(active)active.setAttribute('aria-expanded','false');
      active?.parentElement.classList.remove('mo-combo--open');
      active=null;activeIndex=-1;menu.hidden=true;
      modalBody?.classList.remove('mo-combo-open');
    }
    function render(){
      if(!active)return;
      const query=showAll?'':normalize(active.value);
      const found=choices(active).filter(name=>normalize(name).includes(query));
      menu.replaceChildren();activeIndex=-1;
      if(found.length){
        for(const name of found){
          const option=document.createElement('button');
          option.type='button';option.textContent=name;option.dataset.value=name;
          option.setAttribute('role','option');option.setAttribute('aria-selected','false');
          menu.append(option);
        }
      }else{
        const empty=document.createElement('div');empty.className='mo-combo-empty';
        empty.textContent=active===ward&&!Object.keys(wards).length&&!wardLoadError?'Đang tải danh sách…':
          active===ward&&wardLoadError?'Không tải được danh sách. Vui lòng mở lại form.':
          'Không có gợi ý; có thể nhập tên mới.';
        menu.append(empty);
      }
      menu.hidden=false;active.setAttribute('aria-expanded','true');
      modalBody?.classList.add('mo-combo-open');
    }
    function open(input,all){
      if(active&&active!==input){
        active.setAttribute('aria-expanded','false');
        active.parentElement.classList.remove('mo-combo--open');
      }
      active=input;showAll=!!all;
      input.parentElement.append(menu);
      input.parentElement.classList.add('mo-combo--open');
      render();
    }
    function choose(option){
      if(!active||!option)return;
      const input=active;
      input.value=option.dataset.value;
      close();
      input.dispatchEvent(new Event('change',{bubbles:true}));
      if(input===ward&&provinceCandidates&&provinceCandidates.length>1){province.focus();open(province,true);}
    }
    function updateProvince(){
      const selected=selectedProvince();
      if(provinceCandidates&&(!selected||!provinceCandidates.includes(selected.name))){
        province.setCustomValidity('Chọn tỉnh/TP có xã/phường/đặc khu đã chọn.');
      }else{
        province.setCustomValidity('');
        if(selected&&normalize(province.value)!==normalize(lastProvince)&&
          !(wards[selected.name]||[]).some(name=>exact(name)===exact(ward.value))){
          ward.value='';provinceCandidates=null;
        }
        if(selected)provinceCandidates=null;
      }
      lastProvince=province.value;
      region.value=selected?selected.region:'';
      ward.placeholder=selected?'Chọn xã/phường/đặc khu':'Nhập tên xã/phường/đặc khu';
      updateAddress();
    }
    function updateWard(){
      provinceCandidates=null;province.setCustomValidity('');
      const selected=selectedProvince();
      const name=choices(ward).find(name=>exact(name)===exact(ward.value));
      if(name){
        ward.value=name;
        const matches=wardProvinces.get(exact(name))||[];
        if(!selected){
          provinceCandidates=matches;
          if(matches.length===1){province.value=matches[0];updateProvince();}
          else if(matches.length>1){
            province.value='';region.value='';
            province.setCustomValidity('Tên xã/phường/đặc khu trùng ở nhiều tỉnh. Chọn tỉnh/TP.');
          }
        }
      }
      updateAddress();
    }
    for(const input of [province,ward]){
      input.addEventListener('focus',()=>open(input,true));
      input.addEventListener('click',()=>open(input,true));
      input.addEventListener('input',()=>{
        if(input===province)updateProvince();
        else{provinceCandidates=null;province.setCustomValidity('');updateAddress();}
        open(input,false);
      });
      input.addEventListener('change',()=>{if(input===province)updateProvince();else updateWard();});
      input.addEventListener('keydown',event=>{
        if(event.key==='Escape'){close();return;}
        if(event.key==='Tab'){close();return;}
        if(event.key==='ArrowDown'||event.key==='ArrowUp'){
          event.preventDefault();if(menu.hidden)open(input,true);
          const options=[...menu.querySelectorAll('button[role=option]')];
          if(!options.length)return;
          activeIndex=(activeIndex+(event.key==='ArrowDown'?1:-1)+options.length)%options.length;
          options.forEach((option,index)=>option.setAttribute('aria-selected',String(index===activeIndex)));
          options[activeIndex].scrollIntoView({block:'nearest'});
        }else if(event.key==='Enter'&&!menu.hidden&&activeIndex>=0){
          event.preventDefault();choose(menu.querySelectorAll('button[role=option]')[activeIndex]);
        }
      });
      input.parentElement.querySelector('[data-combo-toggle]').addEventListener('click',()=>{
        input.focus();open(input,true);
      });
    }
    menu.addEventListener('click',event=>{
      const option=event.target.closest('button[role=option]');if(option)choose(option);
    });
    const outside=event=>{
      if(!menu.contains(event.target)&&!event.target.closest('.mo-combo'))close();
    };
    document.addEventListener('pointerdown',outside);
    const modalRoot=root.closest('#modal-root');
    if(modalRoot){
      const observer=new MutationObserver(()=>{
        if(root.isConnected)return;
        close();menu.remove();observer.disconnect();
        document.removeEventListener('pointerdown',outside);
      });
      observer.observe(modalRoot,{childList:true,subtree:true});
    }
    fetch(root.dataset.wardsUrl,{credentials:'same-origin'}).then(response=>{
      if(!response.ok)throw new Error('Ward list unavailable');
      return response.json();
    }).then(data=>{
      for(const [name,items] of Object.entries(data)){
        wards[name]=items.map(clean);
        for(const item of wards[name]){
          const key=exact(item);
          if(!wardProvinces.has(key)){wardProvinces.set(key,[]);wardNames.push(item);}
          if(!wardProvinces.get(key).includes(name))wardProvinces.get(key).push(name);
        }
      }
      wardNames.sort((a,b)=>a.localeCompare(b,'vi'));
      // Preserve saved values; only a new ward selection infers its province.
      ward.placeholder=selectedProvince()?'Chọn xã/phường/đặc khu':'Nhập tên xã/phường/đặc khu';
      if(active)render();
    }).catch(()=>{
      wardLoadError=true;if(active===ward)render();
    });
  });
})();
