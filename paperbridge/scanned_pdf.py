"""Separate scanned appearance from its OCR text; restore native regions later."""
import pymupdf as fitz
import re
import hashlib
import json
import os
import subprocess
import time
import unicodedata
import uuid
from pathlib import Path


def is_scanned(page):
    traces=[s for s in page.get_texttrace() if page.rect.height*.06<(s['bbox'][1]+s['bbox'][3])/2<page.rect.height*.95]
    hidden=sum(len(s['chars']) for s in traces if s['type']==3)
    total=sum(len(s['chars']) for s in traces)
    image_area=max(((fitz.Rect(i['bbox']) & page.rect).get_area() for i in page.get_image_info()),default=0)
    return image_area>=page.rect.get_area()*.8 and (hidden>=max(30,total*.55) or total<30)


def remove_scan_background(page):
    # Keep the OCR operators for parsing. The original bitmap's visible English
    # is removed once, rather than trying to erase inaccurate OCR glyph boxes.
    page.add_redact_annot(page.rect,fill=False,cross_out=False)
    page.apply_redactions(images=1,graphics=0,text=1)


def remove_ocr_symbol_noise(page):
    traces=page.get_texttrace();weights={}
    for span in traces:
        if span['type']==3:
            size=round(span['size'],1);weights[size]=weights.get(size,0)+len(span['chars'])
    if not weights:return
    typical=max(weights,key=weights.get);bad=[];good=[]
    for span in traces:
        text=''.join(chr(c[0]) for c in span['chars'])
        noise=span['type']==3 and span['size']>typical*1.8 and not re.search(r'[A-Za-z]{3}',text)
        for char in span['chars']:
            if noise:
                box=fitz.Rect(char[3]);point=(box.tl+box.br)/2
                bad.append(fitz.Rect(point.x-.01,point.y-.01,point.x+.01,point.y+.01))
            elif span['type']==3:good.append((char,span['size']))
    if not bad:return
    restore=[(c,size) for c,size in good if any(fitz.Rect(c[3]).intersects(b) for b in bad)]
    for area in bad:page.add_redact_annot(area,fill=False,cross_out=False)
    page.apply_redactions(images=0,graphics=0,text=0)
    for char,size in restore:
        text=chr(char[0])
        if 32<=char[0]<127:page.insert_text(char[2],text,fontsize=size,fontname='helv',render_mode=3)


def author_box(layout,page):
    from .professional_layout import author_byline_boxes
    authors=author_byline_boxes(page)
    if not authors:return None
    box=fitz.Rect(authors[0])
    for other in authors[1:]:box.include_rect(other)
    for item in layout.boxes:
        area=fitz.Rect(tuple(map(float,item.xyxy)))
        if layout.names[int(item.cls)]=='plain text' and area.y1<page.rect.height*.35 and area.intersects(box+(-5,-5,5,5)):box.include_rect(area)
    return (box+(-1,-1,1,1)) & page.rect


def word_lines(words):
    """Keep separated columns apart even if OCR assigns the same line ID."""
    groups={}
    for word in words:groups.setdefault(word.get('line',word['box'][1]),[]).append(word)
    lines=[]
    for group in groups.values():
        pending=[];right=None
        height=sorted(w['box'][3] for w in group)[len(group)//2]
        for word in sorted(group,key=lambda w:w['box'][0]):
            x,y,w,h=word['box']
            if right is not None and x-right>max(20,height*2.5):lines.append(pending);pending=[]
            pending.append(word);right=x+w
        if pending:lines.append(pending)
    return lines


def windows_ocr(png,working,cache,cancel=None):
    from .llm import check_cancel
    key=hashlib.sha256(b'lines-v2'+png).hexdigest();cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    saved=cache/(key+'.json')
    if saved.exists():return json.loads(saved.read_text(encoding='utf-8'))
    image=Path(working)/(key+'.png');output=Path(working)/(key+'.json');image.write_bytes(png)
    powershell=Path(os.environ.get('WINDIR','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    command=[str(powershell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(Path(__file__).with_name('windows_ocr.ps1')),str(image.resolve()),str(output.resolve())]
    process=subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    started=time.monotonic()
    try:
        while process.poll() is None:
            check_cancel(cancel)
            if time.monotonic()-started>90:raise RuntimeError('本地扫描 OCR 超时。')
            time.sleep(.1)
        if process.returncode or not output.exists():raise RuntimeError('本地英文 OCR 不可用，请在 Windows 语言设置中安装英文 OCR 组件后重试。')
        result=json.loads(output.read_text(encoding='utf-8-sig'))
        if not result.get('words'):raise ValueError('扫描页未识别到英文正文，请检查清晰度或先进行 OCR。')
        temporary=saved.with_name(saved.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            temporary.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');os.replace(temporary,saved)
        finally:temporary.unlink(missing_ok=True)
        return result
    finally:
        if process.poll() is None:process.kill()
        process.wait()


def ensure_ocr(source,destination,cache,progress=lambda *_:None,cancel=None,recovered=None,pages=None):
    from .llm import check_cancel
    with fitz.open(source) as document:
        # A scan can already have hundreds of OCR words yet omit whole lines.
        # Check every scanned page; supplement uncovered words, never replace
        # a usable text layer or send page images to the translation provider.
        scan_pages=[p.number for p in document if (pages is None or p.number+1 in pages) and is_scanned(p)]
        if not scan_pages:return source
        for index in scan_pages:
            check_cancel(cancel);page=document[index];progress(0,100,f'本地 OCR 扫描页：{index+1}/{len(document)}')
            scale=min(2.5,2400/max(page.rect.width,page.rect.height));pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            result=windows_ocr(pix.tobytes('png'),Path(destination).parent,cache,cancel)
            existing=[fitz.Rect(c[3]) for s in page.get_texttrace() for c in s['chars'] if chr(c[0]).strip()]
            additions=[]
            for words in word_lines(result['words']):
                area=fitz.Rect()
                for word in words:
                    x,y,w,h=word['box'];area.include_rect(fitz.Rect(x,y,x+w,y+h))
                area=fitz.Rect(area.x0/result['width']*page.rect.width,area.y0/result['height']*page.rect.height,area.x1/result['width']*page.rect.width,area.y1/result['height']*page.rect.height)
                # Existing OCR baselines can differ by several points from the
                # visible scan. Recover a whole missing line only: word-level
                # union creates duplicate letters when those boxes disagree.
                search=area+(-2,-4,2,4)
                count=sum(1 for b in existing if b.height<max(area.height*2,20) and (b.tl+b.br)/2 in search)
                letters=sum(len(w['text'].strip()) for w in words)
                if count>=max(3,letters*.2):continue
                additions.extend(words)
                if recovered is not None:recovered.append({'page':index+1,'bbox':list(area),'text':' '.join(w['text'] for w in words)})
            for word in additions:
                text=unicodedata.normalize('NFKC',word['text'])
                font='helv' if all(ord(c)<256 for c in text) else 'china-s'
                x,y,w,h=word['box'];x=page.rect.x0+x/result['width']*page.rect.width;y=page.rect.y0+y/result['height']*page.rect.height
                w=w/result['width']*page.rect.width;h=h/result['height']*page.rect.height
                size=min(h*.85,w/max(fitz.get_text_length(text,fontname=font,fontsize=1),.1))
                if size>.1:page.insert_text((x,y+h*.85),text,fontname=font,fontsize=size,render_mode=3)
        document.save(destination,garbage=4,deflate=True)
    return destination


def ocr_review_warnings(recovered,protected):
    """OCR cannot certify scientific variables; expose recovered prose for review."""
    from .prose_detection import has_english_prose
    pages={}
    for row in recovered:
        if row.get('vision_verified'):continue
        box=fitz.Rect(row['bbox'])
        if not has_english_prose(row['text']):continue
        if any(page==row['page']-1 and (box & fitz.Rect(area)).get_area()>=box.get_area()*.5 for page,area in protected):continue
        pages.setdefault(row['page'],[]).append(row)
    warnings=[]
    for page,rows in pages.items():
        box=fitz.Rect(rows[0]['bbox'])
        for row in rows[1:]:box.include_rect(row['bbox'])
        warnings.append({'kind':'translation','cause':'scan_ocr_review','page':page,'bbox':list(box),
                         'source_text':' '.join(row['text'] for row in rows),
                         'message':'本页缺失的扫描正文已通过本地 OCR 补全并翻译；OCR 可能漏识别行内变量、上下标或标点，请对照原文核对。重复补译不能恢复未识别的符号。'})
    return warnings


def native_formula_boxes(layout,page):
    formulas=[];numbers=[]
    for item in layout.boxes:
        kind=layout.names[int(item.cls)];confidence=float(item.conf)
        if kind not in ('isolate_formula','formula_caption') or confidence<.5:continue
        box=fitz.Rect(tuple(map(float,item.xyxy))) & page.rect
        (numbers if kind=='formula_caption' else formulas).append(box)
    for number in numbers:
        matches=[b for b in formulas if min(b.y1,number.y1)-max(b.y0,number.y0)>0 and
                 abs((b.x0+b.x1)-(number.x0+number.x1))<page.rect.width*.8]
        if matches:min(matches,key=lambda b:abs(b.x1-number.x0)).include_rect(number)
        else:formulas.append(number)
    return [(box+(-1.4,-1.4,1.4,1.4)) & page.rect for box in formulas]
