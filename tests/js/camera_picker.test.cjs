const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function gallery(kind, bank = false) {
  const observers = [], listeners = {}, requests = [], dialogs = [], messages = [];
  let active = 0, peak = 0;
  class Element {
    constructor(tag = 'div') { this.tag = tag; this.dataset = {}; this.children = []; this.events = {}; this.classList = {add() {}}; this.src = ''; this.isConnected = false; this.open = false; }
    addEventListener(name, handler) { this.events[name] = handler; }
    append(...nodes) { nodes.forEach(node => { node.isConnected = true; }); this.children.push(...nodes); }
    replaceChildren() { this.children = []; }
    setAttribute() {}
    removeAttribute(name) { if (name === 'src') this.src = ''; }
    remove() { this.isConnected = false; }
    closest() { return null; }
    matches() { return false; }
    querySelector(selector) { return this.parts?.[selector] || null; }
    querySelectorAll() { return []; }
    getAttribute(name) { return name === 'accept' ? 'image/*' : ''; }
    showModal() { this.open = true; }
    close() { this.open = false; this.events.close?.(); }
    decode() { return Promise.resolve(); }
    set innerHTML(_) {
      this.parts = Object.fromEntries(['.mc-picker__status', '.mc-picker__grid', '.mc-picker__close'].map(key => [key, new Element()]));
    }
  }
  const grid = new Element(), status = new Element(), dialog = new Element('dialog');
  dialog.dataset = {listUrl: '/camdo/mobile-camera/photos/', photoUrl: '/camdo/mobile-camera/photos/00000000-0000-0000-0000-000000000000/'};
  const actions = new Element(), input = new Element('input');
  input.name = bank ? 'anh_bqr' : '';
  input.matches = selector => selector.includes('input[type="file"]');
  input.dispatchEvent = event => { event.target = input; listeners.change?.(event); };
  input.closest = selector => selector.includes('.kh-anh__actions') ? actions : null;
  const ids = { 'pawn-camera-picker': dialog, 'pawn-camera-picker-grid': grid, 'pawn-camera-picker-status': status, 'pawn-camera-picker-close': new Element() };
  const document = {
    body: {append(node) { node.isConnected = true; dialogs.push(node); }},
    querySelector: () => null, querySelectorAll: () => [input],
    getElementById: id => ids[id], createElement: tag => new Element(tag),
    addEventListener: (name, handler) => { listeners[name] = handler; },
  };
  const photos = Array.from({length: 14}, (_, i) => ({id: `photo-${i}`, filename: `image-${i}.jpg`, qr_state: i % 5 === 0 ? 'readable' : 'not_detected'}));
  const context = {
    document, location: {origin: 'https://test.local'},
    window: {addEventListener: (name, handler) => { listeners[name] = handler; }},
    Event: class { constructor(type) { this.type = type; } },
    File: class { constructor(blobs, name, options) { this.name = name; this.type = options.type; } },
    DataTransfer: class { constructor() { this.files = []; this.items = {add: file => this.files.push(file)}; } },
    URL: {createObjectURL: () => 'blob:' + requests.length, revokeObjectURL() {}},
    IntersectionObserver: class {
      constructor(handler) { this.handler = handler; this.targets = []; observers.push(this); }
      observe(target) { this.targets.push(target); }
      unobserve() {} disconnect() {}
    },
    fetch: async url => {
      requests.push(url);
      if (url.endsWith('/photos/')) return {ok:true, json: async () => ({photos})};
      if (url.endsWith('?qr=1')) return {ok:true, json: async () => ({qr_text: 'saved-bank-raw'})};
      active++; peak = Math.max(peak, active);
      await new Promise(resolve => setImmediate(resolve)); active--;
      // A transient thumbnail failure must fall back to the original image.
      const ok = !url.includes('photo-5/?thumb=1');
      return {ok, headers:{get: () => 'image/jpeg'}, json:async () => ({}), blob:async () => ({size:100})};
    },
  };
  const filename = kind === 'KHBL'
    ? path.resolve(__dirname, '../../static/js/mobile_camera_picker.js')
    : path.resolve(__dirname, '../../../KHCD/khcd/static/pawn-camera-picker.js');
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), context);
  async function open() {
    if (kind === 'KHBL') { listeners.DOMContentLoaded(); actions.children[0].events.click(); }
    else listeners.message({origin: context.location.origin, source:{postMessage: message => messages.push(message)}, data:{source:bank?'khcd-pawn-photos':'khcd-customer-popup',type:'picker',detail:{name:bank?'anh_qr':'kh-qr-photo'}}});
    for (let i=0; i<15; i++) await new Promise(resolve => setImmediate(resolve));
    // Deliver several cards in one observer batch, as happens while scrolling.
    observers.forEach(observer => observer.handler(observer.targets.map(target => ({target,isIntersecting:true}))));
    for (let i=0; i<30; i++) await new Promise(resolve => setImmediate(resolve));
  }
  const cards = () => kind === 'KHBL' ? dialogs[0].parts['.mc-picker__grid'].children : grid.children;
  async function choose() {
    await (kind === 'KHBL' ? cards()[0].children[0].events.click() : cards()[0].events.click());
    for (let i=0; i<10; i++) await new Promise(resolve => setImmediate(resolve));
  }
  return {open, choose, input, listeners, messages, requests, photos, cards, peak: () => peak};
}

for (const kind of ['KHBL', 'KHCD']) {
  test(`${kind}: every visible card loads its own image, QR badge and fallback`, async () => {
    const fixture = gallery(kind);
    await fixture.open();
    assert.equal(fixture.cards().length, 14);
    for (const photo of fixture.photos) assert.ok(fixture.requests.some(url => url.includes(`/${photo.id}/?thumb=1`)), photo.id);
    assert.ok(fixture.requests.some(url => url.endsWith('/photo-5/')), 'failed thumbnail loads original');
    assert.ok(fixture.peak() <= 4, 'thumbnail concurrency is bounded');
    const cards = fixture.cards();
    fixture.photos.forEach((photo, i) => {
      assert.ok(cards[i].children[0].src, 'preview is loaded');
      assert.equal(cards[i].children.some(node => node.textContent === 'QR'), photo.qr_state === 'readable');
    });
  });
  test(`${kind}: bank photo keeps RAW and image together`, async () => {
    const fixture = gallery(kind, true);
    await fixture.open(); await fixture.choose();
    assert.ok(fixture.requests.some(url => url.endsWith('/photo-0/?qr=1')));
    assert.ok(fixture.requests.some(url => url.endsWith('/photo-0/')));
    if (kind === 'KHBL') {
      const parameters = {};
      fixture.listeners['htmx:configRequest']({detail:{elt:fixture.input,parameters}});
      assert.equal(parameters.camera_qr_text, 'saved-bank-raw');
      assert.equal(fixture.input.files.length, 1);
      fixture.listeners.change({target:fixture.input});
      assert.equal(fixture.input._cameraQrText, '', 'manual replacement clears old RAW');
    } else {
      assert.equal(fixture.messages[0].type, 'picker-file');
      assert.equal(fixture.messages[0].detail.qrText, 'saved-bank-raw');
      assert.ok(fixture.messages[0].detail.file);
    }
  });
}
