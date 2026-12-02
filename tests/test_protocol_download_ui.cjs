const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(`${__dirname}/../biobot/static/workspace.js`,'utf8');

test('generated code downloads use the authenticated server URL and retain the filename',()=>{
  const link={hidden:true,classList:{toggle(){}},setAttribute(){},removeAttribute(name){delete this[name];}};
  const context=vm.createContext({exportLink:link,exportCopy:{},exportSave:{},exportCode:null,exportCurrent:false,
    protocolName:'Study protocol',FORMAT_CONFIG:{python:{ext:'.py'}},detectFormat:()=> 'python',syncActions(){}});
  const code=source.slice(source.indexOf('  function showDownload('),source.indexOf('  downloadButton.addEventListener('));
  vm.runInContext(code,context);
  context.showDownload("print('test')",true,'/protocol/exports/saved-hash/download');
  assert.equal(link.href,'/protocol/exports/saved-hash/download?filename=Study%20protocol.py');
  assert.equal(link.download,'Study protocol.py');
  context.showDownload(null);
  assert.equal(link.href,undefined);
});

test('saved protocol downloads request the owner-protected file route',()=>{
  const events={},links=[];
  const context=vm.createContext({window:{getWorkspaceProtocol:()=>({code:'{"program":[]}'})},
    libraryProtocol:{id:'saved-id',name:'Study protocol'},protocolName:'Unused',
    FORMAT_CONFIG:{json:{ext:'.json'}},detectFormat:()=> 'json',copyButton:{},
    document:{getElementById:id=>({addEventListener:(name,fn)=>{events[id]=fn;}}),
      createElement:()=>({click(){links.push(this);},remove(){}}),body:{appendChild(){}}}});
  const code=source.slice(source.indexOf('  // Saved-protocol view:'),source.indexOf('  copyButton.addEventListener('));
  vm.runInContext(code,context);
  events['protocol-view-download']();
  assert.equal(links[0].href,'/protocols/saved-id/download?filename=Study%20protocol.json');
});

test('partial semicolon-separated CSV downloads keep the exporter-declared format',()=>{
  const link={hidden:true,classList:{toggle(){}},setAttribute(){},removeAttribute(name){delete this[name];}};
  const context=vm.createContext({exportLink:link,exportCopy:{},exportSave:{},exportCode:null,exportCurrent:false,
    protocolName:'Partial worklist',FORMAT_CONFIG:{csv:{ext:'.csv'},text:{ext:'.txt'}},detectFormat:()=> 'text',syncActions(){}});
  vm.runInContext(source.slice(source.indexOf('  function showDownload('),source.indexOf('  downloadButton.addEventListener(')),context);
  context.showDownload('Source;Destination;Volume\nA1;A5;70',true,'/protocol/exports/hash/download','csv');
  assert.equal(link.download,'Partial worklist.csv');
});
