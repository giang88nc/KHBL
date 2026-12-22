/* CHECK BILL — hành vi trang (GĐ duyệt Đợt 1 + 2, 22/12/2026). Thuật toán máy chủ: apps/pos/check_bill.py.
 *
 * Ô QUÉT = HÀNG ĐỢI: Enter là xóa ô ngay + xếp mã vào hàng; gửi LẦN LƯỢT từng mã (fetch), không khóa nút KIỂM —
 * trước đây nút bị khóa trong lúc chờ nên Enter của máy quét bị nuốt, rồi ô bị xóa mất mã vừa quét.
 * Mã chưa gửi xong được GIỮ trong máy (sessionStorage của thẻ) → F5 / chuyển ngày vẫn tự gửi tiếp, không mất.
 * Máy chủ trả 503 + X-CB-Thu-Lai: 'kk' (máy KK không trả lời) / 'he-thong' (mất CSDL) → giữ mã, tự gửi lại mỗi 5 giây
 *   tới khi lên; 'may-chu' = lỗi riêng mã đó (hoặc HTTP 500) → thử 3 lần rồi chuyển mã sang danh sách "CHƯA KIỂM ĐƯỢC"
 *   (có nút Gửi lại; quét lại thành công thì tự gỡ khỏi danh sách), quét tiếp mã sau.
 * Mất mạng / quá 20 giây / 502-503-504 không kèm X-CB-Thu-Lai (máy chủ đang khởi động lại sau RESET): giữ mã, tự gửi lại;
 *   lần gửi lại kèm lai=1 (CHỈ khi lần trước có thể đã lưu) → nếu thật ra đã lưu, máy chủ báo thành công thay vì kêu "trùng".
 * Lỗi 4xx (trang quá cũ…) gửi lại vô ích → dừng, giữ mã, hiện nút "Tải lại trang". Riêng 403 CSRF (đăng nhập ở thẻ
 *   khác làm đổi mã) → tự xin mã mới 1 lần rồi gửi lại ngay; mọi câu trả lời đều mang X-CB-CSRF để giữ mã luôn đúng.
 * Kết quả LỖI đến muộn (đang xả hàng đợi, người quét đã cầm tờ khác) cũng vào danh sách "CHƯA KIỂM ĐƯỢC" để không lọt.
 * Máy chủ trả PHẦN THAY ĐỔI (header X-CB-Delta: 1, các mảnh OOB) → htmx.swap kiểu "none"; còn lại thay cả khối.
 * Ngừng quét 12 giây (con trỏ vẫn ở ô quét, không mở popup, không đang dò gợi ý, không vừa cuộn bảng) → tự xin vẽ lại
 *   cả khối cho khớp số liệu KK / ngân hàng mới nhất (giữ vị trí cuộn từng bảng + thông báo cuối); cũng đi qua hàng đợi.
 *   KK lỗi (X-CB-KK-Loi) hoặc mất mạng → giữ nguyên bảng đang có, thôi tự làm mới tới lần quét sau.
 * Âm báo xếp lần lượt (không chồng): ✓ 1 tiếng cao · trùng / HĐ ngày khác 2 tiếng · lỗi 1 tiếng trầm dài · mất mạng 3 tiếng.
 * Con trỏ: gõ phím chữ/số khi con trỏ không nằm trong ô nhập nào (sau ✕, ↺, đóng popup…) → tự về ô quét, không mất ký tự.
 * Gửi kèm _t = (gửi, vẽ, chờ hàng đợi) ms của lần quét TRƯỚC để nhật ký máy chủ đo được độ trễ thật ở máy quầy.
 */
(() => {
  'use strict';
  const f = document.getElementById('cb-quet');
  if (!f || !window.htmx) return;
  const ma = document.getElementById('cb-ma'), soLieu = document.getElementById('cb-so-lieu');
  const co = document.getElementById('cb-do'), coCd = document.getElementById('cb-cd'), xem = document.getElementById('cb-xem');
  const cho = f.querySelector('[data-cb-cho]'), hd = document.getElementById('cb-hang-doi'), pl = document.getElementById('cb-loi-ds');
  const NGAY = f.dataset.ngay, HOM_NAY = f.dataset.homNay, URL_QUET = f.dataset.urlQuet, URL_TRANG = f.dataset.urlTrang;
  const SO_DONG = +f.dataset.soDong || 20, CHO_TOI_DA = 20000, NGHI_LAM_MOI = 12000, THU_LAI = 5000, LOI_MAY_TOI_DA = 3;
  const KHO = 'cb-hang-doi', KHO_LOI = 'cb-loi-ds';

  let token = (() => { try { return JSON.parse(document.body.getAttribute('hx-headers'))['X-CSRFToken'] || ''; } catch (_) { return ''; } })();
  function nhanToken(r) {
    const t = r && r.headers.get('X-CB-CSRF');
    if (!t || t === token) return;
    token = t;
    document.body.setAttribute('hx-headers', JSON.stringify({'X-CSRFToken': t}));   // nút ✕ ↺ ✎ (htmx) cũng dùng mã mới
  }
  const moDang = () => document.querySelector('#cb-modal > *, dialog[open], .dc-overlay');
  const dangTim = () => !!document.querySelector('[data-cb-search-summary]:not([hidden])');
  const laO = el => !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  const docKho = k => { try { const v = JSON.parse(sessionStorage.getItem(k) || '[]'); return Array.isArray(v) ? v : []; } catch (_) { return []; } };
  const ghiKho = (k, v) => { try { v.length ? sessionStorage.setItem(k, JSON.stringify(v)) : sessionStorage.removeItem(k); } catch (_) { /* bỏ qua */ } };
  function tapTrung() { if (!moDang()) ma.focus({preventScroll: true}); }
  window.cbTapTrung = tapTrung;

  // Thanh quét dính trên cùng → thông báo kết quả dính ngay dưới nó (CSS dùng --cb-quet-h)
  const doCao = () => document.documentElement.style.setProperty('--cb-quet-h', f.offsetHeight + 'px');
  doCao(); window.addEventListener('resize', doCao);

  // ── Âm báo: xếp lần lượt sau tiếng trước (khi xả hàng đợi không bị chồng tiếng)
  let am = null, amHet = 0;
  const MAU = {ok: [[880, .09]], chu_y: [[660, .08], [660, .08]], loi: [[220, .35]], mang: [[196, .12], [196, .12], [196, .12]]};
  function bip(kieu) {
    try {
      am = am || new (window.AudioContext || window.webkitAudioContext)();
      if (am.state === 'suspended') am.resume();
      let t = Math.max(am.currentTime + .01, amHet);
      if (t - am.currentTime > 3) return;          // đã xếp quá 3 giây tiếng → bỏ, khỏi kêu dồn
      (MAU[kieu] || MAU.ok).forEach(([hz, dai]) => {
        const o = am.createOscillator(), g = am.createGain();
        o.frequency.value = hz; g.gain.value = .06; o.connect(g); g.connect(am.destination);
        o.start(t); o.stop(t + dai); t += dai + .07;
      });
      amHet = t + .05;
    } catch (_) { /* máy không có loa / trình duyệt chặn âm thanh: bỏ qua */ }
  }

  // ── Danh sách CHƯA KIỂM ĐƯỢC (giữ qua F5): mã lỗi riêng 3 lần + kết quả lỗi đến muộn khi xả hàng đợi
  let loiDs = docKho(KHO_LOI).filter(x => x && typeof x.ma === 'string');
  function ghiLoi(m, lyDo, lai) {
    loiDs = loiDs.filter(x => x.ma !== m);
    loiDs.push({ma: m, ly_do: String(lyDo || '').replace(/^\s*✕\s*/, '').slice(0, 240), lai: !!lai});
    loiDs = loiDs.slice(-500);                     // trần an toàn bộ nhớ thẻ — thực tế 1 đêm không tới
    veLoi();
  }
  function goLoi(m) {                              // quét lại / gửi lại được → gỡ khỏi danh sách
    if (!loiDs.some(x => x.ma === m)) return;
    loiDs = loiDs.filter(x => x.ma !== m); veLoi();
  }
  function veLoi() {
    ghiKho(KHO_LOI, loiDs);
    if (!pl) return;
    pl.hidden = !loiDs.length;
    if (pl.hidden) return;
    pl.querySelector('[data-cb-loi-tin]').textContent = `✕ ${loiDs.length} mã CHƯA KIỂM ĐƯỢC — xem lại tờ giấy, quét lại hoặc bấm Gửi lại:`;
    const ul = pl.querySelector('[data-cb-loi-ul]');
    ul.replaceChildren(...loiDs.map(x => { const li = document.createElement('li'); const b = document.createElement('b');
      b.textContent = x.ma; li.append(b, ' — ' + x.ly_do); return li; }));
  }

  // ── Hàng đợi. loiMang: '' | 'mang' | 'kk' | 'may-chu' — tự gửi lại sau 5 giây; hong: mã HTTP 4xx — chờ tải lại trang
  const hang = [];
  let dangGui = false, loiMang = '', hong = 0, daBaoMang = false, henThuLai = 0, henLamMoi = 0, canLamMoi = false, doLan = '';
  let tuTaiLai = false, lanCuon = 0;
  docKho(KHO).forEach(x => {                       // mã chưa gửi xong trước khi tải lại trang → gửi tiếp
    const m = typeof x === 'string' ? x : x && x.ma;
    if (typeof m === 'string' && m) hang.push({loai: 'quet', ma: m, luc: performance.now(), coTheDaLuu: !!(x && x.lai), tre: true});
  });

  function veHang() {
    const q = hang.filter(j => j.loai === 'quet');
    ghiKho(KHO, q.map(j => ({ma: j.ma, lai: !!(j.coTheDaLuu || (dangGui && j === hang[0]))})));   // đang bay = có thể đã lưu
    f.classList.toggle('is-gui', dangGui);
    if (cho) cho.textContent = q.length > 1 ? `Đang gửi ${q.length} mã…` : 'Đang đối chiếu KK…';
    if (!hd) return;
    hd.hidden = !((loiMang || hong) && q.length);
    if (hd.hidden) return;
    hd.querySelector('[data-cb-hd-tin]').textContent = hong
      ? `⚠ Trang cần TẢI LẠI (lỗi ${hong}) — ${q.length} mã chưa gửi được, tải lại xong máy tự gửi tiếp:`
      : loiMang === 'kk' ? `⚠ Máy KK chưa trả lời — ${q.length} mã đang chờ, máy tự gửi lại sau 5 giây:`
      : loiMang === 'he-thong' ? `⚠ Máy chủ chưa ghi được sổ (mất kết nối CSDL) — ${q.length} mã đang chờ, máy tự gửi lại sau 5 giây:`
      : loiMang === 'may-chu' ? `⚠ Máy chủ báo lỗi mã ${q[0].ma} (lần ${q[0].loiMay || 1}/${LOI_MAY_TOI_DA}) — ${q.length} mã đang chờ, tự thử lại sau 5 giây:`
      : `⚠ Mất kết nối máy chủ (hoặc máy chủ đang khởi động lại) — ${q.length} mã chưa gửi được, máy tự gửi lại sau 5 giây:`;
    hd.querySelector('[data-cb-hd-ds]').textContent = q.map(j => j.ma).join(' · ');
    hd.querySelector('[data-cb-hd-gui]').textContent = hong ? 'Tải lại trang' : 'Gửi lại ngay';
  }
  function them(j) {
    if (j.loai === 'lam_moi') {
      const cu = hang.find((x, i) => x.loai === 'lam_moi' && (i > 0 || !dangGui));
      if (cu) { if (!j.nen) cu.nen = false; return; }
    }
    if (j.loai === 'quet' && hang.some((x, i) => x.loai === 'quet' && x.ma === j.ma && (i > 0 || !dangGui))) return;   // máy quét đọc đúp
    hang.push(j);
  }
  function thamSo(them_) {
    const p = new URLSearchParams({d: NGAY, do: co.value, cd: coCd.value, xem: xem.value});
    Object.entries(them_ || {}).forEach(([k, v]) => { if (v !== '') p.set(k, v); });
    return p;
  }
  async function gui(j) {
    const ctl = new AbortController(), hen = setTimeout(() => ctl.abort(), CHO_TOI_DA);
    const xin = () => fetch(URL_TRANG + '?' + thamSo(), {credentials: 'same-origin', signal: ctl.signal, headers: {'HX-Request': 'true'}});
    const goi = () => fetch(URL_QUET, {method: 'POST', credentials: 'same-origin', signal: ctl.signal,
                                       body: thamSo({ma: j.ma, delta: '1', lai: j.coTheDaLuu ? '1' : '', _t: doLan}),
                                       headers: {'X-CSRFToken': token, 'HX-Request': 'true'}});
    try {
      let r = await (j.loai === 'quet' ? goi() : xin());
      if (r.status === 403 && j.loai === 'quet' && !j.doiMa) {     // mã CSRF cũ → xin mã mới 1 lần rồi gửi lại ngay
        j.doiMa = true;
        nhanToken(await xin());
        r = await goi();
      }
      nhanToken(r);
      return {r, html: await r.text()};
    } finally { clearTimeout(hen); }
  }
  const khoaCuon = el => {
    const the = el.closest('.cb-the'), ten = the ? (the.querySelector('h2')?.firstChild?.textContent || '').trim() : '';
    return (the ? (the.id || the.className + '|' + ten) : '') + '|' + [...(the || soLieu).querySelectorAll('.cb-cuon')].indexOf(el);
  };
  // Áp câu trả lời vào khối số liệu; trả hàm khôi phục vị trí cuộn — gọi SAU sauCapNhat (bộ lọc đã hiện lại đủ dòng)
  function apDung(html, delta, giuKq, doiDong) {
    if (doiDong) document.dispatchEvent(new CustomEvent('cb:truoc-cap-nhat'));   // chỉ đóng ô tìm khi dòng bảng thay đổi
    if (delta) {                                   // chỉ thông báo: sự kiện htmx mang đích #cb-kq → ô tìm CK (nghe #cb-so-lieu) không bị đóng
      const dich = doiDong ? soLieu : (soLieu.querySelector('#cb-kq') || soLieu);
      htmx.swap(soLieu, html, {swapStyle: 'none'}, {eventInfo: {target: dich, cbHangDoi: true}});
      return () => {};
    }
    const cuon = [...soLieu.querySelectorAll('.cb-cuon')].filter(el => el.scrollTop > 0).map(el => [khoaCuon(el), el.scrollTop]);
    const y = window.scrollY, kq = giuKq ? (soLieu.querySelector('#cb-kq')?.innerHTML || '') : '';
    htmx.swap(soLieu, html, {swapStyle: 'innerHTML'}, {eventInfo: {target: soLieu, cbHangDoi: true}});
    const kqMoi = soLieu.querySelector('#cb-kq');                  // làm mới nền không xóa kết quả lần quét cuối
    if (kq && kqMoi && !kqMoi.innerHTML.trim()) kqMoi.innerHTML = kq;
    return () => {
      if (cuon.length) {
        const moi = new Map([...soLieu.querySelectorAll('.cb-cuon')].map(el => [khoaCuon(el), el]));
        cuon.forEach(([k, t]) => { const el = moi.get(k); if (el) el.scrollTop = t; });
      }
      if (Math.abs(window.scrollY - y) > 2) window.scrollTo(0, y);
    };
  }
  const chuKq = () => (soLieu.querySelector('#cb-kq [data-cb-kq]')?.innerText || '').trim();
  function loi(vi) {
    loiMang = vi;
    if (!daBaoMang) { bip('mang'); daBaoMang = true; }
    clearTimeout(henThuLai); henThuLai = setTimeout(thuLai, THU_LAI);
  }
  function deRieng(j, lyDo) {                      // lỗi riêng 1 mã đã thử đủ lần → để riêng, quét tiếp mã sau
    hang.shift(); ghiLoi(j.ma, lyDo, j.coTheDaLuu); bip('loi');
  }
  function bom() {
    veHang();
    if (dangGui || loiMang || hong || !hang.length) return;
    const j = hang[0], t0 = performance.now(), tre = j.tre || t0 - j.luc > 1500;
    dangGui = true; veHang();
    gui(j).then(({r, html}) => {
      const t1 = performance.now(), delta = r.headers.get('X-CB-Delta') === '1';
      if (r.ok && j.loai === 'lam_moi' && j.nen && r.headers.get('X-CB-KK-Loi') === '1') {
        hang.shift(); canLamMoi = false; return;                   // KK lỗi: không đè bảng đang có bằng trang lỗi
      }
      if (r.ok) {
        hang.shift(); daBaoMang = false;
        const loai = delta ? (html.includes('id="cb-kpi-da"') ? 'kpi' : 'tin') : '';
        const cuon = apDung(html, delta, j.loai === 'lam_moi', loai !== 'tin');
        sauCapNhat(loai); cuon();
        if (j.loai === 'quet') {
          const k = soLieu.querySelector('#cb-kq [data-cb-kq]'), kieu = k ? k.dataset.cbKq : 'ok';
          if (kieu === 'loi' && (j.giuLoi || tre || hang.some(x => x.loai === 'quet'))) ghiLoi(j.ma, chuKq());   // đến muộn → giữ lại
          else if (kieu !== 'loi') goLoi(j.ma);
          if (!tre || kieu === 'loi') bip(kieu);                    // xả hàng đợi: chỉ kêu khi lỗi
          doLan = [t1 - t0, performance.now() - t1, t0 - j.luc].map(Math.round).join(',');
          canLamMoi = true;
        } else {
          canLamMoi = false;
        }
        return;
      }
      if (j.loai !== 'quet') { hang.shift(); canLamMoi = false; return; }   // làm mới hỏng: bỏ, không chặn việc quét
      const thuLaiLoai = r.headers.get('X-CB-Thu-Lai');
      if (thuLaiLoai) {                                            // máy chủ đã trả lời: KHÔNG lưu mã này
        apDung(html, true, false, false)(); sauCapNhat('tin');
        if (thuLaiLoai === 'kk' || thuLaiLoai === 'he-thong') return loi(thuLaiLoai);   // KK / CSDL chưa lên → gửi lại mãi
        j.loiMay = (j.loiMay || 0) + 1;
        if (j.loiMay >= LOI_MAY_TOI_DA) return deRieng(j, chuKq());
        return loi('may-chu');
      }
      if (r.status === 502 || r.status === 503 || r.status === 504) {   // Caddy: waitress đang khởi động lại / quá hạn
        j.coTheDaLuu = true;
        return loi('mang');
      }
      if (r.status >= 500) {                                       // lỗi máy chủ không rõ đã lưu chưa
        j.coTheDaLuu = true; j.loiMay = (j.loiMay || 0) + 1;
        if (j.loiMay >= LOI_MAY_TOI_DA) return deRieng(j, `Máy chủ lỗi HTTP ${r.status} — báo kỹ thuật`);
        return loi('may-chu');
      }
      hong = r.status; bip('loi');                                 // 4xx: gửi lại vô ích → giữ mã, chờ tải lại trang
    }, () => {
      if (j.loai !== 'quet') { hang.shift(); canLamMoi = false; return; }
      j.coTheDaLuu = true;                                         // mất mạng / quá 20 giây: có thể máy chủ đã lưu
      loi('mang');
    }).finally(() => { dangGui = false; bom(); hen(); });
  }
  function thuLai() { clearTimeout(henThuLai); loiMang = ''; bom(); }
  function hen() {
    clearTimeout(henLamMoi);
    if (!canLamMoi) return;
    henLamMoi = setTimeout(() => {
      if (hang.length || dangGui || loiMang || hong || document.activeElement !== ma || moDang() || dangTim()
          || performance.now() - lanCuon < 4000) return hen();
      them({loai: 'lam_moi', nen: true}); bom();
    }, NGHI_LAM_MOI);
  }
  document.addEventListener('scroll', () => { lanCuon = performance.now(); }, {capture: true, passive: true});
  window.addEventListener('beforeunload', e => {              // đóng thẻ khi còn mã chưa gửi → hỏi lại
    if (!tuTaiLai && hang.some(j => j.loai === 'quet')) { e.preventDefault(); e.returnValue = ''; }
  });

  let vuaQuet = {ma: '', luc: -1e9};
  f.addEventListener('submit', e => {
    e.preventDefault(); e.stopImmediatePropagation();            // chặn đường dự phòng hx-post của htmx
    const v = ma.value.trim(), luc = performance.now();
    ma.value = '';
    if (!v) return;
    if (v === vuaQuet.ma && luc - vuaQuet.luc < 1500) return;     // máy quét đọc đúp cùng 1 mã trong 1,5 giây
    vuaQuet = {ma: v, luc};
    them({loai: 'quet', ma: v, luc});
    if (loiMang) thuLai(); else bom();
  });
  hd?.querySelector('[data-cb-hd-gui]')?.addEventListener('click', () => {
    if (hong) { veHang(); tuTaiLai = true; location.reload(); return; }   // mã đã giữ trong sessionStorage
    thuLai(); tapTrung();
  });
  pl?.querySelector('[data-cb-loi-gui]')?.addEventListener('click', () => {
    const ds = loiDs; loiDs = []; veLoi();
    ds.forEach(x => them({loai: 'quet', ma: x.ma, luc: performance.now(), coTheDaLuu: !!x.lai, giuLoi: true}));
    if (loiMang) thuLai(); else bom();
    tapTrung();
  });
  pl?.querySelector('[data-cb-loi-xoa]')?.addEventListener('click', () => {
    if (!confirm(`Xóa danh sách ${loiDs.length} mã chưa kiểm được? (Các tờ này vẫn CHƯA được kiểm.)`)) return;
    loiDs = []; veLoi(); tapTrung();
  });

  // ── Sau mỗi lần khối số liệu đổi (quét, làm mới, ✕, ↺, ✎, Xem tất cả). tu = 'kpi' khi là phần thay đổi có số liệu
  function sauCapNhat(tu) {
    let hut = false;
    soLieu.querySelectorAll('[data-cb-nhom]').forEach(the => {
      const daCo = new Set();                      // 1 tờ chỉ 1 dòng (gửi lại lai=1 có thể thêm trùng dòng đã có)
      the.querySelectorAll('tbody tr[data-cb-pk]').forEach(tr => { if (daCo.has(tr.dataset.cbPk)) tr.remove(); else daCo.add(tr.dataset.cbPk); });
      if (the.dataset.cbTatCa !== '1') {
        const dong = the.querySelectorAll('tbody tr');
        for (let i = dong.length - 1; i >= SO_DONG; i--) dong[i].remove();
      }
      if (tu === 'kpi' && +(the.querySelector('h2 .cb-dem')?.textContent || 0) > 0 && !the.querySelector('tbody')) hut = true;
    });
    // trang đang hiện lỗi đọc KK (không có thẻ số liệu) mà lần quét vừa rồi đã có số liệu → vẽ lại cả khối
    if (tu === 'kpi' && !soLieu.querySelector('#cb-kpi-da')) hut = true;
    // chế độ Dò cầm đồ không vẽ nhóm → giữ nguyên lựa chọn "Xem tất cả" để khi tắt dò nhóm mở lại như cũ
    if (soLieu.querySelector('[data-cb-nhom]'))
      xem.value = [...soLieu.querySelectorAll('[data-cb-nhom][data-cb-tat-ca="1"]')].map(t => t.dataset.cbNhom).join(',');
    document.body.classList.toggle('cb-cd-focus', coCd.value === '1');
    if (tu !== 'tin') { apDaKiem(); apLoc(); }   // chỉ thông báo: bảng không đổi — giữ nguyên bộ lọc / ô tìm CK đang mở
    if (hut) { them({loai: 'lam_moi'}); setTimeout(bom); }        // máy khác vừa quét nhóm đang trống / hết lỗi KK → vẽ lại cả khối
    const a = document.activeElement;
    if (!a || a === document.body || !a.isConnected) tapTrung();
  }
  document.body.addEventListener('htmx:afterSettle', e => {
    if (e.detail && e.detail.cbHangDoi) return;                  // hàng đợi đã tự gọi sauCapNhat
    const id = (e.detail && e.detail.target && e.detail.target.id) || '';
    if (id === 'cb-so-lieu' || id.startsWith('cb-nhom-')) sauCapNhat();
    if (id === 'cb-modal' && !moDang()) tapTrung();
  });
  document.body.addEventListener('htmx:afterRequest', e => {
    const x = e.detail && e.detail.xhr;
    if (x && typeof x.getResponseHeader === 'function') nhanToken({headers: {get: h => x.getResponseHeader(h)}});
  });

  // Con trỏ lạc khỏi ô quét (sau ✕ / ↺ / đóng popup): phím chữ-số đầu tiên tự đưa về ô quét — không cướp chuột,
  // không đụng Ctrl+C, phím cách, phím điều hướng (bôi đen / chép số trên bảng vẫn bình thường — GĐ chốt 22/09/2026).
  document.addEventListener('keydown', e => {
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing || e.key.length !== 1 || e.key === ' ') return;
    const a = document.activeElement;
    if (a === ma || laO(a) || moDang()) return;
    ma.focus({preventScroll: true});
  }, true);

  // ── DÒ PHIẾU BÁN / DÒ CẦM ĐỒ: hai chế độ LOẠI TRỪ nhau (GĐ chốt 29/09/2026); vẽ lại khối đi qua hàng đợi
  function datNut(nut, bat) {
    document.getElementById(nut.dataset.co).value = bat ? '1' : '0';
    nut.classList.toggle('on', bat); nut.setAttribute('aria-pressed', bat); nut.textContent = bat ? nut.dataset.bat : nut.dataset.tat;
  }
  ['cb-do-nut', 'cb-cd-nut'].forEach(id => {
    const nut = document.getElementById(id);
    nut?.addEventListener('click', () => {
      const bat = document.getElementById(nut.dataset.co).value !== '1';
      datNut(nut, bat);
      if (bat) datNut(document.getElementById(id === 'cb-do-nut' ? 'cb-cd-nut' : 'cb-do-nut'), false);
      document.body.classList.toggle('cb-cd-focus', coCd.value === '1');
      them({loai: 'lam_moi'}); bom(); tapTrung();
    });
  });

  // ── Ngày trước / sau — tính ở máy khách. KHÔNG dùng toISOString(): đó là giờ UTC, ở VN (+7) sẽ lùi mất 1 ngày
  const hai = v => (v < 10 ? '0' : '') + v;
  function chuyen(n) {
    const x = new Date(NGAY + 'T00:00:00'); x.setDate(x.getDate() + n);
    const s = x.getFullYear() + '-' + hai(x.getMonth() + 1) + '-' + hai(x.getDate());
    if (s > HOM_NAY) return;
    location.search = '?d=' + s + (co.value === '1' ? '&do=1' : '') + (coCd.value === '1' ? '&cd=1' : '');
  }
  document.querySelector('[data-lui]')?.addEventListener('click', e => { e.preventDefault(); chuyen(-1); });
  document.querySelector('[data-toi]')?.addEventListener('click', e => { e.preventDefault(); chuyen(1); });

  // ── DANH SÁCH HÓA ĐƠN: Chưa kiểm phiếu / Đã kiểm — lọc tại máy, giữ lựa chọn khi khối vẽ lại
  let hienDaKiem = false;
  function apDaKiem() {
    const nut = document.querySelectorAll('[data-cb-phieu]');
    if (!nut.length) return;
    nut.forEach(b => { const on = b.dataset.cbPhieu === (hienDaKiem ? '1' : '0'); b.classList.toggle('is-on', on); b.setAttribute('aria-pressed', String(on)); });
    let dem = 0;
    document.querySelectorAll('[data-cb-ds] tbody tr').forEach(r => { r.hidden = r.dataset.cbDa !== (hienDaKiem ? '1' : '0'); if (!r.hidden) dem++; });
    const n = document.querySelector('[data-cb-ds-count]'); if (n) n.textContent = dem;
    const rong = document.querySelector('[data-cb-ds-empty]');
    if (rong) { rong.hidden = dem > 0; rong.textContent = hienDaKiem ? 'Chưa có phiếu đã kiểm.' : '✓ Không thiếu tờ nào.'; }
  }
  document.addEventListener('click', e => { const b = e.target.closest('[data-cb-phieu]'); if (!b) return; hienDaKiem = b.dataset.cbPhieu === '1'; apDaKiem(); });
  document.addEventListener('cb:search-clear', apDaKiem);

  // ── CK VÀO: Tất cả / Checked / Uncheck — lọc tại máy, nhớ lựa chọn khi khối vẽ lại
  let locCk = '';
  function apLoc() {
    const h = document.querySelector('[data-cb-loc-ck]');
    if (!h) return;
    h.querySelectorAll('button').forEach(b => b.classList.toggle('is-on', b.dataset.loc === locCk));
    // chỉ bảng CK VÀO chứa bộ lọc — nhóm CHUYỂN KHOẢN cũng mang lớp .cb-the--ck, không được ẩn theo
    h.closest('.cb-the').querySelectorAll('tbody tr').forEach(tr => { tr.hidden = locCk !== '' && tr.dataset.checked !== locCk; });
  }
  document.addEventListener('click', e => { const b = e.target.closest('[data-cb-loc-ck] button'); if (!b) return; locCk = b.dataset.loc; apLoc(); tapTrung(); });

  apDaKiem(); apLoc(); veHang(); veLoi();
  if (hang.length) bom();                         // gửi tiếp mã còn giữ từ trước khi tải lại trang
})();
