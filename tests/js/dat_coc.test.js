const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function harness(selectors = {}) {
  const handlers = {}, triggers = [];
  const document = {
    addEventListener: (type, fn) => (handlers[type] ??= []).push(fn),
    querySelector: selector => selectors[selector],
    getElementById: id => selectors['#' + id],
  };
  document.body = document;
  const htmx = {trigger: (_target, event) => triggers.push(event)};
  const window = {addEventListener() {}, closeKhblModal() {triggers.push('close');}};
  const context = vm.createContext({document, window, htmx, URLSearchParams, AbortController, setTimeout, clearTimeout});
  const load = file => vm.runInContext(fs.readFileSync(path.join(__dirname, '../../static/js', file), 'utf8'), context);
  const emit = (type, event) => handlers[type].forEach(fn => fn(event));
  return {document, window, context, triggers, load, emit};
}

test('Tab, KPI and pagination preserve the filters in view until the response arrives', () => {
  const filters = {tab:'all', page:'3', q:'TDC', due:'today', start:'2026-08-14', mine:'on', progress:'ready', source:'stock'};
  const form = {elements:{tab:{value:filters.tab}}};
  const ui = harness({'#dc-filter':form});
  let sent;
  form.requestSubmit = () => {
    sent = {...filters};
    ui.emit('htmx:configRequest', {detail:{elt:form, parameters:sent}});
  };
  ui.load('dat_coc.js');
  function click(key, value) {
    const button = {dataset:{[key]:value}, getAttribute:()=>'false'};
    const attr = '[data-' + key.replace(/[A-Z]/g, m=>'-'+m.toLowerCase()) + ']';
    ui.emit('click',{target:{closest:selector=>selector===attr && button}});
  }
  click('dcTab','applied');
  assert.equal(sent.sort, 'used');
  assert.equal(sent.due, '');
  assert.equal(sent.page, '1');
  assert.equal(form.elements.tab.value, 'all');
  click('dcWork','review');
  assert.deepEqual(sent, {...filters, tab:'all', page:'1', quick:'review', progress:'', inventory:'', sort:'priority'});
  click('dcPage','5');
  assert.deepEqual(sent, {...filters, page:'5'});
  click('dcRefresh','');
  assert.deepEqual(sent, {...filters, refresh:'1'});
  form.dataset = {filterVersion:'1'};
  click('dcTab','applied');
  assert.equal(sent.sort,'newest');
  click('dcWork','pending');
  assert.equal(sent.quick,'');
});

test('Adding CK shows only the unverified difference and preserves the previously verified CK', () => {
  const badge = {dataset:{}, className:'dc-lifecycle--received',textContent:'Đã thu CK'};
  const hint = {dataset:{verified:'1000000.000'}};
  const situation = {dataset:{},querySelector:()=>badge};
  const form = {dataset:{unlockUrl:'unlock'},classList:{contains:()=>true},
    querySelector:s=>({'.dc-situation':situation,'#dc-bank-hint':hint,'#dc-progress-hint':{}}[s]),
    querySelectorAll:()=>[], elements:{
      CustID:{value:'cust'}, Progress:{value:'ready'}, TienCoc:{},
      CashDeposit:{value:'0',defaultValue:'0'},
      BankDeposit:{value:'1.000.000',defaultValue:'1.000.000',setCustomValidity() {}},
    }};
  const ui = harness({'#dc-save':form,'#dc-row-count':{},'#dc-gold-totals':{replaceChildren() {}},
    '#dc-task-total':{},'#dc-estimate-total':{},'#dc-customer-search':{setCustomValidity() {}},
    '#dc-deposit-summary':{classList:{toggle() {}}}});
  const save={};
  ui.document.querySelectorAll=s=>s==='[data-dc-confirm-receipt]'?[save]:[];
  ui.load('dat_coc_editor.js');
  ui.window.dcEditorRecalculate();
  assert.equal(hint.textContent,'CK đã xác minh 1.000.000 ₫');
  assert.equal(badge.textContent,'Đã thu CK');
  form.elements.BankDeposit.value='1.500.000';
  ui.window.dcEditorRecalculate();
  assert.equal(hint.textContent,'CK đã xác minh 1.000.000 ₫ · Chờ đối soát CK 500.000 ₫');
  assert.equal(badge.textContent,'Chờ đối soát CK');
  assert.equal(save.textContent,'Lưu · chờ đối soát CK');
  form.elements.BankDeposit.value='1.000.000';
  form.elements.CashDeposit.value='500.000';
  ui.window.dcEditorRecalculate();
  assert.equal(hint.textContent,'CK đã xác minh 1.000.000 ₫');
  assert.equal(form.elements.TienCoc.value,'1.500.000');
  assert.equal(save.textContent,'Lưu & xác nhận đã thu');
});

test('Total entry only changes cash until further transfers are verified', () => {
  const badge={dataset:{}, className:'dc-lifecycle--received',textContent:'Đã thu CK'};
  const hint={dataset:{allocated:'1000000.000',verified:'1000000',due:'0'}};
  const cash={}, bank={}, amount={value:'1.500.000',defaultValue:'1.000.000',setCustomValidity(e){this.error=e;}};
  const form={dataset:{unlockUrl:'unlock'},classList:{contains:()=>true},
    querySelector:s=>({'.dc-situation':{dataset:{},querySelector:()=>badge},'#dc-bank-hint':hint,
      '#dc-progress-hint':{},'[data-dc-cash]':cash,'[data-dc-bank]':bank}[s]),
    querySelectorAll:()=>[],elements:{CustID:{value:'C'},Progress:{value:'ready'},TienCoc:amount,deposit_mode:{value:'total'}}};
  const ui=harness({'#dc-save':form,'#dc-row-count':{},'#dc-gold-totals':{replaceChildren(){}},
    '#dc-task-total':{},'#dc-estimate-total':{},'#dc-customer-search':{setCustomValidity(){}},
    '#dc-deposit-summary':{classList:{toggle(){}}}});
  ui.document.querySelectorAll=()=>[];
  ui.load('dat_coc_editor.js');
  ui.window.dcEditorRecalculate();
  assert.equal(cash.textContent,'500.000 ₫');
  assert.equal(bank.textContent,'1.000.000 ₫');
  assert.equal(hint.hidden,true);
  hint.dataset.allocated=hint.dataset.verified='1500000';
  ui.window.dcEditorRecalculate();
  assert.equal(cash.textContent,'0 ₫');
  assert.equal(bank.textContent,'1.500.000 ₫');
  assert.equal(amount.value,'1.500.000');
  amount.value='1.200.000';
  ui.window.dcEditorRecalculate();
  assert.match(amount.error,/thấp hơn CK/);
});

test('Only deposit photo forms wait for image validation before submitting', () => {
  const ui = harness();
  const warnings = [];
  ui.window.dcToast = message => warnings.push(message);
  ui.load('dat_coc_editor.js');
  function submit(id, busy) {
    const event = {
      target: {id, querySelector:selector=>busy && selector==='.dc-photo-group[aria-busy=true]'},
      preventDefault() {this.cancelled=true;},
      stopPropagation() {this.stopped=true;}
    };
    ui.emit('submit', event);
    return Boolean(event.cancelled && event.stopped);
  }
  assert.equal(submit('dc-save', true), true);
  assert.equal(submit('dc-photo-save', true), true);
  assert.equal(submit('dc-save', false), false);
  assert.equal(submit('other', true), false);
  assert.equal(warnings.length, 2);
});

test('A dirty editor can be kept open, cannot close during a save and closes without a prompt on success', () => {
  const status = {}, selector='#dc-save.dc-editor,#dc-photo-save';
  const form = {
    dataset:{}, matches:s=>s===selector, querySelectorAll:()=>[],
    closest:()=>({querySelector:()=>status}),
    setAttribute(k,v) {this[k]=v;},
    getAttribute(k) {return this[k];},
    removeAttribute(k) {delete this[k];}
  };
  const ui = harness({[selector]:form});
  let prompts=0, finished;
  ui.window.confirm=()=>{prompts++;return false;};
  ui.load('dat_coc_editor.js');
  ui.emit('input',{target:{closest:s=>s===selector?form:null, matches:()=>false}});
  ui.window.closeKhblModal();
  assert.equal(prompts,1);
  assert.deepEqual(ui.triggers,[]);
  ui.emit('htmx:beforeSend',{detail:{elt:form,xhr:{addEventListener:(name,cb)=>{finished=cb;}}}});
  assert.equal(form.inert,true);
  assert.equal(status.textContent,'Đang lưu…');
  ui.window.closeKhblModal();
  assert.equal(prompts,1);
  assert.deepEqual(ui.triggers,[]);
  ui.window.closeKhblModal({depositSaved:true});
  assert.deepEqual(ui.triggers,['close']);
  assert.equal(prompts,1);
  finished();
  assert.equal(status.textContent,'');
  assert.equal(form.inert,false);
});

test('Batch scanning waits for restore, keeps queued scans on close, clears only product codes, refreshes once', async () => {
  const table = [], empty = {}, count = {}, pending = {}, clear = {};
  class Node {
    dataset = {};
    classList = {toggle() {}};
    children = [];
    append(...nodes) {this.children.push(...nodes);}
    remove() {table.splice(table.indexOf(this), 1);}
    setAttribute() {}
  }
  const code = {focus() {}};
  const form = {dataset:{canCheck:'1', restoreUrl:'restore', updateUrl:'write'}, elements:{code},
    querySelector:()=>({value:'test'}), closest:s=>s==='[data-dc-check-form]'?form:box};
  const controls = {
    '[data-dc-check-form]':form, '[data-dc-check-pending]':pending, '[data-dc-check-count]':count,
    '[data-dc-check-feedback]':new Node(), '[name=code]':code, '.dc-check-scroll':{},
    '[data-dc-check-empty]':empty, '[data-dc-check-rows]':{querySelector:()=>empty, prepend:fragment=>table.unshift(...fragment.children)},
  };
  const box = {dataset:{}, isConnected:true, querySelector:s=>controls[s], closest:()=>({querySelector:()=>clear})};
  const ui = harness({'[data-dc-stock-check]':box});
  ui.document.createElement = ui.document.createDocumentFragment = ()=>new Node();
  let release;
  const paused = new Promise(resolve=>{release=resolve;});
  const writes = [];
  const receipt = (id,stock) => ({id,customer:'Test',items:[
    {key:'a',code:stock?'SP1':'Khách đặt',checkable:stock,checked:stock},
  ]});
  ui.context.fetch = async (url,{body}) => {
    if (url==='restore') {
      await paused;
      return {ok:true,json:async()=>({receipts:[receipt('OLD',false)]})};
    }
    writes.push(Object.fromEntries(body));
    return {ok:true,json:async()=>({receipt:receipt(body.get('code'),true)})};
  };
  ui.load('dat_coc_stock_check.js');
  ui.load('dat_coc_editor.js');
  for (const id of ['TDC1','TDC2']) {
    code.value=id;
    ui.emit('submit',{target:form, preventDefault() {}});
  }
  ui.window.closeKhblModal();
  assert.deepEqual(ui.triggers, []);
  assert.equal(writes.length,0);
  release();
  await new Promise(setImmediate);
  assert.deepEqual(writes.map(w=>w.code),['TDC1','TDC2']);
  assert.equal(count.textContent,'3 phiếu · 1/1 mã KK đã kiểm');
  assert.equal(table.length,3);
  assert.equal(clear.disabled,false);
  ui.emit('click',{target:{matches:()=>false, closest:s=>s==='[data-dc-check-clear]'?clear:s==='.khbl-modal'?{querySelector:()=>box}:null}});
  await new Promise(setImmediate);
  assert.deepEqual(JSON.parse(writes[2].receipts),['OLD','TDC1','TDC2']);
  assert.deepEqual(JSON.parse(writes[2].items),[{receipt:'TDC1',code:'SP1'},{receipt:'TDC2',code:'SP1'}]);
  assert.equal(table.length,0);
  assert.equal(empty.hidden,false);
  ui.window.closeKhblModal();
  assert.deepEqual(ui.triggers,['close','depositRefresh']);
});
