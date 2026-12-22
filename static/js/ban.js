/* MÀN BÁN HÀNG (/banle/ban-hang/) — tách từ templates/pos/ban.html ngày 05/10/2026, NỘI DUNG GIỮ NGUYÊN trừ chỗ lấy URL.
   Tham số từ server nằm ở script nhỏ trong ban.html: window.KHBL_BAN = { datUrl } và var KHBL_CSRF.
   Gồm: khách vừa sửa → nạp lại · ẩn gợi ý NV/khách · thu/mở TÍNH TỔNG · phím tắt F2/F4/F6 · xem trước VÀNG ĐỔI ·
   chia tiền mặt/CK · nén ảnh Hình 1·2. Chạy dạng `defer` nên DOM + htmx đã sẵn khi file này chạy. */

/* Sửa khách NGAY trên bán hàng: lưu xong (khachSaved) → nạp lại khách đang chọn để cập nhật tên/SĐT */
document.body.addEventListener("khachSaved", function (e) {
  var id = e.detail && e.detail.custId;
  if (!id || !window.htmx) return;
  htmx.ajax("POST", window.KHBL_BAN.datUrl,
            { values: { cust_id: id }, swap: "none", headers: { "X-CSRFToken": KHBL_CSRF } });
});

/* Chỉ gửi dấu của các khối đang có trên chính tab này. Khi nhiều yêu cầu cùng
   chạy, không giả định kết quả của thao tác trước đã hiển thị trên máy quầy. */
(function () {
  const pending = new Set();
  document.addEventListener("htmx:configRequest", function (event) {
    const d = event.detail;
    if (d.verb !== "post" || pending.size || !d.path.startsWith("/banle/ban-hang/")) return;
    const versions = [];
    document.querySelectorAll(".pg-ban [data-pos-v]").forEach(function (el) {
      if (el.id === "pos-staff" && window.KHBLStaff?.expired?.()) return;
      if (el.dataset.posV) versions.push(el.dataset.posV);
    });
    if (versions.length) d.headers["X-Pos-Parts"] = versions.join(",");
  });
  document.addEventListener("htmx:beforeRequest", function (event) {
    const { xhr, requestConfig } = event.detail;
    if (requestConfig.verb !== "post" || !requestConfig.path.startsWith("/banle/ban-hang/")) return;
    pending.add(xhr);
    xhr.addEventListener("loadend", () => pending.delete(xhr), { once: true });
  });
  // Khi chỉ thay khối thông tin, nút vừa chọn mất focus nhưng ô quét vẫn
  // là ô cũ. Trả focus để quét tiếp, không lấn ô người dùng đã chuyển sang.
  document.addEventListener("htmx:afterSettle", function (event) {
    if (event.target.id !== "pos-info" || document.activeElement !== document.body) return;
    if (document.querySelector("#modal-root > *, .khbl-loi-nhay, #toast-root .error")) return;
    const scan = document.querySelector("#pos-ban input[data-autofocus]:enabled");
    if (scan && !scan.value) scan.focus({ preventScroll: true });
  });
})();

/* Chỉ hủy GET gợi ý, không hủy POST đang lưu giỏ. Giữ trigger keyup cũ ở
   template để tab mở từ trước khi nâng cấp vẫn tìm được sau lần thay DOM. */
(function () {
  const boxes = { "o-nv": "nv-goiy", "o-nvsup": "nvsup-goiy", "o-khach": "khach-goiy" };
  const requests = new WeakMap();
  const composing = new WeakSet();
  let timer;
  function cancel(input) {
    if (input.id === "o-khach") clearTimeout(timer);
    else window.KHBLStaff?.cancel(input);
    const old = requests.get(input);
    requests.delete(input);
    if (old && old.xhr.readyState < 4) old.xhr.abort();
    document.getElementById(boxes[input.id])?.replaceChildren();
  }
  function closeOthers(event) {
    for (const id of Object.keys(boxes)) {
      const input = document.getElementById(id);
      if (input && input !== event.target && !document.getElementById(boxes[id])?.contains(event.target)) cancel(input);
    }
  }
  document.addEventListener("mousedown", closeOthers);
  document.addEventListener("focusin", closeOthers);
  document.addEventListener("htmx:beforeCleanupElement", function (event) {
    if (boxes[event.target.id]) cancel(event.target);
  });
  document.addEventListener("htmx:confirm", function (event) {
    const { elt, verb, triggeringEvent } = event.detail;
    if (verb !== "get" || !boxes[elt.id]) return;
    const kind = triggeringEvent?.type;
    if (elt.id === "o-khach" ? kind !== "khbl:customer" : window.KHBLStaff && kind !== "khbl:staff") {
      event.preventDefault();
    }
  });
  document.addEventListener("htmx:beforeRequest", function (event) {
    const { elt, xhr, requestConfig } = event.detail;
    if (requestConfig.verb === "get" && boxes[elt.id]) requests.set(elt, { xhr, text: elt.value });
  });
  document.addEventListener("htmx:beforeOnLoad", function (event) {
    const { elt, xhr, requestConfig } = event.detail;
    if (requestConfig.verb !== "get" || !boxes[elt.id]) return;
    const current = requests.get(elt);
    if (current?.xhr !== xhr || current.text !== elt.value || document.getElementById(elt.id) !== elt) {
      event.preventDefault();
    }
  });
  function search(input) {
    clearTimeout(timer);
    if (!input.isConnected || input.disabled || !input.value.trim() || composing.has(input)) return;
    const last = requests.get(input);
    if (last?.text === input.value && (last.xhr.readyState < 4 || last.xhr.status === 200)) return;
    window.htmx.trigger(input, "khbl:customer");
  }
  function onEdit(event) {
    const input = event.target;
    if (!boxes[input.id]) return;
    cancel(input);
    if (input.id !== "o-khach") return;
    if (event.type === "compositionstart") composing.add(input);
    if (event.type === "compositionend") composing.delete(input);
    if (event.isComposing || composing.has(input) || !input.value.trim()) return;
    // Gõ số ngắn liên tục: chờ ngừng gõ. SĐT đủ số, CCCD hoặc Enter: ưu tiên tra sớm.
    const q = input.value.trim();
    const digits = q.replace(/[ .()\-\t\r\n\u00a0]/g, "");
    const delay = q.includes("|") ? 220 : /^(?:\d{10}|\d{12})$/.test(digits) ? 55 :
      /^\d+$/.test(digits) ? 260 : 160;
    timer = setTimeout(() => search(input), delay);
  }
  for (const type of ["input", "compositionstart", "compositionend"]) {
    // Hủy câu tra cũ trước khi ban_staff.js dựng gợi ý mới ở pha bubble.
    document.addEventListener(type, onEdit, true);
  }
  document.addEventListener("keydown", function (event) {
    const input = event.target;
    if (!boxes[input.id] || event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape") cancel(input);
    if (input.id === "o-khach" && event.key === "Enter") {
      event.preventDefault();
      if (!event.repeat) search(input);
    }
  });
})();

/* TÍNH TỔNG thu/mở (08/09 chiều): class trên .pg-ban__body (không bị OOB thay), nhớ localStorage; nút được ủy quyền */
(function () {
  var body = document.querySelector(".pg-ban__body"); if (!body) return;
  try { if (localStorage.getItem("khbl.tong.thu") === "1") body.classList.add("pg-ban__body--thu"); } catch (_) {}
  document.addEventListener("click", function (e) {
    if (!e.target.closest(".pg-tong__tg")) return;
    var thu = body.classList.toggle("pg-ban__body--thu");
    try { localStorage.setItem("khbl.tong.thu", thu ? "1" : "0"); } catch (_) {}
  });
})();

/* phím tắt — 08/09 chiều: bỏ qua khi popup đang mở; không có đích thì báo toast thay vì im lặng */
document.addEventListener("keydown", function (e) {
  var map = { F2: "#o-khach", F4: "#o-de", F6: "#nut-bot-le" };
  var sel = map[e.key];
  if (!sel) return;
  var mr = document.getElementById("modal-root");
  if (mr && mr.innerHTML.trim()) return;
  e.preventDefault();
  var el = document.querySelector(sel);
  if (el) { el.focus(); if (el.tagName === "BUTTON") el.click(); return; }
  var r = document.getElementById("toast-root");
  if (r) { var d = document.createElement("div"); d.className = "warning"; d.textContent =
    e.key === "F2" ? "Đã chọn khách — bấm × để đổi" : e.key === "F6" ? "Không có gợi ý bớt lẻ" : "Đơn đang khóa"; r.appendChild(d); setTimeout(function () { d.remove(); }, 3000); }
});

/* GIỮ Ô ĐANG GÕ: dùng module chung khblGiuO trong khbl.js (09/09/2026) */

/* form VÀNG ĐỔI (GĐ chốt 07/09/2026): tick Đổi ngang → ô GIÁ = GIÁ BÁN RA (MySQL sell), bỏ tick → GIÁ THÂU
   VÀO (MySQL buy); sửa tay được. Xem trước THÀNH TIỀN đúng thuật toán server: a = TL vàng khách − TL vàng bán
   cùng loại (hạn mức data-hm trên form); a ≤ 0 → toàn bộ × giá bán ra; a > 0 → hạn mức × giá bán ra + a × giá
   thâu MySQL; không có hàng bán cùng loại → toàn bộ × giá thâu. Hột không tính tiền. */
(function () {
  function so(v) { return parseFloat(String(v || "").replace(/\./g, "").replace(",", ".")) || 0; }   /* TIỀN: chấm = nghìn */
  /* TRỌNG LƯỢNG — khớp đúng _so_tl ở server: có phẩy → phẩy thập phân, chấm nghìn; KHÔNG có phẩy → chấm là THẬP PHÂN
     ('258.2' = 258,2 — trước đây so() xóa chấm nên xem trước ra 2582, lệch 10 lần so với server) */
  function soTL(v) {
    var s = String(v || "").replace(/\s/g, "");
    if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    s = s.replace(/[^0-9.\-]/g, "");
    return parseFloat(s) || 0;
  }
  function tienVN(n) { return Math.round(n).toLocaleString("vi-VN"); }
  function hanMuc(base) {
    var f = document.querySelector(".pg-doi-nhap");
    try { var m = JSON.parse((f && f.dataset.hm) || "{}"); return parseFloat(m[base] || 0) || 0; }
    catch (e) { return 0; }
  }
  function tinh() {
    var de = document.getElementById("o-de");
    if (!de) return;
    var op = de.options[de.selectedIndex] || {};
    var ds = op.dataset || {};
    var dv = document.getElementById("o-dv");
    if (dv) dv.textContent = ds.dv || "";
    var giaO = document.getElementById("o-giadoi");
    var tong = soTL(document.getElementById("o-tongtl").value);
    var hot  = soTL(document.getElementById("o-tlhot").value);
    var dirtyEl = document.getElementById('o-dirty'), autoEl = document.getElementById('o-dirty-auto');
    if (dirtyEl) { dirtyEl.readOnly = !!(autoEl && autoEl.checked); if (dirtyEl.readOnly) dirtyEl.value = (Math.round(Math.max(0, tong - hot) * 0.03 * 100) / 100).toLocaleString('vi-VN', {maximumFractionDigits:2}); }
    var vang = Math.max(0, tong - hot - soTL(dirtyEl ? dirtyEl.value : '0'));
    document.getElementById("o-tlvang").textContent = vang ? vang.toLocaleString("vi-VN") : "0";
    var theoGam = ds.dv === "₫/g";
    var hs = theoGam ? 1 : 100;                 /* L/M tính trên CHỈ = 100 ly */
    document.querySelectorAll("[data-dvtl]").forEach(function (e) { e.textContent = theoGam ? "g" : "ly"; });
    /* ô giá nhập theo ĐỒNG (8.750.000 ₫/chỉ) — khớp cách người bán đọc số */
    var ngang = document.getElementById("o-doingang");
    var checked = !!(ngang && ngang.checked);
    var giaO_v = so(giaO.value);
    var thau = (parseFloat(ds.gia) || 0) * 1000;
    var sell = (parseFloat(ds.sell) || 0) * 1000;
    var lbT = document.getElementById("lb-tien-t"), outT = document.getElementById("o-tiendoi");
    var tien, chiTiet = "";
    if (!checked) {
      tien = vang / hs * (giaO_v || thau);
      if (lbT) lbT.textContent = "THÀNH TIỀN";
    } else {
      var hm = op.value ? hanMuc(ds.base || "") : 0;
      var ws = Math.min(vang, hm), wb = vang - ws;          /* a = wb: phần dư tính giá thâu */
      var gBan = giaO_v || sell;
      tien = ws / hs * gBan + wb / hs * thau;
      if (lbT) lbT.textContent = (ws > 0 && wb > 0) ? "THÀNH TIỀN ⇄+thâu" : (ws > 0 ? "THÀNH TIỀN ⇄" : (vang > 0 ? "THÀNH TIỀN (thâu)" : "THÀNH TIỀN"));
      if (vang > 0) chiTiet = "Đổi ngang " + ws.toLocaleString("vi-VN") + (theoGam ? "g" : " ly") + " × " + tienVN(gBan)
        + (wb > 0 ? "  +  thâu dư " + wb.toLocaleString("vi-VN") + (theoGam ? "g" : " ly") + " × " + tienVN(thau) : "")
        + (hm <= 0 ? "  (không có hàng bán cùng loại → toàn bộ giá thâu)" : "");
    }
    if (outT) { outT.textContent = tienVN(tien); outT.title = chiTiet; }
    if (giaO) giaO.title = checked ? ("Giá BÁN RA phần đổi ngang (sửa tay được). Phần dư luôn tính giá thâu MySQL " + tienVN(thau))
                                   : "Giá THÂU VÀO (sửa tay được)";
  }
  /* Điền giá theo LOẠI DẺ + trạng thái tick: tick → giá BÁN RA (data-sell), bỏ tick → giá THÂU (data-gia) */
  function dienGia() {
    var de = document.getElementById("o-de");
    var g = document.getElementById("o-giadoi");
    if (!de || !g) return;
    var op = de.options[de.selectedIndex];
    if (!op || !op.value) { g.value = ""; return; }
    var ngang = document.getElementById("o-doingang");
    var key = (ngang && ngang.checked) ? "sell" : "gia";
    var v = parseFloat(op.dataset[key] || 0) || 0;
    g.value = v ? (v * 1000).toLocaleString("vi-VN") : "";
  }
  /* Đồng bộ checkbox 'Đổi ngang': set hidden, đổi nhãn giá, tô màu khối, điền lại giá */
  window.khblDoiNgangSync = function () {
    var ngang = document.getElementById("o-doingang");
    var hidden = document.getElementById("o-doingang-hidden");
    var box = document.querySelector(".pg-box--doi");
    var lbl = document.getElementById("lb-giadoi-t");
    if (!ngang || !hidden) return;
    hidden.value = ngang.checked ? "1" : "";
    if (box) box.classList.toggle("pg-doi--ngang-on", ngang.checked);
    if (lbl) lbl.textContent = ngang.checked ? "GIÁ BÁN RA" : "GIÁ THÂU VÀO";
    dienGia(); tinh();
  };
  function gan() {
    var de = document.getElementById("o-de");
    if (!de || de.dataset.gan) return;
    de.dataset.gan = "1";
    de.addEventListener("change", function () { dienGia(); tinh(); });
    var ng = document.getElementById("o-doingang");
    if (ng) ng.addEventListener("change", window.khblDoiNgangSync);
    ["o-tongtl", "o-tlhot", "o-giadoi", "o-dirty", "o-dirty-auto"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) { el.addEventListener("input", tinh); el.addEventListener("change", tinh); }
    });
    window.khblDoiNgangSync();
  }
  document.addEventListener("DOMContentLoaded", gan);
  document.addEventListener("htmx:afterSwap", gan);
})();

/* PHƯƠNG THỨC THANH TOÁN: tiền mặt + CK/thẻ tự bù cho đủ TIỀN KHÁCH TRẢ (mượt, chốt khi rời ô) */
(function () {
  function mInt(s) { return parseInt(String(s || "").replace(/[^\d]/g, ""), 10) || 0; }
  function fmt(n) { return Math.max(n, 0).toLocaleString("vi-VN"); }
  function tra() {
    // TIỀN KHÁCH TRẢ hiển thị. 19/09/2026 (GĐ chốt): ÂM = tiệm trả khách, được CHIA tiền mặt + chuyển khoản như
    // chiều dương → lấy ĐỘ LỚN (hai ô lúc đó là "Tiền mặt tiệm trả" / "Chuyển khoản cho khách", đều số dương).
    var el = document.querySelector(".pg-tong__tra b");
    if (!el) return 0;
    return mInt(el.textContent.trim());
  }
  function sync(src) {
    var cash = document.getElementById("o-tienmat"), ck = document.getElementById("o-tienck");
    if (!cash || !ck) return;
    var t = tra();
    if (src === "ck") { var k = Math.min(mInt(ck.value), t); cash.value = fmt(t - k); }
    else { var c = Math.min(mInt(cash.value), t); ck.value = fmt(t - c); }
  }
  function ganPay() {
    var cash = document.getElementById("o-tienmat"), ck = document.getElementById("o-tienck");
    if (!cash || cash.dataset.gan) return;
    cash.dataset.gan = "1";
    cash.addEventListener("input", function () { sync("cash"); });
    if (ck) ck.addEventListener("input", function () { sync("ck"); });
    document.querySelectorAll("input[name='pay_method']").forEach(function (r) {
      r.addEventListener("change", function () { if (cash) cash.value = ""; });  // đổi cách → về auto
    });
  }
  document.addEventListener("DOMContentLoaded", ganPay);
  document.addEventListener("htmx:afterSwap", ganPay);
})();

/* ẢNH VÀNG ĐỔI (Hình 1 · Hình 2, GĐ chốt 19/09/2026): chọn / chụp xong → nén trên trình duyệt (≤1280px JPEG 0.8, như
   Thâu vào) → bắn 'khbl:anh' cho form.pg-doi-hinh tự tải lên làm ẢNH CHỜ. Ô QR khách ở khối CK tự gửi theo 'change'. */
(function () {
  function nen(file) {
    return new Promise(function (ok) {
      if (!file || !/^image\//.test(file.type) || file.size < 350 * 1024) return ok(file);
      var url = URL.createObjectURL(file), img = new Image();
      img.onload = function () {
        var max = 1280, s = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
        var c = document.createElement("canvas");
        c.width = Math.round(img.naturalWidth * s); c.height = Math.round(img.naturalHeight * s);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) { ok(b ? new File([b], (file.name || "anh").replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" }) : file); }, "image/jpeg", 0.8);
      };
      img.onerror = function () { URL.revokeObjectURL(url); ok(file); };
      img.src = url;
    });
  }
  document.addEventListener("change", function (e) {
    var inp = e.target;
    if (!inp || !inp.matches || !inp.matches("form.pg-doi-hinh input[type=file]")) return;
    var f = inp.files && inp.files[0];
    if (!f || (!e.khblCameraPicker && inp.dataset.daNen === f.name + f.size)) return;
    var form = inp.closest("form");
    nen(f).then(function (nf) {
      try { var dt = new DataTransfer(); dt.items.add(nf); inp.files = dt.files; } catch (_) {}
      inp._capturedFile = nf; inp.dataset.daNen = nf.name + nf.size;
      if (window.htmx) htmx.trigger(form, "khbl:anh");
    });
  }, true);
})();
