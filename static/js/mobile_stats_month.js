/* Month changes reload the report and its export link together. */
(function () {
  'use strict';
  document.querySelectorAll('[data-stats-month-form]:not([data-month-bound])').forEach(function (form) {
    form.dataset.monthBound = '1';
    var modal = form.closest('.khbl-modal');
    var month = form.elements.namedItem('month');
    var excel = modal.querySelector('[data-stats-excel]');
    var panel = modal.querySelector('[data-excel-actions]');
    var report = modal.querySelector('.mo-stat');
    var message = modal.querySelector('[data-month-error]');
    var controls = Array.from(form.querySelectorAll('button, input:not([type="hidden"])'));
    var defaults = controls.map(function (control) { return control.disabled; });
    function submit() {
      if (form.reportValidity()) form.requestSubmit();
    }
    month.addEventListener('change', submit);
    form.querySelectorAll('[data-stats-month-value]').forEach(function (button) {
      button.addEventListener('click', function () {
        if (!button.dataset.statsMonthValue) return;
        month.value = button.dataset.statsMonthValue;
        submit();
      });
    });
    form.addEventListener('htmx:beforeRequest', function () {
      // Hide the previous workbook while the selected month is changing.
      panel.hidden = true;
      excel.disabled = true;
      excel.setAttribute('aria-expanded', 'false');
      message.hidden = true;
      report.setAttribute('aria-busy', 'true');
      modal.classList.add('mo-stats-loading');
      controls.forEach(function (control) { control.disabled = true; });
    });
    form.addEventListener('htmx:afterRequest', function (event) {
      if (!form.isConnected || event.detail.successful) return;
      // A successful swap replaces this form; a failure must restore its old period.
      month.value = form.dataset.loadedMonth;
      controls.forEach(function (control, index) { control.disabled = defaults[index]; });
      excel.disabled = false;
      report.removeAttribute('aria-busy');
      modal.classList.remove('mo-stats-loading');
      message.textContent = 'Chưa đổi được tháng. Vui lòng thử lại.';
      message.hidden = false;
    });
  });
})();
