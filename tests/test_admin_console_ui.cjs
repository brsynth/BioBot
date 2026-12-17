const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(`${__dirname}/../biobot/static/admin_console.js`, 'utf8');
const tick = () => new Promise(setImmediate);

function setup({users = [{id:1,first_name:'First',email:'admin@example.test',admin_status:'approved'}], devices = [], integrationRequests = [], models = null, catalog = {status:'complete', counts:{}},
                survey = {users:[],questions:[],tracking_started_at:'2026-12-02T12:00:00Z'}} = {}) {
  class Element {
    constructor(tag='div') {this.tagName=tag;this.children=[];this.events={};this.attributes={};this.value='';this.dataset={};this.textContent='';
      this.classList={toggle(){}};}
    append(...nodes) {for(const node of nodes)this.appendChild(node);}
    appendChild(node) {node.remove();this.children.push(node);node.parentElement=this;if(this.tagName==='select'&&node.selected)this.value=node.value;}
    replaceChildren(...nodes) {for(const child of this.children)child.parentElement=null;this.children=[];this.append(...nodes);}
    remove() {if(this.parentElement){const parent=this.parentElement;parent.children.splice(parent.children.indexOf(this),1);this.parentElement=null;}}
    reportValidity() {return true;}
    contains(node) {return this===node || this.children.some(child=>child.contains(node));}
    addEventListener(name,fn) {this.events[name]=fn;}
    setAttribute(key,value) {this.attributes[key]=value;}
    querySelectorAll(tag) {return this.children.flatMap(child=>[...(child.tagName===tag?[child]:[]),...child.querySelectorAll(tag)]);}
  }
  const elements=new Map();
  const get=id=>{if(!elements.has(id)) elements.set(id,new Element());return elements.get(id);};
  get('admin-csrf-token').value='csrf';
  get('admin-panel-devices').append(get('admin-devices'),get('admin-device-deck'));
  const timers=new Map(), calls=[];
  let serial=0;
  const state={devices,integrationRequests,models,survey,defaultQuota:0.5,studentSurvey:{users:[],questions:[],tracking_started_at:'2026-12-02T12:00:00Z'},
    studentRun:{protocol:'{"program":[]}',code:'print("Student script")',generated_at:'2026-12-02T12:00:00Z'},modelError:false};
  const context=vm.createContext({document:{getElementById:get,createElement:tag=>new Element(tag),body:{dataset:{userId:'1'}}},window:{},AbortController,
    Option:class extends Element {constructor(text,value,defaultSelected,selected){super('option');this.textContent=text;this.value=value;this.selected=selected;}},
    setTimeout:fn=>{timers.set(++serial,fn);return serial;},clearTimeout:id=>timers.delete(id),
    fetch:async(url,options)=>{
      calls.push({url,options});
      let data=url==='/admin/users' ? users : state.devices;
      if(url==='/admin/users/default-quota') {
        if(options.method==='PATCH') {
          const body=JSON.parse(options.body); state.defaultQuota=body.daily_api_limit;
          for(const user of users) if(body.apply_to_all || user.uses_default_quota) {
            user.daily_api_limit=state.defaultQuota; user.uses_default_quota=true;
          }
        }
        data={daily_api_limit:state.defaultQuota};
      }
      if(url==='/devices/catalog') data=catalog;
      if(url==='/admin/devices/integration-requests') data=state.integrationRequests;
      if(url==='/admin/survey') data=state.survey;
      if(url==='/admin/survey?kind=student') data=state.studentSurvey;
      if(/^\/admin\/survey\/\d+\/run$/.test(url)) data=state.studentRun;
      if (/^\/admin\/users\/\d+$/.test(url) && options.method === 'PATCH') {
        Object.assign(users.find(user => String(user.id) === url.split('/').at(-1)), JSON.parse(options.body));
        data = {ok:true};
      }
      if (/^\/admin\/users\/\d+\/recharge$/.test(url) && options.method === 'POST') {
        const user=users.find(user=>String(user.id)===url.split('/')[3]);
        user.daily_api_credit=(user.daily_api_credit||0)+JSON.parse(options.body).amount;
        data={success:true,message:'Quota recharged until 00:00 UTC.'};
      }
      if(url==='/admin/models') {
        if(options.method==='PATCH'&&!state.modelError) {
          const body=JSON.parse(options.body);
          for(const role of state.models.roles) {
            if(body[role.role]) {role.model=body[role.role];role.is_configured=true;}
            if(body.updates?.[role.role]) role.auto_update=body.updates[role.role];
          }
        }
        data=state.modelError ? {error:'Unable to save model settings'} : state.models;
      }
      if(data==='pending') return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true}));
      return {ok:!data.error,json:async()=>data};
    }});
  vm.runInContext(source,context);
  const text=node=>node.textContent+' '+node.children.map(text).join(' ');
  return {context,get,timers,calls,state,text};
}

test('Devices shows persisted discovery and update dates when administration opens',async()=>{
  const {context,get}=setup({catalog:{status:'complete',counts:{ready:3},history:{
    'liquid-handler-discovery':{attempted_at:'2026-12-03T10:00:00Z',completed_at:'2026-12-03T11:00:00Z'},
    'liquid-handler-catalog':{attempted_at:'2026-12-01T10:00:00Z'}
  }}});
  await context.window.adminConsole.open();
  const progress=get('admin-catalog-progress').textContent;
  assert.match(progress,/3 ready/);
  assert.match(progress,/Last discovery attempt:/);
  assert.match(progress,/Last discovery completed:/);
  assert.match(progress,/Last profile update attempt:/);
  assert.doesNotMatch(progress,/never recorded/);
});

test('Survey tab loads per-user milestones and answers on demand and filters by identity',async()=>{
  const stamp='2026-12-02T12:34:56+00:00';
  const w=setup({survey:{tracking_started_at:stamp,questions:[{id:'role',page:'About you',text:'Your role?'}],users:[
    {id:1,first_name:'Alice',email:'alice@example.test',survey_submitted_at:stamp,first_protocol_generated_at:stamp,
     first_protocol_downloaded_at:stamp,first_protocol_saved_at:stamp,answers:[{question_id:'role',answer:'<img src=x onerror=alert(1)>'}]},
    {id:2,first_name:'Bob',email:'bob@example.test',answers:[]}
  ]}});
  await w.context.window.adminConsole.open();
  assert.equal(w.calls.some(call=>call.url==='/admin/survey'),false);
  w.get('admin-tab-survey').events.click();await tick();
  assert.equal(w.get('admin-panel-survey').hidden,false);
  assert.equal(w.get('admin-panel-users').hidden,true);
  const table=w.get('admin-survey').children[0],body=table.children.at(-1);
  assert.equal(body.children.length,2);
  assert.equal(body.children[0].children.length,5);
  for(const cell of body.children[0].children.slice(1)) assert.equal(cell.children[0].dateTime,stamp);
  assert.match(w.text(table),/About you · Your role\?/);
  assert.match(w.text(table),/<img src=x onerror=alert\(1\)>/);
  assert.equal(w.text(table).includes('Not recorded'),true);
  assert.match(w.get('admin-survey-note').textContent,/Generate code completed/);
  w.get('admin-survey-search').value='BOB@';w.get('admin-survey-search').events.input();
  assert.match(w.text(w.get('admin-survey')),/Bob/);
  assert.doesNotMatch(w.text(w.get('admin-survey')),/Alice/);
});

test('Survey request failure offers retry without hiding other admin data',async()=>{
  const w=setup({survey:{error:'Survey temporarily unavailable'}});
  await w.context.window.adminConsole.open();
  w.context.window.adminConsole.selectTab('survey');await tick();
  assert.match(w.text(w.get('admin-survey')),/temporarily unavailable/);
  assert.match(w.text(w.get('admin-users')),/First/);
  w.state.survey={users:[],questions:[],tracking_started_at:'2026-12-02T12:00:00Z'};
  await w.get('admin-survey').children[1].events.click();
  assert.match(w.text(w.get('admin-survey')),/No matching users/);
  assert.equal(w.get('admin-survey').attributes['aria-busy'],'false');
});

test('survey results display assigned tasks and load linked scripts on demand',async()=>{
  const w=setup({survey:{tracking_started_at:'2026-12-02T12:00:00Z',questions:[],users:[
    {id:2,first_name:'Participant',email:'participant@example.test',answers:[],linked_run:{protocol_hash:'own-run'},
     tasks:[{id:'current',text:'Transfer 80 µL to B3 and B4.',active:true,assigned_at:'2026-12-02T12:00:00Z'},
       {id:'old',text:'Transfer 40 µL to C1.',active:false,assigned_at:'2026-12-01T12:00:00Z',answers:{comments:'Earlier feedback'}}]}]}});
  w.context.window.adminConsole.selectTab('survey');await tick();
  assert.match(w.text(w.get('admin-survey')),/Survey results per user/);
  assert.match(w.text(w.get('admin-survey')),/Assigned task/);
  assert.match(w.text(w.get('admin-survey')),/Transfer 80 µL to B3 and B4/);
  assert.match(w.text(w.get('admin-survey')),/Previous task/);
  assert.match(w.text(w.get('admin-survey')),/Earlier feedback/);
  assert.match(w.text(w.get('admin-survey')),/Linked to a script generated by this account/);
  assert.equal(w.calls.some(call=>call.url==='/admin/survey/2/run'),false);
  const find=node=>node.tagName==='button'&&node.textContent==='View linked script' ? node
    : node.children.map(find).find(Boolean);
  await find(w.get('admin-survey')).events.click();
  assert.match(w.text(w.get('admin-survey')),/Student script/);
  assert.match(w.text(w.get('admin-survey')),/Protocol definition/);
});

test('users display even when the device request hangs; timeout offers retry',async()=>{
  const w=setup({devices:'pending'});
  const opening=w.context.window.adminConsole.open();
  await tick();
  assert.match(w.text(w.get('admin-users')),/First/);
  assert.match(w.text(w.get('admin-devices')),/Loading devices/);
  assert.equal(w.timers.size,1);
  [...w.timers.values()][0]();
  await opening;
  assert.match(w.text(w.get('admin-devices')),/timed out/);
  assert.match(w.text(w.get('admin-devices')),/Retry devices/);
  assert.doesNotMatch(w.get('admin-feedback').textContent,/Loading administration/);
  assert.equal(w.get('admin-devices').attributes['aria-busy'],'false');
  w.state.devices=[];
  await w.get('admin-devices').children[1].events.click();
  assert.match(w.text(w.get('admin-devices')),/No matching devices/);
  assert.equal(w.get('admin-feedback').textContent,'');
});

test('a failed user request does not hide the available device records',async()=>{
  const w=setup({users:{error:'Users are temporarily unavailable'},devices:[{key:'device',device_id:'device',device_name:'Saved instrument',status:'ready',features:['measurement'],constraints:[]}]});
  await w.context.window.adminConsole.open();
  assert.match(w.text(w.get('admin-users')),/Users are temporarily unavailable/);
  assert.match(w.text(w.get('admin-devices')),/Saved instrument/);
  assert.match(w.text(w.get('admin-devices')),/measurement/);
  assert.equal(w.get('admin-users').attributes['aria-busy'],'false');
});

test('successful administration clears loading and sends requests with abort signals',async()=>{
  const w=setup();
  await w.context.window.adminConsole.open();
  assert.equal(w.get('admin-feedback').textContent,'');
  assert.equal(w.timers.size,0);
  assert.match(w.text(w.get('admin-users')),/admin@example.test/);
  for(const {options} of w.calls) {
    assert.ok(options.signal);
    assert.equal(options.headers['X-CSRF-Token'],'csrf');
  }
});

test('search filters the flat device list and highlights literal device text',async()=>{
  const w=setup({devices:[
    {key:'a',device_id:'a',device_name:'Scope [X]',status:'ready',categories:['Imaging'],features:['fluorescence']},
    {key:'b',device_id:'b',device_name:'Pipette',status:'ready',categories:['Liquid handling']}
  ]});
  await w.context.window.adminConsole.open();
  w.get('admin-device-search').value='[X]';w.get('admin-device-search').events.input();
  assert.equal(w.get('admin-devices').children.length,1);
  const title=w.get('admin-devices').children[0].children[0];
  assert.equal(title.children.find(child=>child.tagName==='mark').textContent,'[X]');
  w.get('admin-device-search').value='FLUORESCENCE';w.get('admin-device-search').events.input();
  assert.equal(w.get('admin-devices').children.length,1);
  assert.match(w.get('admin-device-results').textContent,/1 of 2/);
  w.get('admin-device-search').value='missing';w.get('admin-device-search').events.input();
  assert.match(w.text(w.get('admin-devices')),/No matching devices/);
  w.get('admin-device-search-reset').events.click();
  assert.equal(w.get('admin-devices').children.length,2);
});

for (const resetId of ['admin-reset-db']) test(`${resetId} requires confirmation and starts the same protected rebuild`,async()=>{
  const w=setup();await w.context.window.adminConsole.open();
  const before=w.calls.length;
  w.context.confirm=()=>false;
  await w.get(resetId).events.click();
  assert.equal(w.calls.length,before);
  const requests=[];
  w.context.confirm=()=>true;
  w.context.fetch=async(url,options)=>{
    requests.push({url,options});
    return {ok:true,json:async()=>url==='/admin/devices/reset' ? {message:'Rebuild started'} :
      url==='/devices/catalog' ? {status:'complete',counts:{ready:3}} : []};
  };
  await w.get(resetId).events.click();
  const reset=requests.find(call=>call.url==='/admin/devices/reset');
  assert.equal(reset.options.method,'POST');
  assert.deepEqual(JSON.parse(reset.options.body),{confirm:'RESET DB'});
  assert.equal(reset.options.headers['X-CSRF-Token'],'csrf');
  assert.match(w.get('admin-catalog-progress').textContent,/3 ready/);
  assert.equal(w.get('admin-reset-db').disabled,false);
});

for (const updateId of ['admin-update-db']) test(`${updateId} checks online without resetting the database`,async()=>{
  const w=setup();await w.context.window.adminConsole.open();
  const requests=[];
  w.context.fetch=async(url,options)=>{
    requests.push({url,options});
    return {ok:true,json:async()=>url==='/admin/devices/update' ? {message:'Checking online'} :
      url==='/devices/catalog' ? {status:'complete',counts:{ready:3},updating:0,update_errors:1} : []};
  };
  await w.get(updateId).events.click();
  const update=requests.find(call=>call.url==='/admin/devices/update');
  assert.equal(update.options.method,'POST');
  assert.equal(update.options.headers['X-CSRF-Token'],'csrf');
  assert.equal(requests.some(call=>call.url==='/admin/devices/reset'),false);
  assert.match(w.get('admin-catalog-progress').textContent,/1 need retry/);
  assert.equal(w.get('admin-update-db').disabled,false);
});

test('editor buttons expose pressed states and preserve device drafts when hidden and shown',async()=>{
  const w=setup({devices:[{key:'a',device_id:'a',device_name:'Instrument A',status:'ready',categories:['Liquid handling']}]});
  await w.context.window.adminConsole.open();
  let detailReads=0;
  w.context.fetch=async()=>{detailReads++;return {ok:true,json:async()=>({profile:{features:['Pipetting'],categories:['Liquid handling'],constraints:[]}})};};
  let deckOpen=false;
  w.context.window.adminDeckEditor={toggle:async()=>{deckOpen=!deckOpen;},isOpen:()=>deckOpen};
  const row=w.get('admin-devices').children[0];
  const edit=row.children.find(child=>child.textContent==='Edit device');
  const deck=row.children.find(child=>child.textContent==='Edit deck');
  assert.equal(edit.attributes['aria-pressed'],'false');assert.equal(deck.attributes['aria-pressed'],'false');
  await edit.events.click();
  const form=row.children.find(child=>child.className==='admin-editor');
  assert.equal(edit.attributes['aria-pressed'],'true');assert.equal(form.hidden,false);
  const input=form.children[0].children[0];input.value='Draft feature';
  await edit.events.click();
  assert.equal(edit.attributes['aria-pressed'],'false');assert.equal(form.hidden,true);
  await edit.events.click();
  assert.equal(edit.attributes['aria-pressed'],'true');assert.equal(input.value,'Draft feature');assert.equal(detailReads,1);
  const currentButton=name=>w.get('admin-devices').children[0].children.find(child=>child.textContent===name);
  await deck.events.click();assert.equal(currentButton('Edit deck').attributes['aria-pressed'],'true');
  assert.equal(w.get('admin-device-deck').parentElement,w.get('admin-devices').children[0]);
  await currentButton('Edit deck').events.click();assert.equal(currentButton('Edit deck').attributes['aria-pressed'],'false');
  assert.equal(currentButton('Edit device').attributes['aria-pressed'],'true');
  assert.equal(input.value,'Draft feature');
});

test('opening a deck from the full list mounts it inside the selected card and survives refresh',async()=>{
  const w=setup({devices:[
    {key:'a',device_id:'a',device_name:'Instrument A',status:'ready',categories:['Liquid handling']},
    {key:'b',device_id:'b',device_name:'Instrument B',status:'ready',categories:['Liquid handling']}
  ]});
  await w.context.window.adminConsole.open();
  const panel=w.get('admin-device-deck');let openKey=null;
  w.context.window.adminDeckEditor={toggle:async key=>{openKey=openKey===key ? null : key;panel.hidden=!openKey;return true;},isOpen:key=>key===openKey};
  const first=w.get('admin-devices').children[0];
  const toggle=first.children.find(child=>child.textContent==='Edit deck');
  await toggle.events.click();
  assert.equal(w.get('admin-devices').children.length,2);
  await toggle.events.click();
  assert.equal(w.get('admin-devices').children.length,2);
  assert.equal(panel.hidden,true);
  await toggle.events.click();
  assert.equal(panel.parentElement,w.get('admin-devices').children[0]);
  assert.equal(panel.hidden,false);
  await w.context.window.adminConsole.open();
  assert.equal(panel.parentElement,w.get('admin-devices').children[0]);
  assert.equal(panel.hidden,false);
});

test('deck toggles preserve the search on the flat device list',async()=>{
  const w=setup({devices:[
    {key:'a',device_id:'a',device_name:'Instrument A',status:'ready',categories:['Liquid handling']},
    {key:'b',device_id:'b',device_name:'Instrument B',status:'ready',categories:['Imaging']}
  ]});
  await w.context.window.adminConsole.open();
  const search=w.get('admin-device-search');search.value='Instrument A';search.events.input();
  let open=false;
  w.context.window.adminDeckEditor={toggle:async()=>{open=!open;return true;},isOpen:()=>open};
  const toggle=w.get('admin-devices').children[0].children.find(child=>child.textContent==='Edit deck');
  await toggle.events.click();await toggle.events.click();
  assert.equal(w.get('admin-devices').children.length,1);
  assert.equal(search.value,'Instrument A');
  search.value='';search.events.input();
  assert.equal(w.get('admin-devices').children.length,2);
});

test('model update policies show per task and persist independently of manual selection',async()=>{
  const w=setup({models:{roles:[
    {role:'documentation',label:'Documentation model',detail:'Finding documentation',model:'gpt-6.2-sol',default:'gpt-6.2-sol',model_class:'sol',auto_update:'off'},
    {role:'light',label:'Light model',detail:'Classification',model:'gpt-4o-mini',default:'gpt-4o-mini',model_class:'mini',auto_update:'off'}
  ],catalog:{models:[]}}});
  w.context.window.adminConsole.selectTab('models');
  await tick();
  const find=(node,label)=>node.attributes['aria-label']===label ? node : node.children.map(child=>find(child,label)).find(Boolean);
  let policy=find(w.get('admin-models'),'Documentation model automatic updates');
  assert.equal(policy.value,'off');
  assert.deepEqual(policy.children.map(option=>option.value),['off','cheaper','always']);
  assert.match(w.text(w.get('admin-models')),/Model class: sol/);
  policy.value='cheaper';
  await policy.events.change();
  const request=w.calls.find(call=>call.options.method==='PATCH');
  assert.deepEqual(JSON.parse(request.options.body),{updates:{documentation:'cheaper'}});
  assert.equal(find(w.get('admin-models'),'Documentation model automatic updates').value,'cheaper');
  assert.equal(find(w.get('admin-models'),'Light model automatic updates').value,'off');
  assert.equal(w.state.models.roles[0].model,'gpt-6.2-sol');
  policy=find(w.get('admin-models'),'Documentation model automatic updates');
  w.state.modelError=true;
  policy.value='always';
  await policy.events.change();
  assert.equal(policy.value,'cheaper');
  assert.match(w.get('admin-feedback').textContent,/Unable to save/);
});

test('model cards preserve selected older model and show exactly one role-specific recommendation',async()=>{
  const w=setup({models:{roles:[
    {role:'main',label:'Main model',model:'gpt-5.4',is_configured:true,default:'gpt-6.2-sol',
      choices:['gpt-6.2-sol','gpt-6-luna','gpt-6-astra'],recommended_model:'gpt-6.2-sol'},
    {role:'documentation',label:'Documentation model',model:'gpt-6-luna',default:'gpt-6-luna',
      choices:['gpt-6.2-sol','gpt-6-luna','gpt-6-astra'],recommended_model:'gpt-6-luna'}
  ],catalog:{models:[
    {id:'gpt-5.4',released_at:'2026-03-05'},
    {id:'gpt-6.2-sol',released_at:'2026-10-01'},
    {id:'gpt-6-luna',released_at:'2026-09-01'},
    {id:'gpt-6-astra',released_at:'2026-09-01'},
    {id:'gpt-6-healthcare',released_at:'2026-11-01'}
  ]}}});
  w.context.window.adminConsole.selectTab('models');await tick();
  const cards=label=>w.get('admin-models').children.find(child=>child.children[0]?.textContent===label)
    .querySelectorAll('button');
  const selected=buttons=>buttons.filter(button=>button.attributes['aria-pressed']==='true');
  const recommended=buttons=>buttons.filter(button=>w.text(button).includes('Recommended'));
  const main=cards('Main model');
  assert.deepEqual(main.map(button=>button.children[0].textContent),[
    'gpt-6.2-sol','gpt-6-luna','gpt-6-astra','gpt-5.4'
  ]);
  assert.equal(selected(main).length,1);
  assert.match(w.text(selected(main)[0]),/gpt-5.4.*Configured/);
  assert.equal(recommended(main).length,1);
  assert.match(w.text(recommended(main)[0]),/gpt-6.2-sol/);
  const doc=cards('Documentation model');
  assert.equal(recommended(doc).length,1);
  assert.equal(recommended(doc)[0],selected(doc)[0]);
  assert.match(w.text(selected(doc)[0]),/In use/);
  for(const choice of [...main,...doc]) assert.doesNotMatch(w.text(choice), /default/i);
  await main[1].events.click();
  assert.deepEqual(JSON.parse(w.calls.find(call=>call.options.method==='PATCH').options.body),{main:'gpt-6-luna'});
  assert.match(w.text(selected(cards('Main model'))[0]),/gpt-6-luna/);
  assert.match(w.text(recommended(cards('Main model'))[0]),/gpt-6.2-sol/);
  await selected(cards('Documentation model'))[0].events.click();
  assert.match(w.text(selected(cards('Documentation model'))[0]),/Configured/);
});

test('model cards show provisional recommended badge when catalog metadata is incomplete',async()=>{
  const w=setup({models:{roles:[{role:'main',label:'Main model',model:'gpt-5.4',is_configured:true,
    choices:['gpt-6-sol','gpt-6-luna'],recommended_model:'gpt-6-sol',recommendation_basis:'relative_price'}],
    descriptions:{'gpt-6-sol':'Strong at coding and multi-step workflows.', 'gpt-6-luna':'Efficient for focused tasks.'},
    catalog:{models:[]}}});
  w.context.window.adminConsole.selectTab('models');await tick();
  const choices=w.get('admin-models').querySelectorAll('button');
  const recommended=choices.filter(button=>w.text(button).includes('Recommended'));
  assert.equal(recommended.length,1);
  assert.match(w.text(recommended[0]),/gpt-6-sol/);
  assert.match(w.text(recommended[0]),/Strong at coding and multi-step workflows/);
  assert.match(w.text(choices.find(button=>w.text(button).includes('gpt-6-luna'))), /Efficient for focused tasks/);
  assert.doesNotMatch(w.text(recommended[0]),/Provisional:/);
  const badge=recommended[0].children.flatMap(child=>child.children).find(child=>child.textContent==='Recommended');
  assert.match(badge.title,/Provisional: estimated tier from relative token prices/);
  assert.equal(recommended[0].attributes['aria-pressed'],'false');
});

test('Users tab saves separate zero and unlimited daily allowances', async () => {
  const users = [{id:1, first_name:'First', email:'first@example.test', daily_api_limit:0.5},
    {id:2, first_name:'Second', email:'second@example.test', daily_api_limit:null}];
  const w = setup({users});
  await w.context.window.adminConsole.open();
  const flatten = root => [root, ...root.children.flatMap(flatten)];
  for (const [index, unlimited, expected] of [[0,false,0], [1,true,null]]) {
    const row = w.get('admin-users').children[index];
    await flatten(row).find(item => item.textContent === 'Edit user').events.click();
    const controls = flatten(row);
    const amount = controls.find(item => item.type === 'number');
    const checkbox = controls.find(item => item.attributes['aria-label'] === 'Unlimited daily allowance');
    amount.value = '0'; checkbox.checked = unlimited; checkbox.events.change();
    assert.equal(amount.disabled, unlimited);
    await controls.find(item => item.textContent === 'Save changes').events.click();
    const call = w.calls.filter(call => call.url === `/admin/users/${index+1}` && call.options.method === 'PATCH').at(-1);
    assert.equal(JSON.parse(call.options.body).daily_api_limit, expected);
  }
  assert.equal(users[0].daily_api_limit, 0);
  assert.equal(users[1].daily_api_limit, null);
  assert.match(w.text(w.get('admin-users')), /Unlimited/);
  assert.doesNotMatch(w.text(w.get('admin-models')), /Daily allowance/);
});


test('Devices tab automatically adds discoveries and preserves search and editor drafts',async()=>{
  const first={key:'a',device_id:'a',device_name:'Instrument A',status:'ready',features:['Pipetting']};
  const w=setup({devices:[first]});
  await w.context.window.adminConsole.open();
  w.context.window.adminConsole.selectTab('devices');
  assert.equal(w.timers.size,1);
  const poll=async()=>{
    const [id,callback]=[...w.timers.entries()][0];w.timers.delete(id);await callback();
  };
  const row=w.get('admin-devices').children[0];
  await poll();
  assert.equal(w.get('admin-devices').children[0],row,'unchanged responses leave the live DOM in place');
  const originalFetch=w.context.fetch;
  w.context.fetch=async(url,options)=>url==='/admin/devices/a'
    ? {ok:true,json:async()=>({profile:{features:['Pipetting'],constraints:[]}})} : originalFetch(url,options);
  await row.children.find(child=>child.textContent==='Edit device').events.click();
  const form=row.children.find(child=>child.className==='admin-editor');
  form.children[0].children[0].value='Unsaved feature';
  const search=w.get('admin-device-search');search.value='instrument';search.events.input();
  w.state.devices=[first,{key:'b',device_id:'b',device_name:'Instrument B',status:'ready'}];
  await poll();
  assert.equal(w.get('admin-devices').children.length,2);
  assert.equal(search.value,'instrument');
  assert.equal(form.children[0].children[0].value,'Unsaved feature');
  assert.equal(form.parentElement,w.get('admin-devices').children[0]);
  w.context.window.adminConsole.selectTab('users');
  assert.equal(w.timers.size,0);
});


test('Users tab recharges one user for today without changing the daily limit',async()=>{
  const users=[{id:1,email:'admin@example.test',daily_api_limit:0.5,daily_api_spent:0.5},
    {id:2,email:'user@example.test',daily_api_limit:0.5,daily_api_spent:0.5}];
  const w=setup({users});await w.context.window.adminConsole.open();
  const row=w.get('admin-users').children[1];
  await row.children.find(child=>child.textContent==='Recharge quota').events.click();
  const form=row.children.find(child=>child.className==='admin-editor');
  form.children[0].children[0].value='0.75';
  await form.children.at(-1).children[0].events.click();
  const request=w.calls.find(call=>call.url==='/admin/users/2/recharge');
  assert.equal(JSON.parse(request.options.body).amount,0.75);
  assert.equal(request.options.method,'POST');
  assert.equal(request.options.headers['X-CSRF-Token'],'csrf');
  assert.equal(users[0].daily_api_credit,undefined);
  assert.equal(users[1].daily_api_limit,0.5);
  assert.match(w.text(w.get('admin-users').children[1]),/0.75 remaining today/);
});

test('uploaded survey scripts show their provenance and hide attachment storage fields',async()=>{
  const w=setup({survey:{questions:[],users:[{id:2,first_name:'Participant',answers:[],
    submissions:[{id:12,version:1,task_id:'task',submitted_at:'2026-12-03T12:00:00Z',
      task_text:'Transfer water',has_script:true,answers:{protocol_run:'upload:abc',
        protocol_upload:'encrypted:private-attachment',uploaded_run:'upload:abc'}}]}]}});
  const originalFetch=w.context.fetch;
  w.context.fetch=async(url,options)=>url==='/admin/survey/2/run?submission=12'
    ? {ok:true,json:async()=>({code:'print("Uploaded script")',protocol:null,generated_at:null,format:'uploaded text'})}
    : originalFetch(url,options);
  w.context.window.adminConsole.selectTab('survey');await tick();
  const find=node=>node.tagName==='button'&&node.textContent==='View linked script' ? node
    : node.children.map(find).find(Boolean);
  assert.match(w.text(w.get('admin-survey')),/Participant-uploaded script/);
  assert.doesNotMatch(w.text(w.get('admin-survey')),/encrypted:private-attachment|uploaded_run|protocol_upload/);
  await find(w.get('admin-survey')).events.click();
  assert.match(w.text(w.get('admin-survey')),/Uploaded script/);
  assert.match(w.text(w.get('admin-survey')),/generation date unverified/);
  assert.doesNotMatch(w.text(w.get('admin-survey')),/Protocol definition|1970/);
});


test('Sanitize confirms scope, sends protected cleanup and refreshes devices', async()=>{
  const w=setup();
  await w.context.window.adminConsole.open();
  let confirmations=0;
  w.context.confirm=message=>{confirmations++;assert.match(message,/unverified/);return false;};
  await w.get('admin-sanitize-db').events.click();
  assert.equal(w.calls.filter(call=>call.url==='/admin/devices/sanitize').length,0);
  w.context.confirm=()=>true;
  w.context.fetch=async(url, options)=>{
    w.calls.push({url,options});
    return {ok:true,json:async()=>url==='/admin/devices/sanitize' ? {success:true,removed:2,message:'Removed 2 devices.'} : []};
  };
  await w.get('admin-sanitize-db').events.click();
  const request=w.calls.find(call=>call.url==='/admin/devices/sanitize');
  assert.equal(request.options.method,'POST');
  assert.equal(request.options.headers['X-CSRF-Token'],'csrf');
  assert.equal(w.get('admin-sanitize-db').disabled,false);
  assert.ok(w.calls.some(call=>call.url==='/admin/devices'));
  assert.equal(confirmations,1);
});


test('prepared legacy devices show pending scope separately from readiness', async()=>{
  const w=setup({devices:[{key:'legacy',device_id:'legacy',device_name:'Legacy robot',status:'ready',scope_pending:true}]});
  await w.context.window.adminConsole.open();
  assert.match(w.text(w.get('admin-devices')), /ready · scope check pending/);
});


test('device integration reviews preserve note drafts and send the administrator decision',async()=>{
  const w=setup({integrationRequests:[{id:7,device_name:'Disputed robot',status:'pending',email:'user@example.test',reason:'Documented programmable transfers',reference_url:'https://maker.example/manual'}]});
  await w.context.window.adminConsole.open();
  const box=w.get('admin-integration-requests');
  assert.match(w.text(box),/Disputed robot/);
  assert.match(w.text(box),/Awaiting review/);
  const card=box.children[0];
  const label=card.children.find(child=>child.tagName==='label');
  const note=label.children[0];note.value='Check chapter 4';note.events.input();
  const recheck=card.children.find(child=>child.textContent==='Recheck and integrate');
  w.context.fetch=async(url,options)=>{
    w.calls.push({url,options});
    if(url.endsWith('/7')) w.state.integrationRequests[0].status='reviewing';
    const data=url==='/admin/devices/integration-requests' ? w.state.integrationRequests : url==='/admin/devices' ? [] : {};
    return {ok:true,json:async()=>data};
  };
  await recheck.events.click();
  const call=w.calls.find(call=>call.url==='/admin/devices/integration-requests/7');
  assert.equal(call.options.headers['X-CSRF-Token'],'csrf');
  assert.deepEqual(JSON.parse(call.options.body),{action:'recheck',note:'Check chapter 4'});
  assert.match(w.text(box),/Checking evidence/);
});


test('global default quota preserves custom values unless apply to all is checked',async()=>{
  const users=[{id:1,email:'default@example.test',daily_api_limit:0.5,uses_default_quota:true},
    {id:2,email:'custom@example.test',daily_api_limit:0.25,uses_default_quota:false}];
  const w=setup({users}); await w.context.window.adminConsole.open();
  const controls=()=>{const flatten=root=>[root,...root.children.flatMap(flatten)];return flatten(w.get('admin-default-quota'));};
  const byId=id=>controls().find(node=>node.id===id);
  const save=()=>controls().find(node=>node.textContent==='Save default quota').events.click();
  assert.equal(byId('admin-default-quota-all').checked,false);
  byId('admin-default-quota-amount').value='1.25';await save();
  assert.equal(users[0].daily_api_limit,1.25);assert.equal(users[1].daily_api_limit,0.25);
  assert.match(w.get('admin-feedback').textContent,/Custom user quotas are retained/);
  byId('admin-default-quota-amount').value='0';byId('admin-default-quota-all').checked=true;await save();
  const body=JSON.parse(w.calls.filter(call=>call.url==='/admin/users/default-quota'&&call.options.method==='PATCH').at(-1).options.body);
  assert.deepEqual(body,{daily_api_limit:0,apply_to_all:true});
  assert.ok(users.every(user=>user.daily_api_limit===0&&user.uses_default_quota));
  assert.equal(byId('admin-default-quota-all').checked,false);
  byId('admin-default-quota-unlimited').checked=true;byId('admin-default-quota-unlimited').events.change();
  assert.equal(byId('admin-default-quota-amount').disabled,true);await save();
  assert.equal(w.state.defaultQuota,null);assert.ok(users.every(user=>user.daily_api_limit===null));
});

test('editing other user fields retains default quota inheritance',async()=>{
  const w=setup({users:[{id:1,email:'user@example.test',daily_api_limit:0.5,uses_default_quota:true}]});
  await w.context.window.adminConsole.open();
  const flatten=root=>[root,...root.children.flatMap(flatten)];
  const row=w.get('admin-users').children[0];
  await flatten(row).find(item=>item.textContent==='Edit user').events.click();
  const controls=flatten(row);
  controls.find(item=>item.type==='number').value='0.5';
  await controls.find(item=>item.textContent==='Save changes').events.click();
  const body=JSON.parse(w.calls.find(call=>call.url==='/admin/users/1'&&call.options.method==='PATCH').options.body);
  assert.equal(Object.hasOwn(body,'daily_api_limit'),false);
});
