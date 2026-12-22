/* Màn bán hàng đã nhận danh sách NV xếp sẵn trong #ban-staff.
   Chỉ lọc gợi ý tại chỗ. Khi chọn vẫn POST ban_dat như _nv_goiy.html. */
(function () {
  "use strict";
  let ttl;
  const timers = new WeakMap();
  const composing = new WeakSet();
  let source, loadedAt, staff;

  // Giữ mốc của danh sách dù OOB thay #pos-info, chỉ tính lại nếu có bản mới.
  function trackSource() {
    const node = document.getElementById("ban-staff");
    if (node !== source) {
      source = node;
      loadedAt = Date.now();
      ttl = Math.min(300, Number(node?.parentElement?.dataset.staffTtl ?? 300)) * 1000;
      staff = undefined;
    }
  }
  trackSource();
  document.addEventListener("htmx:afterSwap", function (event) {
    if (event.target.id === "pos-info" || event.target.id === "pos-staff") trackSource();
  });

  function fold(text) {
    return window.VNText.boDau(text).replace(/\p{Mn}/gu, "").toLowerCase();
  }

  function roster() {
    trackSource();
    if (!source || Date.now() - loadedAt >= ttl || !window.VNText?.boDau) return null;
    if (staff === undefined) {
      try {
        staff = JSON.parse(source.textContent).map(function ({ EmpID, EmpName }) {
          const name = (EmpName || "").trim();
          return { id: String(EmpID), name: EmpName, full: fold(name), last: fold(name.split(/\s+/).pop()) };
        });
      } catch (_) { staff = null; }
    }
    return staff;
  }

  // Cùng thứ tự với services.tim_nhan_vien, rồi views.ban_tim_nv loại người ở ô kia.
  function matches(rows, query, exclude) {
    const q = fold(query.trim());
    const groups = [[], [], [], []];
    for (const row of rows) {
      if (!q || row.last === q) groups[0].push(row);
      else if (row.last.startsWith(q)) groups[1].push(row);
      else if (row.full.split(/\s+/).some(word => word.startsWith(q))) groups[2].push(row);
      else if (row.full.includes(q)) groups[3].push(row);
    }
    return groups.flat().slice(0, 15).filter(row => row.id !== (exclude || ""));
  }

  function cancel(input) {
    clearTimeout(timers.get(input));
    timers.delete(input);
  }
  window.KHBLStaff = { cancel, expired: () => !source || Date.now() - loadedAt >= ttl };

  function suggest(event) {
    const input = event.target;
    if (input.id !== "o-nv" && input.id !== "o-nvsup") return;
    const support = input.id === "o-nvsup";
    const box = input.closest("#pos-info")?.querySelector(support ? "#nvsup-goiy" : "#nv-goiy");
    if (!box || input.disabled) return;
    cancel(input);
    box.replaceChildren();
    if (event.type === "compositionstart") composing.add(input);
    if (event.type === "compositionend") composing.delete(input);
    if (event.isComposing || composing.has(input)) return;

    const rows = roster();
    if (!rows) {
      const request = function () {
        timers.delete(input);
        if (input.isConnected && document.activeElement === input) window.htmx.trigger(input, "khbl:staff");
      };
      if (event.type === "focusin") request();
      else timers.set(input, setTimeout(request, 100));
      return;
    }

    const list = document.createElement("div");
    list.className = "pg-goiy__hop";
    for (const row of matches(rows, input.value, input.dataset.excludeId)) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "pg-goiy__i";
      button.setAttribute("hx-post", window.KHBL_BAN.datUrl);
      button.setAttribute("hx-swap", "none");
      button.setAttribute("hx-vals", JSON.stringify({ [support ? "emp_sup" : "emp"]: row.id }));
      const label = document.createElement("b");
      label.textContent = row.name;
      button.append(label);
      list.append(button);
    }
    if (list.childElementCount) {
      box.append(list);
      window.htmx.process(list);
    }
  }
  for (const type of ["focusin", "input", "compositionstart", "compositionend"]) {
    document.addEventListener(type, suggest);
  }
})();
