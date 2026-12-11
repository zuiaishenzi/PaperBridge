"""Public GitHub releases, verified component downloads and pristine payload reuse."""
import hashlib
import json
import re
import shutil
import stat
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path,PurePosixPath
from zipfile import ZipFile
from .core import ADDON,checked_child,linked,verify_payload,write_json

MANIFEST='paperbridge-release.json'
SCHEMA=1
MAX_JSON=16*1024*1024
SHA=re.compile(r'[0-9a-f]{64}')


def file_hash(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def repository(value):
    value=value.strip().rstrip('/')
    if value.startswith('https://github.com/'):value=value[19:]
    if value.endswith('.git'):value=value[:-4]
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+',value) or value.split('/')[1] in ('.','..'):
        raise ValueError('请填写 GitHub 公开仓库地址或 owner/repo；无需填写密钥。')
    return value


def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+(?:\.\d+){1,3}',value):raise ValueError('更新版本格式无效')
    return tuple(map(int,value.split('.')))+(0,)*(4-len(value.split('.')))


def safe_name(name):
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or name.startswith('/'):
        raise ValueError('更新清单路径无效')
    path=PurePosixPath(name)
    if path.as_posix()!=name or any(p in ('.','..') or p.endswith((' ','.')) or
        p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for p in path.parts):
        raise ValueError('更新清单路径无效')
    return name


def validate_manifest(data):
    if not isinstance(data,dict) or data.get('schema')!=SCHEMA or data.get('minimum_updater',1)>SCHEMA:
        raise ValueError('更新协议不兼容，请下载完整安装程序。')
    if data.get('addon_id')!=ADDON or data.get('platform')!='windows-x64':raise ValueError('更新包不适用于此插件或操作系统')
    version(data.get('version'));files=data.get('files');components=data.get('components')
    if not isinstance(files,dict) or not files or not isinstance(components,dict) or not components:raise ValueError('更新清单缺少文件或组件')
    folded=set();used=set()
    for name,item in files.items():
        safe_name(name)
        if name.casefold() in folded:raise ValueError('更新清单存在重名文件')
        folded.add(name.casefold())
        if not isinstance(item,dict) or not SHA.fullmatch(str(item.get('sha256',''))) or type(item.get('size')) is not int or item['size']<0:
            raise ValueError('更新文件校验信息无效')
        if item.get('component') not in components:raise ValueError('更新组件缺失')
        used.add(item['component'])
    if used!=set(components):raise ValueError('更新清单包含空组件')
    if not {'bundle-manifest.json','zotero/manifest.json','installer/cli.py','setup_portable.py','PaperBridge-Update.exe'}<=set(files):raise ValueError('更新包缺少安装必需文件')
    for key,item in components.items():
        if not re.fullmatch(r'[a-z][a-z0-9-]*',key) or not isinstance(item,dict):raise ValueError('更新组件名称无效')
        asset=safe_name(item.get('asset'))
        suffix='.exe' if item.get('format')=='installer' else '.zip'
        if item.get('format') not in (None,'installer') or '/' in asset or not asset.endswith(suffix) or not SHA.fullmatch(str(item.get('sha256',''))) or type(item.get('size')) is not int or item['size']<=0:
            raise ValueError('更新组件校验信息无效')
        version(item.get('tag','').removeprefix('v'))
    return data


class Github:
    def __init__(self,repo,cache_dir=None):self.repo=repository(repo);self.releases={};self.cache_dir=cache_dir

    def request(self,url,headers=None):
        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,req,fp,code,msg,headers,newurl):
                validate_url(newurl)
                return super().redirect_request(req,fp,code,msg,headers,newurl)
        validate_url(url)
        request=urllib.request.Request(url,headers={'User-Agent':'PaperBridge-Updater/1','Accept':'application/vnd.github+json',**(headers or {})})
        return urllib.request.build_opener(Redirect()).open(request,timeout=60)

    def json(self,url):
        with self.request(url) as response:raw=response.read(MAX_JSON+1)
        if len(raw)>MAX_JSON:raise ValueError('更新清单过大')
        return json.loads(raw)

    def release(self,tag=None):
        key=tag or 'latest'
        if key not in self.releases:
            tail='tags/'+urllib.parse.quote(tag,safe='') if tag else 'latest'
            data=self.json('https://api.github.com/repos/'+self.repo+'/releases/'+tail)
            if data.get('draft') or data.get('prerelease') or not isinstance(data.get('assets'),list):raise ValueError('仅支持正式发布版本')
            version(data.get('tag_name','').removeprefix('v'))
            if tag and data['tag_name']!=tag:raise ValueError('GitHub 发布标签不一致')
            self.releases[key]=data
        return self.releases[key]

    def asset_url(self,release,name):
        matches=[a for a in release['assets'] if a.get('name')==name]
        if len(matches)!=1:raise ValueError('GitHub Release 缺少或重复附件：'+name)
        url=matches[0]['browser_download_url'];parsed=urllib.parse.urlparse(url)
        parts=urllib.parse.unquote(parsed.path).split('/')
        expected=('/'+self.repo+'/releases/download/'+release['tag_name']+'/'+name).split('/')
        same=len(parts)==len(expected) and [p.casefold() for p in parts[1:3]]==[p.casefold() for p in expected[1:3]] and parts[3:]==expected[3:]
        if parsed.scheme!='https' or parsed.netloc!='github.com' or not same:raise ValueError('GitHub 附件地址不匹配')
        return url

    def manifest(self,tag=None):
        release=self.release(tag)
        if any(a.get('name')==MANIFEST for a in release['assets']):data=validate_manifest(self.json(self.asset_url(release,MANIFEST)))
        else:
            from .single_installer import manifest_from_installer
            data=manifest_from_installer(self,release)
        if release['tag_name'].removeprefix('v')!=data['version']:raise ValueError('发布标签与插件版本不一致')
        return data,release

    def prepare(self,manifest,current,destination,log=print):
        if manifest['components'].get('installer',{}).get('format')=='installer':
            from .single_installer import prepare
            return prepare(self,manifest,current,destination,log)
        return prepare_payload(manifest,current,destination,self.download,log)

    def download(self,component,path):
        release=self.release(component['tag']);url=self.asset_url(release,component['asset'])
        digest=hashlib.sha256();size=0
        try:
            with self.request(url) as response,path.open('xb') as output:
                while block:=response.read(1024*1024):
                    size+=len(block)
                    if size>component['size']:raise ValueError('下载文件超过声明大小')
                    output.write(block);digest.update(block)
            if size!=component['size'] or digest.hexdigest()!=component['sha256']:raise ValueError('组件下载校验失败')
        except BaseException:path.unlink(missing_ok=True);raise


def validate_url(url):
    parsed=urllib.parse.urlparse(url)
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443) or parsed.hostname not in {
        'github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com','github-releases.githubusercontent.com'}:
        raise ValueError('更新下载只允许 GitHub HTTPS 地址')


def normalized_config(name,item):
    if name!='.runtime/pdf2zh/pyvenv.cfg':return None
    for ending in (b'\n',b'\r\n'):
        data=b'include-system-site-packages = false'+ending
        if hashlib.sha256(data).hexdigest()==item['sha256'] and len(data)==item['size']:return data
    return None


def component_plan(manifest,current):
    try:old=json.loads((Path(current)/'bundle-manifest.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):old={}
    if not isinstance(old,dict):old={}
    if manifest['components'].get('installer',{}).get('format')=='installer':
        needed=[item for name,item in manifest['files'].items() if normalized_config(name,item) is None and old.get(name)!=item['sha256']]
        return {'components':['installer'],'download_bytes':sum(i.get('compressed_size',i['size']) for i in needed)+2*1024*1024}
    needed={item['component'] for name,item in manifest['files'].items() if name!='bundle-manifest.json'
            and normalized_config(name,item) is None and old.get(name)!=item['sha256']}
    needed.add(manifest['files']['bundle-manifest.json']['component'])
    return {'components':sorted(needed),'download_bytes':sum(manifest['components'][c]['size'] for c in needed)}


def prepare_payload(manifest,current,destination,download,log=print):
    """No user data is copied; output is an exact pristine release payload."""
    validate_manifest(manifest);current=Path(current).resolve();destination=Path(destination).resolve()
    if destination.exists():raise ValueError('更新准备目录必须不存在')
    destination.mkdir(parents=True)
    archive_dir=destination.parent/'downloads';archive_dir.mkdir(exist_ok=True)
    files=manifest['files'];needed=set();reusable={};downloaded=0
    def inspect(pair):
        name,item=pair;normalized=normalized_config(name,item)
        if normalized is not None:return name,normalized
        try:
            path=checked_child(current,name)
            if not path.is_file() or path.stat().st_size!=item['size']:return name,None
            if file_hash(path)==item['sha256']:return name,path
        except (OSError,ValueError):pass
        return name,None
    log('正在校验可复用的本地引擎文件…')
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name,value in pool.map(inspect,files.items()):
            if value is None:needed.add(files[name]['component'])
            else:reusable[name]=value
    required=sum(i['size'] for i in files.values())*2+sum(manifest['components'][c]['size'] for c in needed)+64*1024*1024
    if shutil.disk_usage(destination).free<required:raise RuntimeError('增量升级磁盘空间不足，请释放引擎安装磁盘空间。')
    reused=0
    for name,value in reusable.items():
        if files[name]['component'] in needed:continue
        target=checked_child(destination,name);target.parent.mkdir(parents=True,exist_ok=True)
        if isinstance(value,bytes):target.write_bytes(value)
        else:shutil.copyfile(value,target)
        reused+=1
    for component in sorted(needed):
        item=manifest['components'][component];archive=archive_dir/item['asset']
        log('正在下载更新组件：'+component+'（'+str(round(item['size']/1024/1024,2))+' MB）')
        download(item,archive);downloaded+=item['size']
        # Verify injected transports too, before opening ZIP data.
        if archive.stat().st_size!=item['size'] or file_hash(archive)!=item['sha256']:raise ValueError('组件下载校验失败')
        expected={name for name,row in files.items() if row['component']==component}
        with ZipFile(archive) as bundle:
            entries=bundle.infolist();names=[entry.filename for entry in entries]
            if len(names)!=len(set(names)) or set(names)!=expected:raise ValueError('组件包含缺失、重复或额外文件')
            for entry in entries:
                name=safe_name(entry.filename);row=files[name]
                if entry.is_dir() or entry.file_size!=row['size'] or stat.S_IFMT(entry.external_attr>>16)==stat.S_IFLNK:raise ValueError('组件文件类型或大小无效')
                target=checked_child(destination,name);target.parent.mkdir(parents=True,exist_ok=True)
                with bundle.open(entry) as source,target.open('xb') as output:shutil.copyfileobj(source,output)
                if file_hash(target)!=row['sha256']:raise ValueError('组件文件校验失败：'+name)
        archive.unlink()
    actual=verify_payload(destination)
    if actual!=manifest['version']:raise ValueError('更新清单与插件版本不一致')
    return {'payload':str(destination),'version':actual,'downloaded_bytes':downloaded,'reused_files':reused,'components':sorted(needed)}
