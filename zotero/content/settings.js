/* Only an explicitly entered key is sent; stored keys are never read back. */
const fields = ['base_url', 'model', 'engine', 'qps', 'concurrency', 'timeout', 'max_chars', 'formulas', 'code','file_concurrency','scan_ocr_model'];
const api = window.arguments[0];
const element = id => document.getElementById(id);
let busy = false;
function populate(value) {
  for (const name of fields) element(name).value = value[name];
  element('scan_ocr_model').value=value.scan_ocr_model || 'auto';
  document.querySelector(`input[name="thinking_mode"][value="${value.thinking_mode || 'auto'}"]`).checked = true;
  element('batch_requests').checked = value.batch_requests !== false;
  element('structure_protection').checked = value.structure_protection !== false;
  element('auto_glossary').checked = value.auto_glossary === true;
  const quality=value.quality_mode || (value.allow_incomplete === false ? 'strict' : 'lenient');
  document.querySelector(`input[name="quality_mode"][value="${quality}"]`).checked = true;
  element('api_key').value = '';
  element('api_key').placeholder = value.has_key ? '已加密保存；留空保持原密钥' : '输入 Zotero 使用的密钥';
  element('clear_key').checked = false;
  element('location').textContent = '独立配置：' + value.settings_file;
  updateThinkingHint();
  updateEngineOptions();
}
function updateEngineOptions() {
  const professional = element('engine').value === 'babeldoc';
  document.querySelector(`input[name="engine_choice"][value="${professional ? 'babeldoc' : 'legacy'}"]`).checked = true;
  for (const id of ['legacy_max_chars','legacy_batch','legacy_structure','legacy_hint']) element(id).hidden = professional;
  element('legacy_processing').hidden = professional;
  for (const id of ['formulas','code']) element(id).disabled = professional;
  element('qps').disabled = !professional;
  element('auto_glossary').disabled = !professional;
}
function updateThinkingHint() {
  const model = element('model').value.toLowerCase();
  const mode = document.querySelector('input[name="thinking_mode"]:checked').value;
  let host;
  try { host = new URL(element('base_url').value).hostname; } catch (_) {}
  const fixed = model.includes('instruct-2507') || (model.includes('qwen3-vl') && model.includes('instruct'));
  const switchable = model.includes('deepseek-v3.2') || model.includes('deepseek-v3.1') || model.includes('qwen3.5-') ||
    (model.includes('qwen3-') && !fixed && !['thinking', 'coder', 'omni'].some(word => model.includes(word)));
  const supported = ['api.siliconflow.cn', 'api.siliconflow.com'].includes(host) && switchable;
  element('thinking_hint').textContent = fixed ? (mode === 'on' ? '此模型不能开启思考，请选择自动或关闭。' : '此 Instruct 模型为非思考模型。') :
    supported ? (mode === 'on' ? '开启思考通常耗时更长，适合疑难段落。' : '全文翻译将关闭思考。') :
    mode === 'auto' ? '使用模型默认行为，不发送思考参数。' : '此接口或模型尚未适配思考开关，请选择自动。';
}
function values() {
  const result = {};
  for (const name of fields) result[name] = element(name).value;
  for (const name of ['concurrency', 'timeout', 'max_chars', 'qps','file_concurrency']) result[name] = Number(result[name]);
  result.auto_glossary = element('auto_glossary').checked;
  result.quality_mode = document.querySelector('input[name="quality_mode"]:checked').value;
  result.thinking_mode = document.querySelector('input[name="thinking_mode"]:checked').value;
  result.batch_requests = element('batch_requests').checked;
  result.structure_protection = element('structure_protection').checked;
  result.api_key = element('api_key').value;
  result.clear_key = element('clear_key').checked;
  return result;
}
async function operation(message, action) {
  if (busy) return;
  busy = true;
  for (const name of ['save', 'test', 'update', 'close']) element(name).disabled = true;
  element('status').textContent = message;
  try { await action(); }
  catch (error) { element('status').textContent = error.message || '操作失败，请检查设置。'; }
  finally {
    busy = false;
    for (const name of ['save', 'test', 'update', 'close']) element(name).disabled = false;
  }
}
window.addEventListener('DOMContentLoaded', () => {
  element('engine').addEventListener('change', updateEngineOptions);
  for (const radio of document.querySelectorAll('input[name="engine_choice"]')) radio.addEventListener('change', () => {
    element('engine').value = radio.value;
    updateEngineOptions();
  });
  for (const name of ['model', 'base_url']) element(name).addEventListener('input', updateThinkingHint);
  for (const radio of document.querySelectorAll('input[name="thinking_mode"]')) radio.addEventListener('change', updateThinkingHint);
  element('settings').addEventListener('submit', event => {
    event.preventDefault();
    operation('正在加密保存 Zotero 独立配置…', async () => {
      const saved = await api.save(values());
      populate(saved);
      element('status').textContent = '已保存翻译模式与接口设置；后台引擎已退出。';
    });
  });
  element('test').addEventListener('click', () => {
    if (!element('settings').reportValidity()) return;
    operation('正在测试连接（发送一条简短请求）…', async () => {
      const result = await api.test(values());
      element('status').textContent = result.message + ' 后台引擎已退出。';
    });
  });
  element('close').addEventListener('click', () => window.close());
  element('update').addEventListener('click', () => operation('正在打开插件与引擎统一更新…', async () => {
    await api.update();element('status').textContent='更新窗口已打开。升级前请按提示关闭 Zotero；未保存的翻译设置不会自动保存。';
  }));
  element('about').addEventListener('click',()=>api.about());
  operation('正在读取 Zotero 独立配置…', async () => {
    const saved = await api.load();populate(saved);
    element('status').textContent = saved.configured ? '已读取独立配置，后台引擎已退出。' : '首次使用：请填写并保存 Zotero 独立配置。';
  });
});
