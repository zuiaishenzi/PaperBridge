"""Transactional offline engine/XPI deployment. Never opens user credentials."""
import configparser
import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
import urllib.request
from pathlib import Path
from zipfile import ZipFile,BadZipFile
from concurrent.futures import ThreadPoolExecutor
from .addon_stage import stage_state

ADDON='paperbridge@local.translate'
OWNER='paperbridge.windows-installer.v1'
BASE=Path('.runtime/python/cpython-3.12.15-windows-x86_64-none/python.exe')
PYTHON=Path('.runtime/pdf2zh/Scripts/python.exe')


def atomic(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+secrets.token_hex(5)+'.tmp')
    try:
        with temporary.open('wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def write_json(path,value):atomic(path,json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8'))


def linked(path):
    return path.is_symlink() or getattr(path,'is_junction',lambda:False)()


def read_json(path,default=None):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else default


def discover(roaming=None,candidates=None):
    base=Path(roaming or os.environ.get('APPDATA',Path.home()/'AppData/Roaming'))/'Zotero/Zotero'
    profiles=[];ini=configparser.ConfigParser(interpolation=None)
    if (base/'profiles.ini').exists():
        ini.read(base/'profiles.ini',encoding='utf-8-sig')
        for section in ini.sections():
            if not section.startswith('Profile') or not ini.has_option(section,'Path'):continue
            raw=ini.get(section,'Path');path=base/raw if ini.get(section,'IsRelative',fallback='1')=='1' else Path(raw)
            if path.is_dir():profiles.append({'name':ini.get(section,'Name',fallback=section),'path':str(path.resolve()),'default':ini.get(section,'Default',fallback='0')=='1'})
    paths=list(candidates or [])
    if candidates is None and os.name=='nt':
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
                for key,value in ((r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\zotero.exe',None),(r'SOFTWARE\Zotero\Zotero','Path')):
                    try:
                        with winreg.OpenKey(hive,key,0,winreg.KEY_READ|view) as handle:paths.append(winreg.QueryValueEx(handle,value)[0])
                    except OSError:pass
                try:
                    with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|view) as uninstall:
                        for index in range(winreg.QueryInfoKey(uninstall)[0]):
                            with winreg.OpenKey(uninstall,winreg.EnumKey(uninstall,index)) as handle:
                                try:
                                    if 'zotero' in winreg.QueryValueEx(handle,'DisplayName')[0].lower():paths.append(Path(winreg.QueryValueEx(handle,'InstallLocation')[0])/'zotero.exe')
                                except OSError:pass
                except OSError:pass
        for key in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            if os.environ.get(key):paths.append(Path(os.environ[key])/'Zotero/zotero.exe')
        found=shutil.which('zotero.exe')
        if found:paths.append(found)
    executables=[]
    for raw in paths:
        path=Path(str(raw).strip('"'))
        if path.is_dir():path=path/'zotero.exe'
        if path.is_file() and path.name.lower()=='zotero.exe' and str(path.resolve()) not in executables:executables.append(str(path.resolve()))
    profiles.sort(key=lambda p:not p['default'])
    default_root=Path(executables[0]).parent/'PaperBridge' if executables else None
    return {'zotero':executables,'profiles':profiles,'install_root':str(default_root) if default_root else ''}


def zotero_running():
    if os.name!='nt':return False
    from ctypes import wintypes as w
    class Entry(ctypes.Structure):
        _fields_=[('size',w.DWORD),('usage',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),('module',w.DWORD),('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),('flags',w.DWORD),('exe',w.WCHAR*260)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype=w.HANDLE
    kernel.Process32FirstW.argtypes=[w.HANDLE,ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes=[w.HANDLE,ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes=[w.HANDLE]
    handle=kernel.CreateToolhelp32Snapshot(2,0)
    if handle==w.HANDLE(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry=Entry();entry.size=ctypes.sizeof(entry);more=kernel.Process32FirstW(handle,ctypes.byref(entry))
        while more:
            if entry.exe.lower()=='zotero.exe':return True
            more=kernel.Process32NextW(handle,ctypes.byref(entry))
        return False
    finally:kernel.CloseHandle(handle)


def filesystem_path(path):
    """Use Win32 extended paths for file IO without changing saved locations."""
    path=Path(path)
    if os.name!='nt':return path
    value=str(path.absolute())
    if value.startswith('\\\\?\\'):return Path(value)
    return Path('\\\\?\\UNC\\'+value[2:] if value.startswith('\\\\') else '\\\\?\\'+value)


def checked_child(root,relative):
    relative=Path(relative)
    if relative.is_absolute() or '..' in relative.parts:raise ValueError('安装清单路径越界')
    path=root/relative
    if not path.resolve().is_relative_to(root.resolve()):raise ValueError('安装路径越界')
    for parent in (path,*path.parents):
        if parent==root.parent:break
        if linked(parent):raise ValueError('安装目录不能包含符号链接或目录联接')
    return filesystem_path(path) if len(str(path))>=240 else path


def verify_payload(payload):
    payload=filesystem_path(payload)
    manifest=read_json(payload/'bundle-manifest.json')
    if not isinstance(manifest,dict) or not manifest:raise ValueError('安装包缺少文件校验清单')
    parents=set();files_to_check=[]
    # Check each directory once: repeating Windows junction queries for every
    # ancestor of 23k files otherwise dominates the entire installation.
    for relative,digest in manifest.items():
        part=Path(relative)
        if part.is_absolute() or part.drive or '..' in part.parts or ':' in relative:raise ValueError('安装清单路径越界')
        path=payload/part
        for directory in (payload,*path.parents):
            if directory==payload.parent:break
            if directory in parents:continue
            if linked(directory):raise ValueError('安装目录不能包含符号链接或目录联接')
            parents.add(directory)
        info=path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:raise ValueError('安装文件不能是链接：'+relative)
        files_to_check.append((relative,path,digest))
    def fingerprint(item):
        relative,path,digest=item
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('安装包文件校验失败：'+relative)
    with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(fingerprint,files_to_check))
    files={p.relative_to(payload).as_posix() for p in payload.rglob('*') if p.is_file()}
    if files!=set(manifest)|{'bundle-manifest.json'}:raise ValueError('安装包包含清单以外的文件')
    meta=read_json(payload/'zotero/manifest.json');version=meta['version']
    if not re.fullmatch(r'\d+(?:\.\d+){1,3}',version) or meta['applications']['zotero']['id']!=ADDON:raise ValueError('安装包版本或插件身份无效')
    return version


def run(command,cwd,timeout=180,input=None):
    result=subprocess.run([str(x) for x in command],cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,encoding='utf-8',errors='replace',timeout=timeout,input=input,
                          env={**os.environ,'PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':''},creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    if result.returncode:raise RuntimeError('引擎验证失败：'+result.stdout[-2000:])
    return result.stdout


def configure_engine(release):
    run([release/BASE,release/'setup_portable.py'],release)


def validate_engine(release,version):
    run([release/PYTHON,release/'engine_worker.py','--prepare'],release)
    probe=release/'.install-check';probe.mkdir(exist_ok=True)
    synthetic=probe/'synthetic.pdf'
    run([release/PYTHON,'-c',
         'import pymupdf; d=pymupdf.open(); p=d.new_page(); p.insert_text((72,72),"PaperBridge offline layout test."); d.save('+repr(str(synthetic))+')'],release)
    layout=run([release/PYTHON,release/'engine_worker.py'],release,input=json.dumps({'operation':'layout','source':str(synthetic)}))
    if not any(json.loads(line[12:]).get('event')=='layout' for line in layout.splitlines() if line.startswith('PAPERBRIDGE:')):raise RuntimeError('排版模型推理验证失败')
    token=secrets.token_hex(32);instance=secrets.token_hex(12);session=probe/'session.json'
    write_json(session,{'token':token,'instance_id':instance,'settings_file':str(probe/'unused-settings.json')})
    process=subprocess.Popen([str(release/PYTHON),str(release/'launch_service.py'),'--session-file',str(session)],cwd=release,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    ready=session.with_suffix('.ready.json')
    try:
        deadline=time.monotonic()+50
        while not ready.exists():
            if process.poll() is not None or time.monotonic()>deadline:raise RuntimeError('新引擎本地服务启动失败或超时')
            time.sleep(.2)
        state=read_json(ready)
        if state.get('status')!='ready':raise RuntimeError('新引擎本地服务验证失败')
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request(path,method='GET'):
            req=urllib.request.Request('http://127.0.0.1:'+str(state['port'])+path,method=method,headers={'Authorization':'Bearer '+token})
            with opener.open(req,timeout=10) as response:return json.load(response)
        health=request('/health')
        if health.get('version')!=version or health.get('instance_id')!=instance or not health.get('managed'):raise RuntimeError('新引擎身份或版本校验失败')
        request('/shutdown','POST');process.wait(timeout=15)
    finally:
        if process.poll() is None:process.kill();process.wait()
        for file in probe.iterdir():file.unlink()
        probe.rmdir()


def updated_prefs(data,release,append=True):
    text=data.decode('utf-8-sig');newline='\r\n' if '\r\n' in text else '\n'
    values={'extensions.paperbridge.engineRoot':str(release),'extensions.paperbridge.python':str((release/PYTHON).with_name('pythonw.exe'))}
    for key,value in values.items():
        pattern=re.compile(r'''^[ \t]*user_pref\(\s*(['"])'''+re.escape(key)+r'''\1\s*,[^\r\n]*\);[^\r\n]*(?:\r?\n|$)''',re.M)
        line='user_pref('+json.dumps(key)+', '+json.dumps(value)+');'+newline
        text,count=pattern.subn(lambda _:line,text)
        if not count and append:text+=('' if not text or text.endswith('\n') else newline)+line
    return (b'\xef\xbb\xbf' if data.startswith(b'\xef\xbb\xbf') else b'')+text.encode('utf-8')


class Installer:
    def __init__(self,payload,root,profile,zotero,log=print,running_check=zotero_running,configure=configure_engine,validate=validate_engine):
        self.payload=Path(payload).resolve();self.root=Path(root).absolute();self.profile=Path(profile).absolute();self.zotero=Path(zotero).absolute()
        self.log=log;self.running_check=running_check;self.configure=configure;self.validate=validate

    def safe_remove(self,path):
        path=Path(path)
        if path.parent.resolve()!=(self.root/'versions').resolve() or linked(path):raise ValueError('拒绝清理安装目录之外的路径')
        for item in filesystem_path(path).rglob('*'):
            if linked(item):raise ValueError('旧版本含目录联接，保留该版本')
        shutil.rmtree(filesystem_path(path))

    def recover(self):
        journal=self.root/'transaction.json';tx=read_json(journal)
        if not tx:return
        if tx.get('owner')!=OWNER:raise ValueError('发现无法识别的安装事务')
        if tx['phase']!='committed':
            backup=checked_child(self.root,tx['backup'])
            for item in tx['files']:
                target=Path(item['target'])
                # The journal only restores files in its selected profile or root.
                profile=Path(tx['profile'])
                allowed={self.root/'installation.json',profile/'prefs.js',profile/'user.js',profile/'extensions'/(ADDON+'.xpi'),
                         profile/'extensions/staged'/(ADDON+'.xpi'),profile/'addonStartup.json.lz4'}
                if target not in allowed:raise ValueError('回滚文件越界')
                if item['existed']:atomic(target,(backup/item['backup']).read_bytes())
                else:target.unlink(missing_ok=True)
            self.log('已恢复上次未完成安装前的插件和路径设置。')
        journal.unlink()

    def cleanup(self,state):
        referenced={str(Path(x).resolve()) for x in state['profiles'].values()}
        removed=[]
        for path in (self.root/'versions').iterdir():
            if not path.is_dir() or str(path.resolve()) in referenced:continue
            try:receipt=read_json(path/'installed-by-paperbridge.json',{})
            except (ValueError,OSError):continue
            if receipt.get('owner')!=OWNER or receipt.get('root')!=str(self.root.resolve()):continue
            expected=set(receipt.get('files',[]))|{'installed-by-paperbridge.json'}
            extras=[p.relative_to(path).as_posix() for p in path.rglob('*') if p.is_file() and p.relative_to(path).as_posix() not in expected
                    and not ('__pycache__' in p.parts and p.suffix=='.pyc')
                    and not (p.parent==path/'.runtime/layout-cache-v062' and p.suffix=='.json')]
            if extras:self.log('旧版本含新增文件，已保留：'+path.name);continue
            try:self.safe_remove(path);removed.append(path.name)
            except (OSError,ValueError) as exc:self.log('旧版本暂时保留：'+path.name+'（'+str(exc)+'）')
        return removed

    def install(self):
        if self.running_check():raise RuntimeError('请先关闭所有 Zotero 窗口和正在进行的翻译任务，再点击安装/升级。')
        if not self.profile.is_dir() or not (self.profile/'prefs.js').exists():raise ValueError('请选择已启动过的 Zotero 用户配置目录（包含 prefs.js）')
        if not self.zotero.is_file() or self.zotero.name.lower()!='zotero.exe':raise ValueError('未找到 Zotero，请选择 zotero.exe')
        root=self.root.resolve();profile=self.profile.resolve();app=self.zotero.parent.resolve()
        if root==Path(root.anchor) or root.is_relative_to(profile) or profile.is_relative_to(root) or app.is_relative_to(root) or (root.is_relative_to(app) and root!=app/'PaperBridge'):raise ValueError('引擎不能覆盖 Zotero 程序或配置目录；程序目录内仅允许专用 PaperBridge 子目录')
        checked_child(self.root,'.install-lock')
        self.root.mkdir(parents=True,exist_ok=True)
        lock=self.root/'.install-lock'
        # OS file locking releases on process exit, including an interrupted install.
        with lock.open('a+b') as guard:
            if os.name=='nt':
                import msvcrt
                if not lock.stat().st_size:guard.write(b'0');guard.flush()
                guard.seek(0)
                try:msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
                except OSError:raise RuntimeError('已有安装程序正在运行')
            return self._install()

    def _install(self):
        self.recover();self.log('正在校验离线安装包…')
        version=verify_payload(self.payload);versions=self.root/'versions';versions.mkdir(exist_ok=True)
        required=sum(p.stat().st_size for p in self.payload.rglob('*') if p.is_file())+64*1024*1024
        if shutil.disk_usage(self.root).free<required:raise RuntimeError('安装磁盘空间不足，请选择其他目录')
        stage=versions/('.staging-'+secrets.token_hex(8));final=checked_child(versions,version)
        if final.exists():final=checked_child(versions,version+'-'+secrets.token_hex(4))
        created=False;switching=False
        try:
            self.log('正在部署 Python、依赖、字体和模型（无需联网下载）…')
            shutil.copytree(filesystem_path(self.payload),filesystem_path(stage))
            verify_payload(stage)
            self.configure(stage);self.validate(stage,version)
            stage.rename(final);created=True
            self.configure(final);self.validate(final,version)
            plugin=final/('paperbridge-zotero-'+version+'.xpi')
            with ZipFile(plugin) as archive:
                runtime=json.loads(archive.read('runtime.json'));meta=json.loads(archive.read('manifest.json'))
                if Path(runtime['engine_root']).resolve()!=final.resolve() or meta['version']!=version:raise RuntimeError('新插件路径或版本验证失败')
            update_host=None;updater=final/'PaperBridge-Update.exe'
            if updater.is_file():
                binary=updater.read_bytes();digest=hashlib.sha256(binary).hexdigest()
                host=checked_child(self.root,'update-host/PaperBridge-Update-'+digest[:16]+'.exe')
                if host.exists():
                    if hashlib.sha256(host.read_bytes()).hexdigest()!=digest:raise RuntimeError('更新助手校验失败')
                else:atomic(host,binary)
                update_host=str(host)
            if self.running_check():raise RuntimeError('安装期间 Zotero 已启动，请关闭 Zotero 后重新安装。')
            self.log('新引擎验证成功，正在切换插件；保留设置、密钥和缓存…')
            state_path=self.root/'installation.json';state=read_json(state_path,{'owner':OWNER,'profiles':{}})
            if state.get('owner')!=OWNER:raise ValueError('安装目录存在其他程序的记录')
            target=self.profile/'extensions'/(ADDON+'.xpi')
            pending=self.profile/'extensions/staged'/(ADDON+'.xpi');startup=self.profile/'addonStartup.json.lz4'
            pending_state=stage_state(startup.read_bytes() if startup.exists() else None,self.profile)
            unpacked=self.profile/'extensions'/ADDON
            if unpacked.exists():raise ValueError('发现手工开发版插件目录，请先移出该目录再安装；原目录未改动。')
            # Translation settings/text cache stay in the profile untouched.
            # Carry forward the legacy engine-local layout cache as well.
            migration_failed=False
            if target.is_file():
                try:
                    with ZipFile(target) as old:old_root=Path(json.loads(old.read('runtime.json'))['engine_root'])
                    cache=old_root/'.runtime/layout-cache-v062'
                    if cache.is_dir() and not linked(cache):
                        destination=final/'.runtime/layout-cache-v062';destination.mkdir(parents=True,exist_ok=True)
                        for file in cache.glob('*.json'):
                            if file.is_file() and not linked(file):shutil.copy2(file,destination/file.name)
                except (BadZipFile,KeyError,ValueError,OSError) as exc:
                    migration_failed=True;self.log('旧排版缓存未迁移，保留旧版本目录：'+type(exc).__name__)
            prefs=self.profile/'prefs.js';user=self.profile/'user.js'
            touched=[target,prefs,state_path,pending,startup]+([user] if user.exists() else [])
            backup=self.root/'backups'/(time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(4));backup.mkdir(parents=True)
            files=[]
            for index,path in enumerate(touched):
                if linked(path):raise ValueError('插件或配置文件不能是链接')
                existed=path.exists();name=str(index)+'.bak'
                if existed:shutil.copy2(path,backup/name)
                files.append({'target':str(path),'existed':existed,'backup':name})
            tx={'owner':OWNER,'phase':'switching','profile':str(self.profile),'backup':str(backup.relative_to(self.root)),'files':files}
            write_json(self.root/'transaction.json',tx);switching=True
            atomic(target,plugin.read_bytes());atomic(pending,plugin.read_bytes());atomic(startup,pending_state)
            atomic(prefs,updated_prefs(prefs.read_bytes(),final))
            if user.exists():atomic(user,updated_prefs(user.read_bytes(),final,append=False))
            with ZipFile(target) as archive:
                if json.loads(archive.read('runtime.json'))!=runtime:raise RuntimeError('已安装插件校验失败')
            write_json(final/'installed-by-paperbridge.json',{'owner':OWNER,'version':version,'root':str(self.root.resolve()),
                        'update_host':update_host,
                        'files':[p.relative_to(final).as_posix() for p in final.rglob('*') if p.is_file()]})
            state['profiles'][str(self.profile.resolve())]=str(final.resolve());state['version']=version
            write_json(state_path,state)
            tx['phase']='committed';write_json(self.root/'transaction.json',tx);switching=False
            (self.root/'transaction.json').unlink()
            self.log('插件已安装，正在清理不再使用的受管理旧版本…')
            removed=[] if migration_failed else self.cleanup(state)
            return {'status':'installed','version':version,'engine_root':str(final),'profile':str(self.profile),'plugin':str(target),'backup':str(backup),'removed_versions':removed,'user_data':'unchanged'}
        except BaseException:
            if switching:self.recover()
            if created and final.exists() and not (self.root/'installation.json').exists():self.safe_remove(final)
            elif created and final.exists():
                state=read_json(self.root/'installation.json',{'profiles':{}})
                if str(final.resolve()) not in state.get('profiles',{}).values():self.safe_remove(final)
            raise
        finally:
            if stage.exists():self.safe_remove(stage)
