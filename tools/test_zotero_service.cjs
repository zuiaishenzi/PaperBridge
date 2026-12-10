// Local transport and prompt compatibility regression tests; no network/LLM.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '..');

async function main() {
  let behavior = 'ok', status = 200, sent = [];
  class XHR {
    open(method, url) { this.method = method; this.url = url; }
    setRequestHeader() {}
    send(body) {
      sent.push({ method: this.method, timeout: this.timeout, body });
      queueMicrotask(() => {
        if (behavior === 'timeout') return this.ontimeout();
        if (behavior === 'network') return this.onerror();
        this.status = status;
        this.responseText = behavior === 'invalid' ? '<html>not JSON</html>' : JSON.stringify(status >= 400 ? { error: '配置无效' } : { status: 'ready' });
        this.onload();
      });
    }
  }
  const context = vm.createContext({ XMLHttpRequest: XHR, Zotero: { HTTP: { request() { throw Error('must not use shared Zotero transport'); } } } });
  vm.runInContext(fs.readFileSync(path.join(root, 'zotero/service.js'), 'utf8'), context);
  const service = context.PaperBridgeService;
  service.session = { base: 'http://127.0.0.1:12345', token: 'test-only', process: { isRunning: true } };
  assert.equal((await service.request('GET', '/health')).status, 'ready');
  assert.equal(sent[0].timeout, 60000);
  await service.request('POST', '/jobs', { path: 'fixture.pdf' });
  assert.equal(sent.at(-1).method, 'POST');
  await service.request('POST', '/jobs/fixture/cancel', {});
  assert.equal(sent.at(-1).timeout, 3000, 'cancellation must not wait for the long translation timeout');
  status = 400;
  await assert.rejects(() => service.request('POST', '/settings', {}), /配置无效/);
  status = 200; behavior = 'timeout';
  const count = sent.length;
  await assert.rejects(() => service.request('POST', '/jobs', {}), /60 秒/);
  assert.equal(sent.length, count + 1, 'never retry a job submission automatically');
  behavior = 'network';
  await assert.rejects(() => service.request('GET', '/health'), /127\.0\.0\.1/);
  service.session.process.isRunning = false;
  await assert.rejects(() => service.request('GET', '/health'), /后台已退出/);
  service.session.process.isRunning = true; behavior = 'invalid';
  await assert.rejects(() => service.request('GET', '/health'), /无效响应/);

  let calls = 0;
  const prompt = vm.createContext({ Services: { prompt: { select(...args) {
    calls++; assert.equal(args.length, 5); assert.ok(Array.isArray(args[3])); args[4].value = 1; return true;
  } } } });
  vm.runInContext(fs.readFileSync(path.join(root, 'zotero/bootstrap.js'), 'utf8'), prompt);
  assert.equal(prompt.select(null, '输出形式', ['a', 'b']), 1); assert.equal(calls, 1);
  prompt.Services.prompt.select = (...args) => {
    if (args.length === 5) throw Error('Cannot convert argument 3');
    assert.equal(args.length, 6); assert.equal(args[3], 3); args[5].value = 2; return true;
  };
  assert.equal(prompt.select(null, '旧版输出形式', ['a', 'b', 'c']), 2);
  prompt.Services.prompt.select = () => false;
  assert.equal(prompt.select(null, '取消', ['a']), null);
  calls = 0; prompt.Services.prompt.select = () => { calls++; throw Error('Native prompt unavailable'); };
  assert.throws(() => prompt.select(null, '错误', ['a']), /Native prompt unavailable/);
  assert.equal(calls, 1);
  const loaded = [];
  const parent = { isRegularItem: () => true, loadDataType: async type => loaded.push(type),
    getCreators: () => [{creatorTypeID: 2, lastName: 'Editor'}, {creatorTypeID: 1, lastName: 'Leddy'}],
    getField: field => field === 'date' ? '2020-02-18' : '' };
  prompt.Zotero = { Items: { get: () => parent }, CreatorTypes: { getID: () => 1 } };
  assert.equal(JSON.stringify(await prompt.outputMetadata({parentItemID: 42})), JSON.stringify({author: 'Leddy', year: '2020-02-18'}));
  assert.deepEqual(loaded, ['creators', 'itemData']);
  assert.equal(JSON.stringify(await prompt.outputMetadata({isRegularItem: () => false})), JSON.stringify({author: '', year: ''}));
  assert.throws(() => prompt.assertCompleteResult({warnings:[{kind:'translation',page:8}]}), /第 8 页/);
  assert.throws(() => prompt.assertCompleteResult({status:'failed',warnings:[]}), /未导入/);
  prompt.assertCompleteResult({status:'completed_with_warnings',warnings:[{kind:'image',page:1}]});
  let imported=0;
  prompt.IOUtils={exists:async()=>false};
  prompt.PathUtils={filename:path=>path.split(/[\\/]/).pop()};
  prompt.Zotero.Attachments={importFromFile: async () => { imported++; throw Error('must not import incomplete output'); }};
  prompt.Zotero.ProgressWindow=class {
    constructor() { this.ItemProgress=class { setText() {} setProgress() {} }; }
    changeHeadline() {} addDescription() {} show() {} startCloseTimer() {}
  };
  prompt.PaperBridgeService={ensure:async()=>{},release:async()=>{},
    request:async(method,path)=>path==='/jobs' ? {id:'incomplete-job'} :
      {state:'done',result:{warnings:[{kind:'translation',page:8}],outputs:{chinese:'incomplete.pdf'}}}};
  const attachment={parentItemID:42,isAttachment:()=>true,attachmentContentType:'application/pdf',getFilePathAsync:async()=>'/fixture.pdf'};
  await assert.rejects(()=>prompt.translateSelected({},'both',[attachment]),/未导入 Zotero/);
  assert.equal(imported,0);
  prompt.assertCompleteResult({status:'completed_with_warnings',allow_incomplete:true,warnings:[{kind:'translation',page:6}]});
  let nextJob=0,released=0,peak=0;
  const titles=[];
  prompt.Zotero.Attachments={importFromFile:async()=>({setField:(key,value)=>titles.push(value),saveTx:async()=>{imported++;}})};
  prompt.PaperBridgeService={ensure:async()=>{},release:async()=>{released++;},request:async(method,path)=>{
    if(path==='/jobs')return {id:'batch-'+(++nextJob)};
    peak=Math.max(peak,prompt.activeJobs.size);
    const id=path.split('/').pop();
    return {state:'done',result:{status:'completed_with_warnings',allow_incomplete:true,warnings:id==='batch-1'?[{kind:'translation',page:6}]:[],outputs:{chinese:id+'-mono.pdf',bilingual:id+'-dual.pdf'}}};
  }};
  const second={...attachment,getFilePathAsync:async()=>'/second.pdf'};
  await prompt.translateSelected({},'both',[attachment,second]);
  assert.equal(imported,4);assert.equal(released,1);assert.equal(peak,2);
  assert.equal(titles.filter(t=>t.endsWith('（需检查）')).length,2);
  assert.equal(prompt.activeJobs.size,0);
  // Submit B only after A is already polling, then finish A while B continues.
  let unblockFirst,unblockSecond,firstPolling,secondPolling;
  const firstSeen=new Promise(resolve=>{firstPolling=resolve;});
  const secondSeen=new Promise(resolve=>{secondPolling=resolve;});
  const firstGate=new Promise(resolve=>{unblockFirst=resolve;});
  const secondGate=new Promise(resolve=>{unblockSecond=resolve;});
  let leases=0,shutdowns=0;nextJob=0;
  prompt.PaperBridgeService={ensure:async()=>{leases++;},release:async()=>{leases--;if(!leases)shutdowns++;},request:async(method,path)=>{
    if(path==='/jobs')return {id:'incremental-'+(++nextJob)};
    const id=path.split('/').pop();
    if(id==='incremental-1'){firstPolling();await firstGate;}else{secondPolling();await secondGate;}
    return {state:'done',result:{status:'completed',warnings:[],outputs:{chinese:id+'-mono.pdf'}}};
  }};
  const first=prompt.translateSelected({},'chinese',[attachment]);await firstSeen;
  const later=prompt.translateSelected({},'chinese',[second]);await secondSeen;
  assert.equal(prompt.activeJobs.size,2);assert.equal(leases,2);
  unblockFirst();await first;
  assert.equal(prompt.activeJobs.size,1);assert.equal(leases,1);assert.equal(shutdowns,0);
  unblockSecond();await later;assert.equal(leases,0);assert.equal(shutdowns,1);
  assert.equal(prompt.submissions.size,0);
  assert.equal(typeof prompt.configure,'undefined');

  // Cancel a submission still loading metadata, then accept a fresh one.
  // Finishing the cancelled submission must not cancel/release the new task.
  let metadataSeen,finishMetadata;
  const metadataStarted=new Promise(resolve=>{metadataSeen=resolve;});
  const metadataGate=new Promise(resolve=>{finishMetadata=resolve;});
  const previousGet=prompt.Zotero.Items.get;
  const waitingParent={...parent,loadDataType:async()=>{metadataSeen();await metadataGate;}};
  prompt.Zotero.Items.get=id=>id===99?waitingParent:parent;
  leases=0;shutdowns=0;let posted=0;
  prompt.PaperBridgeService={ensure:async()=>{leases++;},release:async()=>{leases--;if(!leases)shutdowns++;},request:async(method,path)=>{
    if(path==='/jobs'){posted++;return {id:'after-cancel'};}
    return {state:'done',result:{status:'completed',warnings:[],outputs:{chinese:'after-cancel.pdf'}}};
  }};
  const pendingCancelled=prompt.translateSelected({},'chinese',[{...attachment,parentItemID:99}]);
  await metadataStarted;await prompt.cancelJobs({});
  await prompt.translateSelected({},'chinese',[second]);
  assert.equal(posted,1);assert.equal(leases,1);assert.equal(shutdowns,0);
  finishMetadata();await pendingCancelled;
  assert.equal(posted,1);assert.equal(leases,0);assert.equal(shutdowns,1);
  prompt.Zotero.Items.get=previousGet;

  const lifecycle=vm.createContext({});
  vm.runInContext(fs.readFileSync(path.join(root,'zotero/service.js'),'utf8'),lifecycle);
  const shared=lifecycle.PaperBridgeService;
  let startCount=0,stopCount=0,openStart;
  const startGate=new Promise(resolve=>{openStart=resolve;});
  shared.start=async()=>{startCount++;await startGate;shared.session={base:'private',process:{isRunning:true}};return shared.session;};
  shared.dispose=async()=>{stopCount++;};
  const a=shared.ensure(),b=shared.ensure();assert.equal(startCount,1);openStart();await Promise.all([a,b]);
  await shared.release();assert.equal(stopCount,0);assert.equal(shared.leases,1);
  await shared.release();assert.equal(stopCount,1);assert.equal(shared.session,null);
  await shared.ensure();await shared.release(true);assert.equal(shared.leases,0);assert.equal(stopCount,2);
  let finishClose;
  const closeGate=new Promise(resolve=>{finishClose=resolve;});
  shared.dispose=async()=>{stopCount++;await closeGate;};
  await shared.ensure();
  const lastRelease=shared.release();
  const whileClosing=shared.ensure();
  assert.equal(startCount,3,'new submission waits for the old shutdown');
  finishClose();await lastRelease;await whileClosing;
  assert.equal(startCount,4);assert.equal(shared.leases,1);
  await shared.release();assert.equal(stopCount,4);
  let written;
  prompt.IOUtils={exists:async()=>true,readJSON:async()=>({source:'/original.pdf',outputs:{chinese:'/old-mono.pdf',bilingual:'/old-dual.pdf'}}),writeJSON:async(path,value)=>{written={path,value};}};
  await prompt.copyRepairReport('/old-mono.pdf',{getFilePathAsync:async()=>'/storage/new-mono.pdf'});
  assert.equal(written.path,'/storage/new-mono.report.json');assert.equal(written.value.outputs.chinese,'/storage/new-mono.pdf');assert.equal(written.value.source,'/original.pdf');
  const strictEvents=[];
  prompt.IOUtils={exists:async()=>false};
  prompt.Services.prompt.alert=(win,title,message)=>{strictEvents.push('alert');assert(message.includes('自动修复失败'));assert(message.includes('最终文件已导出'));};
  prompt.Zotero.Attachments={importFromFile:async()=>{strictEvents.push('import');return {setField(){},saveTx:async()=>{}};}};
  prompt.PaperBridgeService={ensure:async()=>{},release:async()=>{},request:async(method,path)=>path==='/jobs'?{id:'strict-final'}:{state:'done',result:{quality_mode:'strict',allow_incomplete:true,status:'completed_with_warnings',warnings:[{kind:'translation',page:6}],outputs:{chinese:'/strict-mono.pdf'},auto_repair:{status:'failed',error:'自动修复失败：服务超时'}}}};
  await prompt.translateSelected({},'chinese',[attachment]);
  assert.equal(JSON.stringify(strictEvents),JSON.stringify(['import','alert']));assert.equal(prompt.activeJobs.size,0);
  console.log('PASS: private transport, incremental submissions, shared startup/lifetime, warning imports, prompts and cancellation.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
