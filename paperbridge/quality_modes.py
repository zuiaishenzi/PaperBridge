"""Quality policy: strict repairs a private draft once, then always exports it."""
import json
import time
from pathlib import Path
from .llm import Cancelled,check_cancel
from .paragraph_memory import enrich_issues
from .task_workspace import TaskWorkspace
from .config import ROOT

MODES=('lenient','strict')


def settings_mode(values):
    return values.get('quality_mode', 'strict' if values.get('allow_incomplete') is False else 'lenient')


def run_with_quality(source,conf,translator,progress=lambda *_:None,cancel=None,run=None):
    if run is None:
        from .pdf import run
    mode=conf.get('quality_mode')
    if mode not in MODES:return run(source,conf,translator,progress,cancel)
    effective={**conf,'allow_incomplete':True}
    if mode=='lenient':
        report=run(source,effective,translator,progress,cancel)
        report['quality_mode']=mode
        for path in report.get('outputs',{}).values():Path(path).with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    from .local_repair import repair_report
    from .professional import finish_outputs
    from .translation_quality import clear_failure_reports
    started=time.monotonic()
    with TaskWorkspace(ROOT/'output') as scratch:
        draft_conf={**effective,'output_dir':str(scratch.path/'draft'),'mode':'chinese','avoid_output_overwrite':True}
        progress(0,100,'严格模式：先翻译并检查，再自动修复局部问题…')
        draft_progress=lambda d,t,m:progress(min(84,round(d/max(t,1)*84)),100,m)
        draft=run(source,draft_conf,translator,draft_progress,cancel)
        draft['mode']=conf.get('mode','bilingual')
        if not draft.get('outputs'):draft['outputs']={'chinese':draft['output']}
        draft['warnings']=[{**w,'kind':'translation'} if w.get('kind')=='text' else w for w in draft.get('warnings',[])]
        units=draft.get('repair',{}).get('units',[])
        issues=enrich_issues(draft.get('warnings',[]),units)
        attempt={'attempted':bool(issues),'status':'not_needed','pages':sorted({i['page'] for i in issues if i.get('page',0)>0}),
                 'issue_count':len(issues),'remaining_issues':0,'requests':0}
        result=None
        if issues:
            # No confirmation or whole-document retry: the repair worker can send only these IDs.
            progress(85,100,f'严格模式：自动修复 {len(issues)} 个局部问题，其他段落复用缓存…')
            draft_report=Path(draft['output']).with_suffix('.report.json')
            draft_report.write_text(json.dumps(draft,ensure_ascii=False,indent=2),encoding='utf-8')
            try:
                result=repair_report(draft_report,str(source),effective,'auto',[i['id'] for i in issues],
                                     lambda d,t,m:progress(min(96,85+round(d/max(t,1)*11)),100,m),cancel)
                remaining=result.get('issues',enrich_issues(result.get('warnings',[]),result.get('repair',{}).get('units',[])))
                attempt.update(status='unresolved' if remaining else 'repaired',remaining_issues=len(remaining),
                               requests=result.get('translation_performance',{}).get('requests',0))
                if remaining:attempt['error']='自动补译或重新排版后仍有局部问题，已导出最终文件；具体段落和原因见问题报告。'
            except Cancelled:raise
            except Exception as exc:
                check_cancel(cancel)
                message=str(exc);key=conf.get('api_key','')
                attempt.update(status='failed',remaining_issues=len(issues),error=(message.replace(key,'***') if key else message)[:1200])
                progress(97,100,'局部自动修复失败，将保留已有译文并继续导出最终文件…')
        if result is None:
            warnings=list(draft.get('warnings',[]));links={};export_seconds={}
            paths=finish_outputs(source,draft['outputs']['chinese'],draft.get('repair',{}).get('protected',[]),effective,
                                 lambda d,t,m:progress(min(99,97+round(d/max(t,1)*2)),100,m),cancel,links,warnings,export_seconds)
            # Repeated scans must not duplicate the same problem paragraph.
            unique={json.dumps(w,sort_keys=True,ensure_ascii=False):w for w in warnings};warnings=list(unique.values())
            result={**draft,'outputs':paths,'output':paths.get('bilingual') or paths['chinese'],
                    'warnings':warnings,'issues':enrich_issues(warnings,units),'link_alignment':links}
        else:
            first=draft.get('translation_performance',{});second=result.get('translation_performance',{})
            result['translation_performance']={**first,**second,**{k:first.get(k,0)+second.get(k,0) for k in ('requests','cache_hits','request_seconds_sum')}}
        # Do not retain a path to a provisional file that is about to be removed.
        result.pop('report_path',None)
        result.update(quality_mode='strict',auto_repair=attempt,allow_incomplete=True,
                      status='completed_with_warnings' if result.get('warnings') or attempt['status'] in ('failed','unresolved') else 'completed',
                      seconds=round(time.monotonic()-started,2))
        result['review_pages']=sorted({w['page'] for w in result.get('warnings',[]) if w.get('kind')=='translation' and w.get('page',0)>0})
        attempt['remaining_issues']=len(result.get('issues',[]))
        inner_cleanup=draft.get('temporary_cleanup',{}).get('completed',True) and result.get('temporary_cleanup',{}).get('completed',True)
    result['temporary_cleanup']={'completed':not scratch.pending and inner_cleanup,'abandoned_tasks_removed':scratch.abandoned_removed}
    for path in result['outputs'].values():Path(path).with_suffix('.report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    clear_failure_reports(source,effective)
    progress(100,100,'严格模式：自动修复后已导出，仍有问题请查看报告。' if attempt['status'] in ('failed','unresolved') else '严格模式：检查和自动修复完成。')
    return result
