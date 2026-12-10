"""Recover paragraphs, then compose Chinese prose in each unobstructed column."""
import re
from functools import lru_cache
from pathlib import Path
import pymupdf as fitz

def typical_size(page,box):
    from .pdf_text import spans_in
    weights={}
    for span in spans_in(page,box):
        size=round(span['size'],1)
        weights[size]=weights.get(size,0)+len(span['text'].strip())
    return max(weights,key=weights.get) if weights else 10

def caption(text):
    return bool(re.match(r'^(?:Fig(?:ure)?\.?\s*\d|TABLE\b|Index Terms)',text,re.I))

def merge_fragments(page,rows):
    """Join publishing-engine fragments only when the sentence continues."""
    result=[]
    for region in rows:
        previous=result[-1] if result else None
        if previous and previous.kind==region.kind=='text' and not caption(previous.text) and not caption(region.text):
            a,b=fitz.Rect(previous.bbox),fitz.Rect(region.bbox)
            same_column=abs(a.x0-b.x0)<15 and abs(a.x1-b.x1)<15
            prose=a.width>page.rect.width*.32 and b.width>page.rect.width*.32
            close=-.5<=b.y0-a.y1<5
            size=typical_size(page,b)
            compatible=8.5<=size<=12 and abs(typical_size(page,a)-size)<.6
            continuation=bool(re.match(r'^[a-z]',region.text) and not re.search(r'[.!?;:]$',previous.text))
            starts_list=bool(previous.text.endswith(':') and re.match(r'^\([ivx]+\)',region.text))
            if same_column and prose and close and compatible and (continuation or starts_list):
                previous.text=(previous.text[:-1]+region.text if previous.text.endswith('-') else previous.text+' '+region.text)
                previous.bbox=tuple(a|b)
                continue
        result.append(region)
    return result

def normalize_prose(text):
    text=re.sub(r'\s+',' ',text).strip()
    text=re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])','',text)
    text=re.sub(r'\s*([，。；：！？、])\s*',r'\1',text)
    text=re.sub(r'\(\s*','（',text);text=re.sub(r'\s*\)','）',text)
    text=re.sub(r'（\s*','（',text);text=re.sub(r'\s*）','）',text)
    return text

def paragraph_parts(text):
    text=normalize_prose(text)
    points=list(re.finditer(r'（(?:i|ii|iii|iv|v)）',text))
    if len(points)<2:return [text]
    parts=[text[:points[0].start()].strip()]
    for i,point in enumerate(points):
        end=points[i+1].start() if i+1<len(points) else len(text)
        piece=text[point.start():end].strip()
        if i+1==len(points) and '。' in piece:
            item,tail=piece.split('。',1);parts.append(item+'。')
            if tail.strip():parts.append(tail.strip())
        else:parts.append(piece)
    return [part for part in parts if part]

def wrap_lines(text,font,size,width,indent):
    # Preserve English terms and numeric units; apply Chinese punctuation rules.
    tokens=re.findall(r'[A-Za-z0-9]+(?:[._/\-][A-Za-z0-9]+)*|.',text)
    lines=[];line='';available=width-indent
    closing='，。；：！？、）】》”’%';opening='（【《“‘'
    for token in tokens:
        if font.text_length(token,fontsize=size)>width:
            parts=list(token)
        else:parts=[token]
        for part in parts:
            if not line and part==' ':continue
            proposed=line+part
            if line and font.text_length(proposed,fontsize=size)>available:
                if part[0] in closing:
                    # Move the preceding character too, rather than beginning a
                    # line with punctuation or spilling outside the column.
                    tail=re.search(r'[^'+re.escape(closing)+r'\s]['+re.escape(closing)+r'\s]*$',line)
                    moved=tail.group(0) if tail else line[-1:]
                    line=line[:-len(moved)];part=moved+part
                elif line[-1:] in opening:
                    part=line[-1:]+part;line=line[:-1]
                lines.append(line.rstrip());line=part.lstrip();available=width
            else:line=proposed
    if line:lines.append(line.rstrip())
    # Avoid a final line containing only a bracket and punctuation, or a very
    # short Chinese tail. Move a few preceding characters to the final line.
    if len(lines)>1 and re.search(r'[\u4e00-\u9fff]',lines[-2]):
        while font.text_length(lines[-1],fontsize=size)<size*5 and len(lines[-2])>5:
            char=lines[-2][-1]
            if not re.match(r'[\u4e00-\u9fff，。；：！？、）]',char):break
            lines[-2]=lines[-2][:-1];lines[-1]=char+lines[-1]
    return lines

def compose(paragraphs,box,size,font,lineheight=1.32,gap=4):
    y=box.y0;placed=[]
    for text in paragraphs:
        text=normalize_prose(text)
        indent=size*2
        lines=wrap_lines(text,font,size,box.width,indent)
        for index,line in enumerate(lines):
            baseline=y+font.ascender*size
            placed.append((box.x0+(indent if index==0 else 0),baseline,line))
            y+=size*lineheight
        y+=gap
    last_bottom=placed[-1][1]-font.descender*size if placed else box.y0
    return placed,last_bottom

def compose_around_images(paragraphs,box,size,font,obstacles):
    y=box.y0;placed=[];height=(font.ascender-font.descender)*size
    for paragraph in paragraphs:
        remaining=normalize_prose(paragraph);first=True
        while remaining:
            spans=[(box.x0,box.x1)]
            for obstacle in obstacles:
                obstacle=fitz.Rect(obstacle)+(-4,-2,4,2)
                if y+height<=obstacle.y0 or y>=obstacle.y1:continue
                carved=[]
                for left,right in spans:
                    if obstacle.x1<=left or obstacle.x0>=right:carved.append((left,right));continue
                    if obstacle.x0>left:carved.append((left,min(right,obstacle.x0)))
                    if obstacle.x1<right:carved.append((max(left,obstacle.x1),right))
                spans=carved
            if not spans or max(right-left for left,right in spans)<size*5:
                y+=size*1.32
                if y>box.y1:return placed,y
                continue
            left,right=max(spans,key=lambda span:span[1]-span[0]);indent=size*2 if first else 0
            line=wrap_lines(remaining,font,size,right-left,indent)[0]
            placed.append((left+indent,y+font.ascender*size,line))
            remaining=remaining[len(line):].lstrip();first=False;y+=size*1.32
        y+=4
    bottom=placed[-1][1]-font.descender*size if placed else y
    return placed,bottom

def plan_prose(page,rows,headings,skipped,flow=False):
    from .pdf import BIO
    biographies={id(r) for r in rows if r.kind=='text' and BIO.match(r.text)}
    candidates=[]
    for region in rows:
        box=fitz.Rect(region.bbox)
        if region.kind!='text' or not region.translation or id(region) in skipped:continue
        if id(region) in headings:
            if headings[id(region)]['role'] in ('section','subsection'):candidates.append(region)
            continue
        if id(region) in biographies:candidates.append(region);continue
        if caption(region.text) or len(region.text)<20 or box.width<page.rect.width*.3:continue
        if page.number==0 and (box.y0<140 or typical_size(page,box)<7):continue
        if 7<=typical_size(page,box)<=12:candidates.append(region)
    groups=[]
    def rectangle(region):return fitz.Rect(headings[id(region)]['box'] if id(region) in headings else region.bbox)
    for region in sorted(candidates,key=lambda r:((r.bbox[0]+r.bbox[2])/2>=page.rect.width/2,r.bbox[1])):
        previous=groups[-1][-1] if groups else None
        box=rectangle(region)
        can_join=False
        if previous:
            prev=rectangle(previous)
            band=fitz.Rect(min(prev.x0,box.x0),prev.y1,max(prev.x1,box.x1),box.y0)
            blockers=[r for r in rows if r is not previous and r is not region and r not in candidates and id(r) not in skipped
                      and fitz.Rect(r.bbox).intersects(band)]
            can_join=abs(prev.x0-box.x0)<26 and abs(prev.x1-box.x1)<18 and -6<=box.y0-prev.y1<(page.rect.height if flow else 45) and not blockers
            if id(previous) in biographies or id(region) in biographies:can_join=False
        if can_join:groups[-1].append(region)
        else:groups.append([region])
    plans={};omit=set()
    for group in groups:
        if not flow and all(id(region) in headings for region in group):continue
        box=rectangle(group[0])
        for region in group[1:]:box|=rectangle(region);omit.add(id(region))
        # A few spare points below the last English baseline make room for
        # Chinese glyph metrics, bounded by every neighbouring figure or title.
        bottom=page.rect.height-42
        for other in rows:
            if other in group:continue
            obstacle=fitz.Rect(other.bbox)
            if other.kind=='image' and any(id(r) in biographies for r in group) and obstacle.intersects(box):continue
            if obstacle.y0>box.y0+1 and obstacle.x0<box.x1 and obstacle.x1>box.x0:
                bottom=min(bottom,obstacle.y0-3)
        box.y1=max(box.y0+8,min(box.y1+8,bottom))
        items=[{'heading':headings[id(r)]} if id(r) in headings else {'text':r.translation} for r in group]
        plans[id(group[0])]={'box':box,'paragraphs':[r.translation for r in group if id(r) not in headings],
                             'items':items,'regions':len(group),'size':8 if id(group[0]) in biographies else 9.5,
                             'obstacles':[r.bbox for r in rows if r.kind=='image' and fitz.Rect(r.bbox).intersects(box)]}
    return plans,omit

def draw_prose(page,plan,warnings,index,fontbuffer):
    font=fitz.Font(fontbuffer=fontbuffer);size=plan.get('size',9.5);box=plan['box']
    headfont=fitz.Font(fontbuffer=heading_font_buffer())
    def layout(size):
        y=box.y0;placed=[];heads=[]
        for item in plan['items']:
            if 'heading' in item:
                heading=dict(item['heading']);text=heading['text']
                from .original import heading_layout
                actual,_,height=heading_layout(heading,box.width)
                if placed or heads:y+=5
                heading['box']=fitz.Rect(box.x0,y,box.x1,y+height)
                heads.append(heading);y+=height+6
            else:
                frame=fitz.Rect(box.x0,y,box.x1,box.y1)
                if plan.get('obstacles'):
                    lines,bottom=compose_around_images(paragraph_parts(item['text']),frame,size,font,plan['obstacles'])
                else:lines,bottom=compose(paragraph_parts(item['text']),frame,size,font)
                placed.extend(lines);y=bottom+4
        return placed,heads,y-4
    while True:
        placed,heads,bottom=layout(size)
        if bottom<=box.y1+.1:break
        size=round(size-.2,2)
        if size<5:raise ValueError(f'第 {index+1} 页段落无法排入正文栏位。')
    page.insert_font(fontname='PaperBridgeEmbeddedCJK',fontbuffer=fontbuffer)
    from .original import put_heading
    events=[(y,'text',(x,y,line)) for x,y,line in placed]+[(heading['box'].y0,'heading',heading) for heading in heads]
    heading_styles=[]
    for _,kind,item in sorted(events,key=lambda event:event[0]):
        if kind=='heading':heading_styles.append(put_heading(page,item,index))
        else:
            x,y,line=item
            page.insert_text((x,y),line,fontname='PaperBridgeEmbeddedCJK',fontsize=size,color=(0,0,0))
    if size<8:warnings.append({'page':index+1,'kind':'layout','message':f'正文栏位适配字号：{size:.1f} pt'})
    return {'page':index+1,'regions':plan['regions'],'paragraphs':len(plan['paragraphs']),
            'font_size':size,'line_height':1.32,'first_line_indent':2,'bbox':list(box),'headings':heading_styles}

@lru_cache(maxsize=1)
def heading_font_buffer():
    # Windows supplies a proper Chinese headline font; embed its bytes so other
    # readers do not need the font installed. Other hosts use the embedded CJK.
    path=Path('C:/Windows/Fonts/msyhbd.ttc')
    return fitz.Font(fontfile=str(path)).buffer if path.exists() else fitz.Font('cjk').buffer
