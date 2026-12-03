const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(`${__dirname}/../biobot/static/workspace.js`, 'utf8');
function handler(id, approve) {
  const calls = [];
  const prefix = `document.getElementById("${id}")`;
  const start = source.indexOf(prefix + (id === 'deck-restore-default-btn' ? '?.' : '.') + 'addEventListener("click", async () => {');
  assert.ok(start >= 0);
  const script = source.slice(start, source.indexOf('\n  });', start) + 6);
  let callback;
  vm.runInNewContext(script, {
    document:{getElementById:()=>({addEventListener:(_event, fn)=>callback=fn})},
    activeItem:()=>({id:'protocol',type:'protocol'}),
    selectedDevice:'robot', isTyping:false, libraryProtocol:null, restoringDeck:false, deviceRequest:null,
    confirm:()=>approve,
    chooseDevice:async device=>{calls.push(['choose', device]); return {};},
    rememberDeck:async()=>{calls.push(['save']); return true;},
    showNotice:()=>{}, json:async(url,options)=>calls.push([url,options.method]),
    refreshProtocols:async()=>calls.push(['refresh']),
  });
  return {callback, calls};
}
test('canceling default restoration leaves the private deck and device intact', async()=>{
  const w = handler('deck-restore-default-btn', false);
  await w.callback();
  assert.deepEqual(w.calls, []);
});
test('confirmed default restoration saves the replacement only after loading it', async()=>{
  const w = handler('deck-restore-default-btn', true);
  await w.callback();
  assert.deepEqual(w.calls, [['choose','robot'],['save']]);
});
test('canceling protocol removal leaves the saved protocol intact', async()=>{
  const w = handler('deck-name-trash', false);
  await w.callback();
  assert.deepEqual(w.calls, []);
});

test('canceling protocol removal from the sidebar keeps its row and sends no request', async()=>{
  const start = source.indexOf('control.addEventListener("click", async () => {');
  const script = source.slice(start, source.indexOf('\n        });', start) + 12);
  let callback;
  const control = {disabled:false, addEventListener:(_event, fn)=>callback=fn};
  const calls = [];
  vm.runInNewContext(script, {control, action:'Remove',confirm:()=>false,
    json:async(...args)=>calls.push(args)});
  await callback();
  assert.equal(control.disabled, false);
  assert.deepEqual(calls, []);
});
