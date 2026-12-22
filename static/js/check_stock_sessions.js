/* Phạm vi, tiến độ và lịch sử phiên luôn lấy theo đích kho hiện tại. */
(() => {
  'use strict';
  window.stockSessions = function ({request,scanUrl,node,integer,labels,root,getState,poll}) {
    const $ = key => document.getElementById('stks-' + key);
    const put = (key, value) => { $(key).textContent = value; };
    const url = $('bar').dataset.url, browser = $('browser');
    const fields = ['gold','group','section'];
    const goldName = value => labels[value] || value;
    const scope = s => [s.gold && goldName(s.gold), s.group, s.section && 'Quầy ' + s.section].filter(Boolean).join(' · ') || 'Toàn kho';
    const dates = s => 'Tạo ' + s.created_at + ' · ' + s.created_by +
      (s.closed_at ? '  /  Chốt ' + s.closed_at + ' · ' + s.closed_by : '');
    let saving = false, closeVersion = '', shown, currentProducts;

    function badge(el, session) {
      const missing = session.total - session.done;
      el.textContent = !session.closed_at ? 'Chưa chốt' : missing ? 'Đã chốt · ' : 'Đã chốt · Đủ';
      if (session.closed_at && missing) {
        const link = node('a','stks-missing-link','Thiếu ' + integer(missing));
        link.href = scanUrl({session:session.id,state:'todo'});
        link.title = 'Xem mã sản phẩm thiếu trong phiên ' + session.name;
        if (el === $('status')) link.onclick = e => {
          if (e.ctrlKey || e.metaKey || e.shiftKey) return;
          e.preventDefault();
          root.querySelector('[data-scope="todo"]').click();
        };
        el.append(link);
      }
      el.className = 'stk-badge ' + (!session.closed_at ? 'stks-open' : missing ? '' : 'stk-ok');
    }
    function render() {
      const {session:s, selected, busy, online, version, products} = getState();
      if (s !== shown) {
        shown = s;
        $('leave').hidden = !selected;
        $('status').hidden = !s;
        if (s) {
          put('title', s.name);
          badge($('status'),s);
          put('meta', scope(s) + '  /  ' + dates(s));
        } else if (selected) {
          put('title','Phiên kiểm kê');
          put('meta','Đang tải phiên…');
        }
      }
      $('browse').disabled = busy || saving;
      if (busy || saving) $('leave').removeAttribute('href');
      else $('leave').href = scanUrl({});
      if (!$('new')) return;
      const locked = busy || saving || !online;
      $('new').hidden = Boolean(selected);
      $('new').disabled = locked;
      $('close').hidden = !s || Boolean(s.closed_at);
      $('close').disabled = locked || !version;
      if ($('create').open) {
        if (products !== currentProducts) fillOptions(chosenScope());
        preview();
      }
      if ($('confirm').open) {
        const stale = !s || s.closed_at || version !== closeVersion;
        $('finish').disabled = locked || stale;
        if (!saving && stale) showError($('confirm'), 'Kết quả vừa thay đổi. Hãy đóng hộp thoại và kiểm tra lại phiên.');
      }
    }

    // Giữ đúng phạm vi chọn khi mở từ một ô trong ma trận, kể cả ô trống.
    function chosenScope() {
      return Object.fromEntries(fields.map(k => [k, $(k).value]));
    }
    function fillOptions(filters) {
      currentProducts = getState().products;
      for (const field of fields) {
        const values = new Set(currentProducts.map(p => p[field]));
        if (filters[field]) values.add(filters[field]);
        const options = [...values].sort((a,b) => a.localeCompare(b,'vi'))
          .map(v => new Option(field === 'gold' ? goldName(v) : v,v));
        $(field).replaceChildren(new Option('Tất cả',''), ...options);
        $(field).value = filters[field] || '';
      }
    }
    function preview() {
      const {products,online,busy} = getState(), filters = chosenScope();
      const count = products.reduce((n,p) => n + Number(fields.every(k => !filters[k] || filters[k] === p[k])),0);
      put('count', count ? integer(count) + ' sản phẩm trong phạm vi' : 'Không có sản phẩm phù hợp. Hãy đổi phạm vi.');
      $('count').classList.toggle('warn', !count);
      $('start').disabled = !count || !online || busy || saving;
    }
    function showError(dialog, message) {
      const error = dialog.querySelector('[role=alert]');
      error.textContent = message;
      error.hidden = !message;
    }
    async function save(dialog, payload) {
      const {busy,online} = getState();
      if (busy || !online || saving) return;
      saving = true;
      const submit = payload.action === 'create' ? $('start') : $('finish');
      const label = submit.textContent;
      submit.textContent = 'Đang lưu…';
      showError(dialog,'');
      const controls = dialog.querySelectorAll('input,select,button');
      controls.forEach(el => el.disabled = true);
      render();
      try {
        const {session} = await request(url,payload,30000);
        dialog.close();
        if (payload.action === 'create') {
          location.assign(scanUrl({session:session.id}));
        } else {
          poll();
        }
      } catch (error) {
        showError(dialog,error.message);
        poll();
      } finally {
        saving = false;
        controls.forEach(el => el.disabled = false);
        submit.textContent = label;
        render();
      }
    }
    if ($('new')) {
      $('new').onclick = () => {
        showError($('create'),'');
        $('name').value = '';
        fillOptions(getState().filters);
        preview();
        $('create').showModal();
      };
      for (const key of fields) $(key).onchange = preview;
      $('create-form').onsubmit = e => {
        e.preventDefault();
        const name = $('name').value.trim();
        if (!name) {
          showError($('create'),'Vui lòng nhập tên phiên.');
          $('name').focus();
          return;
        }
        if (!$('start').disabled) save($('create'),{action:'create',name,...chosenScope()});
      };
      $('close').onclick = () => {
        const {session:s, version} = getState();
        closeVersion = version;
        showError($('confirm'),'');
        put('confirm-name',s.name);
        put('confirm-scope',scope(s) + '  /  ' + dates(s));
        put('total',integer(s.total));
        put('done',integer(s.done));
        put('missing',integer(s.total - s.done));
        $('confirm').showModal();
        render();
      };
      $('finish').onclick = () => {
        const {session,version} = getState();
        if (version !== closeVersion || !session || session.closed_at) return render();
        save($('confirm'),{action:'close',session:session.id,version:closeVersion});
      };
    }
    for (const dialog of root.querySelectorAll('.stks-dialog')) {
      dialog.querySelector('[data-dismiss]').onclick = () => dialog.close();
      dialog.oncancel = event => { if (saving) event.preventDefault(); };
    }

    // Một yêu cầu tra cứu cũ không được thay thế kết quả của tab vừa chọn.
    let sequence = 0, byCode = false, page = 1, query = {};
    function sessionRow(s) {
      const row = node('article','stks-row');
      const info = node('div','stks-info'), title = node('div','stks-title'), state = node('span');
      badge(state,s);
      title.append(node('strong','',s.name),state);
      info.append(title,node('div','',scope(s)),node('div','stks-meta',dates(s)));
      const progress = node('div','stks-progress',integer(s.done) + ' / ' + integer(s.total) + ' đã kiểm');
      const bar = node('progress');
      bar.setAttribute('aria-label','Tiến độ ' + s.name);
      bar.max = s.total || 1;
      bar.value = s.done;
      progress.append(bar);
      const label = s.closed_at ? 'Kết quả' : $('new') ? 'Kiểm tiếp' : 'Xem phiên';
      const link = node('a','stk-btn' + (s.closed_at ? '' : ' stk-primary'),label);
      link.href = scanUrl({session:s.id});
      link.setAttribute('aria-label',label + ' · ' + s.name);
      row.append(info,progress,link);
      return row;
    }
    function eventRow(event) {
      const row = node('article','stks-row stks-event');
      const info = node('div','stks-info'), s = event.session, title = node('div','stks-title');
      title.append(node('strong','',s ? s.name : 'Kiểm nhanh'));
      if (s) {
        const state = node('span');
        badge(state,s);
        title.append(state);
      }
      info.append(title,node('div','stks-meta',event.at + ' · ' + event.by));
      const scanned = event.action === 'scan';
      row.append(info,node('span',scanned ? 'stk-badge stk-ok' : 'stk-badge',scanned ? 'Đã kiểm' : 'Bỏ dấu kiểm'));
      if (s) {
        const link = node('a','stk-btn','Xem phiên');
        link.href = scanUrl({session:s.id});
        link.setAttribute('aria-label','Xem phiên ' + s.name);
        row.append(link);
      }
      return row;
    }
    async function load(nextPage = 1) {
      const turn = ++sequence;
      $('pager').hidden = true;
      $('results').replaceChildren();
      if (byCode && !query.code) {
        put('message','Nhập đầy đủ mã sản phẩm để xem các lần kiểm và bỏ dấu kiểm.');
        return;
      }
      put('message','Đang tải…');
      const u = new URL(url,location.href);
      u.search = new URLSearchParams({...query,page:nextPage,target:root.dataset.target});
      try {
        const {items,total,pages} = await request(u,null,12000);
        if (turn !== sequence || !browser.open) return;
        page = nextPage;
        const summary = integer(total) + (byCode ? ' lượt' : ' phiên');
        put('message',items.length ? (byCode ? 'Mã sản phẩm · ' + query.code : '') : byCode ? 'Chưa có lịch sử cho mã này.' : 'Không có phiên phù hợp.');
        $('results').replaceChildren(...items.map(byCode ? eventRow : sessionRow));
        $('results').scrollTop = 0;
        put('size',summary);
        put('page',integer(page) + ' / ' + integer(pages));
        $('pager').hidden = !total;
        $('prev').disabled = page <= 1;
        $('next').disabled = page >= pages;
      } catch (error) {
        if (turn === sequence) put('message',error.message);
      }
    }
    function find() {
      query = byCode ? {code:$('code').value.trim()} : {q:$('query').value.trim(),state:$('filter').value};
      load();
    }
    function showTab(history) {
      byCode = history;
      $('sessions').setAttribute('aria-pressed',String(!byCode));
      $('history').setAttribute('aria-pressed',String(byCode));
      $('query').hidden = $('filter').hidden = byCode;
      $('code').hidden = !byCode;
      if (!browser.open) browser.showModal();
      const input = $(byCode ? 'code' : 'query');
      input.focus();
      input.select();
      find();
    }
    $('browse').onclick = () => {
      $('find').reset();
      showTab(false);
    };
    $('sessions').onclick = () => showTab(false);
    $('history').onclick = () => showTab(true);
    $('filter').onchange = find;
    $('find').onsubmit = e => { e.preventDefault(); find(); };
    $('prev').onclick = () => load(page - 1);
    $('next').onclick = () => load(page + 1);
    browser.onclose = () => { sequence++; };
    render();
    return {render, history(code) {
      $('code').value = code;
      showTab(true);
    }};
  };
})();
