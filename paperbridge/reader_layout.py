"""Preserve figures, explain their labels under captions, and paginate prose."""
import json
import re
import math
from pathlib import Path
import pymupdf as fitz
from .llm import check_cancel
from .output_names import output_path
from .paragraph_layout import caption, normalize_prose, wrap_lines, plan_prose

def glossary_terms(labels):
    from .figure_layout import identifier
    result=[];seen=set()
    for label in labels:
        text=re.sub(r'\s+',' ',label['text']).strip()
        key=text.casefold()
        if key in seen or label.get('score',1)<.65 or not re.search('[A-Za-z]{2}',text):continue
        if identifier(text,figure=True):continue
        words=re.findall(r'(?<![A-Za-z0-9])[A-Za-z]{3,}(?![A-Za-z0-9])',text)
        units={'nacl','nahco','naco','naso','nahpo','mm','mol','rpm','min','sec','ic','log'}
        if not any(w.casefold() not in units for w in words):continue
        seen.add(key);result.append({**label,'text':text})
    return result

def link_paragraphs(pages,original):
    links=[];owners={}
    def prose(r,p):
        b=fitz.Rect(r.bbox)
        return r.kind in ('text','continuation') and len(r.text)>30 and not caption(r.text) and b.width>p.rect.width*.3
    for index in range(len(pages)-1):
        left=[r for r in pages[index] if prose(r,original[index])]
        right=[r for r in pages[index+1] if prose(r,original[index+1])]
        if not left or not right:continue
        a=max(left,key=lambda r:((r.bbox[0]+r.bbox[2])/2>=original[index].rect.width/2,r.bbox[1]))
        b=min(right,key=lambda r:((r.bbox[0]+r.bbox[2])/2>=original[index+1].rect.width/2,r.bbox[1]))
        if a.bbox[3]<original[index].rect.height*.58 or b.bbox[1]>original[index+1].rect.height*.4:continue
        if re.search(r'[.!?;:]\s*$',a.text) or not re.match(r'^[a-z]',b.text):continue
        master=owners.get(id(a),a)
        if master.source_fragments is None:master.source_fragments=[master.text];master.linked_parts=[]
        master.source_fragments.append(b.text);master.linked_parts.append(b)
        master.text=master.text[:-1]+b.text if master.text.endswith('-') else master.text+' '+b.text
        b.kind='continuation';owners[id(b)]=master
        links.append({'from_page':index+1,'to_page':index+2})
    return links

def draw_items(page,box,items,cancel):
    """Return undrawn content; never reduce prose font size to force a fit."""
    from .original import chinese_font_buffer,put_heading,heading_layout
    font=fitz.Font(fontbuffer=chinese_font_buffer())
    page.insert_font(fontname='PaperBridgeEmbeddedCJK',fontbuffer=chinese_font_buffer())
    y=box.y0
    for i,item in enumerate(items):
        check_cancel(cancel)
        if 'heading' in item:
            h=dict(item['heading']);_,_,ink_height=heading_layout(h,box.width);height=ink_height+8
            if y+height+28>box.y1:return items[i:]
            h['box']=fitz.Rect(box.x0,y,box.x1,y+height-8)
            put_heading(page,h,page.number);y+=height;continue
        text=normalize_prose(item['text']);size=item.get('size',9.5)
        indent=0 if item.get('continued') or item.get('glossary') else size*2
        lines=wrap_lines(text,font,size,box.width,indent)
        capacity=max(0,math.floor((box.y1-y-(font.ascender-font.descender)*size)/(size*1.32))+1)
        count=min(capacity,len(lines))
        if count<len(lines) and count:
            # Keep complete sentences together whenever one fits this frame.
            ends=[j+1 for j,line in enumerate(lines[:count]) if re.search('[。！？]$',line)]
            if ends:count=ends[-1]
        if not count:return items[i:]
        for j,line in enumerate(lines[:count]):
            page.insert_text((box.x0+(indent if j==0 else 0),y+font.ascender*size),line,
                             fontname='PaperBridgeEmbeddedCJK',fontsize=size,color=(0,0,0))
            y+=size*1.32
        if count<len(lines):
            # Wrap_lines normalizes spaces; preserve all remaining tokens in order.
            consumed=''.join(lines[:count]);cursor=0
            for char in consumed:
                while cursor<len(text) and text[cursor].isspace() and char!=text[cursor]:cursor+=1
                if cursor<len(text) and text[cursor]==char:cursor+=1
            tail={**item,'text':text[cursor:].lstrip(),'continued':True}
            return [tail]+items[i+1:]
        y+=5
    return []

def export_reader(original,pages,conf,destination,report,progress,cancel):
    from .original import plan_headings,put_heading,put_text,text_placement
    main=fitz.open();main.insert_pdf(original,from_page=0,to_page=len(pages)-1)
    chinese=fitz.open();output=fitz.open();major=0;warnings=[];mapping=[];styles=[];glossaries=[];carry=[]
    try:
        for index,rows in enumerate(pages):
            check_cancel(cancel);progress(1,1,f'正文连续排版：第 {index+1}/{len(pages)} 页')
            source=original[index];page=main[index];extras=[]
            from .pdf_text import fast_drawings
            rules=[fitz.Rect(d['rect']) for d in fast_drawings(source)
                   if fitz.Rect(d['rect']).height<2 and fitz.Rect(d['rect']).width>source.rect.width*.25]
            headings,skip,major=plan_headings(source,rows,major)
            prose,prose_skip=plan_prose(source,rows,headings,skip,flow=True)
            frames=[]
            for key,plan in prose.items():
                b=fitz.Rect(plan['box']);bottom=source.rect.height-42
                for r in rows:
                    ob=fitz.Rect(r.bbox)
                    if r.kind=='continuation' and ob.y1<=b.y0+5 and abs(ob.x0-b.x0)<26 and abs(ob.x1-b.x1)<26:
                        band=fitz.Rect(b.x0,ob.y0,b.x1,b.y0)
                        if not any(other.kind!='continuation' and fitz.Rect(other.bbox).intersects(band)
                                   and fitz.Rect(other.bbox).y0<b.y0-1 for other in rows):b.y0=ob.y0
                for r in rows:
                    if id(r)==key or id(r) in prose_skip or r.kind=='continuation':continue
                    ob=fitz.Rect(r.bbox)
                    if ob.y0>b.y0+1 and ob.x0<b.x1 and ob.x1>b.x0:bottom=min(bottom,ob.y0-4)
                for rule in rules:
                    if rule.y0>b.y0+8 and rule.x0<b.x1 and rule.x1>b.x0:bottom=min(bottom,rule.y0-4)
                b.y1=bottom
                frames.append({'box':b,'items':plan['items'],'kind':'prose'})
            notes=[]
            if conf.get('caption_glossary'):
                for r in rows:
                    if r.kind!='image':continue
                    if r.error:warnings.append({'page':index+1,'kind':'image','message':r.error})
                    if not r.image_labels:continue
                    image=fitz.Rect(r.bbox)
                    candidates=[c for c in rows if c.kind=='text' and caption(c.text) and c.bbox[1]>=image.y1-3
                                and c.bbox[0]<image.x1 and c.bbox[2]>image.x0 and c.bbox[1]-image.y1<60]
                    cap=min(candidates,key=lambda c:c.bbox[1]) if candidates else None
                    if not cap and (image.height<65 or image.y0<140):continue
                    anchor=fitz.Rect(cap.bbox) if cap else image
                    items=[{'text':'图中英文释义：','size':8,'glossary':True}]
                    pairs=[f"{l['text']}：{l['translation']}" for l in r.image_labels
                           if l['text'].strip()!=l['translation'].strip() and re.search('[\u4e00-\u9fff]',l['translation'])]
                    missing=len(r.image_labels)-len(pairs)
                    if missing:warnings.append({'page':index+1,'kind':'image','message':f'{missing} 个图中文字未得到中文释义，原图保留。'})
                    if not pairs:continue
                    items.append({'text':'；'.join(pairs)+'。','size':8,'glossary':True})
                    notes.append({'box':fitz.Rect(anchor.x0,anchor.y1+5,anchor.x1,source.rect.height-42),'items':items,'kind':'glossary'})
                    glossaries.append({'page':index+1,'terms':len(r.image_labels),'caption':cap.text if cap else None})
            # Allocate notes before body below them; figures and references are hard boundaries.
            from .original import chinese_font_buffer
            font=fitz.Font(fontbuffer=chinese_font_buffer())
            for note in notes:
                b=note['box'];bottom=b.y1
                for r in rows:
                    ob=fitz.Rect(r.bbox)
                    fixed=(r.kind in ('image','reference','formula','code','identifier') or
                           (r.kind=='text' and id(r) not in prose and id(r) not in prose_skip))
                    if fixed and ob.y0>=b.y0 and ob.x0<b.x1 and ob.x1>b.x0:bottom=min(bottom,ob.y0-4)
                height=sum(len(wrap_lines(normalize_prose(it['text']),font,8,b.width,0))*8*1.32+5 for it in note['items'])+4
                for rule in rules:
                    if rule.y0>=b.y0 and rule.x0<b.x1 and rule.x1>b.x0:bottom=min(bottom,rule.y0-3)
                b.y1=min(bottom,b.y0+height)
                for frame in frames:
                    f=frame['box']
                    if f.x0<b.x1 and f.x1>b.x0 and f.y0>=b.y0-5 and f.y0<b.y1+5:f.y0=b.y1+5
                if b.height<30:
                    hint=fitz.Rect(b);hint.y0-=4
                    if hint.height>=10.5:
                        frames.append({'box':hint,'items':[{'text':'图中英文释义见续页。','size':8,'glossary':True}],'kind':'glossary'})
                    extras.extend(note['items'])
                else:frames.append(note)
            write=[]
            for r in rows:
                if r.kind in ('reference','image','identifier'):continue
                policy=conf.get({'formula':'formulas','code':'code'}.get(r.kind,''),'translate')
                if r.preserve_native and policy!='omit':policy='keep'
                if r.kind=='continuation' or policy=='omit' or (policy=='translate' and r.translation):
                    page.add_redact_annot(fitz.Rect(r.bbox),fill=False)
                if policy=='translate' and r.translation:write.append(r)
            page.apply_redactions(images=0,graphics=0,text=0)
            for r in write:
                if id(r) in prose or id(r) in prose_skip or id(r) in skip:continue
                if id(r) in headings:put_heading(page,headings[id(r)],index)
                else:
                    b,text,size=text_placement(source,r)
                    put_text(page,b,text,size,warnings,index,align=r.align)
            continuous=not conf.get('caption_glossary')
            if continuous:
                safe=[]
                fixed=[fitz.Rect(r.bbox) for r in rows if r.kind!='continuation'
                       and id(r) not in prose and id(r) not in prose_skip and id(r) not in skip]
                for frame in frames:
                    segments=[fitz.Rect(frame['box'])]
                    for obstacle in fixed:
                        carved=[]
                        for b in segments:
                            if not b.intersects(obstacle):carved.append(b);continue
                            if obstacle.y0-4>b.y0:carved.append(fitz.Rect(b.x0,b.y0,b.x1,obstacle.y0-4))
                            if obstacle.y1+4<b.y1:carved.append(fitz.Rect(b.x0,obstacle.y1+4,b.x1,b.y1))
                        segments=carved
                    for n,b in enumerate(segments):safe.append({**frame,'box':b,'items':frame['items'] if n==0 else []})
                    if not segments:carry.extend(frame['items'])
                frames=safe
            pending=carry if continuous else [];carry=[]
            for frame in sorted(frames,key=lambda f:((f['box'].x0+f['box'].x1)/2>=source.rect.width/2,f['box'].y0)):
                items=pending+frame['items'] if continuous else frame['items']
                rest=draw_items(page,frame['box'],items,cancel) if frame['box'].height>0 else items
                if continuous:pending=rest
                else:extras.extend(rest)
                if frame['kind']=='prose':styles.append({'page':index+1,'font_size':9.5,'first_line_indent':2,'bbox':list(frame['box'])})
            chinese.insert_pdf(main,from_page=index,to_page=index);mapping.append(index)
            if continuous:
                # Stream prose through following columns/pages instead of making
                # an almost empty continuation page after every source page.
                boundary=index==len(pages)-1 or any(r.kind=='reference' for r in pages[index+1])
                if boundary:extras.extend(pending)
                else:carry=pending
            while extras:
                check_cancel(cancel)
                continuation=chinese.new_page(width=source.rect.width,height=source.rect.height)
                remaining=draw_items(continuation,fitz.Rect(42,48,source.rect.width-42,source.rect.height-48),extras,cancel)
                if remaining==extras:raise ValueError('续页内容无法排入页面。')
                extras=remaining;mapping.append(index)
                continuation.insert_font(fontname='PaperBridgeEmbeddedCJK',fontbuffer=chinese_font_buffer())
                continuation.insert_text((42,source.rect.height-25),f'原文第 {index+1} 页 · 译文续页',fontname='PaperBridgeEmbeddedCJK',fontsize=8)
        if conf['mode']=='chinese':output.insert_pdf(chinese)
        else:
            for ti,si in enumerate(mapping):
                rect=original[si].rect;canvas=output.new_page(width=rect.width*2,height=rect.height)
                canvas.show_pdf_page(fitz.Rect(0,0,rect.width,rect.height),original,si)
                canvas.show_pdf_page(fitz.Rect(rect.width,0,rect.width*2,rect.height),chinese,ti)
        check_cancel(cancel)
        def save(doc,path):
            from .pdf_metadata import set_pdf_metadata
            set_pdf_metadata(doc,{'title':path.stem,'creator':'PaperBridge'})
            temp=path.with_suffix('.pdf.tmp');doc.save(str(temp),garbage=4,deflate=True);temp.replace(path)
        destination=Path(destination);save(output,destination)
        report.update(output=str(destination),source=original.name,mode=conf['mode'],layout='original',
                      output_pages=len(output),processed_pages=len(pages),source_page_mapping=mapping,
                      translated_regions=sum(bool(r.translation) for row in pages for r in row),translated_images=0,
                      glossary_figures=glossaries,prose_styles=styles,heading_styles=[],table_styles=[],figure_styles=[],
                      warnings=warnings,status='completed_with_warnings' if warnings else 'completed')
        if conf['mode']=='both':
            path=output_path(conf,original.name,'mono');save(chinese,path)
            report['outputs']={'bilingual':str(destination),'chinese':str(path)}
            path.with_suffix('.report.json').write_text(json.dumps({**report,'mode':'chinese','output':str(path)},ensure_ascii=False,indent=2),encoding='utf-8')
        destination.with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    finally:main.close();chinese.close();output.close()
