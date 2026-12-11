"""Review and repair revisions using exact paragraph memory, never whole-paper retries."""
import json
from pathlib import Path
import pymupdf as fitz
from .paragraph_memory import fingerprint,enrich_issues,text_key
from .llm import check_cancel


def load_review(report_path,source_override=None):
    path=Path(report_path)
    if path.suffix.lower()!='.json' or path.stat().st_size>64*1024*1024:raise ValueError('问题报告无效或过大。')
    report=json.loads(path.read_text(encoding='utf-8-sig'))
    source=Path(source_override or report.get('source',''))
    if not source.is_file() or source.suffix.lower()!='.pdf':raise ValueError('原 PDF 不存在，请重新选择原文 PDF。')
    expected=report.get('repair',{}).get('source_sha256')
    if expected and fingerprint(source)!=expected:raise ValueError('原文指纹不匹配，请选择生成报告时的原 PDF。')
    report['source']=str(source.resolve());report['report_path']=str(path.resolve())
    units=report.get('repair',{}).get('units',[])
    issues=enrich_issues(report.get('warnings',[]),units)
    if not units:
        with fitz.open(source) as pdf:
            for issue in issues:
                page=issue.get('page',0)
                if not 1<=page<=len(pdf):continue
                key=text_key(issue['source_text'])
                matches=[b for b in pdf[page-1].get_text('blocks') if len(key)>=12 and key in text_key(b[4])]
                if len(matches)==1:issue['source_text']=matches[0][4];issue['bbox']=list(matches[0][:4]);issue['current_text']=issue['source_text']
    report['issues']=issues
    return report


def repair_report(report_path,source_override,conf,action,issue_ids,progress=lambda *_:None,cancel=None):
    if action not in ('translate','layout','auto'):raise ValueError('无效修复操作。')
    report=load_review(report_path,source_override)
    issues={i['id']:i for i in report['issues']}
    if not issue_ids or any(i not in issues for i in issue_ids):raise ValueError('请选择有效的问题段落。')
    selected=[issues[i] for i in issue_ids]
    pages=sorted({i['page'] for i in selected if i.get('page',0)>0})
    if not pages:raise ValueError('所选问题没有可靠的页码。')
    source=report['source'];memory=report.get('repair',{});units=memory.get('units',[])
    translate_ids=sorted({u for i in selected if i.get('cause')!='occluded_text' for u in i.get('unit_ids',[])}) if action!='layout' else []
    if units and action=='translate' and not translate_ids:raise ValueError('该问题没有可补译的段落，请使用重新排版。')
    if not units and action=='layout':raise ValueError('旧报告没有段落译文索引，不能安全地仅重新排版。请先单独补译或重新生成译文。')
    has_output=bool(report.get('outputs'))
    base=report.get('outputs',{}).get('chinese')
    dual=report.get('outputs',{}).get('bilingual')
    base=base if base and Path(base).is_file() else None
    dual=dual if dual and Path(dual).is_file() else None
    if has_output and not base and not dual:raise ValueError('已有译文文件不存在，请选择随译文保存的报告；尚未调用接口。')
    context={'units':units,'translate_ids':translate_ids,'layout_ids':sorted({u for i in selected for u in i.get('unit_ids',[])}) if action in ('auto','layout') else []}
    if not units:
        if report.get('outputs'):raise ValueError('旧版译文缺少修复索引，请先用新版生成带段落索引的译文；已保留现有文件。')
        context={'legacy':True,'excerpts':[i.get('excerpt') or i['source_text'] for i in selected]}
    from .professional import worker,finish_outputs
    from .task_workspace import TaskWorkspace
    from .config import ROOT
    from .pdf import extract_references
    local=dict(conf);local.pop('_repair_request',None);local.update(allow_incomplete=True,avoid_output_overwrite=True,auto_glossary=False)
    local['mode']=report.get('mode',conf.get('mode','both'))
    if local['mode'] not in ('bilingual','chinese','both'):local['mode']='both'
    Path(local['output_dir']).mkdir(parents=True,exist_ok=True)
    with TaskWorkspace(ROOT/'output') as scratch:
        directory=scratch.path
        from .scanned_pdf import ensure_ocr,ocr_review_warnings
        recovered=[]
        parse_source=ensure_ocr(source,directory/'ocr-source.pdf',Path(local.get('cache_dir') or ROOT/'data/cache')/'scan-ocr',progress,cancel,recovered,pages=set(pages) if has_output else None)
        rows,_=extract_references(parse_source,local,progress,cancel)
        from .scan_vision import refine_scan_ocr
        reference_boxes=[[r.bbox for r in page if r.kind=='reference'] for page in rows]
        review_areas={page:[i['bbox'] for i in selected if i['page']==page and i.get('bbox')] for page in pages}
        parse_source,visual=refine_scan_ocr(parse_source,directory/'visual-source.pdf',local,recovered,reference_boxes,progress,cancel,pages=set(pages),review_areas=review_areas if all(review_areas.values()) else None)
        result=worker({'source':str(parse_source),'reference_boxes':reference_boxes,
                       'output':str(directory/'generated'),'working':str(directory/'working'),'conf':local,
                       'pages':','.join(map(str,pages)) if has_output else None,'repair':context},progress,cancel)
        check_cancel(cancel)
        merged=directory/'merged.pdf'
        if units and has_output:
            if not base and not dual:raise ValueError('找不到已有译文，无法保留其他页面。')
            if base:
                with fitz.open(base) as prior:prior.save(merged)
            else:
                with fitz.open(dual) as prior,fitz.open(source) as original,fitz.open() as mono:
                    for index,p in enumerate(original):
                        canvas=mono.new_page(width=p.rect.width,height=p.rect.height)
                        canvas.show_pdf_page(p.rect,prior,index,clip=fitz.Rect(p.rect.width,0,p.rect.width*2,p.rect.height))
                    mono.save(merged)
            with fitz.open(merged) as prior,fitz.open(result['mono']) as changed:
                for page in pages:
                    prior.delete_page(page-1);prior.insert_pdf(changed,from_page=page-1,to_page=page-1,start_at=page-1,links=False)
                combined=directory/'revision.pdf';prior.save(combined)
        else:combined=Path(result['mono'])
        # Finished outputs re-scan all pages. Preserve worker issues outside the affected pages.
        warnings=[w for w in report.get('warnings',[]) if w.get('page') not in pages and w.get('kind')!='link']+result.get('warnings',[])+[w for w in ocr_review_warnings(recovered,result['protected']) if w['page'] in pages]+visual['warnings']
        links={};paths=finish_outputs(source,combined,result['protected'],local,progress,cancel,links,warnings)
        changed_pages={u['page'] for u in result.get('paragraphs',[])}
        updated_units=[u for u in units if u['page'] not in changed_pages]+result.get('paragraphs',[])
    revised={**report,'source':source,'outputs':paths,'output':paths.get('bilingual') or paths['chinese'],
             'warnings':warnings,'status':'completed_with_warnings' if warnings else 'completed','allow_incomplete':True,
             'repair':{'version':1,'source_sha256':fingerprint(source),'units':updated_units,'protected':result['protected']},
             'issues':enrich_issues(warnings,updated_units),'link_alignment':links,
             'repair_history':report.get('repair_history',[])+[{'action':action,'pages':pages,'selected_issues':issue_ids,
                'requests':result.get('metrics',{}).get('requests',0)}],
             'translation_performance':result.get('metrics',{}),'temporary_cleanup':{'completed':not scratch.pending},
             'review_pages':sorted({w['page'] for w in warnings if w.get('kind')=='translation' and w.get('page',0)>0})}
    revised.pop('report_path',None)
    for path in paths.values():Path(path).with_suffix('.report.json').write_text(json.dumps(revised,ensure_ascii=False,indent=2),encoding='utf-8')
    progress(100,100,'局部修复完成；已另存新版本。')
    return revised
