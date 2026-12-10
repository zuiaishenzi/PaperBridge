/* Exercise the real bootstrap functions without opening a live Zotero library. */
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path').win32;
const engine='D:\\Program Files\\Zotero\\PaperBridge\\versions\\1.0.28';
const root=path.dirname(path.dirname(engine)),profile='D:\\Zotero 用户配置\\Profiles\\example.default';
const host=path.join(root,'update-host','PaperBridge-Update-0123456789abcdef.exe');
const copies=[],launched=[],addon={};let serviceCalls=0;
const context=vm.createContext({
  console,TextDecoder,Map,Set,
  Zotero:{Prefs:{get:()=>engine},logError:e=>{throw e;}},
  ChromeUtils:{importESModule:()=>({AddonManager:{getAddonByID:async()=>addon,AUTOUPDATE_DISABLE:0}})},
  Services:{dirsvc:{get:key=>({path:key==='ProfD'?profile:'D:\\Program Files\\Zotero\\zotero.exe'})}},
  Ci:{nsIFile:{},nsIProcess:{}},
  Cc:{'@mozilla.org/file/local;1':{createInstance:()=>({initWithPath(value){this.path=value;}})},
      '@mozilla.org/process/util;1':{createInstance:()=>({isRunning:false,init(file){this.file=file;},
        runwAsync(args,length){assert.equal(args.length,length);this.isRunning=true;launched.push({args,file:this.file});}})}},
  IOUtils:{readUTF8:async()=>JSON.stringify({owner:'paperbridge.windows-installer.v1',root,update_host:host}),
    makeDirectory:async()=>{},copy:async(...args)=>copies.push(args)},
  PathUtils:{join:path.join,parent:path.dirname,filename:path.basename},PaperBridgeService:{runtime:{engine_root:engine},running:p=>p.isRunning,
    ensure:async()=>{serviceCalls++;},release:async()=>{},request:async()=>{serviceCalls++;}}
});
vm.runInContext(fs.readFileSync('zotero/bootstrap.js','utf8'),context);
(async()=>{
 await context.disableAutomaticUpdates();assert.equal(addon.applyBackgroundUpdates,0);
 await context.openUpdates({});assert.equal(launched.length,1);
 assert.equal(copies.length,0);assert.equal(launched[0].file.path,host);
 assert.deepEqual(Array.from(launched[0].args),['--engine',engine,'--profile',profile,'--zotero','D:\\Program Files\\Zotero\\zotero.exe']);
 await assert.rejects(context.openUpdates({}),/已经打开/);
 await assert.rejects(context.translateSelected({}),/更新窗口/);
 await assert.rejects(context.settingsAction('/settings'),/更新窗口/);
 context.updateProcess.isRunning=false;context.activeJobs.set('active',true);
 await assert.rejects(context.openUpdates({}),/翻译任务结束/);context.activeJobs.clear();
 let settingsApi;const win={openDialog:(...args)=>{settingsApi=args.at(-1);return {closed:false,focus(){}};}};
 context.openSettings(win);assert.equal(typeof settingsApi.update,'function');
 await settingsApi.update();assert.equal(launched.length,2);assert.equal(serviceCalls,0);
 console.log('Unified entry, Unicode paths, independent host, busy guards and native-XPI disable passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
