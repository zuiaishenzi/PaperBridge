"""Provider-specific thinking controls shared by both clients."""
from urllib.parse import urlparse

MODEL_PRESETS = (
    'deepseek-ai/DeepSeek-V3.2',
    'Qwen/Qwen3-30B-A3B-Instruct-2507',
    'Qwen/Qwen3.5-35B-A3B',
    'Qwen/Qwen3.5-27B',
)
THINKING_CHOICES = {'自动（翻译优先关闭）': 'auto', '关闭思考': 'off', '开启思考': 'on'}

def thinking_parameters(url, model, mode='auto'):
    if mode not in ('auto', 'off', 'on'):
        raise ValueError('无效思考模式。')
    name = model.lower()
    provider = urlparse(url).hostname in ('api.siliconflow.cn', 'api.siliconflow.com')
    fixed = ('instruct-2507' in name or ('qwen3-vl' in name and 'instruct' in name))
    switchable = ('deepseek-v3.2' in name or 'deepseek-v3.1' in name
                  or 'qwen3.5-' in name or ('qwen3-' in name and not fixed and 'thinking' not in name
                                         and 'coder' not in name and 'omni' not in name))
    if fixed:
        if mode == 'on':
            raise ValueError('此 Instruct 模型为非思考模型，不能开启思考；请选择自动或关闭。')
        return {}
    if provider and switchable:
        return {'enable_thinking': mode == 'on'}
    if mode != 'auto':
        raise ValueError('此接口或模型尚未适配思考开关，请选择自动。当前支持硅基流动的 DeepSeek V3.1/V3.2 和可切换的 Qwen3/Qwen3.5 模型。')
    return {}

def thinking_hint(url, model, mode):
    try:
        values = thinking_parameters(url, model, mode)
    except ValueError as error:
        return str(error)
    if values:
        return '实际请求：' + ('开启思考，通常耗时更长。' if values['enable_thinking'] else '关闭思考，适合全文翻译。')
    return '使用模型默认行为；此模型或接口不发送思考开关参数。'
