"""Flag substantial English prose outside native preserved regions."""
import re
import json
from pathlib import Path
import pymupdf as fitz
from .prose_detection import has_english_prose,is_formula_annotation


class IncompleteTranslationError(RuntimeError):
    pass


def clear_failure_reports(source,conf):
    """Retire failed attempts only after the same source exports successfully."""
    for report in Path(conf['output_dir']).glob('*failed*.report.json'):
        if not re.search(r'[-_]failed(?: \(\d+\))?\.report\.json$',report.name):continue
        try:
            old=json.loads(report.read_text(encoding='utf-8'))
            if old.get('status')=='failed' and Path(old.get('source','')).resolve()==Path(source).resolve():report.unlink()
        except (OSError,ValueError,TypeError,AttributeError):continue


def require_complete(source,conf,warnings):
    failures=[w for w in warnings if w.get('kind')=='translation']
    if not failures:return
    if conf.get('allow_incomplete',False) or conf.get('quality_mode') in ('lenient','strict'):return
    from .output_names import output_path
    folder=Path(conf['output_dir']);folder.mkdir(parents=True,exist_ok=True)
    report=output_path(conf,source,'failed').with_suffix('.report.json')
    pages=sorted({w['page'] for w in failures if w.get('page',0)>0})
    report.write_text(json.dumps({'status':'failed','source':str(source),'pages':pages,'warnings':failures,'repair':conf.get('_repair_index',{})},ensure_ascii=False,indent=2),encoding='utf-8')
    page_text='、'.join(map(str,pages)) or '未知'
    raise IncompleteTranslationError(f'第 {page_text} 页仍存在漏译或遮挡，已停止正式导出和附件导入。详情：{report}')


def occluded_chinese(page,zones):
    clips={};masks=[]
    for drawing in page.get_drawings(extended=True):
        level=drawing.get('level',0)
        clips={k:v for k,v in clips.items() if k<=level}
        if drawing['type']=='clip':clips[level]=drawing['scissor'];continue
        items=drawing.get('items',[])
        if (drawing.get('fill')!=(1.,1.,1.) or drawing.get('fill_opacity',1)<.99 or
                len(items)!=1 or items[0][0]!='re'):continue
        area=fitz.Rect(drawing['rect'])
        for clip in clips.values():area &= clip
        if not area.is_empty:masks.append((drawing['seqno'],area))
    count=0
    for span in page.get_texttrace():
        for char in span['chars']:
            if not 0x4e00<=char[0]<=0x9fff:continue
            box=fitz.Rect(char[3]);center=(box.tl+box.br)/2
            if any(center in zone for zone in zones):continue
            if any(seq>span['seqno'] and center in area for seq,area in masks):count+=1
    return count

def prose_warnings(pdf,protected):
    warnings=[]
    for index,page in enumerate(pdf):
        zones=[fitz.Rect(box) for i,box in protected if i==index]
        for block in page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
            lines=[]
            for line in block.get('lines',[]):
                box=fitz.Rect(line['bbox'])
                if box.y1<page.rect.height*.06 or box.y0>page.rect.height*.95:continue
                if any((box & z).get_area()>box.get_area()*.5 for z in zones):continue
                spans=line['spans']
                if spans and all(re.search(r'courier|mono|consolas',s['font'],re.I) for s in spans):continue
                lines.append(''.join(s['text'] for s in spans))
            text='\n'.join(lines)
            if has_english_prose(text) and not is_formula_annotation(text):
                warnings.append({'page':index+1,'kind':'translation','message':'检测到英文说明或中英文混杂，未通过完整性检查。','excerpt':text[:180],'source_text':text,'bbox':list(block['bbox'])})
        covered=occluded_chinese(page,zones)
        if covered>=4:warnings.append({'page':index+1,'kind':'translation','cause':'occluded_text','message':f'检测到 {covered} 个中文字符被白色区域遮挡。'})
    return warnings

def trim_figure_box(page,box):
    box=fitz.Rect(box)&page.rect
    for block in page.get_text('blocks',flags=fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES):
        b=fitz.Rect(block[:4]);text=block[4].strip()
        is_caption=bool(re.match(r'^(?:Figure|Fig\.|Table)\s*\d',text,re.I))
        is_body=len(re.findall(r'\b[A-Za-z]{2,}\b',text))>=20 and b.width>page.rect.width*.5
        if not (is_caption or is_body) or not box.intersects(b):continue
        if b.y0>(box.y0+box.y1)/2:box.y1=min(box.y1,b.y0-.5)
        elif b.y1<(box.y0+box.y1)/2:box.y0=max(box.y0,b.y1+.5)
    return box if box.width>30 and box.height>30 else None
