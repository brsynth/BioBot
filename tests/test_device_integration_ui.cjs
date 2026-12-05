const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(`${__dirname}/../biobot/static/device_integration_requests.js`,'utf8');
function setup({error=null}={}) {
  class Element {
    constructor(){this.events={};this.children=[];this.value='';this.textContent='';this.hidden=true;this.valid=true;}
    addEventListener(name,fn){this.events[name]=fn;}
    appendChild(child){this.children.push(child);}
    replaceChildren(){this.children=[];this.textContent='';}
    focus(){this.focused=true;}
    reportValidity(){return this.valid;}
    querySelector(){return get('submit');}
  }
  const elements=new Map(),calls=[];
  const get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
  get('device-integration-csrf').value='csrf';
  const context=vm.createContext({window:{},document:{getElementById:get,createElement:()=>new Element()},
    fetch:async(url,options)=>{
      calls.push({url,options});
      const data=options.method==='POST' ? (error ? {error} : {message:'Request submitted.'})
        : [{device_name:'<img onerror=alert(1)>',status:'pending',review_note:'Review pending'}];
      return {ok:!error,json:async()=>data};
    }});
  vm.runInContext(source,context);
  return {context,get,calls};
}

test('integration controls and history stay hidden until a chosen device is rejected',async()=>{
  const w=setup();
  assert.equal(w.get('device-integration-offer').hidden,true);
  assert.equal(w.get('device-integration-history').hidden,true);
  w.get('device-integration-open').events.click();
  assert.equal(w.get('device-integration-form').hidden,true);
  await w.get('device-integration-form').events.submit({preventDefault(){}});
  assert.equal(w.calls.length,0);
  const html=fs.readFileSync(`${__dirname}/../biobot/templates/index.html`,'utf8');
  assert.match(html,/<details id="device-integration-history"[^>]* hidden>/);
});

test('rejected model opens an editable integration request without sending it',async()=>{
  const w=setup();
  w.context.window.deviceIntegrationRequests.offer('Manufacturer Model 7');
  assert.equal(w.get('device-integration-offer').hidden,false);
  assert.equal(w.get('device-integration-history').hidden,false);
  assert.equal(w.get('device-integration-form').hidden,true);
  assert.equal(w.get('device-integration-name').value,'Manufacturer Model 7');
  w.get('device-integration-open').events.click();
  assert.equal(w.get('device-integration-form').hidden,false);
  assert.equal(w.get('device-integration-name').focused,true);
  assert.equal(w.calls.length,0);
  w.context.window.deviceIntegrationRequests.clear();
  assert.equal(w.get('device-integration-offer').hidden,true);
  assert.equal(w.get('device-integration-history').hidden,true);
});

test('submission sends the explanation and documentation with CSRF and shows own request status',async()=>{
  const w=setup();
  w.context.window.deviceIntegrationRequests.offer('Maker Model7');
  w.get('device-integration-reason').value='Programmable transfers are documented.';
  w.get('device-integration-url').value='https://maker.example/manual';
  await w.get('device-integration-form').events.submit({preventDefault(){}});
  const call=w.calls.find(call=>call.options.method==='POST');
  assert.equal(call.options.headers['X-CSRF-Token'],'csrf');
  assert.deepEqual(JSON.parse(call.options.body),{device_name:'Maker Model7',reason:'Programmable transfers are documented.',reference_url:'https://maker.example/manual'});
  assert.equal(w.get('device-integration-feedback').textContent,'Request submitted.');
  assert.equal(w.get('device-integration-form').hidden,true);
  assert.equal(w.get('submit').disabled,false);
  assert.match(w.get('device-integration-list').children[0].textContent,/<img onerror=alert\(1\)> — Awaiting administrator review/);
});

test('submission errors remain visible and allow retry',async()=>{
  const w=setup({error:'Please explain the capabilities.'});
  w.context.window.deviceIntegrationRequests.offer('Maker Model7');
  w.get('device-integration-form').hidden=false;
  await w.get('device-integration-form').events.submit({preventDefault(){}});
  assert.equal(w.get('device-integration-feedback').textContent,'Please explain the capabilities.');
  assert.equal(w.get('device-integration-form').hidden,false);
  assert.equal(w.get('submit').disabled,false);
});

test('workspace preserves appeal eligibility for immediate and background scope rejections',async()=>{
  const workspace=fs.readFileSync(`${__dirname}/../biobot/static/workspace.js`,'utf8');
  const json=workspace.slice(workspace.indexOf('  async function json('),workspace.indexOf('  const post ='));
  const resolver=workspace.slice(workspace.indexOf('  async function resolveDevice('),workspace.indexOf('  async function chooseDevice('));
  let response={ok:false,json:async()=>({error:'Outside scope',integration_request_allowed:true,integration_device:'Maker Model7'})};
  const context=vm.createContext({fetch:async()=>response,Error,AbortController,setTimeout:fn=>setTimeout(fn,0),clearTimeout});
  vm.runInContext(json+resolver+';globalThis.resolve=resolveDevice;',context);
  const controller=new AbortController();
  await assert.rejects(context.resolve('/devices/validate',{signal:controller.signal},async()=>{}),error=>error.integrationRequestAllowed && error.integrationDevice==='Maker Model7');
  response={ok:true,json:async()=>({catalog_job:'job',status:'excluded',name:'Maker Model7',integration_request_allowed:true,error:'Outside scope'})};
  await assert.rejects(context.resolve('/devices/validate',{signal:controller.signal},async()=>{}),error=>error.integrationRequestAllowed && error.integrationDevice==='Maker Model7');
  response={ok:true,json:async()=>({catalog_job:'job',status:'documentation_unavailable',name:'Maker Model7',error:'Documentation unavailable'})};
  await assert.rejects(context.resolve('/devices/validate',{signal:controller.signal},async()=>{}),error=>error.message==='Documentation unavailable' && !error.integrationRequestAllowed);
  response={ok:false,json:async()=>({error:'Service unavailable'})};
  await assert.rejects(context.resolve('/devices/validate',{signal:controller.signal},async()=>{}),error=>!error.integrationRequestAllowed);
});
