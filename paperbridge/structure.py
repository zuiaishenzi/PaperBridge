"""Native PDF structure protection; no OCR or model download required."""
import re
import unicodedata
import pymupdf as fitz

MATH_FONTS=('symbol','math','cmsy','cmmi','cmex','mtsyn','rblmi','mtmi','msam','msbm','stixnonuni')

def borderless_boxes(page,blocks=None):
    cells=[]
    for block in blocks if blocks is not None else page.get_text('dict')['blocks']:
        if block['type']!=0:continue
        for line in block['lines']:
            group=[]
            for span in line['spans']:
                if not span['text'].strip():continue
                if group and span['bbox'][0]-group[-1]['bbox'][2]>max(10,span['size']):
                    cells.append(group);group=[]
                group.append(span)
            if group:cells.append(group)
    entries=[]
    for group in cells:
        text=''.join(s['text'] for s in group).strip();box=fitz.Rect(group[0]['bbox'])
        for span in group[1:]:box|=fitz.Rect(span['bbox'])
        entries.append((box,text))
    rows=[]
    for entry in sorted(entries,key=lambda item:(item[0].y0,item[0].x0)):
        if rows and abs(rows[-1][0][0].y0-entry[0].y0)<3:rows[-1].append(entry)
        else:rows.append([entry])
    boxes=[];group=[]
    def flush():
        if len(group)>=3:
            all_cells=[c for row in group for c in row]
            # A paragraph mentioning "Trial 1" is not a numeric table cell.
            numeric=sum(bool(re.search(r'\d',c[1])) and bool(re.fullmatch(
                r'[-+<>≤≥~≈\d.,%±()\sEe–—/×^]+(?:[A-Za-zμ]+(?:[/^]\d+)?)?',c[1]))
                for c in all_cells)/len(all_cells)
            if numeric>=.3:
                box=fitz.Rect(all_cells[0][0])
                for cell in all_cells[1:]:box|=cell[0]
                boxes.append((box+(-2,-2,2,2)) & page.rect)
        group.clear()
    for row in rows:
        row.sort(key=lambda c:c[0].x0)
        valid=len(row)>=2 and all(len(c[1].split())<=7 and len(c[1])<=36 for c in row)
        compatible=not group or (len(row)==len(group[-1]) and 0<row[0][0].y0-group[-1][0][0].y0<32
                                and all(abs(a[0].x0-b[0].x0)<10 for a,b in zip(row,group[-1])))
        if not valid:flush()
        elif not compatible:flush();group.append(row)
        else:group.append(row)
    flush();return boxes

def table_boxes(page,visuals=None,blocks=None,drawings=None):
    boxes=[];horizontal=[];vertical=[]
    # Existing vector clusters already locate ruled grids. Reuse those paths
    # rather than re-extracting every glyph via a second whole-page parser.
    for drawing in drawings if drawings is not None else page.get_drawings():
        for item in drawing['items']:
            if item[0]=='l':
                a,b=item[1:3]
                if abs(a[1]-b[1])<1 and abs(a[0]-b[0])>45:horizontal.append(fitz.Rect(min(a[0],b[0]),a[1],max(a[0],b[0]),a[1]+.5))
                if abs(a[0]-b[0])<1 and abs(a[1]-b[1])>15:vertical.append(fitz.Rect(a[0],min(a[1],b[1]),a[0]+.5,max(a[1],b[1])))
            elif item[0]=='re':
                r=fitz.Rect(item[1])
                if r.width>45 and r.height>15:
                    horizontal.extend([fitz.Rect(r.x0,r.y0,r.x1,r.y0+.5),fitz.Rect(r.x0,r.y1-.5,r.x1,r.y1)])
                    vertical.extend([fitz.Rect(r.x0,r.y0,r.x0+.5,r.y1),fitz.Rect(r.x1-.5,r.y0,r.x1,r.y1)])
    if visuals is None:visuals=page.cluster_drawings()
    for visual in visuals:
        box=fitz.Rect(visual)+(-2,-2,2,2)
        h=[r for r in horizontal if box.contains(r)];v=[r for r in vertical if box.contains(r)]
        if len(h)>=3 and len(v)>=2:boxes.append(box & page.rect)
    for box in borderless_boxes(page,blocks):
        if not any((box & old).get_area()/max(box.get_area(),1)>.7 for old in boxes):boxes.append(box)
    return boxes

def formula_line(line):
    spans=line['spans'];text=''.join(span['text'] for span in spans).strip()
    if not text:return False
    count=sum(len(span['text']) for span in spans if any(name in span['font'].lower() for name in MATH_FONTS))
    operators=sum(unicodedata.category(char)=='Sm' for char in text)
    greek=sum('\u0370'<=char<='\u03ff' for char in text)
    broken=bool(re.search(r'\ufffd|\(cid:\d+\)|[\ue000-\uf8ff]',text))
    words=re.findall(r'[A-Za-z]{3,}',text)
    labelled=bool(re.search(r'\(\d+[a-z]?\)\s*$',text))
    return bool((broken and (operators or len(words)<8)) or
                (count and (count>=3 or count>len(text)*.2 or broken or any(s.get('flags',0)&1 for s in spans))) or
                (labelled and operators) or
                (operators>=2 and len(words)<4) or
                (greek and operators and len(words)<4))

def text_segments(block,visuals):
    """Separate formula/table lines from prose inside the same PDF block."""
    parts=[];current=[]
    def flush():
        if not current:return
        box=fitz.Rect(current[0]['bbox'])
        for line in current[1:]:box|=fitz.Rect(line['bbox'])
        parts.append((current[:],box,False));current.clear()
    for line in block['lines']:
        box=fitz.Rect(line['bbox'])
        if any((box & visual).get_area()/max(box.get_area(),1)>.55 for visual in visuals):
            flush();continue
        if formula_line(line):flush();parts.append(([line],box,True))
        else:current.append(line)
    flush()
    return parts
