"""Bounded document processes and cross-process PDF export serialization."""
import ctypes
import hashlib
import os
import threading
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from .llm import check_cancel


def file_limit(conf):
    return max(1,min(4,int(conf.get('file_concurrency',2)),int(conf.get('concurrency',4)),int(conf.get('qps',4))))


def file_settings(conf,count):
    return {**conf,'concurrency':max(1,int(conf.get('concurrency',4))//count),
            'qps':max(1,int(conf.get('qps',4))//count),'avoid_output_overwrite':True}


@contextmanager
def export_lock(folder,cancel=None):
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    if os.name=='nt':
        from ctypes import wintypes as w
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.argtypes=(ctypes.c_void_p,w.BOOL,w.LPCWSTR);kernel.CreateMutexW.restype=w.HANDLE
        kernel.WaitForSingleObject.argtypes=(w.HANDLE,w.DWORD);kernel.WaitForSingleObject.restype=w.DWORD
        kernel.ReleaseMutex.argtypes=(w.HANDLE,);kernel.CloseHandle.argtypes=(w.HANDLE,)
        name='Local\\PaperBridge-Export-'+hashlib.sha256(os.path.normcase(str(folder)).encode()).hexdigest()
        handle=kernel.CreateMutexW(None,False,name)
        if not handle:raise ctypes.WinError(ctypes.get_last_error())
        owned=False
        try:
            while not owned:
                check_cancel(cancel);status=kernel.WaitForSingleObject(handle,200)
                if status in (0,0x80):owned=True
                elif status!=0x102:raise ctypes.WinError(ctypes.get_last_error())
            yield
        finally:
            if owned:kernel.ReleaseMutex(handle)
            kernel.CloseHandle(handle)
    else:
        import fcntl
        with (folder/'.paperbridge-export.lock').open('a+b') as stream:
            while True:
                check_cancel(cancel)
                try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    threading.Event().wait(.1)
            try:yield
            finally:fcntl.flock(stream,fcntl.LOCK_UN)


def run_isolated(source,conf,translator=None,progress=lambda *_:None,cancel=None):
    check_cancel(cancel)
    from .professional import worker
    return worker({'source':str(source),'conf':conf},progress,cancel,script='file_worker.py')['report']


def run_batch(paths,conf,progress,cancel=None):
    count=min(len(paths),file_limit(conf));settings=file_settings(conf,count)
    percentages=[0]*len(paths);lock=threading.Lock();results=[];failures=[]
    def update(index,done,total,message):
        with lock:
            percentages[index]=done/max(total,1)*100
            progress(sum(percentages),len(paths)*100,f'[{index+1}/{len(paths)}] {Path(paths[index]).name}：{message}')
    def run_one(index,path):
        check_cancel(cancel)
        return run_isolated(path,settings,progress=lambda d,t,m:update(index,d,t,m),cancel=cancel)
    with ThreadPoolExecutor(max_workers=count) as pool:
        tasks={pool.submit(run_one,i,p):p for i,p in enumerate(paths)}
        for task in as_completed(tasks):
            try:results.append(task.result())
            except Exception as exc:failures.append({'source':str(tasks[task]),'error':str(exc)})
    check_cancel(cancel)
    if not results:raise RuntimeError('；'.join(f['error'] for f in failures) or '没有生成译文。')
    outputs={f'{i}:{key}':path for i,r in enumerate(results) for key,path in r['outputs'].items()}
    warnings=[{**w,'source':r.get('source','')} for r in results for w in r.get('warnings',[])]
    warnings.extend({'kind':'job','page':0,'message':f['source']+'：'+f['error']} for f in failures)
    return {'output':next(iter(outputs.values())),'outputs':outputs,'documents':results,'failed_documents':failures,'warnings':warnings}
