(() => {
  const $ = id => document.getElementById('reference-day-history-' + id);
  const dialog = $('dialog');
  if (!dialog) return;
  const form = $('filter'), body = $('rows'), status = $('status'), results = $('results');
  const money = new Intl.NumberFormat('vi-VN');
  const coefficient = new Intl.NumberFormat('vi-VN', {minimumFractionDigits: 6, maximumFractionDigits: 6, signDisplay: 'exceptZero'});
  const percent = new Intl.NumberFormat('vi-VN', {minimumFractionDigits: 2, maximumFractionDigits: 4, signDisplay: 'exceptZero'});
  const usd = new Intl.NumberFormat('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 6});
  const tabs = [...dialog.querySelectorAll('[data-intraday-metric]')];
  let metric = 'reference';
  const clock = new Intl.DateTimeFormat('vi-VN', {timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'});
  let page = 1, pages = 1, more = false, loading = false, loaded = false;
  let activeRange = null, controller = null, serial = 0;
  const dayLabel = value => value ? value.split('-').reverse().join('/') : '—';
  const timeLabel = value => value ? clock.format(new Date(value)) : '—';
  const buttons = () => {
    $('prev').disabled = loading || !loaded || page <= 1;
    $('next').disabled = loading || !loaded || !more;
    results.setAttribute('aria-busy', String(loading));
  };
  const messageRow = text => {
    body.replaceChildren();
    const tr = document.createElement('tr'), td = document.createElement('td');
    td.colSpan = 6; td.className = 'intraday-history-empty'; td.textContent = text;
    tr.append(td); body.append(tr);
  };
  const render = (rows, selected) => {
    body.replaceChildren();
    rows.forEach(row => {
      const tr = document.createElement('tr');
      const cell = (text, className = '') => {
        const td = document.createElement('td'); td.textContent = text; td.className = className; tr.append(td); return td;
      };
      const dateCell = cell(dayLabel(row.day), 'num intraday-history-date');
      const sources = Object.entries(row.source_counts || {});
      if (sources.length) {
        const label = document.createElement('small'); label.textContent = sources.map(([name]) => name).join(' + ');
        label.title = sources.map(([name, count]) => name + ': ' + money.format(count) + ' mẫu').join(' · ');
        dateCell.append(label);
      }
      ['minimum', 'maximum', 'average'].forEach(key => {
        const value = row[key], td = cell('', 'right num intraday-history-' + key);
        const strong = document.createElement('b');
        strong.textContent = value ? selected === 'actual' ? coefficient.format(Number(value.value)) : money.format(value.thousand) : '—'; td.append(strong);
        if (selected === 'actual' && value) {
          const rate = document.createElement('small'); rate.className = 'intraday-history-percent';
          rate.textContent = percent.format(Number(value.percent)) + '%'; td.append(rate);
        }
        if (key !== 'average') {
          const time = document.createElement('time'); time.textContent = timeLabel(value?.at);
          if (value?.at) time.dateTime = value.at;
          time.setAttribute('aria-label', 'Thời điểm đạt ' + (key === 'minimum' ? 'MIN' : 'MAX') + ': ' + time.textContent);
          td.append(time);
          const source = document.createElement('small'); source.className = 'intraday-history-usd';
          source.textContent = value?.usd !== null && value?.usd !== undefined ? 'XAU: ' + usd.format(Number(value.usd)) + ' USD/oz' : 'Chưa lưu USD/oz';
          source.title = value?.source || '';
          if (value?.basis) {
            const basis = value.basis;
            source.title = (value.source || '') + ' · XAU nguồn: ' + timeLabel(basis.quote_at) + ' · KH2: ' + money.format(Number(basis.local_sell_luong)) + ' đ/lượng · Eximbank: ' + money.format(Number(basis.fx)) + ' VNĐ/USD';
          }
          td.append(source);
        }
      });
      cell(money.format(row.count), 'right num');
      const coverage = cell(timeLabel(row.first_at) + ' → ' + timeLabel(row.last_at), 'num intraday-history-coverage');
      coverage.title = 'Mẫu đầu → mẫu cuối; có thể có gián đoạn ở giữa.';
      body.append(tr);
    });
    if (!rows.length) messageRow('Chưa có dữ liệu được ghi nhận trong khoảng ngày này.');
  };
  const load = async (target, range) => {
    controller?.abort();
    const requestId = ++serial;
    const selected = metric;
    controller = new AbortController();
    const request = controller, timeout = setTimeout(() => request.abort(), 12000);
    loading = true; buttons(); status.classList.remove('is-warning');
    status.textContent = 'Đang đọc lịch sử biến động…';
    try {
      const url = new URL(dialog.dataset.url, location.href);
      url.searchParams.set('page', target);
      url.searchParams.set('metric', selected);
      url.searchParams.set('d1', range.start); url.searchParams.set('d2', range.end);
      const response = await fetch(url, {headers: {Accept: 'application/json'}, signal: request.signal});
      if (response.status === 403) throw new Error('Tài khoản chưa được cấp quyền xem bảng giá.');
      if (response.redirected) throw new Error('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.');
      if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error('Chưa tải được lịch sử. Bấm Lọc để thử lại.');
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Chưa tải được lịch sử. Bấm Lọc để thử lại.');
      if (!Array.isArray(data.rows) || data.metric !== selected) throw new Error('Dữ liệu lịch sử không hợp lệ.');
      if (requestId !== serial || !dialog.open) return;
      page = data.page; pages = data.pages; more = data.has_more; loaded = true;
      activeRange = {start: data.start, end: data.end}; render(data.rows, selected);
      $('page').textContent = 'Trang ' + page + '/' + pages;
      status.textContent = dayLabel(data.start) + ' – ' + dayLabel(data.end) + ' · ' + money.format(data.total_days) + ' ngày có dữ liệu · ' + (selected === 'actual' ? 'Hệ số · % · XAU USD/oz' : '1.000đ/lượng · XAU USD/oz') + ' · Giờ Việt Nam';
    } catch (error) {
      if (requestId !== serial || !dialog.open) return;
      loaded = false; status.classList.add('is-warning');
      status.textContent = error.name === 'AbortError' ? 'Tải lịch sử quá lâu. Bấm Lọc để thử lại.' : error.message;
      messageRow('Không tải được dữ liệu. Vui lòng thử lại.');
    } finally {
      clearTimeout(timeout);
      if (requestId === serial) {loading = false; buttons();}
    }
  };
  const rangeFromForm = () => ({start: $('start').value, end: $('end').value});
  const today = () => {
    const parts = new Intl.DateTimeFormat('en', {timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(new Date());
    const part = type => parts.find(p => p.type === type).value;
    return part('year') + '-' + part('month') + '-' + part('day');
  };
  $('end').value = today();
  const start = new Date($('end').value + 'T12:00:00Z'); start.setUTCDate(start.getUTCDate() - 29);
  $('start').value = start.toISOString().slice(0, 10);
  const setMetric = next => {
    metric = next; loaded = false;
    tabs.forEach(tab => {const chosen = tab.dataset.intradayMetric === next; tab.setAttribute('aria-selected', String(chosen)); tab.tabIndex = chosen ? 0 : -1;});
    results.setAttribute('aria-labelledby', 'reference-day-history-tab-' + next);
    $('caption').textContent = next === 'actual' ? 'MIN, MAX, trung bình hệ số chênh lệch thực tế KH2/TG theo ngày; giờ đạt và Ask USD/oz tại MIN/MAX.' : 'MIN, MAX, trung bình giá bán tham khảo 9999, đơn vị 1.000đ/lượng; giờ đạt và Ask USD/oz tại MIN/MAX.';
    messageRow('Đang đọc lịch sử…');
  };
  const open = selected => {setMetric(selected); dialog.showModal(); load(1, rangeFromForm());};
  $('open').addEventListener('click', () => open('reference'));
  document.getElementById('reference-actual-history-open')?.addEventListener('click', () => open('actual'));
  tabs.forEach((tab, index) => {
    const select = () => {setMetric(tab.dataset.intradayMetric); load(1, rangeFromForm());};
    tab.addEventListener('click', select);
    tab.addEventListener('keydown', event => {
      const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : undefined;
      if (next === undefined) return;
      event.preventDefault(); tabs[next].focus(); tabs[next].click();
    });
  });
  $('close').addEventListener('click', () => dialog.close());
  form.addEventListener('submit', event => {event.preventDefault(); if (form.reportValidity()) load(1, rangeFromForm());});
  $('today').addEventListener('click', () => {$('start').value = $('end').value = today(); load(1, rangeFromForm());});
  $('prev').addEventListener('click', () => load(page - 1, activeRange));
  $('next').addEventListener('click', () => load(page + 1, activeRange));
  dialog.addEventListener('close', () => {++serial; controller?.abort(); loading = false; buttons();});
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
})();
