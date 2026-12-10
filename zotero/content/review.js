const api=window.arguments[0], el=id=>document.getElementById(id);
let report=null,busy=false;
function populate(value){
  report=value;el('source').value=value.source;el('issues').replaceChildren();
  for(const issue of value.issues){const option=document.createElement('option');option.value=issue.id;option.textContent=`第 ${issue.page} 页 · ${issue.message}`;el('issues').appendChild(option);}
  if(el('issues').options.length){el('issues').selectedIndex=0;show();}
  el('status').textContent=`${value.issues.length} 个问题。旧报告缺少段落索引时会限制修复，保护已有译文。`;
}
function show(){const item=report?.issues.find(i=>i.id===el('issues').value);el('original').value=item?.source_text||'';el('current').value=item?.current_text||'';}
async function action(fn){if(busy)return;busy=true;for(const id of ['load','translate','layout','auto'])el(id).disabled=true;try{await fn();}catch(error){el('status').textContent=error.message||String(error);}finally{busy=false;for(const id of ['load','translate','layout','auto'])el(id).disabled=false;}}
el('load').onclick=()=>action(async()=>populate(await api.load(el('report').value,el('source').value||undefined)));
el('issues').onchange=show;
for(const name of ['translate','layout','auto'])el(name).onclick=()=>action(async()=>{
  if(!report)throw new Error('请先读取报告。');const ids=[...el('issues').selectedOptions].map(o=>o.value);if(!ids.length)throw new Error('请选择问题。');
  const result=await api.submit(el('report').value,el('source').value,name,ids,message=>el('status').textContent=message);
  el('report').value=result.output.replace(/\.pdf$/i,'.report.json');populate(result);el('status').textContent='已另存修复版并添加到 Zotero。剩余 '+result.issues.length+' 个问题。';
});
el('cancel').onclick=()=>api.cancel();window.addEventListener('unload',()=>api.cancel());
action(async()=>{const initial=await api.initial();el('report').value=initial.report_path||'';if(initial.report_path)populate(await api.load(initial.report_path));else el('status').textContent='未找到相邻的问题报告，请填入 .report.json 文件路径。';});
