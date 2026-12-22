const {test} = require('node:test');
const assert = require('node:assert/strict');
const {rankCandidates} = require('../static/js/check_bill_search.js');

test('exact amount matches CardPay, total or CashPay, never negative payouts or a partial sum', () => {
  const rows = [{card:'1800000.000', pay:2000000}, {pay:1800000, card:0},
    {cash:1800000, pay:2000000}, {pay:-1800000, card:-1800000}, {card:900000,cash:900000}];
  const result = rankCandidates(rows, '1800000.00', '18:54');
  assert.deepEqual(result.map(r=>[r.index,r.field]), [[0,'card'],[1,'pay'],[2,'cash']]);
});

test('within equal amount matches, invoice before CK and nearer in time ranks first', () => {
  const rows = [{card:500000,time:'18:00'}, {card:500000,time:'18:53'},
    {card:500000,time:'18:55'}, {pay:500000,time:'18:54'}];
  const result = rankCandidates(rows,500000,'18:54');
  assert.deepEqual(result.map(r=>r.index), [1,0,2,3]);
  assert.match(result[0].reason, /trước CK 1 phút/);
  assert.match(result[2].reason, /sau CK 1 phút/);
});

test('checked invoices remain discoverable but lose ties to unchecked invoices', () => {
  const result = rankCandidates([{card:500000,time:'20:00',checked:'1'},
    {card:500000,time:'20:00',checked:'0'}],500000,'20:06');
  assert.deepEqual(result.map(r=>r.index), [1,0]);
  assert.match(result[1].reason, /đã kiểm phiếu/);
});

test('already bank-matched invoices rank behind an unallocated cash invoice of the same amount', () => {
  const result = rankCandidates([{card:1223000,received:1223000,time:'08:24'},
    {pay:1223000,cash:1223000,card:0,received:0,time:'15:47'}],1223000,'15:57');
  assert.deepEqual(result.map(r=>r.index),[1,0]);
  assert.match(result[1].reason,/CK đã khớp/);
});

test('missing or malformed bank time keeps stable amount ranking without inventing time evidence', () => {
  for (const time of ['', '—','25:66']) {
    const result = rankCandidates([{pay:500000,time:'12:00'}, {pay:500000}],500000,time);
    assert.deepEqual(result.map(r=>r.index),[0,1]);
    assert.equal(result[0].reason,'Trùng tổng tiền');
  }
});

test('invalid amount and no exact match return no candidates', () => {
  for (const amount of [0,-1,'abc',Infinity,'']) assert.deepEqual(rankCandidates([{pay:500000}],amount,'12:00'),[]);
  assert.deepEqual(rankCandidates([{pay:500001}],500000,'12:00'),[]);
});
