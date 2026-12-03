const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(`${__dirname}/../biobot/static/export_warning.js`,'utf8');

function setup(storage=new Map()) {
  const nodes=new Map();
  const get=id=>{
    if(!nodes.has(id)) nodes.set(id,{events:{},hidden:true,open:false,
      addEventListener(name,fn){this.events[name]=fn;},showModal(){this.open=true;},close(){this.open=false;}});
    return nodes.get(id);
  };
  const context=vm.createContext({window:{},document:{getElementById:get,body:{dataset:{userId:'1'}}},
    localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)}});
  vm.runInContext(source,context);
  return {warning:new context.window.ExportWarning(),get,storage};
}
const job={warning:'Partial CSV export.\nAdd mixing after each pair.\nKeep fresh tips.',download_url:'/protocol/exports/abc/download'};

test('warning requires closing and then retains the exact original message on the deck icon',()=>{
  const w=setup();w.warning.set(job,'chat-a');
  assert.equal(w.get('export-warning-dialog').open,true);
  assert.equal(w.get('export-warning-icon').hidden,true);
  assert.equal(w.get('export-warning-message').textContent,job.warning);
  let prevented=false;
  w.get('export-warning-dialog').events.cancel({preventDefault(){prevented=true;}});
  assert.equal(prevented,true);
  assert.equal(w.get('export-warning-dialog').open,true);
  w.get('export-warning-close').events.click();
  assert.equal(w.get('export-warning-dialog').open,false);
  assert.equal(w.get('export-warning-icon').hidden,false);
  assert.equal(w.get('export-warning-button').title,job.warning);
  assert.equal(w.get('export-warning-tooltip').textContent,job.warning);
  w.get('export-warning-button').events.click();
  assert.equal(w.get('export-warning-dialog').open,true);
});

test('acknowledgement survives reload and stays scoped to the chat, artifact and original warning',()=>{
  const w=setup();w.warning.set(job,'chat-a');w.warning.close();
  const next=setup(w.storage);next.warning.set(job,'chat-a');
  assert.equal(next.get('export-warning-dialog').open,false);
  assert.equal(next.get('export-warning-icon').hidden,false);
  next.warning.set(job,'chat-b');assert.equal(next.get('export-warning-dialog').open,true);
  next.warning.close();next.warning.set({...job,warning:'A different limitation'},'chat-b');
  assert.equal(next.get('export-warning-dialog').open,true);
  next.warning.set(null,'chat-b');
  assert.equal(next.get('export-warning-dialog').open,false);
  assert.equal(next.get('export-warning-icon').hidden,true);
});

test('warning content is literal text rather than executable markup',()=>{
  const w=setup();const warning='<img src=x onerror=alert(1)>\nNeeds manual setup';
  w.warning.set({...job,warning},'chat-a');
  assert.equal(w.get('export-warning-message').textContent,warning);
  assert.equal(w.get('export-warning-message').innerHTML,undefined);
});
