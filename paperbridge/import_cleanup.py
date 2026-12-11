"""Delete only this job's exported copies after verified Zotero import."""
import copy
import hashlib
import json
import os
import uuid
from pathlib import Path
import pymupdf as fitz


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def write_report(path,report):
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def finalize_imports(result,mappings):
    source=Path(result['source']).resolve()
    outputs=result.get('outputs') or {'output':result['output']}
    expected={Path(p).resolve() for p in outputs.values()}
    if not isinstance(mappings,list) or not mappings or len(mappings)!=len(expected):raise ValueError('必须确认本任务的全部译文副本。')
    imported={};reports={}
    for mapping in mappings:
        if Path(mapping['exported']).is_symlink() or Path(mapping['imported']).is_symlink():raise ValueError('导入文件必须是独立的托管副本。')
        exported=Path(mapping['exported']).resolve();target=Path(mapping['imported']).resolve()
        if exported not in expected or exported in imported or exported.parent!=source.parent or exported==source or target==source or target in expected:
            raise ValueError('导入确认包含无效或原文路径；未清理生成文件。')
        if exported.suffix.lower()!='.pdf' or target.suffix.lower()!='.pdf' or target in imported.values():raise ValueError('译文导入路径无效。')
        if os.path.samefile(exported,target):raise ValueError('导入文件必须是独立的托管副本。')
        if exported.stat().st_size!=target.stat().st_size or digest(exported)!=digest(target):raise ValueError('导入副本校验失败；保留生成文件。')
        with fitz.open(exported) as original,fitz.open(target) as checked:
            if not checked.is_pdf or len(checked)!=len(original) or checked.needs_pass:raise ValueError('导入 PDF 验证失败。')
        sidecar=exported.with_suffix('.report.json')
        report=json.loads(sidecar.read_text(encoding='utf-8-sig'))
        if Path(report['source']).resolve()!=source or exported not in {Path(p).resolve() for p in report['outputs'].values()}:
            raise ValueError('生成文件报告与本任务不匹配；未清理。')
        if report.get('repair',{}).get('source_sha256') and digest(source)!=report['repair']['source_sha256']:
            raise ValueError('原文在翻译后发生变化；保留生成文件。')
        imported[exported]=target;reports[exported]=report
    if set(imported)!=expected:raise ValueError('导入确认不完整。')
    updated={key:str(imported[Path(value).resolve()]) for key,value in outputs.items()}
    # Reports must be durably available with imported attachments BEFORE any
    # generated PDF is removed. Original PDFs and cache directories never enter
    # this removal list.
    for exported,target in imported.items():
        report=copy.deepcopy(reports[exported]);report['outputs']=updated;report['output']=str(target)
        report['import_cleanup']={'status':'verified_pending_cleanup','verified':True}
        reports[exported]=report;write_report(target.with_suffix('.report.json'),report)
    pending=[];removed=0
    for exported in imported:
        for path in (exported,exported.with_suffix('.report.json')):
            try:path.unlink();removed+=1
            except OSError:pending.append(str(path))
    cleanup={'status':'pending' if pending else 'completed','verified':True,'removed_files':removed,'pending':pending}
    for exported,target in imported.items():
        reports[exported]['import_cleanup']=cleanup
        try:write_report(target.with_suffix('.report.json'),reports[exported])
        except OSError:
            # The verified report written before cleanup remains available.
            # Keep the managed output paths even if this status update fails.
            cleanup['status']='pending';cleanup.setdefault('pending',[]).append(str(target.with_suffix('.report.json')))
    result['outputs']=updated;result['output']=str(imported[Path(result['output']).resolve()]);result['import_cleanup']=cleanup
    return {'outputs':updated,'output':result['output'],'import_cleanup':cleanup}
