"""Preview-first historical PaperBridge cleanup. Never writes the Zotero database."""
import argparse
import copy
from contextlib import closing
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from installer.core import discover,zotero_running


def linked(path):return path.is_symlink() or getattr(path,'is_junction',lambda:False)()


def safe(path,root):
    path=Path(path).absolute();root=Path(root).absolute()
    if not path.is_relative_to(root):raise ValueError('路径不在允许范围内：'+str(path))
    for part in (path,*path.parents):
        if linked(part):raise ValueError('跳过符号链接或目录联接：'+str(path))
        if part==root:break
    resolved=path.resolve()
    if not resolved.is_relative_to(root.resolve()):raise ValueError('路径越界：'+str(path))
    return resolved


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block:=stream.read(1024*1024):h.update(block)
    return h.hexdigest()


def read_json(path):
    if Path(path).stat().st_size>64*1024*1024:raise ValueError('JSON 文件过大')
    value=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(value,dict):raise ValueError('JSON 结构无效')
    return value


def atomic_json(path,value):
    path=Path(path);temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('w',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def preferences(profile):
    values={}
    for name in ('prefs.js','user.js'):
        path=Path(profile)/name
        if not path.exists():continue
        for key,raw in re.findall(r'^user_pref\("([^"]+)",\s*(.*?)\);\s*$',path.read_text(encoding='utf-8-sig'),re.M):
            if key in ('extensions.zotero.dataDir','extensions.zotero.useDataDir','extensions.zotero.baseAttachmentPath','extensions.paperbridge.engineRoot'):
                try:values[key]=json.loads(raw)
                except ValueError:pass
    return values


def database_stamp(directory):
    return {name:[p.stat().st_size,p.stat().st_mtime_ns] for name in ('zotero.sqlite','zotero.sqlite-wal','zotero.sqlite-shm') if (p:=Path(directory)/name).is_file()}


def attachments(directory,prefs):
    directory=Path(directory).resolve();stamp=database_stamp(directory)
    if 'zotero.sqlite' not in stamp:raise ValueError('数据目录缺少 zotero.sqlite：'+str(directory))
    # Copy the database AND WAL into private scratch. SQLite recovery and SHM
    # operations occur only on the copy, never on the user's library files.
    with tempfile.TemporaryDirectory(prefix='paperbridge-cleanup-index-') as scratch:
        scratch=Path(scratch)
        for name in stamp:shutil.copyfile(directory/name,scratch/name)
        if database_stamp(directory)!=stamp:raise ValueError('Zotero 索引正在变化，请关闭 Zotero 后重新扫描。')
        with closing(sqlite3.connect(scratch/'zotero.sqlite')) as db:
            rows=db.execute('''SELECT a.itemID,a.parentItemID,a.linkMode,a.path,i.key,i.libraryID,
                CASE WHEN d.itemID IS NOT NULL OR p.itemID IS NOT NULL THEN 1 ELSE 0 END
                FROM itemAttachments a JOIN items i ON i.itemID=a.itemID
                LEFT JOIN deletedItems d ON d.itemID=a.itemID
                LEFT JOIN deletedItems p ON p.itemID=a.parentItemID''').fetchall()
    records=[]
    for item,parent,mode,raw,key,library,deleted in rows:
        if not isinstance(raw,str) or not raw.lower().endswith('.pdf'):continue
        if mode in (0,1) and raw.startswith('storage:'):
            filename=raw[8:]
            if Path(filename).name!=filename or not re.fullmatch('[A-Za-z0-9]{8}',key):continue
            path=directory/'storage'/key/filename;managed=True
        elif mode==2:
            if raw.startswith('attachments:'):
                base=prefs.get('extensions.zotero.baseAttachmentPath')
                if not base:continue
                path=Path(base)/raw[12:]
                if not path.resolve().is_relative_to(Path(base).resolve()):continue
            else:
                path=Path(raw)
                if not path.is_absolute():continue
            managed=False
        else:continue
        records.append({'path':path.resolve(),'item':item,'parent':parent,'key':key,'library':library,'deleted':bool(deleted),'managed':managed})
    return records,stamp


def files_under(root,pattern):
    root=Path(root)
    if not root.is_dir() or linked(root):return
    for directory,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not linked(Path(directory)/d)]
        for name in files:
            path=Path(directory)/name
            if path.match(pattern) and not linked(path):yield path


def source_record(raw,records):
    if not isinstance(raw,str):return None
    path=Path(raw).resolve()
    exact=[r for r in records if not r['deleted'] and r['path']==path]
    if len(exact)==1:return exact[0]
    # Relocated libraries retain attachment keys and filenames. Never infer an
    # original just by a similar paper title or translated filename.
    parts=raw.replace('\\','/').split('/')
    matches=[r for r in records if not r['deleted'] and r['managed'] and any(parts[i].lower()=='storage' and i+2<len(parts) and parts[i+1]==r['key'] and parts[i+2]==r['path'].name for i in range(len(parts)-2))]
    return matches[0] if len(matches)==1 else None


def report_outputs(report):
    values=report.get('outputs') or {'output':report.get('output')}
    return values if isinstance(values,dict) and all(isinstance(p,str) for p in values.values()) else {}


def recognized_report(report,pdf):
    if not re.search(r'(?:^|[-_])(?:mono|dual)(?:\s*\(\d+\))?\.pdf$',pdf.name,re.I):return False
    if not (report.get('engine') in ('babeldoc','legacy') or report.get('mode') in ('chinese','bilingual','both')):return False
    names=[p.replace('\\','/').split('/')[-1] for p in report_outputs(report).values()]
    return pdf.name in names and isinstance(report.get('source'),str)


def cache_roots(profile,prefs):
    roots=[]
    if profile:roots.append(Path(profile)/'paperbridge/cache')
    engine=prefs.get('extensions.paperbridge.engineRoot')
    if engine and (Path(engine)/'launch_service.py').is_file() and (Path(engine)/'paperbridge/server.py').is_file():
        engines=[Path(engine)]
        versions=Path(engine).parent
        state=versions.parent/'installation.json'
        if versions.name=='versions' and state.is_file():
            try:
                if read_json(state).get('owner')=='paperbridge.windows-installer.v1':
                    engines.extend(p for p in versions.iterdir() if not linked(p) and (p/'launch_service.py').is_file() and (p/'paperbridge/server.py').is_file())
            except (OSError,ValueError):pass
        for root in set(engines):
            roots.extend((root/'data/zotero/cache',root/'.runtime/layout-cache-v062'))
    return sorted(set(roots))


def make_plan(directory,profile=None,include_cache=True):
    directory=Path(directory).resolve();prefs=preferences(profile) if profile else {}
    records,stamp=attachments(directory,prefs);owned={r['path'] for r in records};notes=[];reports=[]
    folders={r['path'].parent for r in records if r['path'].parent.is_dir()}
    for folder in folders:
        if linked(folder):continue
        reports.extend(folder.glob('*.report.json'))
    if profile:reports.extend(files_under(Path(profile)/'paperbridge/output','*.report.json') or [])
    reports=sorted(set(reports));sources=set(owned);loaded={}
    for path in reports:
        try:
            safe(path,path.parent);report=read_json(path);loaded[path]=report
            source=source_record(report.get('source'),records)
            if source:sources.add(source['path'])
            elif isinstance(report.get('source'),str) and Path(report['source']).is_file():sources.add(Path(report['source']).resolve())
        except (OSError,ValueError) as exc:notes.append({'path':str(path),'reason':str(exc)})
    hashed={}
    def sha(path):
        path=Path(path)
        if path not in hashed:hashed[path]=digest(path)
        return hashed[path]
    active=[r for r in records if r['managed'] and not r['deleted'] and r['path'].is_file()]
    by_size={}
    for record in active:by_size.setdefault(record['path'].stat().st_size,[]).append(record)
    duplicates=[]
    for sidecar,report in loaded.items():
        pdf=sidecar.with_name(sidecar.name[:-12]+'.pdf')
        if pdf.resolve() in sources:continue
        if not pdf.is_file():
            notes.append({'path':str(sidecar),'reason':'生成 PDF 已不存在，无法校验报告对应副本，保留此报告'})
            continue
        try:
            pdf=safe(pdf,pdf.parent)
            if not recognized_report(report,pdf):raise ValueError('无法确认是 PaperBridge 生成的译文')
            source=source_record(report['source'],records)
            if not source or not source['path'].is_file():raise ValueError('找不到对应的原文附件')
            original=source['path'];source_sha=sha(original)
            repair=report.get('repair') or {}
            if not isinstance(repair,dict):raise ValueError('报告的修复索引结构无效')
            expected=repair.get('source_sha256')
            if expected and expected!=source_sha:raise ValueError('原文指纹不匹配')
            pdf_sha=sha(pdf)
            with pdf.open('rb') as stream:
                if b'%PDF-' not in stream.read(1024):raise ValueError('译文不是可识别的 PDF 文件')
            if pdf_sha==source_sha:raise ValueError('文件与原文相同，保留原文副本')
            matches=[r for r in by_size.get(pdf.stat().st_size,[]) if r['path']!=original and r['library']==source['library'] and r['parent']==source['parent'] and sha(r['path'])==pdf_sha]
            if not matches:raise ValueError('没有找到字节一致的非回收站托管译文')
            target=min(matches,key=lambda r:(not r['path'].with_suffix('.report.json').exists(),str(r['path'])))['path']
            safe(target,directory/'storage')
            kept_report=target.with_suffix('.report.json');kept=None
            if kept_report.exists():
                safe(kept_report,directory/'storage');kept=read_json(kept_report)
                kept_source=source_record(kept.get('source'),records)
                if not kept_source or sha(kept_source['path'])!=source_sha:raise ValueError('托管报告的原文与生成报告不一致')
                kept_repair=kept.get('repair') or {}
                if not isinstance(kept_repair,dict) or kept_repair.get('source_sha256') not in (None,source_sha):raise ValueError('托管报告的原文指纹无效')
                if kept.get('repair') and report.get('repair') and kept['repair']!=report['repair']:raise ValueError('两份报告的修复索引不同，保留两份以免丢失信息')
            duplicates.append({'pdf':str(pdf),'report':str(sidecar),'target':str(target),'target_report':str(kept_report),
                'source':str(original),'source_sha256':source_sha,'sha256':pdf_sha,'report_sha256':sha(sidecar),
                'target_report_sha256':sha(kept_report) if kept is not None else None,'bytes':pdf.stat().st_size+sidecar.stat().st_size})
        except (OSError,ValueError,KeyError,TypeError) as exc:notes.append({'path':str(pdf),'reason':str(exc)})
    conflicting=set()
    for row in duplicates:
        repairs=[loaded[Path(other['report'])].get('repair') for other in duplicates if other['target']==row['target']]
        if any(value!=repairs[0] for value in repairs[1:]):conflicting.add(row['target'])
    for row in duplicates:
        if row['target'] in conflicting:notes.append({'path':row['pdf'],'reason':'多个生成报告的修复索引不同，跳过以免丢失报告信息'})
    duplicates=[row for row in duplicates if row['target'] not in conflicting]
    caches=[]
    for cache in cache_roots(profile,prefs) if include_cache else []:
        for path in files_under(cache,'*.json') or []:
            if not re.fullmatch(r'[0-9a-fA-F]{64}\.json',path.name):continue
            try:
                safe(path,cache);data=read_json(path)
                if any(k in data for k in ('api_key','encrypted_key','token')):continue
                if not (isinstance(data.get('translation'),str) or isinstance(data.get('words'),list) and 'width' in data and 'height' in data or cache.name=='layout-cache-v062' and isinstance(data.get('names'),dict) and isinstance(data.get('boxes'),list)):continue
                caches.append({'path':str(path),'root':str(cache),'sha256':sha(path),'bytes':path.stat().st_size})
            except (OSError,ValueError):continue
    return {'data_dir':str(directory),'profile':str(profile) if profile else None,'database_stamp':stamp,
            'duplicates':duplicates,'caches':caches,'skipped':notes,'bytes':sum(r['bytes'] for r in duplicates+caches)}


def live_service():
    for path in Path(tempfile.gettempdir()).glob('paperbridge-*.ready.json'):
        try:
            data=read_json(path);pid=data.get('pid')
            if data.get('status')!='ready' or not isinstance(pid,int) or pid<=0:continue
            if os.name=='nt':
                import ctypes
                kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.OpenProcess.restype=ctypes.c_void_p
                handle=kernel.OpenProcess(0x1000,False,pid)
                if handle:
                    kernel.CloseHandle.argtypes=[ctypes.c_void_p];code=ctypes.c_ulong()
                    try:
                        if kernel.GetExitCodeProcess(ctypes.c_void_p(handle),ctypes.byref(code)) and code.value==259:return True
                    finally:kernel.CloseHandle(handle)
            else:
                try:os.kill(pid,0);return True
                except ProcessLookupError:pass
        except (OSError,ValueError):continue
    return False


def apply_plan(plan):
    if zotero_running() or live_service():raise ValueError('请先正常关闭 Zotero，并等待 PaperBridge 后台翻译服务退出，再重新运行清理。')
    directory=Path(plan['data_dir']);profile=Path(plan['profile']) if plan.get('profile') else None
    records,stamp=attachments(directory,preferences(profile) if profile else {})
    if stamp!=plan['database_stamp']:raise ValueError('附件索引在预览后发生变化，请重新扫描。')
    owned={r['path'] for r in records};changes=[]
    # Validate the entire plan before deleting anything, including caches.
    for row in plan['duplicates']:
        pdf=Path(row['pdf']);sidecar=Path(row['report']);target=Path(row['target']);original=Path(row['source']);kept=Path(row['target_report'])
        if pdf.resolve() in owned or target.resolve() not in owned or pdf==original:raise ValueError('附件所有权变化；已停止清理。')
        for p,r in ((pdf,pdf.parent),(sidecar,pdf.parent),(target,directory/'storage'),(kept,directory/'storage')):safe(p,r)
        if digest(pdf)!=row['sha256'] or digest(target)!=row['sha256'] or digest(original)!=row['source_sha256'] or digest(sidecar)!=row['report_sha256']:raise ValueError('预览后的文件已变化：'+str(pdf))
        if (digest(kept) if kept.exists() else None)!=row['target_report_sha256']:raise ValueError('托管报告在预览后发生变化：'+str(kept))
        generated=read_json(sidecar);value=read_json(kept) if kept.exists() else copy.deepcopy(generated)
        updated={}
        for key,path in report_outputs(value).items():
            match=next((r for r in plan['duplicates'] if path==r['pdf'] or Path(path).name==Path(r['pdf']).name and r['source_sha256']==row['source_sha256']),None)
            updated[key]=match['target'] if match else path
        if str(target) not in updated.values():updated={'output':str(target)}
        value.update(source=str(original),outputs=updated,output=str(target),historical_cleanup={'verified':True,'kept_managed_copy':True})
        changes.append((kept,value))
    for row in plan['caches']:
        path=safe(Path(row['path']),Path(row['root']))
        if digest(path)!=row['sha256']:raise ValueError('预览后的缓存已变化：'+str(path))
    # All reports are durably stored beside managed PDFs before any deletion.
    for path,value in changes:
        atomic_json(path,value)
        if read_json(path)!=value:raise OSError('托管报告写入后校验失败；未删除生成文件。')
    removed=[];failed=[]
    for row in plan['duplicates']:
        for value in (row['pdf'],row['report']):
            try:Path(value).unlink();removed.append(value)
            except OSError as exc:failed.append({'path':value,'reason':str(exc)})
    for row in plan['caches']:
        try:Path(row['path']).unlink();removed.append(row['path'])
        except OSError as exc:failed.append({'path':row['path'],'reason':str(exc)})
    return {'removed':removed,'failed':failed}


def preview(plan):
    print('\n=== 拟清理文件（尚未删除）===')
    for row in plan['duplicates']:
        print('删除译文副本：'+row['pdf']);print('删除报告副本：'+row['report'])
        print('保留托管译文：'+row['target']);print('保留托管报告：'+row['target_report']);print('保留原文：'+row['source']+'\n')
    for row in plan['caches']:print('删除翻译/OCR/版面结果缓存：'+row['path'])
    print(f"\n合计 {2*len(plan['duplicates'])+len(plan['caches'])} 个文件，预计释放 {plan['bytes']/1024/1024:.2f} MB。")
    print('保留所有原文、托管附件、设置、密钥、模型、字体；不改写 Zotero 数据库。')
    print('清理结果缓存后，再次翻译可能需要重新调用接口。')
    if plan['skipped']:
        print('\n=== 无法可靠确认，跳过 ===')
        for row in plan['skipped']:print(row['path']+'：'+row['reason'])


def main():
    parser=argparse.ArgumentParser(description='先列出再确认的 PaperBridge 历史副本与结果缓存清理。')
    parser.add_argument('--data-dir',type=Path);parser.add_argument('--profile',type=Path);parser.add_argument('--keep-cache',action='store_true')
    parser.add_argument('--dry-run',action='store_true');parser.add_argument('--apply',action='store_true');parser.add_argument('--interactive',action='store_true')
    args=parser.parse_args();profile=args.profile;directory=args.data_dir
    if profile is None:
        profiles=discover(candidates=[])['profiles']
        if profiles:
            if len(profiles)>1 and args.interactive and not args.dry_run:
                for i,p in enumerate(profiles,1):print(f'{i}. {p["name"]} · {p["path"]}')
                choice=int(input('选择配置序号（回车选择 1）：').strip() or '1')
                if not 1<=choice<=len(profiles):raise ValueError('配置序号无效')
                profile=Path(profiles[choice-1]['path'])
            else:profile=Path(profiles[0]['path'])
    if directory is None:
        prefs=preferences(profile) if profile else {}
        directory=Path(prefs['extensions.zotero.dataDir']) if prefs.get('extensions.zotero.useDataDir') and prefs.get('extensions.zotero.dataDir') else Path.home()/'Zotero'
    if not (directory/'zotero.sqlite').is_file() and args.interactive and not args.dry_run:
        print('未找到 Zotero 数据库：'+str(directory))
        value=input('请输入含 zotero.sqlite 的数据目录（回车取消）：').strip().strip('"')
        if not value:return
        directory=Path(value)
    plan=make_plan(directory,profile,not args.keep_cache);preview(plan)
    logs=ROOT/'output/cleanup-logs';logs.mkdir(parents=True,exist_ok=True)
    log=logs/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.json')
    atomic_json(log,{'plan':plan,'executed':False});print('\n完整清单已保存：'+str(log))
    import io,contextlib
    listing=io.StringIO()
    with contextlib.redirect_stdout(listing):preview(plan)
    text_log=log.with_suffix('.txt');text_log.write_text(listing.getvalue(),encoding='utf-8-sig');print('可直接打开的文本清单：'+str(text_log))
    if not plan['duplicates'] and not plan['caches']:return
    if args.dry_run:return
    if not args.apply:
        if not args.interactive:return
        if input('\n确认清理以上文件？输入 CLEAN 执行，其他输入取消：').strip()!='CLEAN':print('已取消，未删除文件。');return
    try:result=apply_plan(plan)
    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
        atomic_json(log,{'plan':plan,'executed':False,'execution_attempted':True,'error':str(exc)})
        with text_log.open('a',encoding='utf-8') as stream:stream.write('\n执行已停止：'+str(exc)+'\n')
        raise
    atomic_json(log,{'plan':plan,'executed':True,'result':result})
    with text_log.open('a',encoding='utf-8') as stream:
        stream.write(f"\n执行结果：删除 {len(result['removed'])} 个，失败 {len(result['failed'])} 个。\n")
        for failure in result['failed']:stream.write(failure['path']+'：'+failure['reason']+'\n')
    print(f"完成：删除 {len(result['removed'])} 个文件，失败 {len(result['failed'])} 个。详情见清单。")
    if result['failed']:raise RuntimeError('部分文件被占用或无权限，已保留；请查看清单。')


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,RuntimeError,sqlite3.Error,IndexError,EOFError) as exc:print('未完成：'+str(exc));raise SystemExit(1)
