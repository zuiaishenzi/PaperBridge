"""Reject malformed engine responses before they can poison translation cache."""
import json
import re
import unicodedata
from collections import Counter
from .prose_detection import has_english_prose

TOKEN=re.compile(r'\{\s*v\s*\d+\s*\}|<\s*style\b[^>]*>|<\s*/\s*style\s*>|<\s*/?\s*b\s*\d+\s*>',re.I)

def placeholders(text):
    return Counter(re.sub(r'\s+','',m.group(0)) for m in TOKEN.finditer(text))

def validate_text(source,translated):
    if not isinstance(translated,str) or not translated.strip():raise ValueError('模型返回空译文。')
    if placeholders(source)!=placeholders(translated):raise ValueError('模型未完整保留公式或字体占位符；将重试或保留原文。')
    def greek(text):
        return {c for c in unicodedata.normalize('NFC',text) if (unicodedata.category(c).startswith('L') and 'GREEK' in unicodedata.name(c,'')) or unicodedata.name(c,'').startswith('MATHEMATICAL ')}
    if greek(source)-greek(translated):raise ValueError('模型遗漏或替换了希腊变量或数学字形；需重试或保留原文。')
    if has_english_prose(source) and (not re.search('[\u4e00-\u9fff]',translated) or has_english_prose(translated)):
        raise ValueError('正文仍有未翻译的英文说明，需整句补译。')
    # A number alone is insufficient: dropping "Eq." can make the reference
    # ambiguous and prevent its click area from following the translation.
    from .pdf_links import REFERENCES,CONTINUATION
    def references(text):
        text=unicodedata.normalize('NFKC',text)
        counts=Counter()
        for kind,pattern in REFERENCES:
            for match in pattern.finditer(text):
                counts[(kind,match[1].upper())]+=1;end=match.end()
                while following:=CONTINUATION.match(text,end):
                    counts[(kind,following[1].upper())]+=1;end=following.end()
        return counts
    # A translator may legitimately consolidate repeated mentions of the same
    # reference ("Fig. 1a and Fig. 1b" -> "图1a与1b"). Require identities,
    # rather than forcing the original repetition count and extra requests.
    if set(references(source))-set(references(translated)):
        raise ValueError('模型未完整保留图、表、公式或章节的引用标识，需局部补译。')

def validate_engine_response(prompt,response):
    marker='## Here is the input:'
    if marker in prompt:
        inputs=json.loads(prompt.split(marker,1)[1].strip())
        output=json.loads(response)
        if isinstance(output,dict):output=[output]
        if not isinstance(output,list) or len(output)!=len(inputs):raise ValueError('翻译返回的段落数量不一致。')
        ids=[r['id'] for r in output]
        if len(set(ids))!=len(ids) or set(ids)!={r['id'] for r in inputs}:raise ValueError('翻译返回的段落编号不一致。')
        by_id={r['id']:r for r in output}
        for item in inputs:validate_text(item['input'],by_id[item['id']].get('output'))
    elif 'Now translate the following text:' in prompt:
        validate_text(prompt.split('Now translate the following text:',1)[1].strip(),response)

