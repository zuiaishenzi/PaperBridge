"""Independent, profile-scoped Zotero settings; never consult desktop/env keys."""
import json
import threading
from pathlib import Path
from . import config
from .llm import Translator
from .quality_modes import settings_mode,MODES

FIELDS=('base_url','model','engine','qps','auto_glossary','thinking_mode','batch_requests','structure_protection','concurrency','timeout','max_chars','output_dir','formulas','code','allow_incomplete','file_concurrency','quality_mode','scan_ocr_model')

class ZoteroConfigStore:
    def __init__(self,path):
        self.path=Path(path).resolve();self.lock=threading.RLock()

    def defaults(self):
        return {**config.DEFAULTS,'quality_mode':'lenient','output_dir':str(self.path.parent/'output'),'cache_dir':str(self.path.parent/'cache')}

    def saved(self):
        if not self.path.exists():return {}
        return json.loads(self.path.read_text(encoding='utf-8'))

    def public(self):
        with self.lock:
            saved=self.saved();conf={**self.defaults(),**saved,'quality_mode':settings_mode(saved),'allow_incomplete':True}
            return {**{key:conf[key] for key in FIELDS},'has_key':bool(saved.get('encrypted_key')),
                    'configured':self.path.exists(),'settings_file':str(self.path)}

    def load(self):
        with self.lock:
            if not self.path.exists():raise ValueError('请先在 Zotero → PaperBridge → 翻译设置中保存独立接口配置。')
            saved=self.saved();encrypted=saved.pop('encrypted_key','')
            conf={**self.defaults(),**saved,'quality_mode':settings_mode(saved),'allow_incomplete':True,'api_key':config.protect(encrypted,True) if encrypted else ''}
            return conf

    def draft(self,values):
        if not isinstance(values,dict):raise ValueError('无效设置')
        saved=self.saved();conf={**self.defaults(),**{k:v for k,v in saved.items() if k in FIELDS}}
        for key in FIELDS:
            if key in values:conf[key]=values[key]
        if 'allow_incomplete' in values and not isinstance(values['allow_incomplete'],bool):raise ValueError('无效完整性导出选项。')
        selected=values if 'quality_mode' in values or 'allow_incomplete' in values else saved
        conf['quality_mode']=settings_mode(selected)
        if conf['quality_mode'] not in MODES:raise ValueError('翻译模式必须为宽松模式或严格模式。')
        conf['allow_incomplete']=True
        for key in ('base_url','model','output_dir'):
            if not isinstance(conf[key],str) or not conf[key].strip():raise ValueError('接口地址、模型和输出目录不能为空。')
            conf[key]=conf[key].strip()
        if not isinstance(conf['scan_ocr_model'],str) or not conf['scan_ocr_model'].strip() or len(conf['scan_ocr_model'])>200:raise ValueError('扫描复核模型必须填写 auto、off 或视觉模型名称。')
        conf['scan_ocr_model']=conf['scan_ocr_model'].strip()
        for key,low,high in [('concurrency',1,16),('qps',1,20),('timeout',5,900),('max_chars',500,12000),('file_concurrency',1,4)]:
            try:number=int(conf[key])
            except (ValueError,TypeError):raise ValueError(f'{key} 必须为整数。') from None
            if isinstance(conf[key],bool) or str(number)!=str(conf[key]).strip() or not low<=number<=high:
                raise ValueError(f'{key} 必须为 {low}–{high} 的整数。')
            conf[key]=number
        for key in ('formulas','code'):
            if conf[key] not in ('keep','omit','translate'):raise ValueError('无效公式或代码选项。')
        if not isinstance(conf['batch_requests'],bool):raise ValueError('无效合并请求选项。')
        if not isinstance(conf['structure_protection'],bool):raise ValueError('无效结构保护选项。')
        if conf['engine'] not in ('babeldoc','legacy'):raise ValueError('无效排版引擎。')
        if not isinstance(conf['auto_glossary'],bool):raise ValueError('无效术语提取选项。')
        if not isinstance(conf['allow_incomplete'],bool):raise ValueError('无效完整性导出选项。')
        key=values.get('api_key','')
        if not isinstance(key,str) or len(key)>8192:raise ValueError('无效密钥')
        clear=values.get('clear_key',False)
        if not isinstance(clear,bool):raise ValueError('无效密钥清除选项')
        encrypted=saved.get('encrypted_key','')
        conf['api_key']='' if clear else key.strip() or (config.protect(encrypted,True) if encrypted else '')
        # Saving/clearing a key must be possible before a remote request is
        # authorized. Validate endpoint/model without requiring a stored key.
        Translator({**conf,'api_key':conf['api_key'] or 'validation-only'})
        return conf

    def save(self,values):
        with self.lock:
            conf=self.draft(values)
            saved={key:conf[key] for key in FIELDS}
            saved['encrypted_key']=config.protect(conf['api_key']) if conf['api_key'] else ''
            self.path.parent.mkdir(parents=True,exist_ok=True)
            temporary=self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding='utf-8')
            temporary.replace(self.path)
            return self.public()
