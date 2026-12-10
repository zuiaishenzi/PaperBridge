"""Translate in place: keep source page geometry and original graphics."""
import json
import re
from functools import lru_cache
from pathlib import Path
import pymupdf as fitz
from .llm import check_cancel
from .output_names import output_path

@lru_cache(maxsize=1)
def chinese_font_buffer():
    # Base CJK PDF fonts are not embedded and some readers render blank text.
    return fitz.Font('cjk').buffer

def source_size(page,box):
    from .pdf_text import spans_in
    sizes=[s['size'] for s in spans_in(page,box) if s['text'].strip()]
    return min(24,max(sizes)) if sizes else min(10,box.height*.7)

def text_placement(page,region):
    # Publishers sometimes put a heading and the next paragraph's drop cap in
    # one PDF block. Keep the heading in its own line instead of using cap size.
    box=fitz.Rect(region.bbox);text=region.translation
    from .pdf_text import text_blocks
    blocks=[block for block in text_blocks(page) if block['type']==0]
    matched=next((block for block in blocks if all(abs(a-b)<.1 for a,b in zip(block['bbox'],region.bbox))),None)
    lines=matched['lines'] if matched else []
    if len(lines)==2:
        first=''.join(s['text'] for s in lines[0]['spans']).strip()
        last=''.join(s['text'] for s in lines[1]['spans']).strip()
        first_size=max(s['size'] for s in lines[0]['spans'])
        last_size=max(s['size'] for s in lines[1]['spans'])
        if len(last)==1 and last.isalpha() and last_size>first_size*1.5:
            box=fitz.Rect(lines[0]['bbox'])
            if text.endswith(' '+last):text=text[:-len(last)].rstrip()
            return box,text,first_size
    return box,text,source_size(page,box)

def put_text(page,box,text,size,warnings,page_index,kind='text',color=(0,0,0),rotation=0,align=0,lineheight=1.12):
    page.insert_font(fontname='PaperBridgeEmbeddedCJK',fontbuffer=chinese_font_buffer())
    minimum=1.8 if kind=='图内文字' else 2.4
    size=max(minimum,float(size));initial=size
    while True:
        spare=page.insert_textbox(box,text,fontname='PaperBridgeEmbeddedCJK',fontsize=size,
                                 lineheight=lineheight,color=color,rotate=rotation,align=align,overlay=True)
        if spare>=0:
            if size<initial*.7:
                warnings.append({'page':page_index+1,'kind':'layout','message':f'{kind} 译文为适配原区域缩小字号：{initial:.1f} → {size:.1f} pt'})
            return size
        if size<=minimum:break
        size=max(minimum,size-.2)
    raise ValueError(f'第 {page_index+1} 页{kind}译文无法放入原区域（{box.width:.1f}×{box.height:.1f} pt）：{text[:60]}')

def heading_text(text):
    text=re.sub(r'\s+',' ',text).strip()
    return re.sub(r'^(?:[IVX]+|[A-H]|\d+(?:\.\d+)*|[一二三四五六七八九十]+)[.、．\s]+','',text).strip()

def roman_number(text):
    values={'I':1,'V':5,'X':10,'L':50}
    return sum(-values[c] if i+1<len(text) and values[c]<values[text[i+1]] else values[c] for i,c in enumerate(text))

def plan_headings(page,rows,major):
    plans={};skip=set()
    text_rows=[r for r in rows if r.kind=='text' and r.translation]
    normal=[source_size(page,fitz.Rect(r.bbox)) for r in text_rows if len(r.text)>180]
    body_size=sorted(normal)[len(normal)//2] if normal else 10
    for region in text_rows:
        if id(region) in skip:continue
        box,text,size=text_placement(page,region)
        main=region.align==1 and region.bbox[1]<page.rect.height*.2 and size>=18
        match=re.match(r'^([IVXL]+)\.\s+(.+)',region.text)
        section=bool(match and match[2]==match[2].upper() and len(region.text)<110)
        sub=re.match(r'^([A-H])\.\s+(.+)',region.text)
        subsection=bool(sub and len(region.text)<150 and ' is with ' not in region.text)
        numeric=re.match(r'^(\d+(?:\.\d+)*)\.?\s+([A-Z].+)',region.text)
        # Numbered paragraphs can share a PDF block with a subsection label.
        # A sentence / equation introduction must remain prose, not a heading.
        sentence=bool(numeric and (re.search(r'[.!?;:]\s*$',numeric[2]) or
                                  re.search(r'[。；：]',region.translation)))
        numbered=bool(numeric and not sentence and len(region.text)<120 and size>=body_size-.2)
        if numbered:
            section='.' not in numeric[1];subsection=not section
        table=re.fullmatch(r'TABLE\s+[IVXL0-9]+',region.text)
        if not any((main,section,subsection,table)):continue
        left=[r.bbox[0] for r in text_rows if r.bbox[0]<page.rect.width/2]
        right=[r.bbox[2] for r in text_rows if r.bbox[2]>page.rect.width/2]
        content_left=min(left,default=40);content_right=max(right,default=page.rect.width-40)
        if main or table:
            box.x0,box.x1=content_left,content_right
        else:
            column_right=(region.bbox[0]+region.bbox[2])/2>=page.rect.width/2
            column=[r for r in text_rows if ((r.bbox[0]+r.bbox[2])/2>=page.rect.width/2)==column_right
                    and r.bbox[2]-r.bbox[0]<page.rect.width*.55]
            from .paragraph_layout import typical_size
            prose_column=[r for r in column if len(r.text)>150 and r.bbox[2]-r.bbox[0]>page.rect.width*.32
                          and typical_size(page,fitz.Rect(r.bbox))>=8.5]
            if prose_column:column=prose_column
            box.x0=min(r.bbox[0] for r in column);box.x1=max(r.bbox[2] for r in column)
        if numbered:
            major=int(numeric[1].split('.')[0])
            text=numeric[1]+' '+heading_text(text)
        elif section:
            major=roman_number(match[1])
            continuation=next((r for r in text_rows if r is not region and r.text.isupper() and len(r.text)<80
                and 0<=r.bbox[1]-region.bbox[3]<5 and abs((r.bbox[0]+r.bbox[2]-region.bbox[0]-region.bbox[2])/2)<30),None)
            if continuation:
                text=text.rstrip()+continuation.translation.strip();skip.add(id(continuation))
                box.y1=max(box.y1,continuation.bbox[3])
            text=f'{major} '+heading_text(text)
        elif subsection:text=f'{major or 1}.{ord(sub[1])-64} '+heading_text(text)
        elif table:
            number=region.text.split()[-1]
            text='表 '+str(int(number) if number.isdigit() else roman_number(number))
        else:text=re.sub(r'\s*\n\s*','',text)
        desired=18 if main else max(12.5,body_size+2.5) if section else max(11.5,body_size+1.5) if subsection else 11
        plans[id(region)]={'box':box,'text':text,'size':desired,'role':'main_title' if main else 'section' if section else 'subsection' if subsection else 'table_title',
                           'align':0 if subsection else 1,'body_size':body_size}
    return plans,skip,major

def heading_layout(plan,width):
    from .paragraph_layout import heading_font_buffer,wrap_lines
    font=fitz.Font(fontbuffer=heading_font_buffer());text=plan['text']
    size=min(plan['size'],(width-2)/max(font.text_length(text,fontsize=1),1))
    if plan['role']!='table_title' and size<=plan['body_size']:
        size=max(plan['size'],plan['body_size']+1)
        lines=wrap_lines(text,font,size,max(width-2,1),0)
    else:lines=[text]
    height=(font.ascender-font.descender)*size+(len(lines)-1)*size*1.32
    return size,lines,height

def put_heading(page,plan,page_index):
    from .paragraph_layout import heading_font_buffer
    buffer=heading_font_buffer();font=fitz.Font(fontbuffer=buffer);text=plan['text'];box=plan['box']
    size,lines,height=heading_layout(plan,box.width)
    page.insert_font(fontname='PaperBridgeHeadingCJK',fontbuffer=buffer)
    top=box.y0+max(0,(box.height-height)/2)
    for index,line in enumerate(lines):
        width=font.text_length(line,fontsize=size)
        x=box.x0+(box.width-width)/2 if plan['align']==1 else box.x0
        page.insert_text((x,top+font.ascender*size+index*size*1.32),line,
                         fontname='PaperBridgeHeadingCJK',fontsize=size,color=(0,0,0),render_mode=0,overlay=True)
    return {'page':page_index+1,'role':plan['role'],'text':text,'font_size':round(size,2),'body_size':round(plan['body_size'],2),'lines':len(lines)}

def clean_label_pixels(png,labels,dense_table=False):
    """Remove detected label ink while keeping long grid/axis lines."""
    import cv2
    import numpy as np
    image=cv2.imdecode(np.frombuffer(png,dtype=np.uint8),cv2.IMREAD_COLOR)
    if image is None:raise ValueError('图像解码失败。')
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY);mask=np.zeros(gray.shape,dtype=np.uint8)
    for label in labels:
        x0,y0,x1,y1=label['bbox']
        x0=max(0,int(x0)-1);y0=max(0,int(y0)-1)
        x1=min(image.shape[1],int(x1)+2);y1=min(image.shape[0],int(y1)+2)
        roi=gray[y0:y1,x0:x1]
        if not roi.size:continue
        background=float(np.median(roi))
        label['color']=(0,0,0) if background>127 else (1,1,1)
        ink=(roi<max(25,background-15)) if background>127 else (roi>min(230,background+15))
        mask[y0:y1,x0:x1]=np.maximum(mask[y0:y1,x0:x1],ink.astype('uint8')*255)
    dark=(gray<(235 if dense_table else 100)).astype('uint8')*255
    length=100 if dense_table else 50
    horizontal=cv2.morphologyEx(dark,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(length,1)))
    vertical=cv2.morphologyEx(dark,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,length)))
    mask=cv2.dilate(mask,np.ones((3,3),dtype=np.uint8))
    mask[cv2.bitwise_or(horizontal,vertical)>0]=0
    cleaned=cv2.inpaint(image,mask,2,cv2.INPAINT_TELEA)
    ok,data=cv2.imencode('.png',cleaned)
    if not ok:raise ValueError('图像编码失败。')
    return data.tobytes()

def export_original(original,pages,conf,destination,report,progress,cancel):
    if conf.get('caption_glossary') or conf.get('flow_paragraphs'):
        from .reader_layout import export_reader
        return export_reader(original,pages,conf,destination,report,progress,cancel)
    chinese=fitz.open();chinese.insert_pdf(original,from_page=0,to_page=len(pages)-1)
    output=fitz.open();warnings=[];heading_styles=[];table_styles=[];prose_styles=[];figure_styles=[];major=0
    total=sum(bool(r.translation) for rows in pages for r in rows)
    try:
        for index,rows in enumerate(pages):
            check_cancel(cancel);progress(total,total,f'原位排版：第 {index+1}/{len(pages)} 页')
            page=chinese[index];source=original[index];write=[];images=[];omitted=[]
            headings,heading_skip,major=plan_headings(source,rows,major)
            from .paragraph_layout import plan_prose,draw_prose
            prose,prose_skip=plan_prose(source,rows,headings,heading_skip)
            for region in rows:
                if region.kind=='reference':continue
                policy=conf.get({'image':'images','formula':'formulas','code':'code'}.get(region.kind,''),'translate')
                if region.preserve_native and policy!='omit':policy='keep'
                if policy=='omit':omitted.append(fitz.Rect(region.bbox));continue
                if region.kind=='image':
                    if region.error:warnings.append({'page':index+1,'kind':'image','message':region.error})
                    elif policy=='translate' and region.image_labels:
                        if not region.dense_table:
                            from .figure_layout import plan_labels
                            clip=fitz.Rect(region.image_clip)
                            planned,preserved=plan_labels(region.image_labels,region.image_scale,chinese_font_buffer(),
                                fitz.Rect(0,0,clip.width,clip.height),region.image_ocr_regions)
                            region.image_labels=planned
                            figure_styles.append({'page':index+1,'font_size':planned[0]['draw_size'] if planned else None,
                                'translated_labels':len(planned),'preserved_labels':len(preserved)})
                            if preserved:warnings.append({'page':index+1,'kind':'figure','message':f'{len(preserved)} 个图标签因空间、重叠或文字未变化而保留原样。'})
                        if region.image_labels:
                            images.append(region);page.add_redact_annot(fitz.Rect(region.image_clip),fill=False)
                    continue
                if policy=='translate' and region.translation:
                    page.add_redact_annot(fitz.Rect(region.bbox),fill=False);write.append(region)
            for box in omitted:page.add_redact_annot(box,fill=(1,1,1))
            if write or images or omitted:page.apply_redactions(images=0,graphics=0,text=0)
            for region in write:
                if id(region) in heading_skip or id(region) in prose_skip:continue
                if id(region) in prose:
                    style=draw_prose(page,prose[id(region)],warnings,index,chinese_font_buffer())
                    heading_styles.extend(style.pop('headings'))
                    prose_styles.append(style);continue
                if id(region) in headings:
                    heading_styles.append(put_heading(page,headings[id(region)],index));continue
                box,text,size=text_placement(source,region)
                put_text(page,box,text,size,warnings,index,align=region.align)
            for region in images:
                clip=fitz.Rect(region.image_clip)
                figure=fitz.open();warning_start=len(warnings)
                try:
                    layer=figure.new_page(width=clip.width,height=clip.height)
                    layer.insert_image(layer.rect,stream=clean_label_pixels(region.image_png,region.image_labels,region.dense_table))
                    labels=region.image_labels
                    if region.dense_table:
                        from .table_layout import draw_cell_paragraphs
                        labels,count,minimum=draw_cell_paragraphs(layer,region,warnings,index,put_text)
                        table_styles.append({'page':index+1,'cells':count,'minimum_font_size':round(minimum,2),'cell_padding':True})
                    for label in labels:
                        x0,y0,x1,y1=label['bbox'];scale=region.image_scale
                        box=fitz.Rect(label.get('draw_box',(x0/scale,y0/scale,x1/scale,y1/scale)))
                        rotation=label.get('rotation',0)
                        height=box.width if rotation in (90,270) else box.height
                        put_text(layer,box,label['translation'],label.get('draw_size',max(2.6,height*.72)),warnings,index,'图内文字',label.get('color',(0,0,0)),rotation)
                    page.show_pdf_page(clip,figure,0)
                except (ValueError,RuntimeError) as exc:
                    del warnings[warning_start:]
                    region.error=str(exc)
                    warnings.append({'page':index+1,'kind':'image','message':region.error+'；已保留原图。'})
                    page.insert_image(clip,stream=region.image_png,overlay=True)
                finally:figure.close()
        if conf['mode']=='chinese':output.insert_pdf(chinese)
        else:
            for index in range(len(pages)):
                source=original[index].rect
                page=output.new_page(width=source.width*2,height=source.height)
                page.show_pdf_page(fitz.Rect(0,0,source.width,source.height),original,index)
                page.show_pdf_page(fitz.Rect(source.width,0,source.width*2,source.height),chinese,index)
        from .pdf_metadata import set_pdf_metadata
        set_pdf_metadata(output,{'title':Path(destination).stem,'creator':'PaperBridge','subject':'In-place Chinese translation'})
        check_cancel(cancel)
        temp=Path(destination).with_suffix('.pdf.tmp')
        output.save(str(temp),garbage=4,deflate=True);temp.replace(destination)
        report.update(output_pages=len(output),processed_pages=len(pages),layout='original',mode=conf['mode'],
                      translated_regions=total,translated_images=sum(r.kind=='image' and bool(r.image_labels) and not r.error for rows in pages for r in rows),
                      images_without_detected_english=sum(r.kind=='image' and bool(r.translation) and not r.image_labels and not r.error for rows in pages for r in rows),
                      embedded_chinese_font='Droid Sans Fallback Regular',
                      heading_styles=heading_styles,table_styles=table_styles,prose_styles=prose_styles,figure_styles=figure_styles,
                      warnings=warnings,status='completed_with_warnings' if warnings else 'completed',
                      output=str(destination),source=original.name)
        if conf['mode']=='both':
            chinese_destination=output_path(conf,original.name,'mono')
            check_cancel(cancel)
            set_pdf_metadata(chinese,{'title':chinese_destination.stem,'creator':'PaperBridge','subject':'In-place Chinese translation'})
            temp_chinese=chinese_destination.with_suffix('.pdf.tmp')
            chinese.save(str(temp_chinese),garbage=4,deflate=True);temp_chinese.replace(chinese_destination)
            report['outputs']={'bilingual':str(destination),'chinese':str(chinese_destination)}
            chinese_report={**report,'mode':'chinese','output':str(chinese_destination),'output_pages':len(chinese)}
            chinese_destination.with_suffix('.report.json').write_text(json.dumps(chinese_report,ensure_ascii=False,indent=2),encoding='utf-8')
        Path(destination).with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    finally:output.close();chinese.close()
