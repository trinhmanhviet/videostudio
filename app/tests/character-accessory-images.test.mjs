import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../static/characters.html', import.meta.url), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function editor() {
  const elements = new Map();
  const element = () => ({value: '', style: {}, classList: {add(){}, remove(){}, toggle(){}},
    children: [], addEventListener(){}, appendChild(child){this.children.push(child);}});
  const context = vm.createContext({
    document: {
      documentElement: element(),
      querySelector(selector) {
        if (!elements.has(selector)) elements.set(selector, element());
        return elements.get(selector);
      },
      querySelectorAll: () => [], createElement: element,
    },
    window: {location: {search: ''}, addEventListener(){}},
    URLSearchParams, setTimeout(){},
    // Initial loadData is kept pending; each test supplies its upload response.
    fetch: () => new Promise(() => {}),
  });
  vm.runInContext(script, context);
  vm.runInContext(`
    currentChar = {id: 'bo', acc: [{id: 'rau_quai_non', dx: -12, dy: -3, scale: 1.17, rotation: 7}]};
    selectedAccIndex = 0;
    catalog.accessories = [{id: 'rau_quai_non', file: 'face/rau_quai_non.png', size: [379, 267]}];
    renderPuppet = function() {};
  `, context);
  return {context, elements, run: code => vm.runInContext(code, context)};
}

const file = {size: 2, arrayBuffer: async () => new Uint8Array([1, 2]).buffer};
const variant = {id: 'rau_quai_non_edit_fixture', file: 'custom/edited.png', size: [379, 267]};

test('selected accessory offers PNG download, upload, and explicit save instructions', () => {
  const {run, elements} = editor();
  run('renderAccStack()');
  const card = elements.get('#accStackContainer').children[0].innerHTML;
  assert.match(card, /href="\/api\/characters\/accessories\/rau_quai_non\/image" download/);
  assert.match(card, /type="file" accept="image\/png,.png"/);
  assert.match(card, /uploadAccImage\(0, this.files\[0\]\)/);
  assert.match(card, /379 × 267/);
  assert.match(card, /Lưu nhân vật/);
});

test('upload changes only draft accessory ID, preserves offsets, and does not save roster', async () => {
  const {context, run, elements} = editor();
  const calls = [];
  context.fetch = async (url, options) => {
    calls.push({url, options});
    return {ok: true, json: async () => ({accessory: variant})};
  };
  await context.window.uploadAccImage(0, file);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/api/characters/accessories/rau_quai_non/image');
  assert.equal(calls[0].options.headers['Content-Type'], 'image/png');
  assert.deepEqual(JSON.parse(run('JSON.stringify(currentChar.acc[0])')),
    {id: variant.id, dx: -12, dy: -3, scale: 1.17, rotation: 7});
  assert.equal(run('catalog.accessories.length'), 2);
  assert.equal(elements.get('#btnSaveChar').disabled, false);
  assert.equal(elements.get('#toast').textContent, 'Ảnh mới đã nạp, bấm Lưu nhân vật');
});

test('legacy string accessory keeps acc_offsets when replaced by uploaded variant', async () => {
  const {context, run} = editor();
  run(`currentChar.acc = ['rau_quai_non'];
       currentChar.acc_offsets = {rau_quai_non: {dx: -12, scale: 1.17}};`);
  context.fetch = async () => ({ok: true, json: async () => ({accessory: variant})});
  await context.window.uploadAccImage(0, file);
  assert.deepEqual(JSON.parse(run('JSON.stringify(currentChar.acc[0])')),
    {id: variant.id, dx: -12, scale: 1.17});
});

test('switching character during upload never changes the new character', async () => {
  const {context, run, elements} = editor();
  let finish;
  let started;
  const requested = new Promise(resolve => {started = resolve;});
  context.fetch = () => new Promise(resolve => {finish = resolve; started();});
  const upload = context.window.uploadAccImage(0, file);
  await requested;
  assert.equal(elements.get('#btnSaveChar').disabled, true);
  run(`currentChar = {id: 'toi', acc: ['toc_hui_cua']};`);
  finish({ok: true, json: async () => ({accessory: variant})});
  await upload;
  assert.equal(run('currentChar.acc[0]'), 'toc_hui_cua');
  assert.equal(run('catalog.accessories.length'), 2);
  assert.equal(elements.get('#btnSaveChar').disabled, false);
});

test('rejected upload leaves draft untouched and re-enables save', async () => {
  const {context, run, elements} = editor();
  context.fetch = async () => ({ok: false, json: async () => ({detail: 'PNG phải giữ nền trong suốt'})});
  await context.window.uploadAccImage(0, file);
  assert.equal(run('currentChar.acc[0].id'), 'rau_quai_non');
  assert.equal(run('catalog.accessories.length'), 1);
  assert.equal(elements.get('#btnSaveChar').disabled, false);
  assert.equal(elements.get('#toast').textContent, 'PNG phải giữ nền trong suốt');
});

test('dragging accessory sliders updates values in place without rebuilding slider DOM', () => {
  const {context, run, elements} = editor();
  run('renderAccStack()');
  const container = elements.get('#accStackContainer');
  const beforeCard = container.children[0];
  context.window.updateAccOffset(0, 'dx', '25.5');
  context.window.updateAccOffset(0, 'scale', '1.4');
  assert.equal(container.children.length, 1);
  assert.equal(container.children[0], beforeCard);
  assert.equal(run('currentChar.acc[0].dx'), 25.5);
  assert.equal(run('currentChar.acc[0].scale'), 1.4);
  assert.equal(elements.get('#accVal_0_dx').textContent, '25.5 px');
  assert.equal(elements.get('#accVal_0_scale').textContent, '1.40x');
});
