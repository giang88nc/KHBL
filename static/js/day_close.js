(() => {
  let opener;
  function raw(input) {
    return Number(input.dataset.dcPlaces) === 0 ? input.closest('[data-dc-row]').querySelector('[data-dc-raw]').value : input.value;
  }
  function money(input, typing = false) {
    if (Number(input.dataset.dcPlaces) !== 0) return;
    const hidden = input.closest('[data-dc-row]').querySelector('[data-dc-raw]');
    if (!hidden) return;
    input.setCustomValidity('');
    if (typing) {
      const value = input.value;
      if (!(input.dataset.dcSigned ? /^-?[0-9.\s]*$/ : /^[0-9.\s]*$/).test(value)) { hidden.value = ''; input.setCustomValidity('Chỉ nhập tiền bằng số không âm.'); return; }
      const digits = value.replace(/\D/g, '');
      const before = value.slice(0, input.selectionStart ?? value.length).replace(/\D/g, '').length;
      const sign = input.dataset.dcSigned && value.startsWith('-') ? '-' : '';
      hidden.value = digits ? sign + digits : '';
      input.value = digits ? BigInt(sign + digits).toLocaleString('vi-VN') : sign;
      if (digits) {
        let pos = input.value.startsWith('-') ? 1 : 0, count = 0;
        while (pos < input.value.length && count < before) { if (/\d/.test(input.value[pos])) count++; pos++; }
        input.setSelectionRange(pos, pos);
      }
    } else if (hidden.value !== '') {
      const value = Number(hidden.value);
      if (Number.isFinite(value)) input.value = value.toLocaleString('vi-VN', {maximumFractionDigits:0});
    }
  }
  function difference(output, actual, book, places) {
    output.classList.remove('is-short', 'is-extra', 'is-match');
    if (actual === '' || book === '' || !Number.isFinite(Number(actual))) { output.textContent = '—'; return; }
    const scale = 10 ** places;
    const diff = (Math.round(Number(actual) * scale) - Math.round(Number(book) * scale)) / scale;
    output.textContent = (diff > 0 ? '+' : '') + diff.toLocaleString('vi-VN', {minimumFractionDigits:places,maximumFractionDigits:places});
    output.classList.add(diff < 0 ? 'is-short' : diff > 0 ? 'is-extra' : 'is-match');
  }
  function refresh() {
    const dialog = document.querySelector('.dc-dialog');
    if (!dialog) return;
    let bankOpening = 0, bankClosing = 0, bankComplete = dialog.querySelector('[data-dc-accounts-ready]')?.dataset.dcAccountsReady !== 'false';
    dialog.querySelectorAll('[data-dc-transfer]').forEach(row => {
      const input = row.querySelector('[data-dc-key]'), value = raw(input);
      const valid = value !== '' && input.validity.valid && Number.isFinite(Number(value));
      const closing = valid ? Number(value) + Number(row.dataset.dcNet) : 0;
      row.querySelector('[data-dc-transfer-closing]').textContent = valid ? closing.toLocaleString('vi-VN') : '—';
      bankComplete = bankComplete && valid;
      if (valid) { bankOpening += Number(value); bankClosing += closing; }
    });
    const bankTotal = dialog.querySelector('[data-dc-transfer-opening-total]');
    if (bankTotal) {
      bankTotal.textContent = bankComplete ? bankOpening.toLocaleString('vi-VN') : '—';
      dialog.querySelector('[data-dc-transfer-closing-total]').textContent = bankComplete ? bankClosing.toLocaleString('vi-VN') : '—';
    }
    const cards = dialog.querySelector('[data-dc-actual-cards]');
    if (cards) {
      const inputs = [...cards.querySelectorAll('[data-dc-card-cash]')];
      const complete = inputs.length === 3 && inputs.every(input => raw(input) !== '' && input.validity.valid);
      const allBlank = inputs.every(input => raw(input) === '');
      const cash = complete ? inputs.reduce((sum, input) => sum + Number(raw(input)), 0) : allBlank && cards.dataset.dcCardLegacy !== '' ? Number(cards.dataset.dcCardLegacy) : null;
      const bank = bankComplete ? String(bankClosing) : '';
      cards.dataset.dcCardBank = bank;
      cards.querySelector('#dc-card-bank').value = bankComplete ? bankClosing.toLocaleString('vi-VN') : '';
      cards.querySelector('[data-dc-card-total]').value = cash !== null && bank !== '' ? (cash + Number(bank)).toLocaleString('vi-VN') : '';
    }
    dialog.querySelectorAll('[data-dc-book]').forEach(input => {
      const output = input.dataset.dcDiffTarget ? document.getElementById(input.dataset.dcDiffTarget) : input.closest('[data-dc-row]').querySelector('output');
      difference(output, input.validity.valid ? raw(input) : '', input.dataset.dcBook, Number(input.dataset.dcPlaces));
    });
    dialog.querySelectorAll('[data-dc-total]').forEach(row => {
      const values = row.dataset.dcTotal.split(' ').map(key => dialog.querySelector('[data-dc-key="' + key + '"]'));
      const complete = values.every(input => input && input.value !== '' && input.validity.valid);
      const total = complete ? values.reduce((sum, input) => sum + Math.round(Number(raw(input)) * 1000), 0) / 1000 : '';
      row.querySelector('.dc-total-actual').textContent = complete ? total.toLocaleString('vi-VN', {minimumFractionDigits:3,maximumFractionDigits:3}) + ' chỉ' : '—';
      difference(row.querySelector('.dc-diff'), total, row.dataset.dcTotalBook, 3);
    });
  }
  function close() { const root = document.querySelector('.dc-overlay'); if (root) { root.remove(); opener?.focus(); } }
  function select(button) {
    const dialog = button.closest('.dc-dialog');
    dialog.querySelectorAll('[data-dc-tab]').forEach(tab => {
      const active = tab === button;
      tab.setAttribute('aria-selected', String(active)); tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
    });
    const activeInput = dialog.querySelector('[data-dc-active-tab]');
    if (activeInput) activeInput.value = button.dataset.dcTab;
    button.focus();
  }
  document.addEventListener('click', event => {
    if (event.target.closest('[data-day-close-open]')) opener = event.target.closest('[data-day-close-open]');
    if (event.target.closest('[data-dc-close]') || event.target.matches('[data-day-close-backdrop]')) close();
    const tab = event.target.closest('[data-dc-tab]'); if (tab) select(tab);
  });
  document.addEventListener('input', event => { if (event.target.matches('[data-dc-key]')) { money(event.target, true); refresh(); } });
  document.addEventListener('htmx:afterSwap', event => {
    if (event.detail.target.id === 'cb-modal' && document.querySelector('.dc-dialog')) {
      document.querySelectorAll('.dc-dialog [data-dc-places="0"]').forEach(input => money(input));
      select(document.querySelector('.dc-dialog [aria-selected="true"]'));
      refresh(); document.querySelector('.dc-dialog [data-dc-close]').focus();
    }
  });
  document.addEventListener('invalid', event => {
    const panel = event.target.closest('[role=tabpanel]');
    if (panel?.hidden) { const tab = document.getElementById(panel.getAttribute('aria-labelledby')); if (tab) select(tab); }
  }, true);
  document.addEventListener('keydown', event => {
    const dialog = document.querySelector('.dc-dialog'); if (!dialog) return;
    if (event.key === 'Escape') { event.preventDefault(); close(); return; }
    if (event.target.matches('[data-dc-tab]') && ['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
      event.preventDefault(); const tabs = [...dialog.querySelectorAll('[data-dc-tab]')];
      select(tabs[event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (tabs.indexOf(event.target) + (event.key === 'ArrowLeft' ? tabs.length - 1 : 1)) % tabs.length]);
    }
    if (event.key === 'Tab') {
      const focusable = [...dialog.querySelectorAll('button:not([disabled]), input:not([type="hidden"]), [tabindex="0"]')].filter(el => el.getClientRects().length && el.tabIndex >= 0);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });
})();
