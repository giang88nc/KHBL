const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function setup(names, support = false, excludeId = "") {
  const listeners = {}, calls = [], timers = new Set();
  let node, now = 0;
  class Element {
    children = [];
    attrs = {};
    append(el) { this.children.push(el); }
    replaceChildren() { this.children = []; }
    setAttribute(key, value) { this.attrs[key] = value; }
    get childElementCount() { return this.children.length; }
  }
  function swap(list) {
    node = list && { textContent: JSON.stringify(list.map((EmpName, i) => ({ EmpName, EmpID: String(i + 1) }))) };
    listeners["htmx:afterSwap"]?.({target: {id: "pos-info"}});
  }
  swap(names);
  const box = new Element();
  const input = {
    id: support ? "o-nvsup" : "o-nv", dataset: {excludeId}, value: "", isConnected: true,
    closest: sel => sel === "#pos-info" && {
      querySelector: s => s === (support ? "#nvsup-goiy" : "#nv-goiy") && box,
    },
  };
  const document = {
    activeElement: input, addEventListener(type, fn) { listeners[type] = fn; },
    createElement: () => new Element(), getElementById: id => id === "ban-staff" && node,
  };
  const window = {
    KHBL_BAN: {datUrl: "/dat/"},
    htmx: { process: el => { el.processed = true; }, trigger: (el, event) => calls.push([el.value, event]) },
  };
  const context = vm.createContext({
    window, document, Date: {now: () => now},
    setTimeout(fn) { timers.add(fn); return fn; }, clearTimeout(fn) { timers.delete(fn); },
  });
  for (const file of ["vn_text.js", "ban_staff.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../../static/js", file), "utf8"), context);
  }
  function emit(type, value = "") {
    input.value = value;
    listeners[type]({target: input, type});
    const list = box.children[0];
    if (list) assert.ok(list.processed);
    return list?.children || [];
  }
  return {emit, calls, input, swap, window, age: ms => { now += ms; }, flush() {
    const pending = [...timers];
    timers.clear();
    pending.forEach(fn => fn());
  }};
}

const ids = nodes => nodes.map(button => JSON.parse(button.attrs["hx-vals"]));

test("Vietnamese staff ranking, selection and no request on focus or input", () => {
  const ui = setup(["Tạ MThu Liên", "Thu Hà", "Vũ Thư", "Trần Thủy", "Đỗ Thu", "Lê Nam"]);
  assert.equal(ui.emit("focusin").length, 6);
  for (const q of ["thu", "  THƯ ", "Thu\u031b"]) {
    const rows = ui.emit("input", q);
    assert.deepEqual(ids(rows), ["3", "5", "4", "2", "1"].map(emp => ({emp})));
    assert.equal(rows[0].attrs["hx-post"], "/dat/");
    assert.equal(rows[0].attrs["hx-swap"], "none");
    assert.equal(rows[0].children[0].textContent, "Vũ Thư");
  }
  assert.deepEqual(ids(ui.emit("input", "do thu")), [{emp: "5"}]);
  assert.equal(ui.emit("input", "zzz").length, 0);
  ui.flush();
  assert.deepEqual(ui.calls, []);
});

test("limit to 15 before excluding the salesperson, preserve support field and IME", () => {
  const ui = setup(Array.from({length: 16}, (_, i) => "Nhân viên " + i), true, "3");
  const picks = ids(ui.emit("focusin"));
  assert.equal(picks.length, 14);
  assert.deepEqual(picks.at(-1), {emp_sup: "15"});
  assert.ok(!picks.some(row => row.emp_sup === "3"));
  ui.emit("compositionstart");
  assert.equal(ui.emit("input", "nh").length, 0);
  assert.equal(ui.emit("compositionend", "nhân").length, 14);
});

test("old roster uses the server until OOB refresh, missing normalizer also falls back", () => {
  const ui = setup(["Hà"]);
  ui.age(300000);
  ui.emit("focusin");
  ui.emit("input", "h");
  ui.emit("input", "ha");
  ui.flush();
  assert.deepEqual(ui.calls, [["", "khbl:staff"], ["ha", "khbl:staff"]]);
  ui.swap(["Vũ Đạt"]);
  assert.equal(ui.emit("input", "ha").length, 0);
  assert.deepEqual(ids(ui.emit("input", "dat")), [{emp: "1"}]);
  delete ui.window.VNText;
  ui.emit("input", "Đạt");
  ui.flush();
  assert.deepEqual(ui.calls.at(-1), ["Đạt", "khbl:staff"]);
});

test("missing data and dismissed or replaced inputs do not trigger late requests", () => {
  const ui = setup(null);
  ui.emit("input", "a");
  ui.window.KHBLStaff.cancel(ui.input);
  ui.flush();
  ui.emit("input", "ab");
  ui.input.isConnected = false;
  ui.flush();
  assert.deepEqual(ui.calls, []);
});
