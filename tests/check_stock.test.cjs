const test = require('node:test');
const assert = require('node:assert/strict');
const {stats, filter, prepare, weight, matrix, reveal} = require('../static/js/check_stock.js');

const products = [
  {code:'1B011123',name:'Bông đính hột',group:'Bông',gold:'610',section:'BÔNG 18K',unit:'chỉ',gross:11550000000,stone:50000000},
  {code:'2B020013',name:'Bông 980',group:'BÔNG',gold:'980',section:'Bông 24k',unit:'chỉ',gross:12500000000,stone:0},
  {code:'KB123456',name:'Bông bạch kim',group:'bông',gold:'BK',section:'BÔNG BK',unit:'g',gross:31230000000,stone:20000000},
  {code:'9S111111',name:'Miếng',group:'SJC',gold:'9999',section:'SJC 9999',unit:'chỉ',gross:100000000000,stone:0}
].map(prepare);
const checked = new Set(['1B011123','9S111111','1B011123']);

test('dấu từ máy khác hiện hoặc che lại đúng mã và cập nhật tìm kiếm', () => {
  const items = products.map(p => prepare({...p, code:''}));
  const verified = new Set(['1B011123']);
  const search = () => filter(items, verified, {q:'1b011123'});
  assert.equal(search().length, 0);
  assert.equal(matrix(items, verified).total.done, 0);
  assert.deepEqual([...reveal(items, {0:'1B011123'})], [items[0]]);
  assert.deepEqual(search(), [items[0]]);
  assert.equal(matrix(items, verified).total.done, 1);
  assert.deepEqual(filter(items,verified,{state:'todo'}), items.slice(1));
  assert.equal(reveal(items, {0:'1B011123'}).size, 0);
  reveal(items, {});
  assert.equal(search().length, 0);
  assert.equal(items[0].code, '');
  assert.equal(matrix(items, verified).total.done, 0);
});

test('chốt phiên hiện và tìm được mã thiếu, giữ nguyên số lượng đã kiểm', () => {
  const items = products.map(p => prepare({...p, code:checked.has(p.code) ? p.code : ''}));
  const missing = () => filter(items, checked, {state:'todo', q:'2b020013'});
  assert.equal(missing().length, 0);
  reveal(items, Object.fromEntries(products.map((p,i) => [i,p.code])));
  assert.deepEqual(missing().map(p => p.code), ['2B020013']);
  assert.deepEqual(filter(items, checked, {state:'todo'}).map(p => p.code), ['2B020013','KB123456']);
  const {total} = matrix(items, checked);
  assert.deepEqual([total.n, total.done, total.n - total.done], [4,2,2]);
});

test('khác chữ hoa thường vẫn chung một nhóm, không cộng gram vào chỉ', () => {
  const {rows,total} = stats(products,checked,'group');
  assert.equal(rows.length,2);
  assert.deepEqual(rows.map(r=>[r.name,r.n,r.done]),[['Bông',3,1],['SJC',1,1]]);
  assert.equal(total.n,4);
  assert.equal(total.done,2);
  assert.equal(weight(total.weights['chỉ'].net),'12,400');
  assert.equal(weight(total.weights.g.net),'3,121');
  assert.equal(weight(rows[0].weights['chỉ'].gross),'2,405');
});

test('lọc chi tiết theo loại, nhóm, quầy, dấu và tìm không dấu', () => {
  const find = f => filter(products,checked,f).map(p=>p.code);
  assert.deepEqual(find({group:'Bông',state:'todo'}),['2B020013','KB123456']);
  assert.deepEqual(find({section:'BÔNG 24K',gold:'980'}),['2B020013']);
  assert.deepEqual(find({group:'Bông',gold:'9999'}),[]);
  assert.deepEqual(find({q:'bong dinh hot'}),['1B011123']);
  assert.deepEqual(find({q:'kb123456',state:'done'}),[]);
  assert.deepEqual(find({q:'kb123456'}),['KB123456']);
});

test('không mất mã qua các góc nhìn hoặc khi kho trống', () => {
  for (const field of ['section','group','gold']) {
    const {rows,total} = stats(products,checked,field);
    assert.equal(rows.reduce((n,r)=>n+r.done,0),checked.size);
    assert.equal(rows.reduce((n,r)=>n+r.n,0),total.n);
    assert.equal(stats([],checked,field).total.n,0);
  }
});

const goldColumns = ['610','980','9999','BK','VT'];
const counts = ({n,done}) => [n,done,n-done];
const stock = [
  ...products,
  prepare({...products[0], code:'1B011124'}),
  prepare({...products[0], code:'1V011125', group:'Vòng'})
];
const marks = new Set([...checked, '1V011125', 'MÃ-NGOÀI-KHO']);

test('ma trận đếm đúng giao điểm và tổng theo nhóm, loại vàng, toàn kho', () => {
  const {columns,rows,total} = matrix(stock, marks);
  assert.deepEqual(columns, goldColumns);
  assert.equal(rows.length, 3);
  const bong = rows.find(r => r.name === 'Bông');
  assert.deepEqual(columns.map(g => counts(bong.cells.get(g))), [
    [2,1,1], [1,0,1], [0,0,0], [1,0,1], [0,0,0]
  ]);
  assert.deepEqual(counts(bong), [4,1,3]);
  assert.deepEqual(columns.map(g => counts(total.cells.get(g))), [
    [3,2,1], [1,0,1], [1,1,0], [1,0,1], [0,0,0]
  ]);
  assert.deepEqual(counts(total), [6,3,3]);
});

test('số trên từng ô và các dòng tổng khớp bộ lọc danh sách kiểm kê', () => {
  const {columns,rows,total} = matrix(stock, marks);
  for (const row of [...rows,total]) {
    const group = row === total ? '' : row.name;
    for (const gold of [...columns,'']) {
      const cell = gold ? row.cells.get(gold) : row;
      const expected = ['', 'done', 'todo'].map(state =>
        filter(stock, marks, {group,gold,state}).length);
      assert.deepEqual(counts(cell), expected, row.name + ' · ' + gold);
    }
  }
});

test('kho trống vẫn có năm cột vàng cùng tổng bằng 0', () => {
  const {columns,rows,total} = matrix([], marks);
  assert.deepEqual(columns, goldColumns);
  assert.deepEqual(rows, []);
  assert.deepEqual(counts(total), [0,0,0]);
  for (const gold of columns) assert.deepEqual(counts(total.cells.get(gold)), [0,0,0]);
});

test('mã vàng mới không làm mất hàng chưa xếp nhóm hay thay đổi thứ tự cột chuẩn', () => {
  const extra = prepare({...products[0], code:'SP01', group:'Chưa xếp nhóm', gold:'750'});
  const {columns,rows,total} = matrix([...products,extra], new Set(['SP01']));
  assert.deepEqual(columns, [...goldColumns,'750']);
  const other = rows.find(row => row.name === 'Chưa xếp nhóm');
  assert.deepEqual(counts(other.cells.get('750')), [1,1,0]);
  assert.deepEqual(counts(total.cells.get('750')), [1,1,0]);
  assert.deepEqual(counts(rows.find(row => row.name === 'Bông').cells.get('750')), [0,0,0]);
  assert.deepEqual(counts(total), [5,1,4]);
  assert.deepEqual(matrix(products,checked).columns, goldColumns);
});
