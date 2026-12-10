"""Stable, token-safe paragraph translation memory for local repair."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from .rich_contract import validate_text
from .prose_detection import has_english_prose


def text_key(text):return re.sub(r'\W+','',unicodedata.normalize('NFKC',text or '')).lower()


def fingerprint(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while data:=stream.read(1024*1024):digest.update(data)
    return digest.hexdigest()


class ParagraphMemory:
    def __init__(self,source,context=None):
        import pymupdf as fitz
        with fitz.open(source) as doc:self.heights=[p.rect.height for p in doc]
        self.context=context or {};self.records=[];self.by_object={};self.inputs={}
        self.previous={r['id']:r for r in self.context.get('units',[])}
        self.selected=set(self.context.get('translate_ids',[]));self.seen=set();self.allowed_inputs=set()

    def register(self,paragraph,page,translator):
        from babeldoc.format.pdf.document_il.utils.layout_helper import get_paragraph_unicode,get_char_unicode_string
        try:plain=translator.get_translate_input(paragraph,disable_rich_text_translate=True)
        except (ValueError,KeyError,TypeError):return
        if plain is None or paragraph.box is None:return
        text=get_paragraph_unicode(paragraph);box=paragraph.box;height=self.heights[page.page_number]
        bbox=[box.x,height-box.y2,box.x2,height-box.y]
        unit_id=hashlib.sha256(json.dumps([page.page_number,[round(x,1) for x in bbox],text_key(text)],ensure_ascii=False).encode()).hexdigest()[:24]
        labels={p.placeholder:get_char_unicode_string(p.formula.pdf_character) for p in plain.placeholders if hasattr(p,'formula')}
        record={'id':unit_id,'page':page.page_number+1,'bbox':bbox,'source_text':text,'input':plain.unicode,'translated':None,'formula_labels':labels}
        self.records.append(record);self.by_object[id(paragraph)]=record;self.inputs[id(paragraph)]=plain
        if self.context.get('legacy'):
            key=text_key(text)
            if any(key.startswith(text_key(s)) or text_key(s).startswith(key) for s in self.context.get('excerpts',[]) if len(text_key(s))>=12):self.selected.add(unit_id)
        if unit_id in self.selected:self.seen.add(unit_id);self.allowed_inputs.add(plain.unicode)

    def remember(self,paragraph,translate_input,translated):
        record=self.by_object.get(id(paragraph));plain=self.inputs.get(id(paragraph))
        if record is None or plain is None:return
        try:
            formula_tokens={id(p.formula):p.placeholder for p in plain.placeholders if hasattr(p,'formula')}
            replacements={p.placeholder:formula_tokens[id(p.formula)] for p in translate_input.placeholders if hasattr(p,'formula')}
            for p in translate_input.placeholders:
                if hasattr(p,'left_placeholder'):
                    translated=translated.replace(p.left_placeholder,'').replace(p.right_placeholder,'')
            translated=re.sub(r'\{v\d+\}',lambda m:replacements.get(m.group(),m.group()),translated)
            validate_text(plain.unicode,translated)
            record['translated']=translated
        except (ValueError,KeyError,TypeError):return

    def warning(self,paragraph,message,failure=''):
        record=self.by_object.get(id(paragraph))
        if not record:return {'kind':'translation','page':0,'message':message}
        return {'kind':'translation','page':record['page'],'issue_id':record['id'],'bbox':record['bbox'],
                'source_text':record['source_text'],'excerpt':record['source_text'][:180],'message':message,'failure':failure}

    def replay(self,paragraph,translator):
        from babeldoc.format.pdf.document_il.midend.il_translator import ParagraphTranslateTracker
        record=self.by_object.get(id(paragraph))
        if record is None:return False
        old=self.previous.get(record['id']);plain=self.inputs[id(paragraph)]
        if old is None or old.get('input')!=plain.unicode:
            if has_english_prose(record['source_text']):raise ValueError('修复索引与当前段落不一致，已停止，原译文未修改。')
            return False
        value=old.get('translated')
        if not value:return False
        validate_text(plain.unicode,value)
        translator.post_translate_paragraph(paragraph,ParagraphTranslateTracker(),plain,value)
        return True


def enrich_issues(warnings,units):
    issues={};by_id={u['id']:u for u in units}
    for warning in warnings:
        if warning.get('kind')!='translation':continue
        candidates=[u for u in units if u['page']==warning.get('page')]
        record=by_id.get(warning.get('issue_id'))
        if record is None:
            key=text_key(warning.get('source_text') or warning.get('excerpt',''))
            matching=[u for u in candidates if len(key)>=12 and (text_key(u['source_text']).startswith(key) or key.startswith(text_key(u['source_text'])))]
            if len(matching)==1:record=matching[0]
        if record is None and warning.get('cause')=='occluded_text' and candidates:
            key=hashlib.sha256(('occluded:'+str(warning.get('page'))).encode()).hexdigest()[:24]
            issues[key]={**warning,'id':key,'unit_ids':[u['id'] for u in candidates],
                'source_text':'\n\n'.join(u['source_text'] for u in candidates),
                'current_text':'\n\n'.join(u.get('translated') or u['source_text'] for u in candidates),'bbox':None}
            continue
        if record:
            key=record['id'];source=record['source_text'];current=record.get('translated') or source
            for token,label in record.get('formula_labels',{}).items():current=current.replace(token,label)
        else:
            key=hashlib.sha256(json.dumps(warning,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
            source=warning.get('source_text') or warning.get('excerpt','');current=source
        issues[key]={**warning,'id':key,'unit_ids':[record['id']] if record else [],'source_text':source,
                     'current_text':current,'bbox':record['bbox'] if record else warning.get('bbox')}
    return list(issues.values())
