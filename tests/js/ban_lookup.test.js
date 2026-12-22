const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function setup() {
  const input = { id: "o-khach", value: "", isConnected: true };
  const box = { replaceChildren() {}, contains() { return false; } };
  const listeners = {}, timers = new Set(), sent = [];
  const document = {
    body: { addEventListener() {} },
    addEventListener(name, fn) { (listeners[name] ||= []).push(fn); },
    getElementById(name) { return name === "o-khach" ? input : name === "khach-goiy" ? box : null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  function fire(type, data = {}) {
    const e = { type, target: input, preventDefault() { this.cancelled = true; }, ...data };
    for (const fn of listeners[type] || []) fn(e);
    return !e.cancelled;
  }
  const window = { htmx: { trigger(elt, name) {
    assert.equal(name, "khbl:customer");
    const xhr = { readyState: 1, abort() { this.aborted = true; } };
    const detail = { elt, xhr, requestConfig: { verb: "get" }, value: elt.value };
    fire("htmx:beforeRequest", { detail });
    sent.push(detail);
  } } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../static/js/ban.js"), "utf8"), {
    document, window, setTimeout(fn) { timers.add(fn); return fn; }, clearTimeout(fn) { timers.delete(fn); },
  });
  return { input, fire, sent, edit(value) { input.value = value; fire("input"); },
    flush() { const fns = [...timers]; timers.clear(); fns.forEach(fn => fn()); } };
}

test("rapid input, IME, Enter and empty search", () => {
  const ui = setup();
  for (const ch of "0900000000") ui.edit(ui.input.value + ch);
  ui.fire("keydown", { key: "Enter" });
  ui.fire("keydown", { key: "Enter" });
  ui.flush();
  assert.deepEqual(ui.sent.map(r => r.value), ["0900000000"]);
  ui.fire("compositionstart");
  ui.edit("Tru");
  ui.flush();
  assert.equal(ui.sent.length, 1);
  ui.input.value = "Trương";
  ui.fire("compositionend");
  ui.flush();
  assert.equal(ui.sent[1].value, "Trương");
  ui.edit("");
  ui.flush();
  assert.equal(ui.sent.length, 2);
});

test("dismissed, superseded and detached inputs cannot apply an old QR", () => {
  const ui = setup();
  ui.edit("012345678901|QA");
  ui.flush();
  ui.edit("012345678902|QB");
  assert.equal(ui.sent[0].xhr.aborted, true);
  assert.equal(ui.fire("htmx:beforeOnLoad", { detail: ui.sent[0] }), false);
  ui.flush();
  assert.equal(ui.fire("htmx:beforeOnLoad", { detail: ui.sent[1] }), true);
  ui.fire("mousedown", { target: {} });
  assert.equal(ui.fire("htmx:beforeOnLoad", { detail: ui.sent[1] }), false);
  ui.edit("012345678903|QC");
  ui.input.isConnected = false;
  ui.flush();
  assert.equal(ui.sent.length, 2);
});

test("leaving lookup never aborts POST", () => {
  const ui = setup();
  const detail = { elt: ui.input, requestConfig: { verb: "post", path: "/banle/ban-hang/dat/" },
    xhr: { readyState: 1, addEventListener() {}, abort() { throw new Error("POST was cancelled"); } } };
  ui.fire("htmx:beforeRequest", { detail });
  ui.edit("090");
  ui.fire("mousedown", { target: {} });
  ui.flush();
  assert.equal(ui.sent.length, 0);
  assert.equal(ui.fire("htmx:beforeOnLoad", { detail }), true);
});
