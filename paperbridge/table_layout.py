"""Locate bordered table cells and flow translated text inside each cell."""
import cv2
import numpy as np
import pymupdf as fitz

def detect_cells(png):
    image=cv2.imdecode(np.frombuffer(png,dtype=np.uint8),cv2.IMREAD_COLOR)
    if image is None:raise ValueError('无法读取表格图像。')
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    ink=(gray<235).astype('uint8')*255
    horizontal=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(100,1)))
    vertical=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,100)))
    grid=cv2.dilate(cv2.bitwise_or(horizontal,vertical),np.ones((3,3),dtype=np.uint8))
    contours,_=cv2.findContours(grid,cv2.RETR_TREE,cv2.CHAIN_APPROX_SIMPLE)
    cells=[]
    for contour in contours:
        x,y,w,h=cv2.boundingRect(contour)
        if w>14 and h>14 and w*h<image.shape[0]*image.shape[1]*.7 and cv2.contourArea(contour)>w*h*.8:
            cells.append([x,y,x+w,y+h])
    return sorted(cells,key=lambda box:(box[1],box[0]))

def key(label):
    return label['text'],tuple(round(v,1) for v in label['bbox'])

def cell_paragraphs(png,ocr,translated):
    cells=detect_cells(png)
    if len(cells)<12:raise ValueError('未检测到足够的表格单元格。')
    translation={key(label):label['translation'] for label in translated}
    groups={index:[] for index in range(len(cells))};unmatched=[]
    for label in ocr:
        x0,y0,x1,y1=label['bbox'];cx=(x0+x1)/2;cy=(y0+y1)/2
        candidates=[i for i,box in enumerate(cells) if box[0]-2<=cx<=box[2]+2 and box[1]-2<=cy<=box[3]+2]
        if candidates:
            chosen=min(candidates,key=lambda i:(cells[i][2]-cells[i][0])*(cells[i][3]-cells[i][1]))
            groups[chosen].append(label)
        elif key(label) in translation:unmatched.append({**label,'translation':translation[key(label)]})
    paragraphs=[]
    for index,labels in groups.items():
        if not labels or not any(key(label) in translation for label in labels):continue
        labels.sort(key=lambda label:(round(label['bbox'][1]/6),label['bbox'][0]))
        pieces=[]
        for label in labels:
            text=translation.get(key(label),label['text']).strip()
            if not text:continue
            if pieces and pieces[-1][-1:] not in ('。','；',';','：',':',',','，'):
                pieces[-1]+=' '
            pieces.append(text)
        paragraphs.append({'bbox':cells[index],'text':''.join(pieces)})
    if not paragraphs:raise ValueError('未获得可重排的表格译文。')
    return paragraphs,unmatched

def draw_cell_paragraphs(layer,region,warnings,page_index,put_text):
    paragraphs,unmatched=cell_paragraphs(region.image_png,region.image_ocr_regions or region.image_labels,region.image_labels)
    # Paint the interiors as a group, so text can be drawn without remnants of
    # individual OCR lines. Keep all source grid lines in the same coordinates.
    boxes=[]
    for paragraph in paragraphs:
        box=fitz.Rect(*(v/region.image_scale for v in paragraph['bbox']))
        clear=box
        layer.draw_rect(clear,color=None,fill=(1,1,1),overlay=True)
        inset=min(1.6,box.height*.12,box.width*.08)
        boxes.append((box+(inset,inset,-inset,-inset),paragraph['text']))
    sizes=[]
    for box,text in boxes:
        # Dense source tables have small cells; 5 pt is the initial size with
        # consistent line spacing, rather than varying size for every OCR line.
        sizes.append(put_text(layer,box,text,5,warnings,page_index,'表格单元格',lineheight=1.22))
    return unmatched,len(paragraphs),min(sizes)
