const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(`${__dirname}/../biobot/static/quota.js`,'utf8');
const tick=()=>new Promise(setImmediate);
function setup() {
  const classes=new Set(),label={hidden:true,textContent:'',classList:{toggle(name,on){on?classes.add(name):classes.delete(name);}}};
  const documentEvents={},windowEvents={},timers=new Map(),calls=[];let serial=0;
  const state={data:{remaining:0.3,daily_limit:0.5,spent:0.2,credit:0,personal_key:false}};
  const context={document:{hidden:false,getElementById:()=>label,addEventListener:(name,fn)=>documentEvents[name]=fn},
    window:{addEventListener:(name,fn)=>windowEvents[name]=fn},AbortController,
    setTimeout:(fn,delay)=>{timers.set(++serial,{fn,delay});return serial;},clearTimeout:id=>timers.delete(id),
    fetch:async(url,options)=>{calls.push({url,options});if(state.error)throw Error('offline');return {ok:true,json:async()=>state.data};}};
  vm.runInNewContext(source,context);
  return {context,label,classes,state,calls,timers,documentEvents,windowEvents};
}

test('header displays remaining allowance and reserved use, then updates on refresh',async()=>{
  const w=setup();await tick();
  assert.equal(w.label.hidden,false);assert.equal(w.label.textContent,'$0.30 left today');
  assert.match(w.label.title,/used or reserved/);assert.match(w.label.title,/00:00 UTC/);
  assert.equal(w.calls[0].url,'/user/quota');assert.equal(w.calls[0].options.cache,'no-store');
  w.state.data={...w.state.data,remaining:0.625,credit:0.5};
  await w.context.window.refreshUserQuota();
  assert.equal(w.label.textContent,'$0.625 left today');assert.match(w.label.title,/extra credit/);
  w.state.data.remaining=0;await w.context.window.refreshUserQuota();
  assert.equal(w.label.textContent,'$0.00 left today');assert.ok(w.classes.has('is-empty'));
});

test('unlimited quota and personal credentials are distinguished from exhausted quota',async()=>{
  const w=setup();await tick();
  w.state.data.remaining=null;await w.context.window.refreshUserQuota();
  assert.equal(w.label.textContent,'Quota: Unlimited');assert.equal(w.classes.has('is-empty'),false);
  w.state.data.personal_key=true;w.state.data.remaining=0;await w.context.window.refreshUserQuota();
  assert.equal(w.label.textContent,'$0.00 left today');assert.match(w.label.title,/Personal API quota/);
  assert.equal(w.classes.has('is-empty'),true);
  w.state.data.remaining=null;await w.context.window.refreshUserQuota();
  assert.equal(w.label.textContent,'Personal quota: Unlimited');
});

test('background tabs skip polling and focus, visibility and the timer refresh current quota',async()=>{
  const w=setup();await tick();const count=w.calls.length;
  assert.equal([...w.timers.values()].filter(timer=>timer.delay===30000).length,1);
  w.context.document.hidden=true;await w.context.window.refreshUserQuota();assert.equal(w.calls.length,count);
  w.context.document.hidden=false;await w.windowEvents.focus();assert.equal(w.calls.length,count+1);
  await w.documentEvents.visibilitychange();assert.equal(w.calls.length,count+2);
  await [...w.timers.values()].find(timer=>timer.delay===30000).fn();assert.equal(w.calls.length,count+3);
});

test('connection failures do not leave a stale balance and recover without interrupting chat',async()=>{
  const w=setup();await tick();w.state.error=true;
  await w.context.window.refreshUserQuota();assert.equal(w.label.textContent,'Quota unavailable');
  w.state.error=false;w.state.data.remaining=0.1;
  await w.context.window.refreshUserQuota();assert.equal(w.label.textContent,'$0.10 left today');
});

test('overlapping refreshes share one request',async()=>{
  const w=setup();await tick();let finish;
  w.context.fetch=()=>new Promise(resolve=>finish=resolve);
  const first=w.context.window.refreshUserQuota(),second=w.context.window.refreshUserQuota();
  assert.equal(first,second);
  finish({ok:true,json:async()=>w.state.data});await first;
});
