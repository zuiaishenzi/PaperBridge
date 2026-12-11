"""Authenticated loopback-only bridge used by the Zotero extension."""
import json
import threading
import uuid
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import config
from .llm import Translator, Cancelled
from .document_jobs import run_isolated as run,file_limit,file_settings

class Bridge:
    def __init__(self, get_config=config.load, port=19876, token=None, instance_id=None, stop_event=None, settings_store=None):
        self.get_config = get_config
        self.jobs = {}
        self.lock = threading.Lock()
        self.import_lock = threading.Lock()
        self.running_lock = threading.Lock()
        self.document_slots=None
        self.token = token or config.token()
        self.instance_id = instance_id
        self.stop_event = stop_event
        self.settings_store = settings_store
        self.last_activity = time.monotonic()
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status, value):
                data = json.dumps(value, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type','application/json; charset=utf-8')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def allowed(self):
                actual_port = bridge.http.server_port
                if self.headers.get('Host') not in (f'127.0.0.1:{actual_port}', f'localhost:{actual_port}'):
                    self.send(403, {'error':'Host rejected'})
                    return False
                origin = self.headers.get('Origin')
                if origin and origin != 'null':
                    self.send(403, {'error':'Browser origins are not permitted'})
                    return False
                import hmac
                if not hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+bridge.token):
                    self.send(401, {'error':'本地服务认证失败，请重新启动翻译任务或重新安装插件。'})
                    return False
                bridge.last_activity = time.monotonic()
                return True

            def do_GET(self):
                if not self.allowed():
                    return
                if self.path == '/health':
                    self.send(200, {'status':'ready','version':'1.0.33','instance_id':bridge.instance_id,'managed':bridge.stop_event is not None})
                elif self.path == '/settings':
                    if bridge.settings_store is None:self.send(403,{'error':'仅 Zotero 独立服务提供设置接口。'})
                    else:
                        try:self.send(200,bridge.settings_store.public())
                        except Exception:self.send(500,{'error':'独立设置读取失败。'})
                elif self.path.startswith('/jobs/'):
                    with bridge.lock:
                        job = bridge.jobs.get(self.path.split('/')[-1])
                        value = {k:v for k,v in job.items() if k!='cancel'} if job else None
                    self.send(200 if value else 404, value or {'error':'任务不存在'})
                else:
                    self.send(404, {'error':'Unknown endpoint'})

            def do_POST(self):
                if not self.allowed():
                    return
                if self.path in ('/settings','/settings/test'):
                    if bridge.settings_store is None:
                        self.send(403,{'error':'此服务不支持修改 Zotero 独立设置。'});return
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=16384:raise ValueError('设置请求大小无效。')
                        values=json.loads(self.rfile.read(size))
                        if self.path=='/settings':self.send(200,bridge.settings_store.save(values))
                        else:
                            if bridge.running_lock.locked():raise ValueError('翻译期间不能测试连接。')
                            conf=bridge.settings_store.draft(values)
                            conf['timeout']=min(conf['timeout'],30)
                            Translator(conf)._one('Reply with OK only. Connection test '+uuid.uuid4().hex)
                            self.send(200,{'ok':True,'message':'连接成功；此测试没有修改已保存设置。'})
                    except ValueError as exc:
                        self.send(400,{'error':str(exc)})
                    except (TypeError,KeyError):
                        self.send(400,{'error':'设置无效，请检查地址、模型、并发数、超时和输出目录。'})
                    except Exception:
                        self.send(400,{'error':'保存或连接测试失败，请检查密钥、接口及本机加密服务。'})
                    return
                if self.path == '/shutdown':
                    if bridge.stop_event is None:
                        self.send(403, {'error':'此服务由桌面程序管理，不能由插件关闭。'})
                        return
                    self.send(200, {'stopping':True})
                    for job in list(bridge.jobs.values()):job['cancel'].set()
                    bridge.stop_event.set()
                    return
                if self.path.startswith('/jobs/') and self.path.endswith('/cancel'):
                    job_id = self.path.split('/')[2]
                    with bridge.lock:
                        job = bridge.jobs.get(job_id)
                        if job:
                            job['cancel'].set()
                    self.send(200 if job else 404, {'cancelled':bool(job)})
                    return
                if self.path.startswith('/jobs/') and self.path.endswith('/finalize-import'):
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=16384:raise ValueError('导入确认请求大小无效。')
                        body=json.loads(self.rfile.read(size));job_id=self.path.split('/')[2]
                        with bridge.lock:
                            job=bridge.jobs.get(job_id)
                            if not job or job['state']!='done':raise ValueError('只能确认已完成任务的导入。')
                        from .import_cleanup import finalize_imports
                        with bridge.import_lock:
                            result=finalize_imports(job['result'],body['imports'])
                        self.send(200,result)
                    except Exception as exc:self.send(400,{'error':str(exc)})
                    return
                if self.path == '/repairs/open':
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=16384:raise ValueError('请求大小无效。')
                        body=json.loads(self.rfile.read(size))
                        from .local_repair import load_review
                        report=load_review(body['report_path'],body.get('source'))
                        self.send(200,report)
                    except (ValueError,OSError,KeyError,TypeError) as exc:self.send(400,{'error':str(exc)})
                    return
                if self.path != '/jobs':
                    self.send(404, {'error':'Unknown endpoint'})
                    return
                try:
                    size = int(self.headers.get('Content-Length','0'))
                    if not 0 < size <= 16384:
                        raise ValueError('Invalid request size')
                    body = json.loads(self.rfile.read(size))
                    source = str(Path(body['path']).resolve())
                    if not Path(source).is_file() or Path(source).suffix.lower() != '.pdf':
                        raise ValueError('PDF 文件不存在')
                    conf = dict(bridge.get_config())
                    # Zotero exports beside the selected attachment. The desktop
                    # bridge keeps its independently configured output directory.
                    if bridge.settings_store is not None:
                        conf['output_dir'] = str(Path(source).parent)
                        conf['short_output_names'] = True
                        metadata=body.get('metadata',{})
                        if not isinstance(metadata,dict) or any(not isinstance(metadata.get(k,''),str) or
                                                               len(metadata.get(k,''))>512 for k in ('author','year')):
                            raise ValueError('无效的作者或年份信息')
                        conf['output_metadata']={k:metadata.get(k,'') for k in ('author','year')}
                    if 'repair' in body:
                        repair=body['repair']
                        if not isinstance(repair,dict) or repair.get('action') not in ('translate','layout','auto') or not isinstance(repair.get('issue_ids'),list):raise ValueError('修复请求无效。')
                        from .local_repair import load_review
                        reviewed=load_review(repair['report_path'],source)
                        if set(repair['issue_ids'])-{i['id'] for i in reviewed['issues']}:raise ValueError('所选问题不存在。')
                        conf['_repair_request']={k:repair[k] for k in ('report_path','action','issue_ids')}
                        conf['allow_incomplete']=True  # Repair revisions must remain reviewable between attempts.
                    conf['layout']='original'
                    options = body.get('options', {})
                    for key in ('caption_glossary','flow_paragraphs'):
                        if key in options:
                            if not isinstance(options[key],bool):raise ValueError('无效排版选项')
                            conf[key]=options[key]
                    for key in ('mode','images','formulas','code'):
                        if key in options:
                            valid = ('bilingual','chinese','both') if key=='mode' else ('keep','omit','translate')
                            if options[key] not in valid:
                                raise ValueError('无效翻译选项')
                            conf[key] = options[key]
                    Translator(conf)  # Validate before accepting a job.
                    job_id = uuid.uuid4().hex
                    with bridge.lock:
                        if any(j.get('source')==source and j['state'] in ('queued','running') for j in bridge.jobs.values()):
                            self.send(409,{'error':'该 PDF 已在翻译队列中。'});return
                        # Bound retained history to avoid unbounded memory growth.
                        if len(bridge.jobs) >= 100:
                            completed=next((k for k,j in bridge.jobs.items() if j['state'] not in ('queued','running')),None)
                            if completed:bridge.jobs.pop(completed)
                            else:self.send(429,{'error':'队列已满，请等待部分任务完成。'});return
                        if not bridge.running_lock.locked():
                            bridge.running_lock.acquire()
                            bridge.document_limit=file_limit(conf)
                            bridge.document_slots=threading.BoundedSemaphore(bridge.document_limit)
                        conf=file_settings(conf,bridge.document_limit)
                        bridge.jobs[job_id] = dict(id=job_id,source=source,state='queued',done=0,total=0,message='排队中',cancel=threading.Event())
                        slots=bridge.document_slots
                    threading.Thread(target=bridge.worker,args=(job_id,source,conf,slots),daemon=True).start()
                    self.send(202, {'id':job_id})
                except (ValueError,KeyError,TypeError,json.JSONDecodeError) as exc:
                    self.send(400, {'error':str(exc)})
                except Exception:
                    target='Zotero 独立设置' if bridge.settings_store else '桌面端设置'
                    self.send(500, {'error':f'本地配置读取失败，请检查{target}。'})

        self.http = ThreadingHTTPServer(('127.0.0.1',port),Handler)
        self.http.daemon_threads = True

    def worker(self, job_id, source, conf,slots):
        def update(**values):
            with self.lock:
                self.jobs[job_id].update(values)
        cancel = self.jobs[job_id]['cancel']
        acquired=False
        try:
            from .llm import check_cancel
            while not acquired:
                check_cancel(cancel);acquired=slots.acquire(timeout=.2)
            check_cancel(cancel)
            update(state='running')
            result = run(source,conf,Translator(conf,cancel),
                lambda done,total,message:update(done=done,total=total,message=message),cancel)
            count=sum(w.get('kind')=='image' for w in result.get('warnings',[]))
            incomplete=sum(w.get('kind')=='translation' for w in result.get('warnings',[]))
            if incomplete:
                from .translation_quality import require_complete
                require_complete(source,conf,result['warnings'])
            pages=sorted({w['page'] for w in result.get('warnings',[]) if w.get('kind')=='translation' and w.get('page',0)>0})
            message=('已导出，需检查'+('第 '+'、'.join(map(str,pages))+' 页' if pages else '完整性报告')+'；详见报告') if incomplete else (f'已完成；{count} 项图中文字释义提示，详见报告' if count else '完成')
            if result.get('auto_repair',{}).get('status') in ('failed','unresolved'):
                message='自动修复未完全成功，最终文件已导出；请查看问题报告。'
            update(state='done',result=result,message=message)
        except Cancelled as exc:
            update(state='cancelled',message=str(exc))
        except Exception as exc:
            update(state='error',message=str(exc))
        finally:
            if acquired:slots.release()
            with self.lock:
                if not any(j['state'] in ('queued','running') for j in self.jobs.values()) and self.running_lock.locked():self.running_lock.release()

    def start(self):
        threading.Thread(target=self.http.serve_forever,daemon=True).start()

    def close(self):
        for job in list(self.jobs.values()):
            job['cancel'].set()
        self.http.shutdown()
        self.http.server_close()
