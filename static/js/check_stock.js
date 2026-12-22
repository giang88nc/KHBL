/* Kiểm kho. Mọi phép cộng cân nặng dùng số nguyên, tách chỉ và gram. */
(() => {
  'use strict';
  const integer = new Intl.NumberFormat('vi-VN').format;
  const decimal = new Intl.NumberFormat('vi-VN', {minimumFractionDigits: 3, maximumFractionDigits: 3});
  const rate = new Intl.NumberFormat('vi-VN', {style: 'percent', maximumFractionDigits: 1});
  const labels = {'610':'610 · 18K', '980':'980 · 24K', '9999':'9999', BK:'Bạch kim', VT:'Vàng trắng'};
  const order = ['610', '980', '9999', 'BK', 'VT'];
  const goldTitle = gold => ['610','980','9999'].includes(gold) ? 'Vàng ' + gold : gold;
  const measures = [
    {state:'', title:'Tồn kho', cls:'stk-strong', count:c => c.n},
    {state:'done', title:'Đã kiểm', cls:'stk-good', count:c => c.done},
    {state:'todo', title:'Chưa kiểm', cls:'stk-wait', count:c => c.n - c.done},
  ];
  const byName = {group:'Nhóm vàng', gold:'Loại vàng', section:'Quầy'};
  const weight = n => decimal.format(n / 1e10);
  const ratio = row => row.n ? row.done / row.n : 0;
  const fold = s => s.normalize('NFD').replace(/\p{M}/gu, '').replace(/[đĐ]/g, 'd').toLowerCase().trim();
  const groupKey = name => ({name, n:0, done:0, weights:{}});
  function prepare(p) {
    // Tên nhóm PMV có thể khác chữ hoa/thường giữa các quầy.
    const group = p.group.normalize('NFC').toLowerCase();
    p.group = group === 'sjc' ? 'SJC' : group[0].toUpperCase() + group.slice(1);
    p.section = p.section.normalize('NFC').toUpperCase();
    p.search = fold(p.code + ' ' + p.name);
    return p;
  }
  function reveal(products, revealed) {
    // Máy chủ trả mã được phép xem, kể cả các sản phẩm thiếu sau khi chốt.
    const changed = new Set();
    products.forEach((p,i) => {
      const code = revealed[i] || '';
      if (p.code === code) return;
      p.code = code;
      p.search = fold(code + ' ' + p.name);
      changed.add(p);
    });
    return changed;
  }
  function stats(products, checked, field) {
    const groups = new Map(), total = groupKey('Tổng cộng');
    for (const p of products) {
      const key = p[field];
      if (!groups.has(key)) groups.set(key, groupKey(key));
      for (const row of [groups.get(key), total]) {
        row.n++;
        if (checked.has(p.code)) row.done++;
        const w = row.weights[p.unit] ||= {gross:0, net:0};
        w.gross += p.gross;
        w.net += p.gross - p.stone;
      }
    }
    const rows = Array.from(groups.values()).sort((a,b) => b.n-a.n || a.name.localeCompare(b.name, 'vi'));
    return {rows, total};
  }
  function matrix(products, checked) {
    // Giữ đủ năm cột cả khi trống. Mã mới từ PMV được tách riêng để tổng luôn khớp.
    const columns = [...new Set([...order, ...products.map(p => p.gold)])];
    const newRow = name => ({
      name, n:0, done:0, cells:new Map(columns.map(gold => [gold, {n:0, done:0}])),
    });
    const groups = new Map(), total = newRow('Tổng cộng');
    for (const p of products) {
      if (!groups.has(p.group)) groups.set(p.group, newRow(p.group));
      const done = Number(checked.has(p.code));
      for (const row of [groups.get(p.group), total]) {
        const cell = row.cells.get(p.gold);
        cell.n++;
        cell.done += done;
        row.n++;
        row.done += done;
      }
    }
    const rows = [...groups.values()].sort((a,b) => b.n-a.n || a.name.localeCompare(b.name,'vi'));
    return {columns,rows,total};
  }
  function filter(products, checked, f) {
    const q = fold(f.q || '');
    return products.filter(p =>
      (!f.state || (f.state === 'done') === checked.has(p.code)) &&
      (!f.gold || p.gold === f.gold) && (!f.group || p.group === f.group) &&
      (!f.section || p.section === f.section) &&
      (!q || p.search.includes(q))
    );
  }
  if (typeof module === 'object' && module.exports) {
    module.exports = {stats, matrix, filter, prepare, reveal, weight};
    return;
  }

  const $ = key => document.getElementById('stk-' + key);
  const root = document.getElementById('stock');
  if (!root) return;
  const {mode, target, scan, status} = root.dataset;
  const scanning = mode === 'scan';
  const form = $('form'), input = $('code'), reset = $('reset'), dialog = $('dialog');
  const params = new URLSearchParams(location.search);
  const selected = scanning ? params.get('session') || '' : '';
  const sessionFields = selected ? {session:selected} : {};
  let session = null;
  const f = {state:['done','todo'].includes(params.get('state')) ? params.get('state') : '', q:''};
  for (const field of Object.keys(byName)) f[field] = params.get(field) || '';
  let by = f.gold ? 'group' : 'matrix', page = 1, products = [], checked = new Set(), filtered = [], version = '', epoch = '', catalog = '';
  let timer, reading = false, failures = 0, online = false, writing = false, resetting = false;
  let pendingReset, revision = 0, lastCode = '', updated = new Set(), ownReset = false;
  const queue = [], pageSize = 40;
  const node = (name, cls, value) => {
    const el = document.createElement(name);
    if (cls) el.className = cls;
    if (value !== undefined) el.textContent = value;
    return el;
  };
  const put = (id, value) => { $(id).textContent = value; };
  function icon(key) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    const use = document.createElementNS(svg.namespaceURI, 'use');
    use.setAttribute('href', '#stk-' + key);
    svg.setAttribute('aria-hidden', 'true');
    svg.append(use);
    return svg;
  }
  function scanUrl(filters) {
    const u = new URL(scan, location.href);
    for (const [k,v] of Object.entries(filters)) if (v) u.searchParams.set(k, v);
    return u.href;
  }
  const sessions = document.getElementById('stks-bar') && window.stockSessions({
    request,scanUrl,node,integer,labels,root,poll,
    getState: () => ({session,selected,products,filters:f,busy:writing || resetting,online,version}),
  });
  function totals(el, row, type) {
    el.replaceChildren();
    for (const unit of ['chỉ', 'g']) {
      const w = row.weights[unit];
      if (w) el.append(node('span', '', weight(w[type]) + ' ' + unit));
    }
    if (!el.childElementCount) el.textContent = '—';
    return el;
  }
  function drawSummary() {
    if (selected) {
      put('total-label','Trong phiên');
      const label = session?.closed_at ? 'Thiếu' : 'Chưa kiểm';
      put('todo-label',label);
      put('todo-tab',label);
      if (session?.closed_at) $('search').placeholder = 'Tìm tên hoặc mã sản phẩm';
      $('scanner').hidden = Boolean(session?.closed_at);
      if (reset) reset.hidden = $('reset-head').hidden = Boolean(session?.closed_at);
    }
    put('total', integer(products.length));
    put('done', integer(checked.size));
    put('todo', integer(products.length - checked.size));
    const progress = products.length ? checked.size / products.length : 0;
    put('percent', rate.format(progress));
    $('progress').value = progress * 100;
  }
  function drawLegend() {
    const {rows, total} = stats(products, checked, 'gold');
    const legend = $('legend'), segments = [];
    legend.replaceChildren();
    put('ring-count', integer(total.n));
    let sum = 0;
    for (const row of rows) {
      const color = 'var(--seg-' + (order.indexOf(row.name) + 1) + ')';
      const btn = node('button', 'stk-type');
      const dot = node('i');
      dot.style.background = color;
      btn.append(dot, node('span', '', labels[row.name] || row.name), node('b', '', integer(row.n)),
        node('small', '', rate.format(row.n / total.n)));
      btn.dataset.gold = row.name;
      btn.setAttribute('aria-pressed', String(f.gold === row.name));
      btn.title = 'Lọc bảng theo ' + (labels[row.name] || row.name);
      legend.append(btn);
      const start = sum;
      sum += row.n;
      segments.push(color + ' ' + (100 * start / total.n) + '% ' + (100 * sum / total.n) + '%');
    }
    $('ring').style.background = segments.length ? 'conic-gradient(' + segments.join(',') + ')' : '';
    totals($('net'), total, 'net');
  }
  function appendCounts(tr, counts, scope, name, extraClass='') {
    for (const {state,title,cls,count} of measures) {
      const n = count(counts);
      const td = node('td', cls + extraClass);
      const link = node('a', '', integer(n));
      link.href = scanUrl({...scope, state});
      link.title = name + ' · ' + title;
      if (!n) td.classList.add('stk-zero');
      td.append(link);
      tr.append(td);
    }
  }
  function drawMatrix(list) {
    const table = $('matrix');
    const {columns,rows,total} = matrix(list,checked);
    const top = node('tr'), sub = node('tr');
    const group = node('th','stk-row-name','Nhóm vàng');
    group.scope = 'col';
    group.rowSpan = 2;
    top.append(group);
    for (const gold of [...columns,null]) {
      const heading = node('th',gold ? 'stk-age' : 'stk-mx-total',gold ? goldTitle(gold) : 'TỔNG');
      heading.scope = 'colgroup';
      heading.colSpan = measures.length;
      if (gold) heading.style.setProperty('--tone','var(--seg-' + (order.indexOf(gold)+1) + ')');
      top.append(heading);
      for (const {title,cls} of measures) {
        const th = node('th',cls + (gold ? '' : ' stk-mx-total'),title);
        th.scope = 'col';
        sub.append(th);
      }
    }
    table.tHead.replaceChildren(top,sub);
    function renderRow(row) {
      const tr = node('tr'), scope = row === total ? {} : {group:row.name};
      const th = node('th','stk-row-name');
      th.scope = 'row';
      const link = node('a','',row.name);
      link.href = scanUrl(scope);
      th.append(link);
      tr.append(th);
      for (const [gold,cell] of row.cells) {
        appendCounts(tr,cell,{...scope,gold},row.name + ' · ' + goldTitle(gold));
      }
      appendCounts(tr,row,scope,row.name + ' · Tất cả loại vàng',' stk-mx-total');
      return tr;
    }
    table.tBodies[0].replaceChildren(...rows.map(renderRow));
    if (!rows.length) table.tBodies[0].append(empty(1 + sub.cells.length, 'Không có sản phẩm còn tồn.'));
    table.tFoot.replaceChildren(renderRow(total));
    put('detail',integer(rows.length) + ' nhóm vàng · ' + integer(list.length) + ' sản phẩm');
  }
  function summaryRow(row, footer=false) {
    const tr = node('tr');
    const scope = {gold:f.gold};
    if (!footer) scope[by] = row.name;
    const href = scanUrl(scope);
    const name = by === 'gold' ? labels[row.name] || row.name : row.name;
    const th = node('th');
    const link = node('a', '', name);
    link.href = href;
    th.scope = 'row';
    th.append(link);
    tr.append(th);
    appendCounts(tr,row,scope,name);
    tr.append(totals(node('td','stk-mass'),row,'gross'),totals(node('td','stk-mass'),row,'net'));
    const td = node('td');
    const bar = node('progress');
    bar.max = row.n || 1;
    bar.value = row.done;
    bar.setAttribute('aria-label', name);
    const flex = node('div', 'stk-ratio');
    flex.append(bar, node('span','',rate.format(ratio(row))));
    td.append(flex);
    const arrow = node('td','stk-arrow');
    arrow.append(icon('forward'));
    tr.append(td, arrow);
    tr.addEventListener('click', e => { if (!e.target.closest('a')) location.assign(href); });
    return tr;
  }
  function empty(count, text) {
    const tr = node('tr');
    const td = node('td', 'stk-empty', text);
    td.colSpan = count;
    tr.append(td);
    return tr;
  }
  function drawStats() {
    drawLegend();
    $('matrix').hidden = by !== 'matrix';
    $('stats').hidden = by === 'matrix';
    $('chip').hidden = !f.gold;
    put('chip', (labels[f.gold] || f.gold) + ' ×');
    $('start').href = scanUrl({gold:f.gold});
    root.querySelectorAll('[data-by]').forEach(b => b.setAttribute('aria-pressed',String(by === b.dataset.by)));
    if (by === 'matrix') return drawMatrix(products);
    const list = f.gold ? products.filter(p => p.gold === f.gold) : products;
    const {rows, total} = stats(list, checked, by);
    put('column', byName[by]);
    put('detail', integer(rows.length) + ' ' + byName[by].toLowerCase() + ' · ' + integer(list.length) + ' sản phẩm');
    $('rows').replaceChildren(...rows.map(r => summaryRow(r)));
    if (!rows.length) $('rows').append(empty(8, 'Không có sản phẩm còn tồn.'));
    $('sum').replaceChildren(summaryRow(total,true));
  }
  function fillFilters() {
    for (const field of Object.keys(byName)) {
      const el = $(field);
      const values = [...new Set(products.map(p => p[field]))].sort((a,b) => a.localeCompare(b,'vi'));
      // Giữ nguyên phạm vi khi món cuối cùng vừa rời kho.
      if (f[field] && !values.includes(f[field])) values.push(f[field]);
      el.replaceChildren(el.options[0], ...values.map(v => new Option(field === 'gold' ? labels[v] || v : v, v)));
      el.value = f[field];
    }
  }
  function productRow(p) {
    const done = checked.has(p.code);
    const visible = p.code && (done || session?.closed_at);
    const tr = node('tr', updated.has(p) ? 'stk-flash' : '');
    if (done && p.code === lastCode) tr.classList.add('stk-last');
    const code = node('th', visible ? 'stk-id' : 'stk-id stk-masked');
    if (visible && sessions) {
      const btn = node('button','stk-history-code',p.code);
      btn.title = 'Xem lịch sử kiểm kê của ' + p.code;
      btn.setAttribute('aria-haspopup','dialog');
      btn.onclick = () => sessions.history(p.code);
      code.append(btn);
    } else code.textContent = visible ? p.code : '********';
    code.scope = 'row';
    tr.append(code,node('td','stk-name',p.name || '—'),node('td','',labels[p.gold] || p.gold),
      node('td','',p.group),node('td','',p.section));
    for (const n of [p.gross, p.stone, p.gross-p.stone]) tr.append(node('td','stk-num',weight(n) + ' ' + p.unit));
    const cell = node('td');
    const marker = node('span',done ? 'stk-badge stk-ok' : 'stk-badge',
      done ? 'Đã kiểm' : session?.closed_at ? 'Thiếu' : 'Chưa kiểm');
    marker.prepend(icon(done ? 'check' : 'time'));
    cell.append(marker);
    tr.append(cell);
    if (reset && !session?.closed_at) {
      const td = node('td','stk-undo');
      if (done) {
        const btn = node('button');
        btn.dataset.undo = p.code;
        btn.title = 'Kiểm lại ' + p.code;
        btn.setAttribute('aria-label', btn.title);
        btn.append(icon('rotate'));
        td.append(btn);
      }
      tr.append(td);
    }
    return tr;
  }
  function drawList() {
    filtered = filter(products, checked, f);
    const pages = Math.max(1,Math.ceil(filtered.length / pageSize));
    page = Math.min(pages,Math.max(1,page));
    const start = (page - 1) * pageSize;
    const items = filtered.slice(start,start + pageSize);
    put('count',integer(filtered.length));
    root.querySelectorAll('[data-state]').forEach(b => b.setAttribute('aria-pressed',String(f.state === b.dataset.state)));
    $('rows').replaceChildren(...items.map(productRow));
    if (!items.length) $('rows').append(empty(reset && !session?.closed_at ? 10 : 9,'Không có sản phẩm phù hợp với bộ lọc.'));
    put('range',items.length ? integer(start+1) + ' – ' + integer(start+items.length) + ' / ' + integer(filtered.length) : '0 sản phẩm');
    put('page',integer(page) + ' / ' + integer(pages));
    $('prev').disabled = page <= 1;
    $('next').disabled = page >= pages;
    controls();
  }
  function controls() {
    const locked = !online || resetting || Boolean(selected && (!session || session.closed_at));
    sessions?.render();
    if (form) {
      input.disabled = $('submit').disabled = locked;
      put('pending', queue.length ? 'Đang xử lý ' + queue.length + ' mã' : '');
    }
    if (reset) {
      const busy = locked || writing;
      reset.disabled = busy || !version || !filtered.some(p => checked.has(p.code));
      root.querySelectorAll('[data-undo]').forEach(btn => btn.disabled = busy || !version);
    }
  }
  function draw() {
    drawSummary();
    if (scanning) drawList();
    else drawStats();
    updated.clear();
  }
  function setFilters(changes) {
    Object.assign(f,changes);
    page = 1;
    if (scanning) {
      for (const key of Object.keys(byName)) $(key).value = f[key];
      const {q, ...fields} = f;
      history.replaceState(null,'',scanUrl({...sessionFields,...fields}));
      drawList();
    } else drawStats();
  }
  if (scanning) {
    for (const key of Object.keys(byName)) $(key).addEventListener('change', e => setFilters({[key]:e.target.value}));
    $('search').addEventListener('input', e => setFilters({q:e.target.value}));
    $('clear').onclick = () => {
      $('search').value = '';
      setFilters({q:'',state:'',gold:'',group:'',section:''});
    };
    root.querySelectorAll('[data-scope]').forEach(a => {
      a.href = scanUrl({...sessionFields,state:a.dataset.scope});
      a.onclick = e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey) return;
        e.preventDefault();
        $('clear').click();
        setFilters({state:a.dataset.scope});
      };
    });
    root.querySelectorAll('[data-state]').forEach(b => b.onclick = () => setFilters({state:b.dataset.state}));
    function step(delta) {
      page += delta;
      drawList();
      root.querySelector('.stk-list').scrollIntoView({block:'start'});
    }
    $('prev').onclick = () => step(-1);
    $('next').onclick = () => step(1);
  } else {
    $('legend').onclick = e => {
      const b = e.target.closest('[data-gold]');
      if (!b) return;
      if (by === 'gold' || by === 'matrix') by = 'group';
      setFilters({gold: f.gold === b.dataset.gold ? '' : b.dataset.gold});
    };
    $('chip').onclick = () => setFilters({gold:''});
    root.querySelectorAll('[data-by]').forEach(b => b.onclick = () => {
      by = b.dataset.by;
      setFilters(by === 'gold' || by === 'matrix' ? {gold:''} : {});
    });
  }

  async function request(url, fields, timeout) {
    const abort = new AbortController();
    const alarm = setTimeout(() => abort.abort(),timeout);
    try {
      const opts = {cache:'no-store',credentials:'same-origin',signal:abort.signal};
      if (fields) {
        opts.method = 'POST';
        opts.body = new URLSearchParams({...fields,target,csrfmiddlewaretoken:root.querySelector('[name=csrfmiddlewaretoken]').value});
      }
      const r = await fetch(url,opts);
      if (r.redirected || r.status === 403) throw new Error('Phiên hoặc quyền truy cập đã thay đổi. Tải lại trang.');
      if (r.status === 204) return null;
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || 'Không thể đồng bộ kho.');
      return data;
    } catch (e) {
      if (e.name === 'AbortError' || e instanceof TypeError || e instanceof SyntaxError)
        throw new Error(fields ? 'Chưa xác nhận được kết quả. Kiểm tra lại dấu sau khi đồng bộ.' : 'Mất kết nối kho. Đang thử lại…');
      throw e;
    } finally { clearTimeout(alarm); }
  }
  function schedule(ms) {
    clearTimeout(timer);
    if (!document.hidden && !session?.closed_at) timer = setTimeout(() => poll(),ms);
  }
  async function poll(fresh=false) {
    clearTimeout(timer);
    if (reading || document.hidden || resetting) return;
    reading = true;
    $('refresh').disabled = true;
    const turn = revision;
    try {
      const url = new URL(status,location.href);
      url.search = new URLSearchParams({...sessionFields,target,catalog,version,fresh:fresh ? '1' : '0'});
      const data = await request(url,null,11000);
      if (turn !== revision || resetting) return;
      const initial = !epoch, reconnected = !online;
      online = true;
      failures = 0;
      $('alert').hidden = true;
      $('sync').className = 'stk-sync is-live';
      put('sync','Trực tuyến');
      $('sync').title = 'Đồng bộ lúc ' + new Date().toLocaleTimeString('vi-VN');
      if (data) {
        if (selected && String(data.session?.id) !== selected) throw new Error('Vui lòng chọn lại phiên kiểm kê.');
        session = data.session || null;
        if (data.products) {
          products = data.products.map(prepare);
          if (scanning) fillFilters();
        }
        if (data.revealed) updated = reveal(products,data.revealed);
        const next = new Set(data.checked);
        if (!initial && epoch !== data.epoch) {
          lastCode = '';
          if (form) {
            $('log').replaceChildren();
            $('log').hidden = $('log-btn').hidden = true;
          }
          if (dialog?.open) dialog.close();
          if (form && !ownReset) result('warn','Lượt kiểm đã thay đổi. Đã đồng bộ lại kho.');
        }
        if (session?.closed_at && dialog?.open) dialog.close();
        ownReset = false;
        checked = next;
        ({version,catalog,epoch} = data);
        draw();
      }
      controls();
      if (form && !input.disabled && reconnected && !writing && !root.querySelector('dialog[open]')) {
        if (initial) result('', 'Sẵn sàng quét mã · Nhấn Enter khi nhập tay.');
        if (document.activeElement === document.body || initial) input.focus({preventScroll:true});
      }
    } catch (e) {
      if (turn !== revision) return;
      online = false;
      failures++;
      $('sync').className = 'stk-sync is-off';
      put('sync','Mất kết nối');
      put('alert',e.message + (epoch ? ' Số liệu hiển thị là lần đồng bộ gần nhất.' : ''));
      $('alert').hidden = false;
      controls();
    } finally {
      reading = false;
      $('refresh').disabled = false;
      schedule(turn !== revision ? 100 : failures ? Math.min(30000,2000 * 2**failures) : 2000);
    }
  }
  $('refresh').onclick = () => poll(true);
  document.addEventListener('visibilitychange', () => document.hidden ? clearTimeout(timer) : poll());
  window.addEventListener('online', () => poll());

  function result(kind, message) {
    put('result',message);
    $('result').className = kind;
    if (!form || !kind) return;
    const line = node('li', kind, message);
    line.prepend(node('time','',new Date().toLocaleTimeString('vi-VN')));
    $('log').prepend(line);
    if ($('log').childElementCount > 100) $('log').lastElementChild.remove();
    $('log-btn').hidden = false;
    $('log-btn').textContent = 'Lịch sử quét (' + $('log').childElementCount + ')';
    if (kind === 'error') $('log').hidden = false;
  }
  async function drain() {
    if (writing) return;
    writing = true;
    while (queue.length) {
      const {code, round} = queue[0];
      controls();
      try {
        if (round !== epoch) throw new Error('Lượt kiểm đã đổi. Quét lại mã này.');
        const sentCatalog = catalog;
        const data = await request(form.action,{...sessionFields,code,epoch:round,catalog:sentCatalog},16000);
        revision++;
        lastCode = data.code;
        const p = sentCatalog === catalog ? products[data.position] : null;
        version = '';
        if (p) {
          p.code = data.code;
          p.search = fold(data.code + ' ' + p.name);
          checked.add(p.code);
          updated.add(p);
          draw();
        }
        const detail = p ? [p.name, p.section, weight(p.gross) + ' ' + p.unit].filter(Boolean).join(' · ') : '';
        result(data.duplicate ? 'warn' : 'success',
          [data.duplicate ? 'Đã kiểm trước đó' : 'Đã kiểm', data.code, detail].filter(Boolean).join(' · '));
      } catch (e) {
        result('error',e.message);
      }
      queue.shift();
    }
    writing = false;
    controls();
    schedule(0);
  }
  if (form) {
    let auto, last = 0, fast = 0;
    // Máy không phát Enter gửi sau một chuỗi phím nhanh. Chỉ máy chủ biết mã chưa kiểm.
    input.addEventListener('input', e => {
      clearTimeout(auto);
      const value = input.value;
      fast = !e.isComposing && e.inputType === 'insertText' && input.selectionStart === value.length &&
        (value.length === 1 || (fast && value.length === fast+1 && e.timeStamp-last < 50)) ? value.length : 0;
      last = e.timeStamp;
      if (fast >= 6) auto = setTimeout(() => {
        if (input.value === value && document.activeElement === input && !input.disabled) form.requestSubmit();
      },150);
    });
    form.onsubmit = e => {
      e.preventDefault();
      clearTimeout(auto);
      const code = input.value.trim();
      if (!code || !epoch || input.disabled || root.querySelector('dialog[open]')) return;
      input.value = '';
      fast = 0;
      input.focus({preventScroll:true});
      queue.push({code,round:epoch});
      drain();
    };
    document.addEventListener('keydown', e => {
      if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || root.querySelector('dialog[open]') || input.disabled ||
          e.target.matches('input,select,textarea,[contenteditable]') || document.querySelector('#modal-root > *')) return;
      if (/^[a-z0-9]$/i.test(e.key)) input.focus({preventScroll:true});
    });
    $('log-btn').onclick = () => { $('log').hidden = !$('log').hidden; };
    window.addEventListener('beforeunload', e => {
      if (writing || resetting) { e.preventDefault(); e.returnValue = ''; }
    });
  }
  if (reset) {
    function confirmReset(codes) {
      if (!codes.length || writing || resetting || !online || !version) return;
      pendingReset = {...sessionFields,codes:JSON.stringify(codes),version};
      const scope = [f.group, labels[f.gold] || f.gold, f.section, f.q.trim()].filter(Boolean).join(' · ');
      const text = codes.length === 1 ? 'Xóa dấu kiểm của ' + codes[0] + '?' :
        'Xóa dấu kiểm của ' + integer(codes.length) + ' sản phẩm ' + (scope ? 'khớp bộ lọc “' + scope + '” trên tất cả các trang?' : selected ? 'trong phiên này?' : 'trong toàn kho?');
      put('confirm-text',text);
      dialog.showModal();
    }
    reset.onclick = () => confirmReset(filtered.filter(p => checked.has(p.code)).map(p => p.code));
    $('rows').onclick = e => {
      const btn = e.target.closest('[data-undo]');
      if (btn) confirmReset([btn.dataset.undo]);
    };
    $('cancel').onclick = () => dialog.close();
    $('confirm').onclick = async () => {
      if (resetting || !pendingReset) return;
      resetting = true;
      revision++;
      dialog.close();
      controls();
      result('','Đang bỏ dấu kiểm…');
      try {
        const data = await request(reset.dataset.url,pendingReset,30000);
        result(data.warning ? 'warn' : 'success',data.warning || 'Đã bỏ dấu kiểm của ' + integer(data.cleared) + ' sản phẩm.');
        ownReset = true;
        version = lastCode = '';
        if (form) $('log').hidden = true;
      } catch (e) { result('error',e.message); }
      finally {
        pendingReset = null;
        resetting = false;
        online = false;
        controls();
        poll();
      }
    };
  }
  poll();
})();
