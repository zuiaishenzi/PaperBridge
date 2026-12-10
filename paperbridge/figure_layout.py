"""Keep scientific identifiers intact and fit figure labels as a single cohort."""
import math
import re
from statistics import median
import pymupdf as fitz

def identifier(text,figure=False):
    if re.fullmatch(r'(?:map|ko|GO[: ]?|K|ENSG)\s*[0-9O]{3,12}',text.strip(),re.I):return True
    tokens=[token.strip('()[]{}.,;:') for token in text.strip().split()]
    tokens=[token for token in tokens if token]
    return bool(tokens) and all(re.fullmatch(r'[\w.+:/%()\-]+',t) and
        (bool(re.search(r'[A-Za-z]',t) and re.search(r'\d',t)) or
         bool(re.fullmatch(r'[\d.+%()\-]+',t)) or
         t in {'CK','PDH','PDL','SHH','SHL','CHH','CHL','CBH','CBL','SSH','SSL','CSH','CSL','DNA','RNA','ATP','ADP','NADH','NADPH','pH'} or
         (figure and bool(re.fullmatch('[A-Z]{2,6}',t)) and t not in {'FORCE','TIME','LOAD','RATE','LEVEL','WEIGHT','LENGTH','HEIGHT','DEPTH','STRESS','STRAIN','TEMP','SPEED','ENERGY','NUMBER','GROUP','CLASS','WIDTH'})) for t in tokens)

def translatable(label):
    text=label['text'].strip()
    angle=label.get('angle',label.get('rotation',0))
    distance=abs((angle+45)%90-45)
    if label.get('score',1)<.75:return False
    if 'angle' not in label and not label.get('font_size') and 'bbox' in label and len(text)>5:
        x0,y0,x1,y1=label['bbox'];ratio=(y1-y0)/max(x1-x0,1)
        if .7<ratio<2.5:return False
    return bool(re.search('[A-Za-z]{2}',text)) and not identifier(text,figure=True) and distance<=8

def native_labels(page,clip,scale):
    labels=[]
    for block in page.get_text('dict')['blocks']:
        if block['type']:continue
        for line in block['lines']:
            box=fitz.Rect(line['bbox'])
            if not clip.contains(box):continue
            text=''.join(span['text'] for span in line['spans']).strip()
            if not text:continue
            dx,dy=line.get('dir',(1,0));angle=math.degrees(math.atan2(-dy,dx))%360
            labels.append({'text':text,'score':1,'angle':angle,'rotation':round(angle/90)*90%360,
                'font_size':median(span['size'] for span in line['spans']),
                'bbox':[(box.x0-clip.x0)*scale,(box.y0-clip.y0)*scale,
                        (box.x1-clip.x0)*scale,(box.y1-clip.y0)*scale]})
    return labels

def plan_labels(labels,scale,fontbuffer,bounds,all_labels=None):
    """Never expand a label into a neighbour or redraw unchanged OCR tokens."""
    candidates=[];preserved=[];font=fitz.Font(fontbuffer=fontbuffer)
    for label in labels:
        text=label['translation'].strip()
        if not translatable(label) or text==label['text'].strip():
            preserved.append(label);continue
        box=fitz.Rect(*(v/scale for v in label['bbox']))
        if box.is_empty or not bounds.contains(box):preserved.append(label);continue
        # OCR can return overlapping blocks on circular plots. Do not erase
        # any region that also contains a neighbouring token.
        collision=False
        for other in all_labels or labels:
            if other is label or (other['bbox']==label['bbox'] and other['text']==label['text']):continue
            other_box=fitz.Rect(*(v/scale for v in other['bbox']))
            overlap=(box & other_box).get_area()
            if overlap>min(box.get_area(),other_box.get_area())*.12:collision=True;break
        if collision:preserved.append(label);continue
        rotation=label.get('rotation',0)
        if not label.get('font_size') and rotation==0 and box.height>box.width*2.5 and len(label['text'])>3:
            rotation=90
            label={**label,'rotation':rotation}
        height=box.width if rotation in (90,270) else box.height
        preferred=min(10,max(3,label.get('font_size',height*.65)))
        candidates.append((label,box,preferred))
    if not candidates:return [],preserved
    preferred=median(item[2] for item in candidates)
    # Probe PDF's actual font metrics; labels use the same final size instead
    # of independently shrinking axis titles and legends.
    fits=[]
    with fitz.open() as probe:
        page=probe.new_page(width=bounds.width,height=bounds.height)
        page.insert_font(fontname='FigureCJK',fontbuffer=fontbuffer)
        for label,box,_ in candidates:
            size=preferred
            while size>=max(2.6,preferred*.7):
                shape=page.new_shape()
                width=box.height if label.get('rotation',0) in (90,270) else box.width
                one_line=font.text_length(label['translation'],fontsize=size)<=width
                if one_line and shape.insert_textbox(box,label['translation'],fontname='FigureCJK',fontsize=size,
                        rotate=label.get('rotation',0),lineheight=1.12)>=0:break
                size=round(size-.2,2)
            if size<max(2.6,preferred*.7):preserved.append(label)
            else:fits.append((label,box,size))
    common=min((item[2] for item in fits),default=preferred)
    return [{**label,'draw_box':tuple(box),'draw_size':common} for label,box,_ in fits],preserved
