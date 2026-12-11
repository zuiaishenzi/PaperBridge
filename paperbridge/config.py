import base64
import ctypes
import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DEFAULTS = dict(base_url='https://api.openai.com/v1', model='gpt-4.1-mini',
                allow_incomplete=True, file_concurrency=2,
                engine='babeldoc', qps=4, auto_glossary=False,
                thinking_mode='auto', batch_requests=True, structure_protection=True,scan_ocr_model='auto',
                api_key='', mode='bilingual', layout='original', images='keep', formulas='keep',
                code='keep', caption_glossary=False, flow_paragraphs=True, reference_page=0, reference_end_page=0,
                max_chars=2500, concurrency=4, vision_model='', image_method='auto', timeout=120,
                output_dir=str(ROOT / 'output' / 'pdf'))

class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]

def protect(value, decrypt=False):
    """Windows DPAPI, bound to the current Windows account."""
    if os.name != 'nt':
        raise RuntimeError('此版本的密钥持久保存需要 Windows；其他平台可用环境变量 PAPERBRIDGE_API_KEY。')
    raw = base64.b64decode(value) if decrypt else value.encode('utf-8')
    buffer = ctypes.create_string_buffer(raw)
    src, dst = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ctypes.WinError()
    try:
        result = ctypes.string_at(dst.data, dst.size)
        return result.decode('utf-8') if decrypt else base64.b64encode(result).decode('ascii')
    finally:
        ctypes.windll.kernel32.LocalFree(dst.data)

def load():
    conf = dict(DEFAULTS)
    path = DATA / 'settings.json'
    if path.exists():
        saved = json.loads(path.read_text(encoding='utf-8'))
        encrypted = saved.pop('encrypted_key', '')
        conf.update(saved)
        if encrypted:
            conf['api_key'] = protect(encrypted, True)
    conf['api_key'] = os.getenv('PAPERBRIDGE_API_KEY') or conf['api_key']
    return conf

def save(conf):
    DATA.mkdir(parents=True, exist_ok=True)
    saved = dict(conf)
    key = saved.pop('api_key', '')
    saved['encrypted_key'] = protect(key) if key else ''
    temp = DATA / 'settings.tmp'
    temp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(DATA / 'settings.json')

def token():
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / 'bridge-token.txt'
    if not path.exists():
        path.write_text(secrets.token_urlsafe(32), encoding='ascii')
    return path.read_text(encoding='ascii').strip()
