/* Chọn ảnh đã chụp trên điện thoại cho các form ảnh dùng chung. */
(() => {
  'use strict';

  const owner = document.querySelector('meta[name="khbl-camera-owner"]')?.content || '';
  const gallery = document.querySelector('meta[name="khbl-camera-gallery"]')?.content || '';
  const photoUrl = id => `/banle/mobile/camera/photos/${encodeURIComponent(id)}/`;
  const photoHeaders = gallery ? { 'X-Camera-Gallery': gallery } : owner ? { 'X-Camera-Owner': owner } : {};
  const actionSelectors = [
    '.kh-anh__actions', '.pg-ck__actions', '.pg-hinh__nut',
    '.pg-ckqr__nut', '.dc-photo-actions', '.kh-qr__actions'
  ].join(',');
  const inputSelector = 'input[type="file"][data-photo-input], input[type="file"][data-dc-photo-input], input[type="file"][data-camera-qr-input], .pg-ckqr input[type="file"]';
  const thumbnailQueue = [];
  let activeThumbnails = 0;
  function drainThumbnails() {
    while (activeThumbnails < 4 && thumbnailQueue.length) {
      const job = thumbnailQueue.shift();
      activeThumbnails++;
      Promise.resolve().then(job).finally(() => { activeThumbnails--; drainThumbnails(); });
    }
  }

  function install(input) {
    if (input.dataset.cameraPicker) return;
    const accept = input.getAttribute('accept') || '';
    if (!/image/i.test(accept)) return;

    const actions = input.closest(actionSelectors) || input.closest('[data-photo], .dc-photo')?.querySelector(actionSelectors);
    const label = input.closest('label');
    const button = actions?.querySelector('[data-camera-picker-button]') || document.createElement('button');
    button.type = 'button';
    button.classList.add('mc-picker-trigger');
    button.textContent = '📲';
    button.title = 'Chọn ảnh đã chụp trên điện thoại';
    button.setAttribute('aria-label', button.title);
    button.dataset.cameraPickerButton = '1';
    button.disabled = input.disabled;

    if (!button.isConnected && actions) {
      if (label && label.parentElement === actions) label.after(button);
      else actions.append(button);
    } else if (!button.isConnected && label) {
      label.after(button);
    } else if (!button.isConnected) {
      input.after(button);
    }
    input.dataset.cameraPicker = '1';
    button.addEventListener('click', () => {
      if (input.disabled) return;
      openPicker(input, button);
    });
  }

  function createDialog(input) {
    const photoLabel = input.closest('[data-photo]')?.dataset.label
      || input.closest('.dc-photo')?.querySelector('b')?.textContent.trim()
      || (input.matches('[data-camera-qr-input]') ? 'quét QR CCCD' : '')
      || (input.closest('.pg-ckqr') ? 'QR chuyển khoản' : 'ảnh');
    const dialog = document.createElement('dialog');
    dialog.className = 'mc-picker';
    dialog.setAttribute('aria-labelledby', 'mc-picker-title');
    dialog.innerHTML = `
      <div class="mc-picker__head">
        <div><h2 id="mc-picker-title">Ảnh lưu từ điện thoại</h2></div>
        <button type="button" class="mc-picker__close" aria-label="Đóng">×</button>
      </div>
      <p class="mc-picker__status" role="status" aria-live="polite">Đang tải ảnh…</p>
      <div class="mc-picker__grid"></div>
      <p class="mc-picker__foot">Chọn ảnh để đưa vào ô “${escapeHtml(photoLabel)}”.</p>`;
    document.body.append(dialog);
    const close = () => { if (dialog.open) dialog.close(); else dialog.remove(); };
    dialog.querySelector('.mc-picker__close').addEventListener('click', close);
    dialog.addEventListener('close', () => {
      dialog._cameraPickerObserver?.disconnect();
      dialog._cameraPickerUrls?.forEach(url => URL.revokeObjectURL(url));
      dialog.remove();
    }, { once: true });
    dialog._cameraPickerUrls = new Set();
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
    return dialog;
  }

  function escapeHtml(value) {
    const node = document.createElement('span');
    node.textContent = value;
    return node.innerHTML;
  }

  async function openPicker(input, trigger) {
    const dialog = createDialog(input);
    const status = dialog.querySelector('.mc-picker__status');
    const grid = dialog.querySelector('.mc-picker__grid');
    trigger.disabled = true;
    dialog.showModal();
    try {
      const response = await fetch('/banle/mobile/camera/photos/', { cache: 'no-store', credentials: 'same-origin', headers: photoHeaders });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không tải được danh sách ảnh Camera.');
      const photos = Array.isArray(data.photos) ? data.photos : [];
      status.textContent = photos.length ? `${data.total ?? photos.length} ảnh · ảnh tự hết hạn sau 1h` : 'Chưa có ảnh lưu từ điện thoại.';
      if (!photos.length) { grid.hidden = true; return; }

      photos.forEach((photo, index) => {
        const card = document.createElement('article');
        card.className = 'mc-picker__card';
        const image = document.createElement('img');
        image.alt = photo.filename || 'Ảnh Camera';
        image.loading = 'eager'; // Visibility is already controlled by our observer.
        image.decoding = 'async';
        const name = document.createElement('span');
        name.className = 'mc-picker__name';
        name.textContent = photo.filename || 'Ảnh Camera';
        const selectPhoto = async () => {
          status.textContent = 'Đang nạp ảnh vào ô hiện tại…';
          try {
            input._cameraQrText = '';
            if (input.matches('[data-camera-qr-input]') || ['anh_bqr', 'anh_qr'].includes(input.name)) {
              if(photo.qr_state==='multiple_qr')throw new Error('Hơn 1 mã trên hình');
              const qrResponse = await fetch(`${photoUrl(photo.id)}?qr=1`, { cache: 'no-store', credentials: 'same-origin', headers: photoHeaders });
              if (qrResponse.ok) {
                const qrData = await qrResponse.json().catch(() => ({}));
                if (qrData.qr_text) {
                  input._cameraQrText = qrData.qr_text;
                  if (input.matches('[data-camera-qr-input]')) {
                    const change = new Event('change', { bubbles: true });
                    change.khblCameraPicker = true;
                    input.dispatchEvent(change);
                    dialog.close();
                    return;
                  }
                }
              }
            }
            const result = await fetch(photoUrl(photo.id), { cache: 'no-store', credentials: 'same-origin', headers: photoHeaders });
            if (!result.ok) throw new Error('Ảnh không còn khả dụng. Hãy tải lại danh sách ảnh.');
            const blob = await result.blob();
            const safeName = (photo.filename || 'camera.jpg').replace(/[\\/:*?"<>|]/g, '_');
            const file = new File([blob], safeName, { type: blob.type || 'image/jpeg', lastModified: Date.now() });
            try {
              const transfer = new DataTransfer();
              transfer.items.add(file);
              input.files = transfer.files;
              input._capturedFile = null;
            } catch (_) {
              input._capturedFile = file;
            }
            const change = new Event('change', { bubbles: true });
            change.khblCameraPicker = true;
            input.dispatchEvent(change);
            dialog.close();
          } catch (error) {
            status.textContent = error.message || 'Không nạp được ảnh.';
          }
        };
        image.tabIndex = 0;
        image.setAttribute('role', 'button');
        image.setAttribute('aria-label', `Chọn ảnh ${photo.filename || ''}`);
        image.title = 'Bấm để chọn ảnh';
        image.addEventListener('click', selectPhoto);
        image.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            selectPhoto();
          }
        });
        card.append(image, name);
        if (['readable','barcode_readable','matrix_readable','code_readable','multiple_qr'].includes(photo.qr_state)) {
          const badge = document.createElement('span');
          const kind={readable:'QR',barcode_readable:'Barcode',matrix_readable:'2D',code_readable:'Mã',multiple_qr:'⚠️'}[photo.qr_state];
          badge.className = 'mc-picker__qr'; badge.textContent = kind;
          badge.title = photo.qr_state==='multiple_qr'?'Hơn 1 mã trên hình':'Ảnh đã nhận diện được '+kind;
          badge.setAttribute('aria-label', badge.title);
          card.append(badge);
        }
        grid.append(card);
        const loadThumbnail = () => {
          if (image.dataset.loading || image.src) return;
          image.dataset.loading = '1';
          thumbnailQueue.push(async () => {
            if (!dialog.open || !image.isConnected) return;
            for (const suffix of ['?thumb=1', '']) {
              let url;
              try {
                const result = await fetch(`${photoUrl(photo.id)}${suffix}`, { cache: 'no-store', credentials: 'same-origin', headers: photoHeaders });
                if (!result.ok || !/^image\//i.test(result.headers.get('Content-Type') || '')) throw new Error('Không tải được ảnh.');
                const blob = await result.blob();
                if (!blob.size) throw new Error('Ảnh trống.');
                if (!dialog.open || !image.isConnected) return;
                url = URL.createObjectURL(blob);
                dialog._cameraPickerUrls.add(url); image.src = url;
                if (image.decode) await image.decode();
                return;
              } catch (_) {
                if (url) { URL.revokeObjectURL(url); dialog._cameraPickerUrls.delete(url); image.removeAttribute('src'); }
                if (!dialog.open || !image.isConnected) return;
              }
            }
            image.alt = 'Không tải được ảnh xem trước';
            image.title = 'Bấm để thử chọn ảnh gốc hoặc mở lại thư viện.';
            delete image.dataset.loading;
          });
          drainThumbnails();
        };
        image._loadCameraThumbnail = loadThumbnail;
        // Make the first visible cards deterministic even inside a modal scroll
        // root; defer the rest so a large multi-employee gallery stays light.
        if (index < 8) loadThumbnail();
        else if ('IntersectionObserver' in window) {
          dialog._cameraPickerObserver ||= new IntersectionObserver(entries => entries.forEach(entry => {
            if (entry.isIntersecting) { entry.target._loadCameraThumbnail(); dialog._cameraPickerObserver.unobserve(entry.target); }
          }), { root: grid, rootMargin: '220px' });
          dialog._cameraPickerObserver.observe(image);
        } else loadThumbnail();
      });
    } catch (error) {
      status.textContent = error.message || 'Không tải được danh sách ảnh Camera.';
    } finally {
      trigger.disabled = false;
    }
  }

  function attach(root = document) {
    if (root.matches?.(inputSelector)) install(root);
    root.querySelectorAll?.(inputSelector).forEach(install);
  }

  document.addEventListener('DOMContentLoaded', () => attach());
  document.addEventListener('khbl:photoInputsAdded', event => attach(event.target));
  document.addEventListener('change', event => {
    if (!event.khblCameraPicker && event.target.matches?.(inputSelector)) event.target._cameraQrText = '';
  }, true);
  document.addEventListener('htmx:configRequest', event => {
    const source = event.detail.elt;
    const input = ['anh_bqr','anh_qr'].includes(source?.name) ? source : source?.querySelector?.('input[name="anh_qr"]');
    if (['anh_bqr','anh_qr'].includes(input?.name) && input._cameraQrText) {
      event.detail.parameters.camera_qr_text = input._cameraQrText;
    }
  });
  document.addEventListener('htmx:afterSwap', event => attach(event.detail.target));
  // HTMX refreshes #pos-tong with an out-of-band swap after each QR upload.
  // Reinstall triggers for those newly rendered file inputs as well.
  document.addEventListener('htmx:oobAfterSwap', () => attach());
})();
