"""Conservatively locate ruled, numbered pseudocode for native code retention."""
import re
import pymupdf as fitz


def algorithm_boxes(page):
    lines=[(fitz.Rect(line['bbox']),''.join(s['text'] for s in line['spans']))
           for block in page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
           for line in block.get('lines',[])]
    rules=[]
    for drawing in page.get_drawings():
        for item in drawing.get('items',[]):
            if item[0]=='l' and abs(item[1].y-item[2].y)<.5 and abs(item[1].x-item[2].x)>100:
                rules.append(fitz.Rect(min(item[1].x,item[2].x),item[1].y,max(item[1].x,item[2].x),item[1].y))
    boxes=[]
    for title,text in lines:
        if not re.match(r'^Algorithm\s+\d+\b',text,re.I):continue
        tops=[r for r in rules if 0<=title.y0-r.y0<=10 and r.x0<=title.x0+2 and r.x1>=title.x1-2]
        if not tops:continue
        top=max(tops,key=lambda r:r.y0)
        bottoms=sorted((r for r in rules if r.y0>title.y1+30 and abs(r.x0-top.x0)<3 and abs(r.x1-top.x1)<3),key=lambda r:r.y0)
        for bottom in bottoms:
            content=[t for b,t in lines if b.y0>=title.y1 and b.y1<=bottom.y0+1 and b.x0>=top.x0-2 and b.x1<=top.x1+2]
            numbers=[int(m.group(1)) for t in content if (m:=re.match(r'^\s*(\d+)\s*:',t))]
            code='\n'.join(content)
            if len(set(numbers))<3 or not re.search(r'\b(?:for|while|return|Require|Ensure)\b',code):continue
            boxes.append((fitz.Rect(top.x0-1,top.y0-1,top.x1+1,bottom.y0+1)&page.rect))
            break
    return boxes
