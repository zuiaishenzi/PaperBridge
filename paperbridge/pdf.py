"""Extract PDF regions and produce paginated, reflowed Chinese output."""
import html
import io
import json
import hashlib
import re
import tempfile
import unicodedata
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass
from pathlib import Path
import pymupdf as fitz
from .llm import check_cancel, Cancelled, CombinedCancel
from . import config

@dataclass
class Region:
    page: int
    bbox: tuple
    text: str = ''
    kind: str = 'text'
    translation: str = ''
    error: str = ''
    embedded_text: str = ''
    dense_table: bool = False
    image_png: bytes = b''
    image_scale: float = 1
    image_clip: tuple = ()
    image_labels: list = None
    align: int = 0
    image_ocr_regions: list = None
    image_native_labels: list = None
    source_fragments: list = None
    linked_parts: list = None
    preserve_native: bool = False
    protection_reason: str = ''

REFERENCE = re.compile(r'^(?:(?:[IVX]+|\d+)[.\s]+)?(?:REFERENCES(?: AND NOTES)?|BIBLIOGRAPHY|LITERATURE CITED)\s*[:.]?\s*$', re.I)
BIO = re.compile(r'^[A-Z][a-z]+(?:\s+[A-Z][a-z]+|\s+[A-Z]\.){1,4}\s*(?:\([^)]*\))?\s+(?:received|is |was |obtained|has )')

def mark_references(ordered,width,index,conf,state):
    in_refs,ref_start,bio_seen=state
    for region in ordered:
        if region.kind=='text' and REFERENCE.fullmatch(region.text):
            in_refs,ref_start=True,ref_start or index+1
        override=int(conf.get('reference_page') or 0);end=int(conf.get('reference_end_page') or 0)
        if override:
            in_refs=index+1>=override and (not end or index+1<=end)
            if in_refs:ref_start=override
        elif in_refs and region.kind=='text' and BIO.match(region.text):in_refs,bio_seen=False,True
        if in_refs:region.kind='reference'
    if not int(conf.get('reference_page') or 0):
        from .references import protect_columns
        protect_columns(ordered,width,REFERENCE,BIO)
        if any(r.kind=='reference' for r in ordered):ref_start=ref_start or index+1
    return in_refs,ref_start,bio_seen

def extract_references(path,conf,progress=None,cancel=None):
    """Professional preparation needs reference text, not legacy figure scans."""
    from .pdf_text import text_blocks
    rows=[];state=(False,None,False)
    with fitz.open(path) as doc:
        if doc.needs_pass:raise ValueError('PDF 已加密；请先提供可读取的解密副本。')
        for index,page in enumerate(doc):
            check_cancel(cancel);regions=[]
            if progress:progress(index,len(doc),f'快速检查参考文献：第 {index+1}/{len(doc)} 页')
            for block in text_blocks(page):
                box=fitz.Rect(block['bbox'])
                if block['type']!=0 or box.y1<45 or box.y0>page.rect.height-35:continue
                text=clean('\n'.join(''.join(s['text'] for s in l['spans']) for l in block['lines']))
                if text:regions.append(Region(index,tuple(box),text))
            ordered=reading_order(regions,page.rect.width)
            state=mark_references(ordered,page.rect.width,index,conf,state);rows.append(ordered)
        if not any(r.text for page in rows for r in page):raise ValueError('未提取到文字：扫描型 PDF 需要先 OCR。')
        return rows,dict(source_pages=len(doc),reference_start_page=state[1],protected_structures=[],biographies_detected=state[2],
                         regions={k:sum(r.kind==k for page in rows for r in page) for k in ('text','image','formula','code','reference')})

def clean(text):
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'(?<=[a-z])-\n(?=[a-z])', '', text)
    return re.sub(r'\s+', ' ', text).strip()

def reading_order(regions, width):
    # Wide blocks divide a page into bands; read left then right within each band.
    wide = sorted([r for r in regions if r.bbox[2] - r.bbox[0] > width * .65 or
                   (r.bbox[0]<width*.25 and REFERENCE.fullmatch(r.text))], key=lambda r:r.bbox[1])
    narrow = [r for r in regions if r not in wide]
    ordered = []
    for divider in wide:
        band = [r for r in narrow if (r.bbox[1]+r.bbox[3])/2 < divider.bbox[1]]
        ordered.extend(sorted(band, key=lambda r:(r.bbox[0] >= width/2, r.bbox[1], r.bbox[0])))
        narrow = [r for r in narrow if r not in band]
        ordered.append(divider)
    ordered.extend(sorted(narrow, key=lambda r:(r.bbox[0] >= width/2, r.bbox[1], r.bbox[0])))
    return ordered

def drawing_clusters(page,path,conf,drawings):
    source=Path(path);stat=source.stat()
    key=hashlib.sha256(f'geometry-v1|{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{page.number}'.encode()).hexdigest()
    cache=Path(conf.get('cache_dir') or config.DATA/'cache')/'geometry'
    target=cache/(key+'.json')
    if target.exists():
        try:return [fitz.Rect(box) for box in json.loads(target.read_text(encoding='utf-8'))]
        except (ValueError,OSError,TypeError):pass
    boxes=page.cluster_drawings(drawings=drawings,x_tolerance=12,y_tolerance=12)
    try:
        cache.mkdir(parents=True,exist_ok=True)
        temporary=target.with_suffix(f'.{threading.get_ident()}.tmp')
        temporary.write_text(json.dumps([list(box) for box in boxes]),encoding='utf-8');temporary.replace(target)
    except OSError:pass  # An unavailable cache must not stop translation.
    return boxes

def extract(path, conf, progress=None, cancel=None):
    doc = fitz.open(path)
    try:
        if doc.needs_pass:
            raise ValueError('PDF 已加密；请先提供可读取的解密副本。')
        pages, in_refs, ref_start, bio_seen = [], False, None, False
        protected=[]
        for index, page in enumerate(doc):
            check_cancel(cancel)
            if progress:progress(index,len(doc),f'结构识别：第 {index+1}/{len(doc)} 页（正文、公式、表格）')
            from .pdf_text import text_blocks,fast_drawings
            blocks = text_blocks(page)
            need_image_text=bool(conf.get('caption_glossary') or conf.get('images')=='translate')
            textpage=page.get_textpage() if need_image_text else None
            drawings=fast_drawings(page)
            regions = []
            visuals = [fitz.Rect(image['bbox']) for image in page.get_image_info()]
            # Preserve vector figures/tables as clipped images, including their internal labels.
            visuals += [fitz.Rect(r) for r in drawing_clusters(page,path,conf,drawings)
                        if r.width > 60 and r.height > 35 and r.width*r.height < page.rect.width*page.rect.height*.8]
            tables=[]
            if conf.get('structure_protection',True):
                from .structure import table_boxes
                tables=table_boxes(page,visuals,blocks,drawings);visuals+=tables
            merged = []
            for box in visuals:
                box = box & page.rect
                if box.is_empty:
                    continue
                overlap = [r for r in merged if r.intersects(box)]
                for other in overlap:
                    box |= other
                    merged.remove(other)
                merged.append(box)
            for box in merged:
                embedded=page.get_textbox(box,textpage=textpage).strip() if need_image_text else ''
                dense=box.width>350 and box.height>350 and len(drawings)>200
                table=any((box & t).get_area()/max(t.get_area(),1)>.7 for t in tables)
                regions.append(Region(index, tuple(box), kind='image',embedded_text=embedded,dense_table=dense or table,
                                      preserve_native=table,protection_reason='table' if table else ''))
                if table:protected.append({'page':index+1,'kind':'table','bbox':list(box)})
            text_blocks=[]
            for block in blocks:
                if block['type']!=0:continue
                if conf.get('structure_protection',True):
                    from .structure import text_segments
                    text_blocks.extend({**block,'lines':lines,'bbox':tuple(box),'native_formula':formula}
                                       for lines,box,formula in text_segments(block,merged))
                else:text_blocks.append(block)
            for block in text_blocks:
                if block['type'] != 0:
                    continue
                lines = block['lines']
                raw = '\n'.join(''.join(s['text'] for s in line['spans']) for line in lines)
                text = clean(raw)
                if not text:
                    continue
                box = fitz.Rect(block['bbox'])
                if box.y1 < 45 or box.y0 > page.rect.height - 35:
                    continue  # running header / license footer
                if any((box & image).get_area() / max(box.get_area(), 1) > .7 for image in merged):
                    continue
                spans = [s for l in lines for s in l['spans']]
                math_chars = sum(len(s['text']) for s in spans if any(x in s['font'].lower() for x in ('symbol','math','cmsy','cmmi','mtsyn','rblmi')))
                mono_chars = sum(len(s['text']) for s in spans if any(x in s['font'].lower() for x in ('courier','mono','consolas')))
                kind = 'text'
                from .figure_layout import identifier
                if block.get('native_formula'):kind='formula'
                elif mono_chars > len(raw)*.5 or re.search(r'\b(?:def \w+\(|#include|function \w+\(|public static)\b', raw):
                    kind = 'code'
                elif (math_chars > len(raw)*.25 or re.search(r'[=∑∫≤≥].*\(\d+\)\s*$', text)) and len(text) < 550:
                    kind = 'formula'
                elif identifier(text) and not REFERENCE.fullmatch(text):kind='identifier'
                native=kind=='formula' and conf.get('structure_protection',True)
                regions.append(Region(index, tuple(box), raw if kind == 'code' else text, kind,
                                      preserve_native=native,protection_reason='formula' if native else ''))
                if native:protected.append({'page':index+1,'kind':'formula','bbox':list(box)})
            if conf.get('layout')=='original' and index==0:
                # A title spread across separate PDF blocks must be translated
                # as a complete sentence, otherwise adjacent lines repeat words.
                titles=[]
                for region in regions:
                    if region.kind!='text' or region.bbox[1]>page.rect.height*.2:continue
                    font_sizes=[s['size'] for block in blocks if block['type']==0 and tuple(block['bbox'])==region.bbox for line in block['lines'] for s in line['spans']]
                    center=(region.bbox[0]+region.bbox[2])/2
                    if font_sizes and max(font_sizes)>=18 and abs(center-page.rect.width/2)<page.rect.width*.08:
                        titles.append(region)
                titles.sort(key=lambda r:r.bbox[1])
                for region in titles:region.align=1
                if len(titles)>1 and all(b.bbox[1]-a.bbox[3]<20 for a,b in zip(titles,titles[1:])):
                    title_box=fitz.Rect(titles[0].bbox)
                    for region in titles[1:]:title_box|=fitz.Rect(region.bbox)
                    for region in titles:regions.remove(region)
                    regions.append(Region(index,tuple(title_box),' '.join(r.text for r in titles),align=1))
            ordered = reading_order(regions, page.rect.width)
            in_refs,ref_start,bio_seen=mark_references(ordered,page.rect.width,index,conf,(in_refs,ref_start,bio_seen))
            if conf.get('layout')=='original':
                from .paragraph_layout import merge_fragments
                ordered=merge_fragments(page,ordered)
            pages.append(ordered)
        if not any(r.text for rows in pages for r in rows):
            raise ValueError('未提取到文字：扫描型 PDF 需要先 OCR，此版本不内置 OCR。')
        return pages, dict(source_pages=len(doc), reference_start_page=ref_start,protected_structures=protected,
                          biographies_detected=bio_seen,
                          regions={kind:sum(r.kind==kind for rows in pages for r in rows)
                                   for kind in ('text','image','formula','code','reference')})
    finally:
        doc.close()

CSS = '''body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.55; color: #172b40; }
h2 { font-size: 15pt; color: #126b72; margin-bottom: 14pt; }
p { margin: 0 0 9pt; text-indent: 2em; } img { max-width: 100%; }
.small { font-size: 8pt; color: #617487; } .ref { font-size: 8.5pt; color: #303c49; }
pre { font-size: 8pt; white-space: pre-wrap; }'''

def story_pdf(content, directory):
    story = fitz.Story(html=content, user_css=CSS, archive=fitz.Archive(str(directory)))
    def rectfn(rect_num, filled):
        media = fitz.Rect(0, 0, 595, 842)
        return media, fitz.Rect(36, 36, 559, 803), None
    return story.write_with_links(rectfn)

def translation_batches(work,conf):
    """Small ordered groups of text only, bounded including JSON overhead."""
    groups=[];current=[]
    for region in work:
        if not conf.get('batch_requests',True) or region.kind!='text':
            if current:groups.append(current);current=[]
            groups.append([region]);continue
        candidate=current+[region]
        size=len(json.dumps({str(i):r.text for i,r in enumerate(candidate)},ensure_ascii=False))
        if current and (len(candidate)>6 or size>int(conf['max_chars'])):
            groups.append(current);current=[region]
        else:current=candidate
    if current:groups.append(current)
    return groups

def translate_regions(pages, original, conf, translator, progress, cancel):
    """Only network calls run in workers. All PyMuPDF access stays on this thread."""
    workers = int(conf.get('concurrency',4))
    if not 1 <= workers <= 16:
        raise ValueError('并发请求数应为 1 至 16。')
    work = [r for rows in pages for r in rows if not r.preserve_native and (r.kind == 'text' or
            (r.kind=='image' and conf.get('caption_glossary')) or
            (r.kind in ('formula','code','image') and conf[{'formula':'formulas','code':'code','image':'images'}[r.kind]]=='translate'))]
    total, completed = len(work), 0
    groups=translation_batches(work,conf)
    progress(0,total,f'并发翻译：{workers} 路，{total} 个区域合并为 {len(groups)} 个任务')
    original_cancel=translator.cancel
    run_cancel=CombinedCancel(cancel or original_cancel)
    translator.cancel=run_cancel
    pool = ThreadPoolExecutor(max_workers=workers,thread_name_prefix='paperbridge-llm')
    pending, iterator = {}, iter(groups)
    def translate(region,png=None,method='vision'):
        translator.set_context(region.page+1,region.kind)
        try:
            check_cancel(run_cancel)
            if png is not None:
                if method in ('original','glossary'):
                    from .ocr import recognize_layout
                    translator._status('OCR 定位图中文字')
                    found={'regions':region.image_native_labels} if region.image_native_labels else recognize_layout(png,run_cancel)
                    region.image_ocr_regions=found.get('regions',[])
                    from .figure_layout import translatable
                    if method=='glossary':
                        from .reader_layout import glossary_terms
                        labels=glossary_terms(found.get('regions',[]))
                    else:labels=[r for r in found.get('regions',[]) if translatable(r)]
                    translations=translator.translate_labels([r['text'] for r in labels])
                    region.image_labels=[{**r,'translation':t} for r,t in zip(labels,translations)]
                    return '\n'.join(translations) if translations else '此图无可翻译英文文字'
                if method=='embedded':return translator.translate_image_text(region.embedded_text)
                if method=='ocr':
                    from .ocr import recognize
                    translator._status('本地 OCR 识别')
                    text=recognize(png,run_cancel)
                    return translator.translate_image_text(text)
                return translator.translate_image(png)
            return translator.translate(region.text,kind=region.kind)
        finally:translator.clear_context()
    def translate_many(group):
        translator.set_context(group[0].page+1,'text')
        try:
            check_cancel(run_cancel)
            return translator.translate_batch([r.text for r in group])
        finally:translator.clear_context()
    def submit(group):
        check_cancel(cancel)
        if len(group)>1:
            pending[pool.submit(translate_many,group)]=group
            return
        region=group[0]
        if region.kind == 'image':
            setting=conf.get('image_method','auto')
            if setting not in ('auto','vision','ocr'):raise ValueError('无效图片识别方式。')
            embedded=len(re.findall('[A-Za-z]',region.embedded_text))>=20
            method=('embedded' if embedded else 'ocr' if region.dense_table else 'vision') if setting=='auto' else setting
            if conf.get('caption_glossary'):method='glossary'
            elif conf.get('layout')=='original':method='original'
            clip=(fitz.Rect(region.bbox)+(-1,-1,1,1)) & original[region.page].rect
            scale=min(3,2600/max(clip.width,clip.height)) if method in ('ocr','original','glossary') else min(2,1600/max(clip.width,clip.height))
            png=original[region.page].get_pixmap(clip=clip,matrix=fitz.Matrix(scale,scale),alpha=False).tobytes('png')
            if method in ('original','glossary'):
                region.image_png,region.image_scale,region.image_clip=png,scale,tuple(clip)
                from .figure_layout import native_labels
                if not region.dense_table:region.image_native_labels=native_labels(original[region.page],clip,scale)
            future=pool.submit(translate,region,png,method)
        else:
            future=pool.submit(translate,region)
        pending[future]=group
    try:
        # Bound queued image payloads; never rasterize an entire document into RAM.
        for _ in range(workers*2):
            region=next(iterator,None)
            if region is not None:submit(region)
        last_heartbeat=time.monotonic()
        while pending:
            check_cancel(cancel)
            ready,_=wait(pending,timeout=.1,return_when=FIRST_COMPLETED)
            if time.monotonic()-last_heartbeat>=1:
                details=translator.activity_summary()
                progress(completed,total,f'翻译 {completed}/{total} · 等待 {len(pending)} 个任务 · {details}')
                last_heartbeat=time.monotonic()
            for future in ready:
                group=pending.pop(future);region=group[-1]
                try:
                    values=future.result()
                    if len(group)==1:values=[values]
                    if len(values)!=len(group):raise ValueError('批量译文段落数量不匹配')
                    for item,value in zip(group,values):item.translation=value
                except Cancelled:raise
                except Exception as exc:
                    if region.kind!='image':raise
                    region.error=str(exc)
                completed+=len(group)
                message=f'翻译 {completed}/{total} · 第 {region.page+1}/{len(pages)} 页 · {workers} 路并发'
                if region.error:message+=f' · 图片失败，已保留原图：{region.error}'
                progress(completed,total,message)
                region=next(iterator,None)
                if region is not None:submit(region)
    finally:
        run_cancel.set()
        for future in pending:future.cancel()
        pool.shutdown(wait=True,cancel_futures=True)
        translator.cancel=original_cancel
    return completed

def run(source, conf, translator, progress=lambda *a:None, cancel=None, page_limit=None):
    source = Path(source).resolve()
    if source.suffix.lower() != '.pdf' or not source.is_file():
        raise ValueError('请选择存在的 PDF 文件。')
    if conf.get('engine','babeldoc')=='babeldoc':
        from .professional import run as professional_run
        try:return professional_run(source,conf,progress,cancel,page_limit)
        finally:translator.close()
    started=time.monotonic()
    pages, report = extract(source, conf,progress,cancel)
    report['extraction_seconds']=round(time.monotonic()-started,2)
    if page_limit:
        pages = pages[:page_limit]
    mode = conf.get('mode','bilingual')
    if mode not in ('bilingual','chinese','both'):
        raise ValueError('无效输出模式。')
    for key in ('images','formulas','code'):
        valid = ('keep','omit','translate')
        if conf.get(key) not in valid:
            raise ValueError(f'无效选项 {key}')
    output = fitz.open()
    chinese_output = fitz.open() if mode=='both' else None
    original = fitz.open(source)
    outdir = Path(conf['output_dir']).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    suffix = 'dual' if mode in ('bilingual','both') else 'mono'
    from .output_names import output_path
    destination = output_path(conf,source,suffix)
    if destination == source:
        raise ValueError('输出不能覆盖原文。')
    try:
        if conf.get('flow_paragraphs'):
            from .reader_layout import link_paragraphs
            report['linked_paragraphs']=link_paragraphs(pages,original)
        started=time.monotonic()
        completed = translate_regions(pages,original,conf,translator,progress,cancel)
        report['translation_performance']={**translator.metrics,'seconds':round(time.monotonic()-started,2)}
        progress(completed,completed,f"正文翻译完成：{report['translation_performance']['seconds']} 秒，{translator.metrics['requests']} 次请求，{translator.metrics['cache_hits']} 次缓存命中；正在排版")
        if conf.get('layout')=='original' or conf.get('caption_glossary') or conf.get('flow_paragraphs'):
            from .original import export_original
            report=export_original(original,pages,conf,destination,report,progress,cancel)
            return report
        with tempfile.TemporaryDirectory(prefix='paperbridge-') as temp:
            directory = Path(temp)
            for page_index, rows in enumerate(pages):
                check_cancel(cancel)
                progress(completed,completed,f'正在排版 PDF：第 {page_index+1}/{len(pages)} 页')
                content = [f'<h2>第 {page_index+1} 页 · 中文译文</h2>']
                segments, reference_boxes = [], []
                untranslated_page = bool(rows) and all(r.kind == 'reference' for r in rows)
                for n, region in enumerate(rows):
                    check_cancel(cancel)
                    policy = conf.get({'image':'images','formula':'formulas','code':'code'}.get(region.kind,''), '')
                    if region.preserve_native and policy!='omit':policy='keep'
                    if region.kind=='identifier':policy='keep'
                    if region.kind == 'reference':
                        # References get a dedicated page, avoiding HTML image auto-shrink at page bottoms.
                        if len(content)>1:
                            segments.append(('html',''.join(content)))
                        content=[]
                        reference_boxes.append(fitz.Rect(region.bbox))
                        continue
                    if reference_boxes:
                        segments.append(('reference',reference_boxes))
                        reference_boxes=[]
                    if not content:
                        content=[f'<h2>第 {page_index+1} 页 · 中文译文（续）</h2>']
                    if policy == 'omit':
                        continue
                    if policy == 'keep' or region.kind == 'image':
                        name = f'p{page_index}-{n}.png'
                        clip = fitz.Rect(region.bbox) + (-1,-1,1,1)
                        pix = original[page_index].get_pixmap(clip=clip, matrix=fitz.Matrix(2,2), alpha=False)
                        pix.save(str(directory/name))
                        width = min(510, max(30, fitz.Rect(region.bbox).width*1.35))
                        content.append(f'<p><img src="{name}" width="{width:.0f}"></p>')
                        if policy == 'translate':
                            content.append('<p class="small">图内文字 · 英中对照</p>')
                            if region.error:
                                content.append(f'<p>图片翻译未完成，已保留原图：{html.escape(region.error)}</p>')
                            else:
                                content.extend(f'<p>{html.escape(line)}</p>' for line in region.translation.splitlines() if line.strip())
                    else:
                        tag = 'pre' if region.kind == 'code' else 'p'
                        content.append(f'<{tag}>{html.escape(region.translation)}</{tag}>')
                if untranslated_page and rows:
                    translated = fitz.open()
                    translated.insert_pdf(original, from_page=page_index, to_page=page_index)
                else:
                    if len(content)>1:
                        segments.append(('html',''.join(content)))
                    if reference_boxes:
                        segments.append(('reference',reference_boxes))
                    translated=fitz.open()
                    for kind,value in segments:
                        if kind=='html':
                            part=story_pdf(value,directory)
                            translated.insert_pdf(part)
                            part.close()
                        else:
                            clip=fitz.Rect(value[0])
                            for box in value[1:]:clip |= box
                            clip=(clip+(-1,-1,1,1)) & original[page_index].rect
                            pix=original[page_index].get_pixmap(clip=clip,matrix=fitz.Matrix(2,2),alpha=False)
                            scale=min(523/clip.width,720/clip.height,1.5)
                            refpage=translated.new_page(width=595,height=842)
                            refpage.insert_text((36,35),'References (original)',fontsize=12,color=(.07,.42,.45))
                            refpage.insert_image(fitz.Rect(36,55,36+clip.width*scale,55+clip.height*scale),stream=pix.tobytes('png'))
                    if not len(translated):
                        translated.new_page(width=595,height=842)
                try:
                    for ti in range(len(translated)):
                        if chinese_output is not None:chinese_output.insert_pdf(translated,from_page=ti,to_page=ti)
                        if mode == 'chinese':
                            output.insert_pdf(translated, from_page=ti, to_page=ti)
                        else:
                            canvas = output.new_page(width=1190, height=842)
                            canvas.show_pdf_page(fitz.Rect(0,0,595,842), original, page_index)
                            canvas.show_pdf_page(fitz.Rect(595,0,1190,842), translated, ti)
                            canvas.draw_line((595,0),(595,842), color=(.8,.85,.88))
                            canvas.insert_text((600,832), f'Source {page_index+1} / Translation {ti+1}', fontsize=7)
                finally:
                    translated.close()
            check_cancel(cancel)
            from .pdf_metadata import set_pdf_metadata
            set_pdf_metadata(output,{'title':source.stem+' '+suffix,'creator':'PaperBridge','subject':'Academic PDF Chinese translation'})
            temp_output = destination.with_suffix('.pdf.tmp')
            output.save(str(temp_output), garbage=4, deflate=True)
            temp_output.replace(destination)
            report.update(output_pages=len(output), translated_regions=completed-sum(bool(r.error) for rows in pages for r in rows), processed_regions=completed, processed_pages=len(pages),
                          mode=mode, concurrency=int(conf.get('concurrency',4)),
                          translated_images=sum(r.kind=='image' and bool(r.translation) for rows in pages for r in rows),
                          output=str(destination), source=str(source))
            report['warnings']=[{'page':r.page+1,'kind':r.kind,'message':r.error} for rows in pages for r in rows if r.error]
            report['status']='completed_with_warnings' if report['warnings'] else 'completed'
            if chinese_output is not None:
                chinese_destination=output_path(conf,source,'mono')
                check_cancel(cancel)
                set_pdf_metadata(chinese_output,{'title':source.stem+' 中文','creator':'PaperBridge'})
                temp_chinese=chinese_destination.with_suffix('.pdf.tmp')
                chinese_output.save(str(temp_chinese),garbage=4,deflate=True);temp_chinese.replace(chinese_destination)
                report['outputs']={'bilingual':str(destination),'chinese':str(chinese_destination)}
                chinese_report={**report,'mode':'chinese','output':str(chinese_destination),'output_pages':len(chinese_output)}
                chinese_destination.with_suffix('.report.json').write_text(json.dumps(chinese_report,ensure_ascii=False,indent=2),encoding='utf-8')
            destination.with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            return report
    finally:
        translator.close()
        if chinese_output is not None:chinese_output.close()
        output.close()
        original.close()
