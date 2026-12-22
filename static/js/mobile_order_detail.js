/* Read-only receipt photos; no camera or media stream is opened. */
(function () {
  'use strict';
  if (window.khblMobileOrderDetailPhotos) return;
  window.khblMobileOrderDetailPhotos = true;
  document.addEventListener('click', function (event) {
    var close = event.target.closest('[data-mo-photo-close]');
    if (close) {
      var opened = close.closest('.mo-photo-dialog');
      if (opened) opened.close();
      return;
    }
    var link = event.target.closest('[data-mo-photo-open]');
    if (!link) return;
    var detail = link.closest('.mo-order-detail');
    var dialog = detail && detail.querySelector('.mo-photo-dialog');
    if (!dialog || typeof dialog.showModal !== 'function') return;
    event.preventDefault();
    var image = dialog.querySelector('[data-mo-photo-full]');
    var label = link.getAttribute('data-photo-label') || 'Hình phiếu';
    image.src = link.href;
    image.alt = label;
    dialog.querySelector('[data-mo-photo-title]').textContent = label;
    if (!dialog.open) dialog.showModal();
  });
})();
