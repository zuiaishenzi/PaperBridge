"""One complete document per process. Credentials arrive on stdin only."""
import json
import os
import sys
os.environ.pop('PAPERBRIDGE_LAYOUT_WORKER',None)


def main():
    from paperbridge.pdf import run
    from paperbridge.llm import Translator
    from paperbridge.document_jobs import export_lock
    from paperbridge.translation_quality import require_complete
    from contextlib import nullcontext
    job=json.load(sys.stdin);conf=job['conf'];source=job['source']
    if conf.get('quality_mode') in ('lenient','strict'):conf={**conf,'allow_incomplete':True}
    def emit(value):print('PAPERBRIDGE:'+json.dumps(value,ensure_ascii=False),flush=True)
    try:
        client=Translator(conf)
        try:
            # Professional exports take this lock only while publishing PDFs.
            guard=export_lock(conf['output_dir']) if conf.get('engine')=='legacy' and conf.get('quality_mode')!='strict' else nullcontext()
            with guard:
                progress=lambda d,t,m:emit({'event':'progress','done':d,'total':t,'message':m})
                if conf.get('_repair_request'):
                    from paperbridge.local_repair import repair_report
                    request=conf['_repair_request']
                    report=repair_report(request['report_path'],source,conf,request['action'],request['issue_ids'],progress)
                else:
                    from paperbridge.quality_modes import run_with_quality
                    report=run_with_quality(source,conf,client,progress,run=run)
        finally:client.close()
        require_complete(source,conf,report.get('warnings',[]))
        report['allow_incomplete']=bool(conf.get('allow_incomplete',False))
        report['process_id']=os.getpid()
        emit({'event':'finished','report':report})
    except Exception as exc:
        message=str(exc);key=conf.get('api_key','')
        emit({'event':'error','message':message.replace(key,'***') if key else message})
        sys.exit(1)


if __name__=='__main__':main()
