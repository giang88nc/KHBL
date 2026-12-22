/* Local, explainable candidate ranking. Finding a candidate never confirms it. */
(() => {
  'use strict';
  function minutes(value) {
    const match = /^(\d{2}):(\d{2})$/.exec(value || '');
    return match && +match[1] < 24 && +match[2] < 60 ? +match[1] * 60 + +match[2] : null;
  }
  function rankCandidates(records, amount, bankTime) {
    amount = Number(amount);
    if (!Number.isFinite(amount) || amount <= 0) return [];
    const bankMinute = minutes(bankTime);
    return records.flatMap((record, index) => {
      const field = ['card', 'pay', 'cash'].find(name => Number(record[name]) === amount);
      if (!field) return [];
      const labels = {card: 'Trùng CardPay', pay: 'Trùng tổng tiền', cash: 'Trùng CashPay · kiểm tra phương thức'};
      const minute = minutes(record.time);
      const delta = bankMinute === null || minute === null ? null : bankMinute - minute;
      let reason = labels[field];
      if (delta !== null) reason += delta < 0 ? ` · HĐ sau CK ${-delta} phút` : ` · HĐ trước CK ${delta} phút`;
      if (String(record.checked) === '1') reason += ' · đã kiểm phiếu';
      const settled = Number(record.card) > 0 && Number(record.received) >= Number(record.card);
      if (settled) reason += ' · CK đã khớp';
      return [{index, field, reason, quality: {card: 3, pay: 2, cash: 1}[field],
        settled: Number(settled),
        future: delta === null ? 1 : Number(delta < 0), distance: delta === null ? Infinity : Math.abs(delta),
        checked: Number(String(record.checked) === '1')}];
    }).sort((a, b) => a.settled - b.settled || b.quality - a.quality || a.future - b.future || a.distance - b.distance
      || a.checked - b.checked || a.index - b.index);
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {rankCandidates};
  if (typeof document === 'undefined') return;

  let candidates = [], current = 0, source = null, searching = false, originalRows = [];
  const find = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  function clear(returnToSource = false) {
    originalRows.forEach(row => { if (row.isConnected) row.parentNode.appendChild(row); });
    originalRows = [];
    all('[data-cb-ds] tbody tr').forEach(row => {
      row.classList.remove('cb-candidate', 'cb-candidate--active');
      row.removeAttribute('aria-current');
      if (row.dataset.cbSearchFocus) { row.removeAttribute('tabindex'); delete row.dataset.cbSearchFocus; }
      row.querySelector('[data-cb-candidate-label]')?.remove();
    });
    const summary = find('[data-cb-search-summary]');
    if (summary) summary.hidden = true;
    candidates = []; searching = false;
    document.dispatchEvent(new CustomEvent('cb:search-clear'));
    if (returnToSource && source?.isConnected) {
      source.focus({preventScroll: true});
      source.scrollIntoView({block: 'center', inline: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth'});
    }
    source = null;
  }
  function move(index) {
    current = Math.max(0, Math.min(index, candidates.length - 1));
    candidates.forEach((candidate, i) => {
      candidate.row.classList.toggle('cb-candidate--active', i === current);
      if (i === current) candidate.row.setAttribute('aria-current', 'true');
      else candidate.row.removeAttribute('aria-current');
    });
    find('[data-cb-search-position]').textContent = candidates.length ? `${current + 1} / ${candidates.length}` : '0';
    find('[data-cb-search-prev]').disabled = current <= 0;
    find('[data-cb-search-next]').disabled = current >= candidates.length - 1;
    const target = candidates[current]?.row || find('[data-cb-search-summary]');
    target.focus({preventScroll: true});
    target.scrollIntoView({block: 'center', inline: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth'});
  }
  function search(button) {
    clear(); source = button; searching = true;
    const rows = all('[data-cb-ds] tbody tr');
    originalRows = rows;
    const records = rows.map(row => ({card: row.dataset.cbCard, pay: row.dataset.cbPay,
      cash: row.dataset.cbCash, received: row.dataset.cbBankReceived, time: row.dataset.cbTime, checked: row.dataset.cbDa}));
    const ranked = rankCandidates(records, button.dataset.cbSearchAmount, button.dataset.cbSearchTime);
    candidates = ranked.map(candidate => ({...candidate, row: rows[candidate.index]}));
    const selectedRows = new Set(candidates.map(candidate => candidate.row));
    rows.forEach(row => { row.hidden = !selectedRows.has(row); });
    candidates.forEach((candidate, i) => {
      const row = candidate.row;
      row.parentNode.appendChild(row);
      row.classList.add('cb-candidate');
      if (!row.hasAttribute('tabindex')) { row.tabIndex = -1; row.dataset.cbSearchFocus = '1'; }
      const label = document.createElement('small');
      label.dataset.cbCandidateLabel = '';
      label.className = 'cb-candidate-label';
      label.textContent = `${i + 1}. ${candidate.reason}`;
      row.cells[0].appendChild(label);
    });
    all('[data-cb-phieu]').forEach(button => {
      button.classList.remove('is-on'); button.setAttribute('aria-pressed', 'false');
    });
    const amount = new Intl.NumberFormat('vi-VN').format(Number(button.dataset.cbSearchAmount));
    const summary = find('[data-cb-search-summary]');
    summary.hidden = false;
    find('[data-cb-search-message]').textContent = candidates.length
      ? `Gợi ý ${candidates.length} HĐ trùng ${amount} ₫ · ưu tiên chưa khớp CK, CardPay và giờ CK ${button.dataset.cbSearchTime || '—'}. Đối chiếu trước khi gán mã.`
      : `Không có HĐ trùng ${amount} ₫ ở CardPay, tổng tiền hoặc CashPay trong ngày (đã tìm cả phiếu đã kiểm).`;
    const count = find('[data-cb-ds-count]'); if (count) count.textContent = candidates.length;
    const empty = find('[data-cb-ds-empty]'); if (empty) empty.hidden = true;
    move(0);
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.hasAttribute('data-cb-search-amount')) search(button);
    else if (button.hasAttribute('data-cb-search-clear')) clear(true);
    else if (button.hasAttribute('data-cb-search-prev')) move(current - 1);
    else if (button.hasAttribute('data-cb-search-next')) move(current + 1);
    else if (button.hasAttribute('data-cb-phieu') && searching) clear();
  });
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && searching) clear(true); });
  document.body.addEventListener('htmx:afterSwap', event => {
    if (event.detail.target?.id === 'cb-so-lieu' && searching) clear();
  });
  // 22/12/2026: quét chỉ thay vài dòng (OOB) — đóng tìm TRƯỚC khi thay để các dòng về đúng thứ tự cũ
  document.addEventListener('cb:truoc-cap-nhat', () => { if (searching) clear(); });
})();
