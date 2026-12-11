"""Own a short-lived mature layout engine; preserve native references/figures."""
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
import pymupdf as fitz
from .config import ROOT
from .llm import check_cancel,Cancelled
from .professional_layout import normalize_dropcaps,fit_first_page_title,restyle_section_titles,author_byline_boxes,fit_title_date
from .native_regions import insert_native_region
from .selection_fonts import normalize_cjk_font_metrics
from .pdf_links import rebuild_links,copy_link
from .output_names import output_path
from .translation_quality import prose_warnings,require_complete,clear_failure_reports
from .task_workspace import TaskWorkspace
from .pdf_metadata import set_pdf_metadata

PYTHON=ROOT/'.runtime/pdf2zh/Scripts/python.exe'

def available():return PYTHON.is_file() and (ROOT/'.runtime/engine-ready.json').is_file()

def _stop(process):
    if process.poll() is None:
        if os.name=='nt':
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW,timeout=10)
        else:process.terminate()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)

def worker(job,progress,cancel,prepare=False,script='engine_worker.py'):
    if not PYTHON.exists():raise ValueError('专业引擎尚未安装，请运行 install_engine.cmd。')
    command=[str(PYTHON),str(ROOT/script)]+(['--prepare'] if prepare else [])
    environment={**os.environ,'PYTHONUTF8':'1','PYTHONUNBUFFERED':'1'}
    environment.pop('PYTHONPATH',None)  # Never load desktop CPython 3.14 extensions in the 3.12 engine.
    process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        text=True,encoding='utf-8',env=environment,cwd=str(ROOT),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    events=queue.Queue();last=None;errors=[]
    def read_stdout():
        for line in process.stdout:
            if line.startswith('PAPERBRIDGE:'):
                try:events.put(json.loads(line[len('PAPERBRIDGE:'):]))
                except ValueError:pass
        events.put(None)
    def read_stderr():
        for line in process.stderr:
            if len(errors)<12:errors.append(line.strip())
    threading.Thread(target=read_stdout,daemon=True).start();threading.Thread(target=read_stderr,daemon=True).start()
    started=time.monotonic();last_message='正在启动专业引擎…';heartbeat=time.monotonic();last_percent=0
    try:
        if not prepare:process.stdin.write(json.dumps(job,ensure_ascii=False))
        process.stdin.close()
        while True:
            check_cancel(cancel)
            try:event=events.get(timeout=.2)
            except queue.Empty:
                if time.monotonic()-heartbeat>=2:
                    progress(last_percent,100,f'{last_message} · 已运行 {int(time.monotonic()-started)} 秒');heartbeat=time.monotonic()
                continue
            if event is None:break
            if event['event']=='progress':
                last_message=event['message'];last_percent=event['done'];progress(event['done'],event['total'],last_message);heartbeat=time.monotonic()
            elif event['event']=='error':raise RuntimeError(event['message'])
            else:last=event
        process.wait(timeout=10)
        if process.returncode or not last:
            message='；'.join(errors[-3:]) or '专业引擎没有生成译文。'
            key=(job or {}).get('conf',{}).get('api_key','')
            if key:message=message.replace(key,'***')
            raise RuntimeError(message[:1200])
        return last
    finally:
        _stop(process)
        for pipe in (process.stdout,process.stderr):pipe.close()

def prepare(progress=lambda *_:None,cancel=None):return worker(None,progress,cancel,prepare=True)

def protect_input(original,rows,destination,raster_placeholders=True,scanned_pages=()):
    """Remove protected text from model input, but reserve its visible area."""
    protected=[]
    with fitz.open(original.name) as input_pdf:
        for index,regions in enumerate(rows):
            zones=[];references=[]
            for region in regions:
                if region.kind in ('reference','image','code','formula','author'):
                    box=fitz.Rect(region.bbox)&original[index].rect
                    if box.is_empty:continue
                    if region.kind=='reference':references.append(box)
                    else:zones.append(box)
            # Restore continuous reference columns as a whole. Per-entry clips
            # can cut the antialiased fringe of a glyph at its bounding edge.
            merged=[]
            for box in sorted(references,key=lambda r:(round(r.x0/40),r.y0)):
                match=next((r for r in merged if abs(r.x0-box.x0)<30 and
                            box.y0>=r.y0 and box.y0-r.y1<12),None)
                if match is None:merged.append(fitz.Rect(box))
                else:match.include_rect(box)
            zones.extend((box+(-1,-1,1,1))&original[index].rect for box in merged)
            if not any(r.kind=='author' for r in regions):zones.extend(author_byline_boxes(original[index]))
            # Keep pictures in place even when they contain extractable English.
            for block in original[index].get_text('blocks',flags=fitz.TEXTFLAGS_BLOCKS & ~fitz.TEXT_PRESERVE_IMAGES):
                box=fitz.Rect(block[:4])
                if box.y1<original[index].rect.height*.06 or box.y0>original[index].rect.height*.95:
                    zones.append(box+(-.2,-.2,.2,.2))
            normalize_dropcaps(input_pdf[index],zones)
            for box in zones:input_pdf[index].add_redact_annot(box,fill=(1,1,1))
            if zones:
                from .image_colors import prepare_image_redactions
                prepare_image_redactions(input_pdf[index],zones)
                input_pdf[index].apply_redactions(images=2,graphics=1,text=0)
            if index in scanned_pages:
                from .scanned_pdf import remove_scan_background,remove_ocr_symbol_noise
                remove_scan_background(input_pdf[index])
                remove_ocr_symbol_noise(input_pdf[index])
            for box in zones:
                if raster_placeholders:
                    image=original[index].get_pixmap(clip=box,matrix=fitz.Matrix(1.5,1.5),alpha=False)
                    input_pdf[index].insert_image(box,stream=image.tobytes('png'))
                protected.append((index,tuple(box)))
        input_pdf.save(destination,garbage=4,deflate=True)
    return protected

def finish_outputs(source,mono_file,protected,conf,progress,cancel,link_stats=None,quality_warnings=None,export_timings=None):
    from .document_jobs import export_lock
    outdir=Path(conf['output_dir']);outdir.mkdir(parents=True,exist_ok=True)
    with export_lock(outdir,cancel),tempfile.TemporaryDirectory(prefix='.paperbridge-export-',dir=outdir) as staging:
        return _finish_outputs(source,mono_file,protected,conf,progress,cancel,Path(staging),link_stats,quality_warnings,export_timings)

def _finish_outputs(source,mono_file,protected,conf,progress,cancel,staging,link_stats=None,quality_warnings=None,export_timings=None):
    stamp=time.monotonic()
    def mark(name):
        nonlocal stamp
        now=time.monotonic()
        if export_timings is not None:export_timings[name]=round(now-stamp,3)
        stamp=now
    outdir=Path(conf['output_dir']);outdir.mkdir(parents=True,exist_ok=True)
    paths={};mode=conf['mode'];staged=[]
    with fitz.open(source) as original,fitz.open(mono_file) as mono:
        expected_pages=len(original)
        fit_first_page_title(original[0],mono[0])
        fit_title_date(original[0],mono[0])
        if len(mono)!=len(original):raise RuntimeError('专业引擎改变了页数，不能安全回填参考文献；已停止导入。')
        for index in range(len(original)):
            if abs(original[index].rect.width-mono[index].rect.width)>.1 or abs(original[index].rect.height-mono[index].rect.height)>.1:
                raise RuntimeError('专业引擎改变了页面尺寸，不能安全回填原始区域。')
            restyle_section_titles(mono[index])
        mark('layout_finishing')
        check_cancel(cancel)
        progress(98,100,'正在精简中文字体…')
        # Subset the translated document before grafting native figures and
        # references, so their original font programs are never rewritten.
        mono.subset_fonts(fallback=False)
        normalize_cjk_font_metrics(mono)
        mark('font_subsetting')
        check_cancel(cancel)
        for index,box_tuple in protected:
            check_cancel(cancel);box=fitz.Rect(box_tuple)
            mono[index].add_redact_annot(box,fill=(1,1,1))
        for index in sorted({i for i,_ in protected}):mono[index].apply_redactions(images=2,graphics=0,text=0)
        for index,box_tuple in protected:
            box=fitz.Rect(box_tuple)
            insert_native_region(mono[index],original,index,box)
        mark('native_region_restore')
        from .occlusion_repair import repair_white_masks
        repaired=repair_white_masks(mono,protected)
        if export_timings is not None:export_timings['occluded_characters_repaired']=repaired
        from .pdf_color_state import normalize_color_history
        normalized=normalize_color_history(mono)
        if export_timings is not None:export_timings['obsolete_color_setters_removed']=normalized
        progress(98,100,'正在对齐引用链接与译文…')
        stats=rebuild_links(original,mono,protected,cancel)
        if link_stats is not None:link_stats.update(stats)
        checks=prose_warnings(mono,protected)
        if quality_warnings is not None:quality_warnings.extend(checks)
        require_complete(source,conf,(quality_warnings or checks))
        mark('links_and_quality')
        if mode in ('chinese','both'):
            set_pdf_metadata(mono)
            target=output_path(conf,source,'mono');temporary=staging/target.name
            mono.save(temporary,garbage=4,deflate=True);staged.append((temporary,target));paths['chinese']=str(target)
        mark('mono_write')
        if mode in ('bilingual','both'):
            progress(98,100,'正在生成 dual 双语对照…')
            with fitz.open() as dual:
                for index,page in enumerate(original):
                    check_cancel(cancel);r=page.rect
                    canvas=dual.new_page(width=r.width*2,height=r.height)
                    canvas.show_pdf_page(fitz.Rect(0,0,r.width,r.height),original,index)
                    canvas.show_pdf_page(fitz.Rect(r.width,0,r.width*2,r.height),mono,index)
                # Internal links require all target pages to exist first.
                for index,page in enumerate(original):
                    canvas=dual[index];r=page.rect
                    for document,offset in ((original,0),(mono,r.width)):
                        for link in document[index].get_links():
                            target_offset=document[link['page']].rect.width if offset and link.get('kind') in (fitz.LINK_GOTO,fitz.LINK_NAMED) and link.get('page',-1)>=0 else 0
                            copied=copy_link(link,link['from'],offset,target_offset,document=document)
                            if copied:canvas.insert_link(copied)
                set_pdf_metadata(dual)
                target=output_path(conf,source,'dual');temporary=staging/target.name
                dual.save(temporary,garbage=4,deflate=True);staged.append((temporary,target));paths['bilingual']=str(target)
        mark('dual_write')
    check_cancel(cancel)
    for temporary,target in staged:
        with fitz.open(temporary) as checked:
            if len(checked)!=expected_pages:raise RuntimeError('导出页数校验失败。')
    for temporary,target in staged:temporary.replace(target)
    mark('publish')
    return paths

def run(source,conf,progress=lambda *_:None,cancel=None,page_limit=None):
    from .pdf import extract_references
    started=time.monotonic();timings={}
    if not available():prepare(progress,cancel)
    (ROOT/'output').mkdir(parents=True,exist_ok=True)
    with TaskWorkspace(ROOT/'output') as scratch:
        directory=scratch.path
        from .scanned_pdf import ensure_ocr,ocr_review_warnings
        recovered=[]
        parse_source=ensure_ocr(source,directory/'ocr-source.pdf',Path(conf.get('cache_dir') or ROOT/'data/cache')/'scan-ocr',progress,cancel,recovered,pages=set(range(1,page_limit+1)) if page_limit else None)
        scan_started=time.monotonic()
        rows,analysis=extract_references(parse_source,conf,lambda d,t,m:progress(round(d/max(t,1)*3),100,m),cancel)
        timings['reference_scan']=round(time.monotonic()-scan_started,3)
        from .scan_vision import refine_scan_ocr
        reference_boxes=[[r.bbox for r in page if r.kind=='reference'] for page in rows]
        parse_source,visual=refine_scan_ocr(parse_source,directory/'visual-source.pdf',conf,recovered,reference_boxes,progress,cancel,pages=set(range(1,page_limit+1)) if page_limit else None,review_areas=conf.get('_scan_review_areas'))
        worker_started=time.monotonic()
        result=worker({'source':str(parse_source),'reference_boxes':reference_boxes,
                       'output':str(directory/'generated'),'working':str(directory/'working'),
                       'conf':conf,'pages':f'1-{page_limit}' if page_limit else None},progress,cancel)
        timings['worker_wall']=round(time.monotonic()-worker_started,3)
        timings['engine_stages']=result.get('timings',{})
        protected=result['protected'];analysis['regions']['image']=result['figures']
        from .paragraph_memory import fingerprint
        conf={**conf,'_repair_index':{'version':1,'source_sha256':fingerprint(source),'units':result.get('paragraphs',[]),'protected':protected}}
        link_stats={};quality_warnings=list(result.get('warnings',[]))+ocr_review_warnings(recovered,protected)+visual['warnings']
        require_complete(source,conf,quality_warnings)
        export_started=time.monotonic();export_timings={}
        paths=finish_outputs(source,result['mono'],protected,conf,progress,cancel,link_stats,quality_warnings,export_timings)
        timings['export_wall']=round(time.monotonic()-export_started,3);timings['export_stages']=export_timings
    output=paths.get('bilingual') or paths['chinese']
    report={**analysis,'engine':'babeldoc','engine_versions':result['versions'],'source':str(source),'mode':conf['mode'],
            'outputs':paths,'output':output,'status':'completed_with_warnings' if quality_warnings else 'completed','warnings':quality_warnings,
            'protected_native_regions':len(protected),'seconds':round(time.monotonic()-started,2),
            'translation_performance':result['metrics']}
    report['scanned_document']=result.get('scan_info',{})
    report['scanned_document']['visual_review']={k:v for k,v in visual.items() if k!='warnings'}
    from .paragraph_memory import fingerprint,enrich_issues
    report['repair']={'version':1,'source_sha256':fingerprint(source),'units':result.get('paragraphs',[]),'protected':protected}
    report['issues']=enrich_issues(quality_warnings,result.get('paragraphs',[]))
    report['link_alignment']=link_stats
    report['stage_seconds']=timings
    report['export_engine_version']=fitz.VersionBind
    report['allow_incomplete']=bool(conf.get('allow_incomplete',False))
    report['review_pages']=sorted({w['page'] for w in quality_warnings if w.get('kind')=='translation' and w.get('page',0)>0})
    report['temporary_cleanup']={'completed':not scratch.pending,'abandoned_tasks_removed':scratch.abandoned_removed}
    report['request_timing_note']='Request sums include parallel requests and must not be added to wall-clock stage times.'
    if link_stats.get('unmatched'):
        report['warnings'].append({'page':0,'kind':'link','message':f"{link_stats['unmatched']} 个链接未找到可靠的译文位置，已移除旧热区，避免点击错位。"})
    for path in paths.values():Path(path).with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    clear_failure_reports(source,conf)
    progress(100,100,'专业翻译完成，参考文献与图表已恢复原貌。')
    return report
