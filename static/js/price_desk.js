(() => {
  const desk = document.querySelector('.price-desk');
  if (!desk) return;
  const $ = id => document.getElementById(id);
  const fmt = value => new Intl.NumberFormat('vi-VN').format(Math.round(value));
  const pct = value => new Intl.NumberFormat('vi-VN',{maximumFractionDigits:2}).format(value);
  const date = value => new Date(value);
  const time = value => date(value).toLocaleString('vi-VN', {day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
  const signed = value => (value > 0 ? '+' : value < 0 ? '−' : '') + fmt(Math.abs(value));
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const frames = new WeakMap();
  let data = {};
  try { data = JSON.parse($('price-dashboard-data').textContent) || {}; } catch (_) {}
  let focus = data.focus || document.querySelector('[data-price-row]')?.dataset.goldType || '9999', market = null;
  const svgNS = 'http://www.w3.org/2000/svg';
  const svg = (name, attrs) => {
    const node = document.createElementNS(svgNS, name);
    Object.entries(attrs).forEach(([key,value]) => node.setAttribute(key,value));
    return node;
  };
  const animateNumber = (node, value) => {
    if (!node) return;
    cancelAnimationFrame(frames.get(node));
    const previous = Number(node.dataset.value || value * .96);
    node.dataset.value = value;
    if (reduced || previous === value) {node.textContent = fmt(value); return;}
    const start = performance.now();
    const step = now => {
      const progress = Math.min(1, (now-start)/480);
      node.textContent = fmt(previous + (value-previous)*(1-Math.pow(1-progress,3)));
      if (progress < 1) frames.set(node,requestAnimationFrame(step));
    };
    frames.set(node,requestAnimationFrame(step));
  };
  const miniChart = (node, points, key, color) => {
    node.replaceChildren();
    if (points.length < 2) return;
    const values = points.slice(-20).map(p=>p[key]);
    const min = Math.min(...values), max = Math.max(...values);
    const coords = values.map((v,i)=>i/(values.length-1)*100+','+(20-(v-min)/(max-min||1)*16)).join(' ');
    node.append(svg('polyline',{points:coords,fill:'none',stroke:color,'stroke-width':1.5,'stroke-linecap':'round','stroke-linejoin':'round'}));
  };
  const cell = (text, className='') => {const td=document.createElement('td');td.textContent=text;td.className=className;return td;};
  const marketValues = new Map();
  const marketTypes = [['SJC','SJC'],['9999','Vàng 9999'],['980','Vàng 980'],['610','Vàng 610']];
  const fullTime = value => {
    if(!value || !Number.isFinite(date(value).getTime())) return '—';
    const options={timeZone:'Asia/Ho_Chi_Minh'};
    return date(value).toLocaleTimeString('vi-VN',{...options,hour:'2-digit',minute:'2-digit'})+' '+
      date(value).toLocaleDateString('vi-VN',{...options,day:'2-digit',month:'2-digit',year:'numeric'});
  };
  const renderSjcCard=source=>{
    const row=source?.rows?.find(item=>item.code==='SJC'),card=$('metric-sjc');
    const late=!!row?.stale||!source?.ok;
    card.classList.toggle('is-stale',late);
    for(const field of ['buy','sell']){
      const node=$('metric-sjc-'+field),value=row?.[field+'_luong'];
      if(!Number.isFinite(value)){cancelAnimationFrame(frames.get(node));node.textContent='—';delete node.dataset.value;continue;}
      const old=node.dataset.value===undefined?null:Number(node.dataset.value);
      animateNumber(node,value);
      if(old!==null&&old!==value){node.classList.remove('market-price--rise','market-price--fall');void node.offsetWidth;node.classList.add(value>old?'market-price--rise':'market-price--fall');}
      node.title='Vàng SJC 1L, 10L, 1KG · '+(field==='buy'?'Mua':'Bán')+' · đ/lượng · '+fullTime(row.published_at);
    }
    $('metric-sjc-at').textContent=row?fullTime(row.published_at)+' · đ/lượng'+(late?' · Phiên cũ':''):market?'Chưa đọc được giá SJC':'Chờ nguồn SJC · đ/lượng';
    $('metric-sjc-at').title=source?.error||'SJC Hồ Chí Minh · đúng dòng 1L, 10L, 1KG';
  };
  const renderMarket = () => {
    const body=$('market-rows');body.replaceChildren();
    const sources=market?.sources||[],sourceByKey=Object.fromEntries(sources.map(source=>[source.key,source]));
    renderSjcCard(sourceByKey.sjc);
    const localDates=marketTypes.map(([key])=>data.series?.[key]?.effective_at).filter(Boolean);
    $('market-local-time').textContent=fullTime(localDates.length?localDates.reduce((a,b)=>date(a)>date(b)?a:b):data.updated_at);
    $('market-local-state').textContent='MySQL · giá đã lưu';
    ['mihong','sjc'].forEach(key=>{
      const source=sourceByKey[key],rows=source?.rows||[],stamps=rows.map(row=>row.published_at).filter(Boolean);
      const stamp=stamps.length?stamps.reduce((a,b)=>date(a)>date(b)?a:b):null;
      $('market-'+key+'-time').textContent=market?fullTime(stamp):'Đang kiểm tra…';
      const state=$('market-'+key+'-state'),stale=rows.filter(row=>row.stale).length;
      state.textContent=!market?'Hồ Chí Minh':!source?.ok?'Mất kết nối':!rows.length?'Chưa có giá':
        stale===rows.length?'Phiên cũ >60p':stale?'Có giá phiên cũ':'● Phiên mới';
      state.className=!source?.ok&&market?'market-offline':stale?'market-late':'market-fresh';
      state.title=source?.error||(key==='mihong'?'Mi Hồng · TP.HCM':'SJC · Hồ Chí Minh · đ/lượng nguồn ÷10 = đ/chỉ');
      const reference=rows.find(row=>row.local_type==='9999'&&row.comparison_note);
      if(reference){state.textContent+=' · 9999 ↔ 999';state.title+=' · '+reference.comparison_note;}
    });
    let late=0,count=0,gaps=0;
    const sourcePrice=(type,key,field,item)=>{
      const value=item?.[field],valid=Number.isFinite(value)&&value>0;
      const td=cell(valid?fmt(value):'—','right num market-source--'+key+(field==='sell'?' market-cell--sell':'')+(!valid?' market-cell--missing':''));
      if(item?.stale)td.classList.add('market-cell--stale');
      if(item?.comparison_note){td.classList.add('market-cell--reference');td.dataset.sourceCode=item.code;}
      td.title=valid?(item.product||data.series?.[type]?.name||type)+' · '+(field==='sell'?'Bán ra':'Mua vào')+' · '+fullTime(item.published_at||item.effective_at)+(item.stale?' · Phiên cũ':''):
        key==='local'?'Chưa có giá cùng đơn vị đồng/chỉ':'Nguồn chưa niêm yết đúng loại; không thay bằng loại khác.';
      if(item?.comparison_note)td.title+=' · '+item.comparison_note;
      const cacheKey=type+':'+key+':'+field,previous=marketValues.get(cacheKey);
      if(valid&&Number.isFinite(previous)&&value!==previous){td.dataset.value=previous;animateNumber(td,value);td.classList.add(value>previous?'market-price--rise':'market-price--fall');}
      if(valid)marketValues.set(cacheKey,value);
      return td;
    };
    const gapCell=(type,key,local,item)=>{
      const comparable=Number.isFinite(local?.sell)&&Number.isFinite(item?.sell)&&item.sell>0;
      const gap=comparable?local.sell-item.sell:null,name=key==='sjc'?'SJC':'Mi Hồng';
      const td=cell('','right num market-source--'+key+' market-cell--gap'),pill=document.createElement('span');
      pill.className='market-gap '+(gap===null?'is-neutral':gap>0?'is-positive':gap<0?'is-negative':'is-equal')+(item?.stale?' is-stale':'');
      pill.textContent=gap===null?'—':(gap>0?'↑ ':gap<0?'↓ ':'✓ ')+signed(gap);
      td.title=gap===null?'Cần giá bán '+name+' đúng loại và giá tiệm cùng đơn vị đồng/chỉ.':
        'Bán Kim Hạnh 2 − bán '+name+' = '+signed(gap)+' đồng/chỉ.'+(item.stale?' So với phiên cũ.':'')+(item.comparison_note?' '+item.comparison_note:'');
      const cacheKey=type+':'+key+':gap',old=marketValues.get(cacheKey);
      if(gap!==null){if(Number.isFinite(old)&&gap!==old)td.classList.add(gap>old?'market-price--rise':'market-price--fall');marketValues.set(cacheKey,gap);}
      td.append(pill);
      if(comparable&&!item.stale&&Math.abs(gap)/item.sell>=.01)gaps++;
      return td;
    };
    marketTypes.forEach(([type,label])=>{
      const tr=document.createElement('tr');tr.dataset.marketGoldType=type;tr.classList.toggle('is-market-selected',type===focus);
      const name=document.createElement('th');name.scope='row';const select=document.createElement('button');select.type='button';select.textContent=label;
      select.title='Xem thống kê '+label;select.addEventListener('click',()=>{if(data.series?.[type]){focus=type;render();}});name.append(select);tr.append(name);
      const local=data.series?.[type]?.unit==='chỉ'?data.series[type]:null;
      tr.append(sourcePrice(type,'local','buy',local),sourcePrice(type,'local','sell',local));
      for(const key of ['mihong','sjc']){
        const item=sourceByKey[key]?.rows?.find(row=>row.local_type===type&&row.unit==='đ/chỉ');
        tr.append(sourcePrice(type,key,'buy',item),sourcePrice(type,key,'sell',item),gapCell(type,key,local,item));
        if(item){count++;if(item.stale)late++;}
      }
      body.append(tr);
    });
    const offline=sources.filter(source=>!source.ok).length;
    $('market-check-time').textContent=market?'Kiểm tra '+date(market.checked_at).toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'}):'Lấy giá mỗi 2 phút';
    $('market-assessment').textContent=!market?'Đang đọc nguồn · “—” là không có giá đúng loại.':
      offline?offline+' nguồn mất kết nối · giữ giá đọc gần nhất và đánh dấu phiên cũ.':
      late?late+'/'+count+' giá ở phiên cũ · chênh lệch = bán KH2 − bán từng nguồn.':
      gaps?gaps+' cặp đối chiếu lệch ≥1% · cần kiểm tra sản phẩm và chính sách thu mua.':
      'Chênh lệch riêng = bán KH2 − bán Mi Hồng / SJC · SJC 980 không niêm yết.';
  };
  const render = () => {
    const entry=data.series?.[focus]; if(!entry) return;
    document.querySelectorAll('[data-focus-name]').forEach(n=>n.textContent=focus);
    document.querySelectorAll('[data-price-row]').forEach(n=>n.classList.toggle('is-selected',n.dataset.goldType===focus));
    animateNumber($('metric-buy'),entry.buy);animateNumber($('metric-sell'),entry.sell);animateNumber($('metric-spread'),entry.spread);
    $('metric-buy-note').textContent='đ/'+entry.unit+' · giá đã lưu';$('metric-sell-note').textContent='đ/'+entry.unit+' · giá đã lưu';
    $('metric-margin').textContent=pct(entry.spread/entry.sell*100)+'% giá bán · đ/'+entry.unit;
    if(data.updated_at)$('price-last-update').textContent='Giá đã lưu · '+time(data.updated_at);
    document.querySelectorAll('[data-mini]').forEach(n=>miniChart(n,entry.points,n.dataset.mini,n.dataset.mini==='buy'?'#277d6d':'#b19153'));
    renderMarket();
  };
  const refreshLocal = async () => {
    try{
      const response=await fetch(desk.dataset.dashboardUrl,{headers:{Accept:'application/json'}});
      if(!response.ok)throw new Error();data=await response.json();render();
    }catch(_){$('price-last-update').title='Chưa lấy được số liệu mới; giữ giá đã đọc.';}
  };
  let marketLoading=false;
  const refreshMarket = async () => {
    if(marketLoading)return;marketLoading=true;$('market-refresh').disabled=true;
    try{
      const response=await fetch(desk.dataset.marketUrl,{headers:{Accept:'application/json'}});
      if(!response.ok)throw new Error();market=await response.json();renderMarket();
    }catch(_){
      if(market){
        market.sources=market.sources.map(s=>({...s,ok:false,rows:s.rows.map(r=>({...r,stale:true}))}));
        renderMarket();
      }else{
        market={checked_at:new Date().toISOString(),sources:[
          {key:'mihong',ok:false,rows:[],error:'Không kết nối được nguồn'},
          {key:'sjc',ok:false,rows:[],error:'Không kết nối được nguồn'}
        ]};
        renderMarket();
      }
      $('market-check-time').textContent='Mất kết nối';$('market-assessment').textContent='Không đọc được thị trường; số liệu phiên trước có thể đã cũ.';
    }
    finally{marketLoading=false;$('market-refresh').disabled=false;}
  };
  document.querySelectorAll('[data-select-gold]').forEach(button=>button.addEventListener('click',()=>{focus=button.dataset.selectGold;render();}));
  $('market-refresh').addEventListener('click',refreshMarket);
  window.addEventListener('gia:saved',refreshLocal);
  window.setInterval(()=>{if(!document.hidden){refreshLocal();refreshMarket();}},120000);
  render();if(!data.series)refreshLocal();refreshMarket();
})();
