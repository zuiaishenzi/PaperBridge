"""Small native-PDF repairs around the professional layout kernel."""
import re
import statistics
import unicodedata
from datetime import date
import pymupdf as fitz
from .config import ROOT


def fit_title_date(original,translated):
    """Keep a standalone title-page calendar date on one centered line."""
    if original.number!=0:return 0
    flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    source_lines=[l for b in original.get_text('dict',flags=flags)['blocks'] for l in b.get('lines',[])]
    target_lines=[l for b in translated.get_text('dict',flags=flags)['blocks'] for l in b.get('lines',[])]
    months='January February March April May June July August September October November December'.split()
    pattern=re.compile(r'('+'|'.join(months)+r')\s+(\d{1,2}),?\s+(\d{4})',re.I)
    fontfile=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Regular.ttf'
    if not fontfile.exists():return 0
    font=fitz.Font(fontfile=str(fontfile));changes=[]
    for line in source_lines:
        text=''.join(s['text'] for s in line['spans']).strip()
        match=pattern.fullmatch(text)
        box=fitz.Rect(line['bbox']);center=(box.x0+box.x1)/2
        if not match or box.y1>original.rect.height*.5 or abs(center-original.rect.width/2)>original.rect.width*.15:continue
        try:value=date(int(match[3]),next(i+1 for i,m in enumerate(months) if m.lower()==match[1].lower()),int(match[2]))
        except ValueError:continue
        chinese=f'{value.year}年{value.month}月{value.day}日'
        size=max(s['size'] for s in line['spans'])
        nearby=[l for l in target_lines if abs((l['bbox'][1]+l['bbox'][3])/2-(box.y0+box.y1)/2)<size*2 and
                abs((l['bbox'][0]+l['bbox'][2])/2-center)<max(box.width,size*len(chinese)) and
                re.fullmatch(r'[\d年月日\s]+',unicodedata.normalize('NFKC',''.join(s['text'] for s in l['spans'])))]
        nearby.sort(key=lambda l:(l['bbox'][1],l['bbox'][0]))
        if re.sub(r'\s+','',unicodedata.normalize('NFKC',''.join(s['text'] for l in nearby for s in l['spans'])))!=chinese:continue
        width=font.text_length(chinese,fontsize=size)
        top=(box.y0+box.y1)/2-(font.ascender-font.descender)*size/2
        baseline=top+font.ascender*size
        area=fitz.Rect(center-width/2,top,center+width/2,baseline-font.descender*size)
        if not translated.rect.contains(area):continue
        if any(l not in nearby and fitz.Rect(l['bbox']).intersects(area+(-1,-1,1,1)) for l in target_lines):continue
        changes.append((nearby,area.x0,baseline,chinese,size))
    for lines,_,_,_,_ in changes:
        for line in lines:translated.add_redact_annot(fitz.Rect(line['bbox'])+(-.2,-.2,.2,.2),fill=(1,1,1))
    if changes:
        translated.apply_redactions(images=0,graphics=0,text=0)
        translated.insert_font(fontname='pbdate',fontfile=str(fontfile))
        for _,x,y,text,size in changes:translated.insert_text((x,y),text,fontname='pbdate',fontsize=size)
    return len(changes)


def author_byline_boxes(page):
    """Keep personal names/ORCID marks between the title and abstract native."""
    if page.number!=0:return []
    lines=[l for b in page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks'] for l in b.get('lines',[])]
    abstracts=[l for l in lines if re.match(r'^Abstract\b',''.join(s['text'] for s in l['spans']).strip(),re.I)]
    if not abstracts:return []
    abstract_top=min(l['bbox'][1] for l in abstracts)
    title=[l for l in lines if l['bbox'][3]<abstract_top and max(s['size'] for s in l['spans'])>=13]
    if not title:return []
    bottom=max(l['bbox'][3] for l in title)
    candidates=[];names=0
    for line in lines:
        if not bottom<=line['bbox'][1]<abstract_top:continue
        text=''.join(s['text'] for s in line['spans'])
        found=re.findall(r'\b[A-Z][a-z]+\s+[A-Z][a-z]+\b',text)
        from .prose_detection import is_author_list
        if found and (not re.search(r'\d',text) or is_author_list(text)):
            candidates.append(fitz.Rect(line['bbox'])+(-.5,-.5,.5,.5));names+=len(found)
    if names<2:return []
    # PDF extractors may split the trailing IEEE affiliation from the names.
    # Preserve that same baseline as one native author row as well.
    rows=list(candidates)
    for line in lines:
        box=fitz.Rect(line['bbox'])
        if not bottom<=box.y0<abstract_top:continue
        if any(row.contains(box) for row in rows):continue
        if any(abs(box.y0-row.y0)<max(box.height,row.height)*.4 for row in rows):
            candidates.append(box+(-.5,-.5,.5,.5))
    return candidates

def normalize_dropcaps(page,protected):
    blocks=page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
    for block in blocks:
        for line in block.get('lines',[]):
            for cap in line['spans']:
                if not re.fullmatch('[A-Z]',cap['text']) or cap['size']<18:continue
                capbox=fitz.Rect(cap['bbox'])
                for body in blocks:
                    lines=body.get('lines',[])
                    if not lines:continue
                    first=lines[0]['spans'];text=''.join(s['text'] for s in first)
                    box=fitz.Rect(body['bbox'])
                    if not re.match(r'^[A-Z][A-Z-]+\s+[a-z]',text):continue
                    size=statistics.median(s['size'] for s in first)
                    first_left=min(s['bbox'][0] for s in first)
                    if cap['size']<size*1.6 or not (0<=first_left-capbox.x1<size):continue
                    if abs(box.y0-capbox.y0)>size:continue
                    area=box|capbox
                    if any(area.intersects(z) for z in protected):continue
                    text=' '.join(''.join(s['text'] for s in l['spans']) for l in lines)
                    word,rest=text.split(' ',1);text=unicodedata.normalize('NFKC',cap['text']+word.lower()+' '+rest)
                    # Test fit before removing any source characters.
                    with fitz.open() as probe:
                        scratch=probe.new_page(width=page.rect.width,height=page.rect.height)
                        if scratch.insert_textbox(area,text,fontname='tiro',fontsize=size,lineheight=1.0)<0:continue
                    page.add_redact_annot(capbox,fill=(1,1,1));page.add_redact_annot(box,fill=(1,1,1))
                    page.apply_redactions(images=0,graphics=0,text=0)
                    page.insert_textbox(area,text,fontname='tiro',fontsize=size,lineheight=1.0)
                    return 1
    return 0

def fit_first_page_title(original,translated):
    blocks=original.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
    spans=[s for b in blocks for l in b.get('lines',[]) for s in l['spans'] if s['text'].strip()]
    if not spans:return False
    weighted=sorted((s['size'],len(s['text'].strip())) for s in spans)
    half=sum(weight for _,weight in weighted)/2;seen=0
    for body_size,weight in weighted:
        seen+=weight
        if seen>=half:break
    candidates=[b for b in blocks if b.get('lines') and b['bbox'][1]<original.rect.height*.2 and
                max(s['size'] for l in b['lines'] for s in l['spans'])>body_size*1.8]
    if not candidates:return False
    candidates.sort(key=lambda b:b['bbox'][1])
    area=fitz.Rect(candidates[0]['bbox'])
    for block in candidates[1:]:
        if block['bbox'][1]-area.y1>body_size*2:return False
        area.include_rect(fitz.Rect(block['bbox']))
    if area.width<original.rect.width*.65:return False
    area+=(-1,-2,1,2)
    lines=translated.get_text('dict',clip=area,flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
    # Source Form XObjects may contain clipped, invisible English text. Keep
    # only the actual Chinese title lines instead of concatenating those copies.
    title_lines=[l for b in lines for l in b.get('lines',[]) if
                 any(re.search('[\u4e00-\u9fff]',s['text']) for s in l['spans'])]
    text=''.join(s['text'] for l in title_lines for s in l['spans'])
    text=re.sub(r'\s+',' ',text.replace('\x03',' ')).strip()
    if not re.search('[\u4e00-\u9fff]',text):return False
    fontfile=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Bold.ttf'
    if not fontfile.exists():return False
    font=fitz.Font(fontfile=str(fontfile))
    size=min(22,area.width/font.text_length(text,fontsize=1))
    if size<body_size*1.15:return False  # Keep readable hierarchy if a title is exceptionally long.
    translated.add_redact_annot(area,fill=(1,1,1));translated.apply_redactions(images=0,graphics=0,text=0)
    translated.insert_font(fontname='pbtitle',fontfile=str(fontfile))
    translated.insert_text((area.x0,area.y0+area.height*.55),text,fontname='pbtitle',fontsize=size)
    return True

def restyle_section_titles(page):
    """Enlarge recognizable short section headings without covering body text."""
    blocks=page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
    lines=[l for b in blocks for l in b.get('lines',[])]
    sizes=[s['size'] for l in lines for s in l['spans'] if re.search('[\u4e00-\u9fff]',s['text'])]
    if not sizes:return 0
    body_size=statistics.median(sizes)
    fontfile=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Bold.ttf'
    if not fontfile.exists():return 0
    font=fitz.Font(fontfile=str(fontfile));changes=[]
    for line in lines:
        text=''.join(s['text'] for s in line['spans']).replace('\x03',' ').strip()
        major=bool(re.match(r'^(?:[IVX]+\.|[一二三四五六七八九十]+[、.．])\s*[\u4e00-\u9fff]',text))
        minor=bool(re.match(r'^[A-Z]\.\s*[\u4e00-\u9fff]',text))
        if not (major or minor) or len(text)>45:continue
        box=fitz.Rect(line['bbox']);right=box.x0>=page.rect.width/2
        peers=[fitz.Rect(l['bbox']) for l in lines if (l['bbox'][0]>=page.rect.width/2)==right and
               l['bbox'][2]-l['bbox'][0]<=page.rect.width*.52 and
               any(s['size']>=body_size*.95 and re.search('[\u4e00-\u9fff]',s['text']) for s in l['spans'])]
        if not peers:continue
        left=min(r.x0 for r in peers);edge=max(r.x1 for r in peers)
        size=min(body_size*(1.2 if major else 1.1),(edge-left)/font.text_length(text,fontsize=1))
        if size<body_size*1.05:continue
        baseline=box.y1+font.descender*size;top=baseline-font.ascender*size
        if any(l is not line and fitz.Rect(l['bbox']).intersects(fitz.Rect(left,top,edge,box.y0)) for l in lines):continue
        x=left+((edge-left)-font.text_length(text,fontsize=size))/2 if major else left
        changes.append((box,x,baseline,text,size))
    for box,_,_,_,_ in changes:page.add_redact_annot(box+(-.1,-.1,.1,.1),fill=(1,1,1))
    if changes:
        page.apply_redactions(images=0,graphics=0,text=0)
        page.insert_font(fontname='pbheading',fontfile=str(fontfile))
        for _,x,y,text,size in changes:page.insert_text((x,y),text,fontname='pbheading',fontsize=size)
    return len(changes)
