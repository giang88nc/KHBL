const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

// Mô phỏng HTMX: khbl:scan phát từ form, lấy giá trị trước beforeSend,
// thay nguyên #pos-ban, rồi mới settle. Không gọi API / PMV.
function setup() {
  let block, time = 1000;
  const sent = [], timers = new Set();
  function emitter(props = {}) {
    const handlers = {};
    return Object.assign(props, {
      addEventListener(name, fn) { (handlers[name] ||= []).push(fn); },
      fire(type, extra = {}) {
        const event = { type, target: this, preventDefault() {}, ...extra };
        for (const fn of handlers[type] || []) fn(event);
      },
    });
  }
  const document = emitter({
    contains(el) { return el.isConnected; },
    getElementById() { return null; },
    querySelector(sel) { return block.querySelector(sel); },
  });
  function render(value = "", disabled = false) {
    const form = emitter({
      className: "pg-scan", contains(el) { return input === el; },
      querySelector() { return input; },
    });
    const input = emitter({
      name: "ma", tagName: "INPUT", type: "text", dataset: {},
      defaultValue: value, disabled, isConnected: true,
      get value() { return value; },
      set value(code) { value = code; this.setSelectionRange(code.length, code.length); },
      matches() { return true; },
      closest(sel) { return sel === "form" || sel === "form.pg-scan" ? form : null; },
      focus() { document.activeElement = this; },
      select() { this.setSelectionRange(0, this.value.length); },
      setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
    });
    return {
      id: "pos-ban", input, form,
      querySelector(sel) {
        if (sel === "form.pg-scan") return form;
        if (sel === "form.pg-scan input[name=ma]" || (sel === "[data-autofocus]" && !disabled)) return input;
        return null;
      },
      querySelectorAll(sel) { return sel.startsWith(".khbl-scan__in") && !input.dataset.scan ? [input] : []; },
    };
  }
  const window = { htmx: { trigger(form, name) {
    assert.equal(name, "khbl:scan");
    assert.equal(form, block.form);
    const detail = { elt: form, xhr: emitter(), target: form, code: block.input.value,
      requestConfig: { triggeringEvent: { target: form, type: name } } };
    document.fire("htmx:beforeRequest", { detail });
    form.fire("htmx:beforeSend", { detail });
    sent.push(detail);
  } } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../static/js/khbl.js"), "utf8"), {
    document, window, setTimeout(fn) { timers.add(fn); return fn; }, clearTimeout(fn) { timers.delete(fn); },
  });
  block = render();
  window.khblBind(block);
  return {
    get input() { return block.input; },
    codes() { return sent.map(r => r.code); },
    type(code, delay = 10) {
      for (const key of code) {
        const el = block.input, pos = el.selectionStart;
        el.value = el.value.slice(0, pos) + key + el.value.slice(el.selectionEnd);
        el.setSelectionRange(pos + 1, pos + 1);
        el.fire("input", { timeStamp: time += delay, inputType: "insertText" });
      }
    },
    enter() { block.input.fire("keydown", { key: "Enter" }); },
    flush() { const fns = [...timers]; timers.clear(); fns.forEach(fn => fn()); },
    fail() { sent.at(-1).xhr.fire("loadend"); },
    swap(value = "", disabled = false) {
      const detail = sent.at(-1);
      document.fire("htmx:beforeSwap", { detail });
      const next = render(value, disabled);
      document.fire("htmx:oobBeforeSwap", { target: block, detail: { fragment: next } });
      block.input.isConnected = false;
      document.activeElement = null;
      block = next;
      document.fire("htmx:afterSwap", { target: block, detail });
      detail.successful = true;
      detail.xhr.fire("loadend");
    },
    settle() { document.fire("htmx:afterSettle", { target: block }); },
  };
}

test("hai mã liên tiếp không nối sau OOB, Enter và timer không nộp trùng", () => {
  const ui = setup();
  ui.type("0123456789"); ui.enter(); ui.enter(); ui.flush();
  ui.swap(); ui.settle();
  assert.equal(ui.input.value, "");
  ui.type("1234567890"); ui.flush(); ui.enter();
  assert.deepEqual(ui.codes(), ["0123456789", "1234567890"]);
});

test("lỗi trả mã đã chọn sẵn, sửa tay cần Enter, không tự cắt mã dài", () => {
  const ui = setup();
  ui.type("SAI"); ui.enter(); ui.swap("SAI"); ui.settle();
  assert.equal(ui.input.value, "SAI");
  assert.deepEqual([ui.input.selectionStart, ui.input.selectionEnd], [0, 3]);
  ui.input.setSelectionRange(2, 3);
  ui.type("123456789012345678"); ui.flush();
  assert.deepEqual(ui.codes(), ["SAI"]);
  ui.enter();
  assert.deepEqual(ui.codes(), ["SAI", "SA123456789012345678"]);
});

test("đang chờ mạng giữ mã tiếp theo, không tự nộp lại hoặc ghép với mã lỗi", () => {
  const ui = setup();
  ui.type("SP00000001"); ui.enter();
  ui.type("SP00000002"); ui.enter(); ui.flush();
  ui.swap("SP00000001"); ui.settle(); ui.flush();
  assert.equal(ui.input.value, "SP00000002");
  assert.deepEqual(ui.codes(), ["SP00000001"]);
  ui.enter();
  assert.deepEqual(ui.codes(), ["SP00000001", "SP00000002"]);
});

test("ba tem khi mạng chậm không dính nhau, chỉ gửi tem đã xác nhận", () => {
  const ui = setup();
  ui.type("1B60000975"); ui.enter();
  ui.type("KC600175"); ui.flush();
  ui.type("1B60000865"); ui.enter();
  ui.swap(); ui.settle();
  assert.equal(ui.input.value, "1B60000865");
  assert.deepEqual(ui.codes(), ["1B60000975"]);
  ui.enter();
  assert.deepEqual(ui.codes(), ["1B60000975", "1B60000865"]);
});

test("quét lại sau mã lỗi thay toàn bộ mã cũ, gõ chậm rồi nối nhanh cần Enter", () => {
  const ui = setup();
  ui.type("OLD"); ui.enter(); ui.swap("OLD"); ui.settle();
  ui.type("KC600175"); ui.flush();
  assert.deepEqual(ui.codes(), ["OLD", "KC600175"]);
  ui.swap(); ui.settle();
  ui.type("1B", 100); ui.type("60000865"); ui.flush();
  assert.deepEqual(ui.codes(), ["OLD", "KC600175"]);
  ui.enter();
  assert.deepEqual(ui.codes(), ["OLD", "KC600175", "1B60000865"]);
});

test("đang gõ qua OOB và settle vẫn nguyên mã, timer của form cũ không gửi", () => {
  const ui = setup();
  ui.type("SP00000001"); ui.enter();
  ui.type("SP0000"); ui.swap(); ui.type("00"); ui.settle(); ui.type("02");
  ui.flush();
  assert.equal(ui.input.value, "SP00000002");
  assert.deepEqual(ui.codes(), ["SP00000001"]);
  ui.enter();
  assert.deepEqual(ui.codes(), ["SP00000001", "SP00000002"]);
});

test("mã GĐB 9 số còn nguyên và không chuyển mã mới vào hóa đơn khóa", () => {
  const ui = setup();
  ui.type("260921119"); ui.flush();
  ui.type("SP00000002"); ui.enter(); ui.swap("", true); ui.settle();
  ui.enter(); ui.flush();
  assert.equal(ui.input.value, "");
  assert.deepEqual(ui.codes(), ["260921119"]);
});

test("lỗi kết nối giữ mã để đối chiếu và không tự gửi lại", () => {
  const ui = setup();
  ui.type("SP00000001"); ui.enter(); ui.fail(); ui.flush();
  assert.equal(ui.input.value, "SP00000001");
  assert.deepEqual(ui.codes(), ["SP00000001"]);
  ui.type("SP00000002"); ui.enter(); ui.type("mới", 100); ui.fail();
  assert.equal(ui.input.value, "mới");
});
