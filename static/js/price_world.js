(() => {
  const desk=document.querySelector('.price-desk');if(!desk)return;
  const $=id=>document.getElementById(id);
  const money=new Intl.NumberFormat('vi-VN',{maximumFractionDigits:0});
  const referenceMoney=new Intl.NumberFormat('vi-VN',{maximumFractionDigits:0});
  const signedMoney=new Intl.NumberFormat('vi-VN',{maximumFractionDigits:0,signDisplay:'exceptZero'});
  const coefficientFormat=new Intl.NumberFormat('vi-VN',{minimumFractionDigits:4,maximumFractionDigits:6});
  const actualFormat=new Intl.NumberFormat('vi-VN',{minimumFractionDigits:6,maximumFractionDigits:6,signDisplay:'exceptZero'});
  const coefficientPercent=new Intl.NumberFormat('vi-VN',{minimumFractionDigits:2,maximumFractionDigits:4,signDisplay:'exceptZero'});
  const usd=new Intl.NumberFormat('en-US',{minimumFractionDigits:3,maximumFractionDigits:3});
  const signedUsd=new Intl.NumberFormat('en-US',{minimumFractionDigits:3,maximumFractionDigits:3,signDisplay:'exceptZero'});
  const signedPercent=new Intl.NumberFormat('en-US',{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:'exceptZero'});
  const sessionValue=(node,value,format,suffix='')=>{
    const valid=value!==null&&value!==undefined&&Number.isFinite(Number(value));
    node.textContent=valid?format.format(Number(value))+suffix:'—';
    node.classList.toggle('is-positive',valid&&Number(value)>0);
    node.classList.toggle('is-negative',valid&&Number(value)<0);
  };
  const clock=value=>value?new Date(value).toLocaleTimeString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
  const stamp=value=>value?clock(value)+' '+new Date(value).toLocaleDateString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',day:'2-digit',month:'2-digit'}):'—';
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches,frames=new WeakMap();
  let board=null,loading=false,chartActive=false,lastChecked=0,chartLoaded=false,receivedAt=performance.now();
  const coefficientInput=$('reference-coefficient'),autoInput=$('reference-auto');
  const validCoefficient=value=>/^-?(?:\d+(?:\.\d{0,6})?|\.\d{1,6})$/.test(String(value))&&Number(value)>=-1&&Number(value)<=1;
  let coefficient='0.02',automatic=true,parameterVersion=0,renderedVersion=-1,inputError='',applyTimer;
  coefficientInput.value=coefficient;autoInput.checked=true;coefficientInput.readOnly=true;

  const price=(node,value,format)=>{
    if(value===null||value===undefined||!Number.isFinite(Number(value))){cancelAnimationFrame(frames.get(node));node.textContent='—';delete node.dataset.value;node.classList.remove('motion-rise','motion-fall');return;}
    value=Number(value);const previous=node.dataset.value===undefined?null:Number(node.dataset.value);
    if(previous===value)return;
    cancelAnimationFrame(frames.get(node));node.dataset.value=String(value);node.title=format.format(value);
    node.classList.remove('motion-rise','motion-fall');
    if(previous!==null&&value!==previous){void node.offsetWidth;node.classList.add(value>previous?'motion-rise':'motion-fall');}
    if(reduced||previous===null){node.textContent=format.format(value);return;}
    const start=performance.now();
    const step=now=>{const p=Math.min(1,(now-start)/280);node.textContent=format.format(previous+(value-previous)*(1-Math.pow(1-p,3)));if(p<1)frames.set(node,requestAnimationFrame(step));};
    frames.set(node,requestAnimationFrame(step));
  };
  const hourLabel=value=>value?new Date(value).toLocaleTimeString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',hour:'2-digit',minute:'2-digit'}):'—';
  const renderHourly=()=>{
    const state=board.hourly||{},fix=state.latest,prior=state.previous,row=$('reference-hourly');
    const target=fix?.slot_at||(state.status==='waiting'?state.slot_at:state.next_slot_at);
    const at=$('reference-hourly-at');at.textContent=hourLabel(target);
    if(target)at.dateTime=target;else at.removeAttribute('datetime');
    at.title=target?new Date(target).toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh'}):'Chờ mốc giờ đầu tiên';
    row.classList.toggle('is-waiting',!fix);row.classList.toggle('is-delayed',!!fix&&state.status==='missing');
    row.querySelectorAll('.reference-hourly-usd,.reference-hourly-vnd,.reference-hourly-swap').forEach(node=>node.hidden=!fix);
    $('reference-hourly-wait').hidden=!!fix;
    $('reference-hourly-wait').textContent=state.status==='waiting'?'Đang chờ giá':'Chờ mốc giờ';
    if(!fix){row.title='Ghi tick OANDA hợp lệ đầu tiên trong phút đầu mỗi giờ; không điền giá cho các mốc đã qua.';return;}
    const domestic=fix.price_kind==='domestic';
    const unit=$('reference-hourly-unit');unit.textContent=domestic?'đ/L':'thuần';
    unit.title=domestic?'Giá trong nước · đ/lượng · đã cộng hệ số tại mốc chốt':'Giá TG quy đổi · đ/lượng · mốc cũ chưa lưu hệ số';
    row.classList.toggle('is-unadjusted',!domestic);
    const was=row.dataset.slot;row.dataset.slot=fix.slot_at;
    price($('reference-hourly-usd'),fix.usd,usd);price($('reference-hourly-vnd'),fix.vnd_display,money);
    [['usd','usd',signedUsd],['vnd','vnd_luong',signedMoney]].forEach(([id,key,format])=>{
      const delta=state.deltas?.[key],direction=delta?.direction;
      const node=$('reference-hourly-'+id),arrow=$('reference-hourly-'+id+'-direction');
      node.classList.toggle('is-up',direction==='up');node.classList.toggle('is-down',direction==='down');
      arrow.textContent=direction==='up'?'↑':direction==='down'?'↓':direction==='flat'?'→':'';
      arrow.className=direction?'is-'+direction:'';
      node.title=(id==='usd'?usd.format(Number(fix.usd))+' USD/oz':money.format(Number(fix.vnd_display))+' đ/lượng')+
        (delta&&prior?' · '+format.format(Number(delta.value))+(id==='usd'?' USD':' đ')+' so với '+stamp(prior.slot_at):' · Chưa có phiên trước cùng cách tính');
    });
    row.title='CHỐT '+stamp(fix.slot_at)+' · Nhận Ask '+stamp(fix.quote_at)+' · Lưu '+stamp(fix.recorded_at)+
      ' · USD bán Eximbank '+money.format(Number(fix.fx))+
      (domestic?' · Giá trong nước: quy đổi × (1 + hₜ) · chp '+fix.chp+' · hₜ '+fix.coefficient+' tại lúc chốt':
        ' · Mốc cũ: giá quy đổi thuần, chưa lưu chp/hₜ tại lúc chốt; không dùng hệ số hiện tại tính ngược')+
      (state.status==='missing'?' · Chưa ghi được mốc '+hourLabel(state.slot_at):'');
    if(was&&was!==fix.slot_at){row.classList.remove('hourly-updated');void row.offsetWidth;row.classList.add('hourly-updated');}
  };
  const rowBodies=[$('reference-rows')];
  rowBodies.forEach(body=>{
    body.replaceChildren();
    ['9999','999'].forEach(code=>{
      const tr=document.createElement('tr');tr.dataset.motionGold=code;
      const name=document.createElement('th');name.scope='row';name.textContent='Vàng '+code;
      const small=document.createElement('small');small.textContent=code==='9999'?'99,99%':'99,9%';name.append(small);tr.append(name);
      ['buy','sell'].forEach(field=>{const td=document.createElement('td');td.className='right num reference-value motion-value motion-value--'+field;td.dataset.motionField=field;td.textContent='—';tr.append(td);});body.append(tr);
    });
  });
  const status=()=>{
    if(!board)return true;
    const q=board.quote||{},serverNow=board.checked_at?new Date(board.checked_at).getTime():Date.now();
    const age=q.published_at?Math.max(0,Math.floor((serverNow-new Date(q.published_at).getTime()+performance.now()-receivedAt)/1000)):null;
    const chartAge=q.chart_at?Math.max(0,Math.floor((serverNow-new Date(q.chart_at).getTime()+performance.now()-receivedAt)/1000)):age;
    const stale=!!(board.stale||q.market_closed||age===null||age>30||chartAge>30);
    const reconnect=!!(board.client_reconnecting||!q.ok||board.degraded);
    const fxMissing=!board.fx?.rate||board.fx?.stale;
    const pending=renderedVersion!==parameterVersion;
    const waitingTick=age!==null&&age>=3&&!stale&&!reconnect;
    const label=q.market_closed?'ĐÓNG PHIÊN':pending?'ĐANG ÁP DỤNG':age===null?(board.client_reconnecting?'ĐANG NỐI LẠI':'ĐANG KẾT NỐI'):fxMissing?'CHỜ TỶ GIÁ':stale?'GIÁ CŨ · '+age+'s':reconnect?'ĐANG NỐI LẠI':waitingTick?'CHỜ TICK · '+age+'s':'● LIVE';
    $('reference-state').textContent=label;$('motion-state').textContent=label;
    $('reference-state').classList.toggle('is-warning',stale||reconnect);
    $('motion-state').classList.toggle('is-warning',stale||reconnect);
    document.querySelector('.price-reference').classList.toggle('is-stale',stale);
    $('market-panel-motion').classList.toggle('is-stale',stale);
    const note=board.client_reconnecting?'Không đọc được dữ liệu từ máy chủ · đang tự kết nối lại.':q.market_closed?'OANDA đã đóng phiên · giữ giá phiên gần nhất.':fxMissing?'Đang chờ tỷ giá bán Eximbank hợp lệ.':stale?'Giữ giá gần nhất · '+(age===null?'chờ nguồn':age+' giây trước')+' · đang tự kết nối lại.':
      reconnect?'Đang nối lại · giá nguồn '+age+' giây trước.':board.fx?.carry_forward?'Eximbank: phiên '+stamp(board.fx.published_at)+' · chưa có phiên mới.':'OANDA:XAUUSD';
    $('motion-note').textContent=note;$('reference-note').textContent=note;
    $('reference-note').hidden=!(stale||reconnect||board.fx?.carry_forward);
    $('reference-note').classList.toggle('is-warning',stale||reconnect||!!board.fx?.carry_forward);
    if(pending){
      rowBodies.forEach(body=>body.querySelectorAll('td').forEach(n=>price(n,null,money)));
      ['reference-delta-world','reference-delta-local'].forEach(id=>price($(id),null,money));
    }
    return stale;
  };
  // A transient network failure retains the last displayed number with explicit age/status.
  const displayPrice=(node,value,format,unavailable)=>{
    if(unavailable&&(value===null||value===undefined)&&node.dataset.value!==undefined)return;
    price(node,value,format);
  };
  const render=()=>{
    if(!board)return;const q=board.quote||{},fx=board.fx||{},stale=status();
    price($('motion-usd-bid'),q.bid,usd);price($('motion-usd-ask'),q.ask,usd);
    $('motion-usd-spread').textContent='USD CL: '+(q.spread?usd.format(Number(q.spread)):'—');
    $('motion-fx').textContent='1 USD = '+(fx.rate?money.format(Number(fx.rate)):'—')+' VNĐ · Eximbank – Bán CK';
    $('motion-fx').title=fx.branch?fx.branch+' · bảng '+fx.quote_number:'';
    $('motion-fx-time').textContent='Eximbank '+stamp(fx.published_at);
    $('motion-quote-time').textContent='XAU '+stamp(q.published_at);
    price($('reference-fx'),fx.rate,money);
    $('reference-fx').title=(fx.branch||'Eximbank')+' · bảng '+(fx.quote_number||'—');
    price($('reference-usd-bid'),q.bid,usd);price($('reference-usd-ask'),q.ask,usd);
    sessionValue($('reference-ch'),q.ch,signedUsd);
    sessionValue($('reference-chp'),q.chp,signedPercent,'%');
    price($('reference-previous-close'),q.previous_close,usd);
    $('reference-previous-close').title='OANDA · Previous close · USD/oz · đối chiếu bằng giá chart − ch';
    const close=Number(q.previous_close),rate=Number(fx.rate);
    const closeVnd=Number.isFinite(close)&&close>0&&Number.isFinite(rate)&&rate>0&&!fx.stale
      ?Math.round(close*rate*37.5/31.1034768/1000)*1000:null;
    price($('reference-close-vnd'),closeVnd,money);
    $('reference-close-vnd').title=closeVnd===null?'Chờ giá đóng cửa TG và tỷ giá Eximbank hợp lệ':'Quy đổi thuần: TG × Eximbank Bán CK × 37,5 ÷ 31,1034768; làm tròn 1.000đ/lượng, không cộng hệ số';
    renderHourly();
    ['open','high','low'].forEach(key=>price($('reference-'+key),q[key],usd));
    $('reference-session-label').title='Giá chart OANDA: '+(q.last?usd.format(Number(q.last)):'—')+' USD/oz · ch = giá chart − đóng cửa phiên trước';
    $('reference-fx-time').textContent='Eximbank '+stamp(fx.published_at);
    $('reference-quote-time').textContent=clock(q.published_at);
    $('reference-quote-time').title='Nhận Bid/Ask '+stamp(q.published_at)+' · chart nguồn '+stamp(q.chart_at);
    $('reference-fx').title+=' · phiên '+stamp(fx.published_at)+' · '+(fx.basis||'Bán CK')+' · kiểm tra nguồn '+stamp(fx.fetched_at)+(fx.carry_forward?' · phiên gần nhất, ngân hàng chưa công bố phiên mới':'');
    const referenceStale=stale||renderedVersion!==parameterVersion;
    const shown=stale&&automatic&&board.last_good?board.last_good:board;
    $('reference-formula').title=board.formula||'';
    if(automatic&&renderedVersion===parameterVersion&&shown.coefficient!==undefined)coefficientInput.value=String(shown.coefficient);
    $('reference-trend-rate').textContent=shown.coefficient!==undefined?coefficientPercent.format(Number(shown.coefficient)*100)+'%':'—';
    const autoNotes={ready:'hₜ = 0,02 × (1 − chp), dùng trực tiếp trị số nguồn (0,32% → 0,32) · OANDA chp '+signedPercent.format(Number(q.chp))+'%.',missing_chp:'Chưa có chp hợp lệ · tạm dùng hệ số gốc 0,02.',paused:'Chờ nguồn hợp lệ · hệ số gốc 0,02.'};
    const coefficientNote=$('reference-coefficient-note');
    coefficientNote.textContent=inputError||(referenceStale&&!stale?'Đang áp dụng hệ số mới…':automatic?autoNotes[board.auto_status]||'Đang kiểm tra XAU.':'Thủ công · áp dụng '+coefficientFormat.format(Number(board.coefficient))+'.');
    const missingChp=automatic&&board.auto_status==='missing_chp';
    coefficientNote.classList.toggle('is-warning',!!inputError||missingChp);
    coefficientNote.hidden=!inputError&&!missingChp;
    coefficientInput.title=coefficientNote.textContent;
    const actual=board.actual_coefficient||{};
    const actualReady=!stale&&actual.status==='ready'&&actual.value!==null&&actual.value!==undefined;
    price($('reference-actual-coefficient'),actualReady?actual.value:null,actualFormat);
    price($('reference-actual-rate'),actualReady?actual.percent:null,{format:value=>coefficientPercent.format(value)+'%'});
    price($('reference-actual-local'),actual.local_sell_display,money);
    price($('reference-actual-world'),actualReady?actual.world_sell_display:null,money);
    $('reference-actual-local').title=actual.local_sell?money.format(Number(actual.local_sell))+' đ/lượng · 9999':'Chưa có giá bán 9999 Kim Hạnh 2';
    $('reference-actual-world').title=actualReady?money.format(Number(actual.world_sell))+' đ/lượng · Ask × Eximbank Bán CK ÷ 31,1034768 × 37,5':'Chờ giá TG và tỷ giá hợp lệ';
    $('reference-actual-at').textContent=actual.local_at?'KH2 niêm yết '+new Date(actual.local_at).toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh',hour:'2-digit',minute:'2-digit',day:'2-digit',month:'2-digit',year:'numeric'}):'KH2 chưa có thời điểm niêm yết';
    const actualNote=$('reference-actual-note');
    actualNote.textContent=stale?'Giá TG/tỷ giá chưa hợp lệ · chờ cập nhật.':actualReady?'Đối chiếu KH2 với TG · độc lập hệ số xu hướng.':actual.status==='invalid_local'?'Giá bán 9999 KH2 không hợp lệ.':actual.status==='stale_world'?'Chờ giá TG và tỷ giá Eximbank hợp lệ.':'Chưa có giá bán 9999 hiện hành của KH2.';
    actualNote.classList.toggle('is-warning',!actualReady);
    actualNote.hidden=actualReady;
    $('reference-actual-local').title+=' · '+$('reference-actual-at').textContent;
    document.querySelector('.reference-actual').classList.toggle('is-negative',actualReady&&Number(actual.value)<0);

    const day=board.intraday||{},minimum=day.minimum,maximum=day.maximum;
    price($('reference-day-min'),minimum?.thousand,referenceMoney);
    price($('reference-day-max'),maximum?.thousand,referenceMoney);
    price($('reference-day-average'),day.average?.thousand,referenceMoney);
    $('reference-day-min-at').textContent=clock(minimum?.at);$('reference-day-max-at').textContent=clock(maximum?.at);
    $('reference-day-count').textContent=money.format(day.count||0)+' mẫu';
    $('reference-day-count').title=Object.entries(day.source_counts||{}).map(([name,count])=>name+': '+money.format(count)+' mẫu').join(' · ');
    $('reference-day-coverage').textContent=day.first_at?'Ghi từ '+clock(day.first_at)+' · '+day.day+' · x1.000đ/Lượng':'Đang ghi nhận dữ liệu trong ngày · x1.000đ/Lượng';
    ['world','local'].forEach(kind=>{
      const delta=board.differences?.[kind==='world'?'reference_world':'local_reference'];
      const node=$('reference-delta-'+kind);
      displayPrice(node,referenceStale?null:delta?.thousand,signedMoney,referenceStale);
      if(!referenceStale&&delta){
        $('reference-delta-'+kind+'-rate').textContent=(Number(delta.percent)>=0?'+':'')+new Intl.NumberFormat('vi-VN',{maximumFractionDigits:2}).format(Number(delta.percent))+'%';
        node.classList.toggle('is-negative',Number(delta.thousand)<0);
      }else if(!referenceStale){$('reference-delta-'+kind+'-rate').textContent='—';node.classList.remove('is-negative');}
      const description=kind==='world'?'Tham khảo − Giá TG':'Kim Hạnh 2 − Tham khảo';
      node.parentElement.title=description+' · '+(referenceStale?'Dữ liệu gần nhất':delta?signedMoney.format(Number(delta.thousand))+' ×1.000đ/Lượng · '+$('reference-delta-'+kind+'-rate').textContent:'Chưa có giá đối chiếu');
    });
    ['9999','999'].forEach(code=>{
      const pure=(board.pure_rows||[]).find(row=>row.code===code);
      ['buy','sell'].forEach(side=>{
        const node=$('motion-gold-'+code+'-'+side);
        displayPrice(node,stale?null:pure?.[side+'_display'],money,stale);
        if(pure?.[side]!==null&&pure?.[side]!==undefined)node.title=money.format(Number(pure[side]))+' đ/lượng · quy đổi thuần '+code;
      });
    });
    (shown.rows||[]).forEach(row=>{
      rowBodies.forEach(body=>{
        const tr=body.querySelector('[data-motion-gold="'+row.code+'"]');if(!tr)return;
        ['buy','sell'].forEach(field=>{
          const node=tr.querySelector('[data-motion-field="'+field+'"]');
          const historical=stale&&automatic&&board.last_good&&renderedVersion===parameterVersion;
          displayPrice(node,referenceStale&&!historical?null:row[field+'_display'],referenceMoney,referenceStale);
          node.title=referenceStale?'Giá gần nhất · xem tuổi dữ liệu':money.format(Number(row[field]))+' đ/lượng';
        });
      });
    });
  };
  // Widget chính thức chỉ hiển thị dữ liệu TradingView; quy đổi và biến động phiên cùng OANDA:XAUUSD qua bộ thu nền.
  const mountChart=(host,full=false)=>{
    const script=document.createElement('script');script.type='text/javascript';script.async=true;
    script.src=full?'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js':'https://s3.tradingview.com/external-embedding/embed-widget-mini-symbol-overview.js';
    script.textContent=JSON.stringify(full?{autosize:true,symbol:'OANDA:XAUUSD',interval:'1',
      timezone:'Asia/Ho_Chi_Minh',theme:'light',style:'2',locale:'vi_VN',
      allow_symbol_change:false,hide_top_toolbar:!full,hide_side_toolbar:!full,
      hide_legend:!full,hide_volume:true,save_image:false,calendar:false,
      backgroundColor:'#fffdf7',gridColor:'rgba(190,174,139,0.12)',
      support_host:'https://www.tradingview.com'}:{symbol:'OANDA:XAUUSD',width:'100%',height:'100%',locale:'vi_VN',
      dateRange:'1D',colorTheme:'light',isTransparent:false,autosize:true,chartOnly:false,noTimeScale:false,
      largeChartUrl:'https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD'});
    let timeout;
    const failure=()=>{
      if(!full){chartLoaded=false;$('motion-chart-status').textContent='Chưa tải được chart · bấm ↻ thử lại hoặc mở TradingView ↗';}
    };
    script.onerror=failure;
    const observer=new MutationObserver(()=>{
      const frame=host.querySelector('iframe');if(!frame)return;
      frame.title='TradingView · OANDA XAU/USD · biểu đồ tương tác';
      frame.addEventListener('load',()=>{
        if(!full)$('motion-chart-status').textContent='TradingView · OANDA XAU/USD · 1 ngày';
      },{once:true});
      observer.disconnect();clearTimeout(timeout);
    });
    observer.observe(host,{childList:true,subtree:true});
    timeout=setTimeout(()=>{observer.disconnect();if(!host.querySelector('iframe'))failure();},15000);
    host.append(script);
    return ()=>{observer.disconnect();clearTimeout(timeout);};
  };
  let cleanCompact=null,cleanLarge=null;
  const loadChart=()=>{
    if(chartLoaded)return;chartLoaded=true;
    if(cleanCompact)cleanCompact();
    const host=$('motion-tradingview');
    host.querySelectorAll('iframe,script').forEach(node=>node.remove());
    $('motion-chart-status').textContent='Đang kết nối TradingView…';
    cleanCompact=mountChart(host);
  };
  const sticker=document.querySelector('.price-reference--sticker'),workspace=document.querySelector('.price-workspace');
  const placeSticker=()=>{
    if(!matchMedia('(min-width:1100px)').matches){workspace.style.minHeight='';sticker.classList.remove('is-outside-workspace');return;}
    const form=document.getElementById('gia-form'),natural=sticker.scrollHeight+2;
    const budget=Math.min(natural,Math.max(160,innerHeight-168));
    const minimum=Math.ceil(Math.max(form.offsetHeight,budget))+'px';
    if(workspace.style.minHeight!==minimum)workspace.style.minHeight=minimum;
    const region=workspace.getBoundingClientRect(),anchor=Math.max(108,form.getBoundingClientRect().top);
    sticker.style.setProperty('--reference-top',Math.min(anchor,region.bottom-budget)+'px');
    sticker.classList.toggle('is-outside-workspace',region.bottom<=108);
  };
  const stickerObserver=new ResizeObserver(placeSticker);
  stickerObserver.observe(document.getElementById('gia-form'));stickerObserver.observe(sticker);
  let stickerFrame;
  document.addEventListener('scroll',()=>{if(stickerFrame)return;stickerFrame=requestAnimationFrame(()=>{stickerFrame=null;placeSticker();});},{passive:true,capture:true});
  window.addEventListener('resize',placeSticker);document.fonts.ready.then(placeSticker);placeSticker();
  const dialog=$('motion-chart-dialog');
  $('motion-chart-expand').addEventListener('click',()=>{
    dialog.showModal();
    const host=document.createElement('div');host.className='motion-tv tradingview-widget-container';
    const widget=document.createElement('div');widget.className='tradingview-widget-container__widget';
    host.append(widget);$('motion-chart-large').replaceChildren(host);
    requestAnimationFrame(()=>{if(dialog.open)cleanLarge=mountChart(host,true);});
  });
  $('motion-chart-close').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',()=>{
    if(cleanLarge)cleanLarge();cleanLarge=null;$('motion-chart-large').replaceChildren();
  });
  dialog.addEventListener('click',event=>{
    if(event.target!==dialog)return;
    const rect=dialog.getBoundingClientRect();
    if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dialog.close();
  });
  const refresh=async()=>{
    if(loading)return;loading=true;$('motion-refresh').disabled=true;$('reference-refresh').disabled=true;
    const version=parameterVersion,url=new URL(desk.dataset.worldUrl,location.href);
    url.searchParams.set('coefficient',coefficient);url.searchParams.set('mode',automatic?'auto':'manual');
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),4000);
    try{
      const response=await fetch(url,{headers:{Accept:'application/json'},signal:controller.signal});
      if(!response.ok)throw new Error();const data=await response.json();if(!Array.isArray(data.rows))throw new Error();
      if(version!==parameterVersion)return;
      board=data;receivedAt=performance.now();renderedVersion=version;lastChecked=Date.now();render();
    }catch(_){if(version!==parameterVersion)return;renderedVersion=version;board={...(board||{rows:[],points:[],coefficient,quote:{}}),client_reconnecting:true};render();}
    finally{clearTimeout(timeout);loading=false;$('motion-refresh').disabled=false;$('reference-refresh').disabled=false;if(version!==parameterVersion)refresh();}
  };
  const applyParameters=()=>{
    clearTimeout(applyTimer);
    const value=autoInput.checked?'0.02':coefficientInput.value;
    inputError=validCoefficient(value)?'':'Hệ số phải từ -1 đến 1, tối đa 6 số lẻ; đang giữ hệ số trước.';
    coefficientInput.setAttribute('aria-invalid',String(!!inputError));
    if(inputError){if(board)render();else $('reference-coefficient-note').textContent=inputError;return;}
    if(coefficient===value&&automatic===autoInput.checked){if(board)render();return;}
    coefficient=value;automatic=autoInput.checked;parameterVersion++;
    if(board)render();refresh();
  };
  coefficientInput.addEventListener('input',()=>{clearTimeout(applyTimer);applyTimer=setTimeout(applyParameters,300);});
  coefficientInput.addEventListener('change',applyParameters);
  coefficientInput.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();applyParameters();}});
  autoInput.addEventListener('change',()=>{coefficientInput.value='0.02';coefficientInput.readOnly=autoInput.checked;applyParameters();});
  window.addEventListener('price:market-tab',event=>{chartActive=event.detail.tab==='motion';if(chartActive){loadChart();if(!board||Date.now()-lastChecked>=1000)refresh();else render();}});
  $('motion-refresh').addEventListener('click',()=>{loadChart();refresh();});
  $('reference-refresh').addEventListener('click',refresh);
  setInterval(()=>{if(!document.hidden)refresh();},1000);
  setInterval(()=>{if(!document.hidden&&board)status();},1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  refresh();
})();
