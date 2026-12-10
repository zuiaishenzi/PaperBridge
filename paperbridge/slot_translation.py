"""Translate prose slots while retaining every engine token locally."""
import json
import re
from .llm import SYSTEM
from .rich_contract import TOKEN,validate_text

SLOT_SYSTEM=SYSTEM+'''\n输入是 JSON 段落片段数组，片段之间原有数学公式或样式标记，现已在本地保护。
按上下文将每个 text 片段译成中文。仅返回 JSON 数组 [{"id":原编号,"text":"译文"}]，数量和编号不变。
不要补写公式、占位符或其他片段内容。保留引用编号、变量、数值、标点和片段两端语义。'''


def translate_slots(text,client):
    spans=[];tokens=[];start=0
    for match in TOKEN.finditer(text):
        spans.append(text[start:match.start()]);tokens.append(match.group());start=match.end()
    spans.append(text[start:])
    rows=[{'id':i,'text':span} for i,span in enumerate(spans) if span.strip()]
    if not rows:return text
    payload=json.dumps(rows,ensure_ascii=False)
    response=client._one(payload,SLOT_SYSTEM)
    try:
        value=response.strip()
        if value.startswith('```'):value=re.sub(r'^```(?:json)?\s*|\s*```$','',value)
        data=json.loads(value)
        if not isinstance(data,list) or len(data)!=len(rows):raise ValueError('分段补译返回数量不一致。')
        if any(not isinstance(r,dict) or type(r.get('id')) is not int or not isinstance(r.get('text'),str) for r in data):raise ValueError('分段补译返回结构无效。')
        mapping={r['id']:r['text'] for r in data}
        if len(mapping)!=len(rows) or set(mapping)!={r['id'] for r in rows}:raise ValueError('分段补译返回编号不一致。')
        for row in rows:
            value=mapping[row['id']];validate_text(row['text'],value)
            # Keep explicit separator whitespace; typesetting subsequently normalizes Chinese spacing.
            spans[row['id']]=(' ' if row['text'].startswith(' ') else '')+value.strip()+(' ' if row['text'].endswith(' ') else '')
        translated=''.join(span+(tokens[i] if i<len(tokens) else '') for i,span in enumerate(spans))
        validate_text(text,translated)
        return translated
    except (ValueError,TypeError,KeyError):
        client._cache_path(payload,SLOT_SYSTEM,client.conf['model']).unlink(missing_ok=True)
        raise
