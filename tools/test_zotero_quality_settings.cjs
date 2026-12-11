// Exercise settings controls and persistence without a Zotero profile or provider.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const elements=new Map(),radios=[];
function element(id){if(!elements.has(id))elements.set(id,{value:'',checked:false,disabled:false,hidden:false,textContent:'',addEventListener(){}});return elements.get(id);}
function radio(name,value){let checked=false;const item={name,value,addEventListener(){}};Object.defineProperty(item,'checked',{get:()=>checked,set:on=>{if(on)for(const r of radios.filter(r=>r.name===name))r.checked=false;checked=on;}});radios.push(item);return item;}
for(const value of ['lenient','strict'])radio('quality_mode',value);
for(const value of ['babeldoc','legacy'])radio('engine_choice',value);
for(const value of ['auto','off','on'])radio('thinking_mode',value);
const document={getElementById:element,querySelector:selector=>{
 const name=selector.match(/name="([^"]+)"/)[1],value=selector.match(/value="([^"]+)"/);
 return radios.find(r=>r.name===name && (value?r.value===value[1]:r.checked));
},querySelectorAll:selector=>radios.filter(r=>r.name===selector.match(/name="([^"]+)"/)[1])};
const context=vm.createContext({document,window:{arguments:[{}],addEventListener(){}},URL});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../zotero/content/settings.js'),'utf8'),context);
const settings={base_url:'https://api.example.com/v1',model:'test',engine:'babeldoc',qps:4,concurrency:4,timeout:120,max_chars:2500,formulas:'keep',code:'keep',file_concurrency:2};
context.populate(settings);assert.equal(context.values().quality_mode,'lenient');
assert.equal(context.values().scan_ocr_model,'auto');
context.populate({...settings,scan_ocr_model:'off'});assert.equal(context.values().scan_ocr_model,'off');
context.populate({...settings,scan_ocr_model:'custom-vision'});assert.equal(context.values().scan_ocr_model,'custom-vision');
radios.find(r=>r.name==='quality_mode'&&r.value==='strict').checked=true;
assert.equal(context.values().quality_mode,'strict');assert.equal(context.values().api_key,'');
context.populate({...settings,quality_mode:'strict',has_key:true});assert.equal(context.values().quality_mode,'strict');
radios.find(r=>r.name==='quality_mode'&&r.value==='lenient').checked=true;
assert.equal(context.values().quality_mode,'lenient');
context.populate({...settings,allow_incomplete:false});assert.equal(context.values().quality_mode,'strict');
const html=fs.readFileSync(path.join(__dirname,'../zotero/content/settings.xhtml'),'utf8');
assert(html.includes('宽松模式')&&html.includes('严格模式'));assert(!html.includes('id="allow_incomplete"'));assert(!html.includes('桌面端'));
console.log('PASS: visible two-mode switch, lenient default, saved strict reload, old-setting migration and key retention.');
