/* Zotero 7–10 bootstrapped extension. Never stores LLM API keys. */
var windows = new Set();
var stopping = false;
var activeJobs = new Map();
var preparing = false;
var submissions = new Set();
var contextMenuID = null;
var chromeHandle = null;
var settingsWindow = null;
var updateProcess = null;
function updaterRunning() { return updateProcess && PaperBridgeService.running(updateProcess); }

async function disableAutomaticUpdates(id = 'paperbridge@local.translate') {
  // Updates must switch XPI and engine together through the unified updater.
  // Keep native XPI-only background upgrades disabled, including published builds.
  try {
    const { AddonManager } = ChromeUtils.importESModule('resource://gre/modules/AddonManager.sys.mjs');
    const addon = await AddonManager.getAddonByID(id);
    if (addon) addon.applyBackgroundUpdates = AddonManager.AUTOUPDATE_DISABLE;
  } catch (error) { Zotero.logError(error); }
}
async function install({ id } = {}) { await disableAutomaticUpdates(id); }
function uninstall() {}

async function startup({ id, rootURI } = {}) {
  await disableAutomaticUpdates(id);
  Services.scriptloader.loadSubScriptWithOptions(rootURI + 'service.js', { target: globalThis, ignoreCache: true });
  await PaperBridgeService.init(rootURI);
  const aom = Cc['@mozilla.org/addons/addon-manager-startup;1'].getService(Ci.amIAddonManagerStartup);
  chromeHandle = aom.registerChrome(Services.io.newURI(rootURI + 'manifest.json'), [['content', 'paperbridge', 'content/']]);
  stopping = false;
  if (Zotero.MenuManager) {
    contextMenuID = Zotero.MenuManager.registerMenu({
      menuID: 'paperbridge-translate-context', pluginID: id, target: 'main/library/item',
      menus: [{ menuType: 'submenu', l10nID: 'paperbridge-context-menu',
        onShowing: (event, context) => {
          context.setVisible(context.items?.some(item => item.isRegularItem() ||
            (item.isAttachment() && item.attachmentContentType === 'application/pdf')));
          context.setEnabled(!preparing && !stopping && !updaterRunning());
        },
        menus: ['bilingual', 'chinese', 'both'].map(mode => ({
          menuType: 'menuitem', l10nID: 'paperbridge-context-' + mode,
          onCommand: (event, context) => {
            const win = event.target.ownerGlobal || Zotero.getMainWindow();
            translateSelected(win, mode, context.items).catch(error =>
              Services.prompt.alert(win, 'PaperBridge', String(error.message || error)));
          }
        }))
      }]
    });
  }
  for (let win of Zotero.getMainWindows()) addWindow(win);
}
function onMainWindowLoad({ window }) { addWindow(window); }
function onMainWindowUnload({ window }) { removeWindow(window); }
async function shutdown() {
  stopping = true;
  for(const submission of submissions)submission.cancelled=true;
  if (contextMenuID) { Zotero.MenuManager.unregisterMenu(contextMenuID); contextMenuID = null; }
  for (let win of [...windows]) removeWindow(win);
  await Promise.allSettled([...activeJobs.keys()].map(id=>request('POST',`/jobs/${id}/cancel`,{})));
  activeJobs.clear();
  await PaperBridgeService.release(true);
  if (settingsWindow && !settingsWindow.closed) settingsWindow.close();
  settingsWindow = null;
  if (chromeHandle) { chromeHandle.destruct(); chromeHandle = null; }
}

function addWindow(win) {
  if (windows.has(win)) return;
  windows.add(win);
  win.MozXULElement?.insertFTLIfNeeded('paperbridge.ftl');
  const doc = win.document;
  const menu = doc.createXULElement('menu');
  menu.id = 'paperbridge-menu';
  menu.setAttribute('label', 'PaperBridge 文献翻译');
  const popup = doc.createXULElement('menupopup');
  menu.appendChild(popup);
  for (let [label, fn] of [
    ['翻译所选文献 PDF…', () => translateSelected(win)],
    ['翻译设置（Zotero 独立）…', () => openSettings(win)],
    ['查看与修复问题段落…', () => openReview(win)],
    ['检查更新（插件与引擎）…', () => openUpdates(win)],
    ['关于、许可证与源码…', () => openAbout(win)],
    ['取消全部翻译任务', () => cancelJobs(win)]
  ]) {
    const item = doc.createXULElement('menuitem');
    item.setAttribute('label', label);
    item.addEventListener('command', () => Promise.resolve(fn()).catch(e =>
      Services.prompt.alert(win, 'PaperBridge', String(e.message || e))));
    popup.appendChild(item);
  }
  const tools = doc.getElementById('menu_ToolsPopup');
  if (tools) tools.appendChild(menu);
}
function removeWindow(win) {
  win.document.getElementById('paperbridge-menu')?.remove();
  win.document.querySelector('link[href="paperbridge.ftl"]')?.remove();
  windows.delete(win);
}
async function settingsAction(path, body) {
  if (updaterRunning()) throw new Error('请先关闭更新窗口，再修改或测试翻译设置。');
  if (preparing || submissions.size || activeJobs.size) throw new Error('请等待当前翻译任务结束，再修改或测试设置。');
  preparing = true;
  try {
    await PaperBridgeService.ensure();
    return await PaperBridgeService.request(body === undefined ? 'GET' : 'POST', path, body, undefined, 35000);
  } finally { await PaperBridgeService.release(); preparing = false; }
}
function openSettings(win) {
  if (settingsWindow && !settingsWindow.closed) { settingsWindow.focus(); return; }
  settingsWindow = win.openDialog('chrome://paperbridge/content/settings.xhtml', 'paperbridge-settings',
    'chrome,centerscreen,resizable,dialog=no,width=680,height=790', {
      load: () => settingsAction('/settings'),
      save: values => settingsAction('/settings', values),
      test: values => settingsAction('/settings/test', values),
      update: () => openUpdates(win),
      about: () => openAbout(win)
    });
}
async function openAbout(win) {
  const root=Zotero.Prefs.get('extensions.paperbridge.engineRoot',true) || PaperBridgeService.runtime.engine_root;
  const read=async name=>{try{return await IOUtils.readUTF8(PathUtils.join(root,name));}catch(_){return '可在安装目录及项目仓库查看 '+name;}};
  const license=await read('LICENSE'),notices=await read('THIRD_PARTY_NOTICES.md');
  win.openDialog('chrome://paperbridge/content/about.xhtml','paperbridge-about','chrome,centerscreen,resizable,dialog=no,width=800,height=680',
    {license,notices,openURL:url=>Zotero.launchURL(url)});
}
async function openUpdates(win) {
  if (updaterRunning()) throw new Error('统一更新窗口已经打开，请切换到该窗口。');
  if (preparing || submissions.size || activeJobs.size) throw new Error('请等待翻译任务结束，再打开统一更新。');
  preparing=true;
  try {
    const engine=Zotero.Prefs.get('extensions.paperbridge.engineRoot',true) || PaperBridgeService.runtime.engine_root;
    const receipt=JSON.parse(await IOUtils.readUTF8(PathUtils.join(engine,'installed-by-paperbridge.json')));
    if (receipt.owner !== 'paperbridge.windows-installer.v1' || !receipt.root) throw new Error('请先使用一键安装程序安装新版，再进行在线升级。');
    const host=receipt.update_host;
    if(!host || PathUtils.parent(host).toLowerCase()!==PathUtils.join(receipt.root,'update-host').toLowerCase() ||
        !/^PaperBridge-Update-[a-f0-9]{16}\.exe$/.test(PathUtils.filename(host)))
      throw new Error('请运行新版一键安装程序，部署统一更新助手。');
    const executable=Cc['@mozilla.org/file/local;1'].createInstance(Ci.nsIFile);executable.initWithPath(host);
    const process=Cc['@mozilla.org/process/util;1'].createInstance(Ci.nsIProcess);process.init(executable);
    const args=['--engine',engine,'--profile',Services.dirsvc.get('ProfD',Ci.nsIFile).path,
      '--zotero',Services.dirsvc.get('XREExeF',Ci.nsIFile).path];
    process.runwAsync(args,args.length,null);updateProcess=process;
  } finally { preparing=false; }
}
async function request(method, path, body) {
  return PaperBridgeService.request(method, path, body);
}
function select(win, title, choices) {
  const selected = { value: 0 };
  let accepted;
  try {
    accepted = Services.prompt.select(win, 'PaperBridge', title, choices, selected);
  } catch (error) {
    // Older Gecko uses an explicit array-length argument; newer Zotero does not.
    if (!/NS_ERROR_XPC|convert|argument|arg \d/i.test(String(error))) throw error;
    accepted = Services.prompt.select(win, 'PaperBridge', title, choices.length, choices, selected);
  }
  if (!accepted) return null;
  return selected.value;
}
async function outputMetadata(attachment) {
  const item = attachment.parentItemID ? Zotero.Items.get(attachment.parentItemID) : attachment;
  if (!item || !item.isRegularItem()) return { author: '', year: '' };
  await item.loadDataType('creators');
  await item.loadDataType('itemData');
  const creators = item.getCreators();
  const author = creators.find(c => c.creatorTypeID === Zotero.CreatorTypes.getID('author')) || creators[0];
  return { author: author ? (author.lastName || author.name || '') : '', year: String(item.getField('date') || '') };
}

function assertCompleteResult(result) {
  const failures=(result.warnings || []).filter(w => w.kind === 'translation');
  if ((failures.length && result.allow_incomplete !== true) || ['failed','incomplete','partial'].includes(result.status)) {
    const pages=[...new Set(failures.map(w => w.page).filter(p => p > 0))].join('、');
    throw new Error(`译文未通过完整性检查${pages ? '（第 '+pages+' 页）' : ''}，未导入 Zotero。请查看失败报告并重试。`);
  }
}

async function translateSelected(win, requestedMode, selectedItems) {
  if(updaterRunning())throw new Error('请先关闭更新窗口，再提交翻译；更新完成后请重新启动 Zotero。');
  if(preparing)throw new Error('正在处理设置，请稍候再提交文献。');
  const submission={cancelled:false};submissions.add(submission);
  let progress, partial = false, needsReview = false, acquired=false;
  try {
    const items = selectedItems || win.ZoteroPane.getSelectedItems();
    if (!items.length) throw new Error('请选择一篇文献或 PDF 附件。');
    const candidates = [];
    for (const item of items) {
      const attachments = item.isAttachment() ? [item] : (item.isRegularItem() ? item.getAttachments().map(id => Zotero.Items.get(id)) : []);
      for (const attachment of attachments) {
        if (attachment.attachmentContentType !== 'application/pdf') continue;
        const path = await attachment.getFilePathAsync();
        if (path && !(item.isRegularItem?.() && /[-_](?:mono|dual)(?: \(\d+\))?\.pdf$/i.test(path)) && !candidates.some(c => c.path === path)) candidates.push({ attachment, path });
      }
    }
    if (!candidates.length) throw new Error('所选文献没有本地可用的 PDF 附件；请先下载附件。');
    const modes = ['bilingual', 'chinese', 'both'];
    const selected = requestedMode ? modes.indexOf(requestedMode) : select(win, '输出形式', ['双语对照（左原文 / 右中文）', '仅中文', '同时保存双语与中文']);
    if (selected === null) return;
    if (selected < 0) throw new Error('无效输出形式。');
    const mode = modes[selected];
    progress = new Zotero.ProgressWindow({ closeOnClick: false });
    progress.changeHeadline('PaperBridge · 正在翻译');
    progress.addDescription('后台引擎按需启动，完成后自动退出；可从工具菜单取消。');
    progress.show();
    acquired=true;await PaperBridgeService.ensure();
    if (stopping || submission.cancelled) return;
    const errors = [], repairNotices = [];
    await Promise.all(candidates.map(async ({ attachment, path }, index) => {
      let id, finished=false;
      const name = `[${index + 1}/${candidates.length}] ` + PathUtils.filename(path);
      const line = new progress.ItemProgress('chrome://zotero/skin/attachment-pdf.png', name + ' · 排队中');
      try {
      if (stopping || submission.cancelled) return;
      const metadata = await outputMetadata(attachment);
      if(stopping || submission.cancelled)return;
      const submitted = await request('POST', '/jobs', { path, metadata, options: {
      mode, images: 'keep', caption_glossary: false, flow_paragraphs: true
    }});
    id = submitted.id;
    activeJobs.set(id, true);
    if (submission.cancelled) await request('POST', `/jobs/${id}/cancel`, {});
    while (!stopping && activeJobs.has(id)) {
      const job = await request('GET', '/jobs/' + id);
      if(['done','error','cancelled'].includes(job.state))finished=true;
      line.setText(name + ' · ' + (job.message || job.state));
      line.setProgress(job.total ? job.done / job.total * 100 : 0);
      if (job.state === 'cancelled') { line.setText(job.message); return; }
      if (job.state === 'error') { partial=true; progress.changeHeadline('PaperBridge · 未完成'); throw new Error(job.message); }
      if (job.state === 'done') {
        try { assertCompleteResult(job.result); }
        catch (error) { partial=true; progress.changeHeadline('PaperBridge · 未完成'); throw error; }
        line.setText('正在添加译文附件…');
        const qualityWarnings = (job.result.warnings || []).filter(w => w.kind === 'translation');
        const reviewPages = [...new Set(qualityWarnings.map(w => w.page).filter(p => p > 0))];
        if (qualityWarnings.length) needsReview = true;
        const parent = attachment.parentItemID;
        const outputs = job.result.outputs || { [mode]: job.result.output };
        const seen = new Set(), imports=[];
        for (const file of Object.values(outputs)) {
          if (seen.has(file)) continue;
          seen.add(file);
          const imported = await Zotero.Attachments.importFromFile({ file, libraryID: attachment.libraryID,
            ...(parent ? { parentItemID: parent } : {}) });
          imported.setField('title', PathUtils.filename(file).replace(/\.pdf$/i, '') + (qualityWarnings.length ? '（需检查）' : ''));
          await imported.saveTx();
          await copyRepairReport(file, imported);
          imports.push({exported:file,imported:await imported.getFilePathAsync()});
        }
        await finalizeImportedJob(id,job.result,imports);
        if(job.result.import_cleanup?.status!=='completed'){
          needsReview=true;
          repairNotices.push(name+'：译文已导入，重复副本清理未完成；已保留文件。'+(job.result.import_cleanup?.error || '文件可能正被占用。'));
        }
        if (['failed','unresolved'].includes(job.result.auto_repair?.status)) {
          repairNotices.push(name+'：'+(job.result.auto_repair.error || '局部问题未完全修复')+'\n最终文件已导出并添加到 Zotero。'+(reviewPages.length ? '需检查第 '+reviewPages.join('、')+' 页。' : ''));
        }
        line.setProgress(100);
        line.setText(name + (qualityWarnings.length ? ' · 已导出，需检查' + (reviewPages.length ? '第 ' + reviewPages.join('、') + ' 页' : '完整性报告') : ' · 已完成'));
        return;
      }
      await Zotero.Promise.delay(1000);
    }
      } catch (error) {
        if (!submission.cancelled) { partial = true; errors.push(error.message || String(error)); line.setText(name + ' · ' + (error.message || String(error))); }
      } finally {
        if(id){
          if(!finished && !stopping){try{await request('POST',`/jobs/${id}/cancel`,{});}catch(_){} }
          activeJobs.delete(id);
        }
      }
    }));
    progress.changeHeadline(submission.cancelled ? 'PaperBridge · 任务已取消' : partial ? 'PaperBridge · 部分任务未完成' : needsReview ? 'PaperBridge · 已导出（需检查）' : 'PaperBridge · 已完成');
    if (errors.length) throw new Error(errors.join('\n'));
    if (repairNotices.length) Services.prompt.alert(win,'PaperBridge · 任务提示',repairNotices.join('\n\n'));
  } catch (error) {
    if (!submission.cancelled) throw error;
    if (progress) progress.changeHeadline('PaperBridge · 任务已取消');
  } finally {
    submissions.delete(submission);
    if(acquired)await PaperBridgeService.release();
    if (progress) progress.startCloseTimer(partial || needsReview ? 15000 : 5000);
  }
}
async function cancelJobs(win) {
  for(const submission of submissions)submission.cancelled=true;
  await Promise.allSettled([...activeJobs.keys()].map(id => request('POST', `/jobs/${id}/cancel`, {})));
}

async function finalizeImportedJob(id,result,imports){
  try{Object.assign(result,await request('POST',`/jobs/${id}/finalize-import`,{imports}));}
  catch(error){result.import_cleanup={status:'pending',verified:false,error:error.message || String(error)};}
}
async function copyRepairReport(file, imported) {
  const sourceReport=file.replace(/\.pdf$/i,'.report.json');
  if (!await IOUtils.exists(sourceReport)) return;
  const target=await imported.getFilePathAsync();
  if (!target) return;
  const report=await IOUtils.readJSON(sourceReport);
  for(const key of Object.keys(report.outputs||{})) if(report.outputs[key]===file) report.outputs[key]=target;
  report.output=target;
  await IOUtils.writeJSON(target.replace(/\.pdf$/i,'.report.json'),report);
}
async function openReview(win) {
  const items=win.ZoteroPane.getSelectedItems();
  let attachment=null,reportPath='',repairID=null,cancelled=false;
  for(const item of items){
    const attachments=item.isAttachment()?[item]:item.isRegularItem()?item.getAttachments().map(id=>Zotero.Items.get(id)):[];
    for(const candidate of attachments){
      const path=await candidate.getFilePathAsync();if(!path)continue;
      const sidecar=path.replace(/\.pdf$/i,'.report.json');
      if(await IOUtils.exists(sidecar)){attachment=candidate;reportPath=sidecar;break;}
      const children=await IOUtils.getChildren(PathUtils.parent(path));
      const failed=children.find(p=>/-failed(?: \(\d+\))?\.report\.json$/i.test(p));
      if(failed){attachment=candidate;reportPath=failed;}
    }
    if(reportPath)break;
  }
  if(!attachment)attachment=items.find(i=>i.isAttachment())||null;
  const withService=async fn=>{
    if(preparing || updaterRunning())throw new Error('请先关闭更新窗口或等待设置操作结束，再查看或修复段落。');
    const pending={cancelled:false};submissions.add(pending);
    try{await PaperBridgeService.ensure();if(stopping || pending.cancelled)throw new Error('任务已取消。');return await fn();}
    finally{submissions.delete(pending);await PaperBridgeService.release();}
  };
  win.openDialog('chrome://paperbridge/content/review.xhtml','paperbridge-review','chrome,centerscreen,resizable,dialog=no,width=980,height=800',{
    initial:async()=>({report_path:reportPath}),
    load:(report_path,source)=>withService(()=>request('POST','/repairs/open',{report_path,source})),
    cancel:async()=>{cancelled=true;if(repairID)await request('POST',`/jobs/${repairID}/cancel`,{}).catch(()=>{});},
    submit:(report_path,path,action,issue_ids,update)=>withService(async()=>{
      cancelled=false;
      const submitted=await request('POST','/jobs',{path,repair:{report_path,action,issue_ids},metadata:attachment?await outputMetadata(attachment):{}});
      repairID=submitted.id;activeJobs.set(repairID,true);let finished=false;
      try{
        while(!stopping){
          if(cancelled)await request('POST',`/jobs/${repairID}/cancel`,{});
          const job=await request('GET','/jobs/'+repairID);update(job.message||job.state);
          if(job.state==='error'||job.state==='cancelled'){finished=true;throw new Error(job.message);}
          if(job.state==='done'){
            finished=true;
            if(attachment){const imports=[];for(const file of new Set(Object.values(job.result.outputs))){
              const imported=await Zotero.Attachments.importFromFile({file,libraryID:attachment.libraryID,...(attachment.parentItemID?{parentItemID:attachment.parentItemID}:{})});
              imported.setField('title',PathUtils.filename(file).replace(/\.pdf$/i,'')+(job.result.issues.length?'（需检查）':''));await imported.saveTx();await copyRepairReport(file,imported);
              imports.push({exported:file,imported:await imported.getFilePathAsync()});
            }await finalizeImportedJob(repairID,job.result,imports);}
            return job.result;
          }
          await Zotero.Promise.delay(700);
        }
        throw new Error('插件已关闭。');
      }finally{if(!finished && repairID)await request('POST',`/jobs/${repairID}/cancel`,{}).catch(()=>{});activeJobs.delete(repairID);repairID=null;}
    })
  });
}
