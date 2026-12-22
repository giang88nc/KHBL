(() => {
  let measure = 'tien';
  let staffSort = 'revenue';
  function sortStaff() {
    const section = document.querySelector('#bc-nv');
    if (!section) return;
    const tbody = section.querySelector('tbody');
    const rows = [...tbody.querySelectorAll('tr[data-revenue]')];
    const secondary = staffSort === 'revenue' ? 'support' : 'revenue';
    rows.sort((a, b) => Number(b.dataset[staffSort]) - Number(a.dataset[staffSort])
      || Number(b.dataset[secondary]) - Number(a.dataset[secondary])
      || a.querySelector('th').textContent.localeCompare(b.querySelector('th').textContent, 'vi'));
    rows.forEach((row, i) => {
      row.querySelector('.bc-rank').textContent = i + 1;
      tbody.appendChild(row);
    });
    section.querySelectorAll('[data-staff-sort]').forEach(button => {
      const active = button.dataset.staffSort === staffSort;
      button.classList.toggle('on', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }
  function sync() {
    sortStaff();
    const result = document.querySelector('.bc-result');
    const form = document.querySelector('#bc-loc');
    if (!result || !form) return;
    for (const name of ['d1', 'd2']) form.elements[name].value = result.dataset[name];
    form.querySelectorAll('[name="ky"]').forEach(button => {
      const active = button.value === result.dataset.ky;
      button.classList.toggle('on', active);
      button.setAttribute('aria-pressed', String(active));
    });
    const check = document.querySelector('#bc-check-bill');
    if (check) { const url = new URL(check.href); url.searchParams.set('d', result.dataset.d2); check.href = url; }
    const matrices = result.querySelector('.bc-matrices');
    if (matrices) matrices.dataset.measure = measure;
    result.querySelectorAll('[data-measure]').forEach(button => {
      if (button.tagName !== 'BUTTON') return;
      const active = button.dataset.measure === measure;
      button.classList.toggle('on', active);
      button.setAttribute('aria-pressed', String(active));
    });
    result.querySelectorAll('.bc-unit').forEach(unit => {
      unit.textContent = {tien: 'Đơn vị: đồng', chi: 'Đơn vị: chỉ', mon: 'Đơn vị: món / dòng / phiếu'}[measure];
    });
  }
  document.addEventListener('click', event => {
    const sortButton = event.target.closest('[data-staff-sort]');
    if (sortButton) { staffSort = sortButton.dataset.staffSort; sortStaff(); }
    const button = event.target.closest('.bc-measures button');
    if (button) { measure = button.dataset.measure; sync(); }
  });
  document.addEventListener('htmx:afterSwap', event => {
    if (event.detail.target.id === 'bc-so-lieu') sync();
  });
  document.addEventListener('htmx:historyRestore', sync);
  document.addEventListener('htmx:beforeRequest', event => {
    if (event.detail.elt.id === 'bc-loc') document.querySelector('#bc-so-lieu')?.setAttribute('aria-busy', 'true');
  });
  document.addEventListener('htmx:afterRequest', event => {
    if (event.detail.elt.id !== 'bc-loc') return;
    document.querySelector('#bc-so-lieu')?.setAttribute('aria-busy', 'false');
    if (event.detail.failed) {
      const status = document.querySelector('#bc-cho');
      if (status) { status.textContent = 'Không tải được báo cáo. Bấm Xem báo cáo để thử lại.'; status.style.display = 'inline'; }
    }
  });
  document.addEventListener('htmx:beforeRequest', event => {
    if (event.detail.elt.id !== 'bc-loc') return;
    const status = document.querySelector('#bc-cho');
    if (status) { status.textContent = 'Đang tổng hợp…'; status.style.removeProperty('display'); }
  });
  sync();
})();
