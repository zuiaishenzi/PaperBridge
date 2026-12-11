"""Read the existing installer ZIP over HTTPS ranges; retain per-file verification."""
import hashlib
import io
import json
import re
import shutil
import stat
import struct
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile
from .core import ADDON,checked_child,verify_payload


class RangeReader(io.RawIOBase):
    def __init__(self,request,asset,cache_dir=None):
        self.request=request;self.asset=asset;self.size=asset['size'];self.position=0
        self.blocks=[];self.full=None;self.cache_dir=cache_dir;self.received=0
        digest=asset.get('digest') or ''
        self.cached=Path(cache_dir)/('.paperbridge-installer-'+digest[7:]+'.exe') if cache_dir is not None and re.fullmatch(r'sha256:[0-9a-f]{64}',digest) else None
        if self.cached and self.cached.is_file() and not self.cached.is_symlink() and self.cached.stat().st_size==self.size:
            with self.cached.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest=='sha256:'+actual:self.full=self.cached.open('rb')

    def readable(self):return True
    def seekable(self):return True
    def tell(self):return self.position
    def seek(self,offset,whence=0):
        offset=offset+(self.position if whence==1 else self.size if whence==2 else 0)
        if whence not in (0,1,2) or offset<0:raise ValueError('安装包偏移无效')
        self.position=offset;return offset

    def prefetch(self,start,end):
        if self.full or end<=start:return
        if start<0 or end>self.size or end-start>16*1024*1024:raise ValueError('安装包范围无效')
        if any(a<=start and end<=a+len(b) for a,b in self.blocks):return
        with self.request(self.asset['browser_download_url'],{'Range':f'bytes={start}-{end-1}','Accept-Encoding':'identity'}) as response:
            if response.status==200:
                # Some proxies strip Range. Verify the WHOLE installer before
                # using that response, rather than treating it as a partial block.
                self.full=tempfile.NamedTemporaryFile(dir=self.cache_dir,prefix='.paperbridge-download-',suffix='.part',delete=False) if self.cached else tempfile.TemporaryFile(dir=self.cache_dir)
                partial=Path(self.full.name) if self.cached else None
                digest=hashlib.sha256();count=0
                try:
                    while block:=response.read(1024*1024):
                        count+=len(block);self.received+=len(block)
                        if count>self.size:raise ValueError('安装包大小超过发布声明')
                        digest.update(block);self.full.write(block)
                    if count!=self.size or 'sha256:'+digest.hexdigest()!=self.asset.get('digest'):raise ValueError('完整安装包校验失败')
                    if partial:
                        self.full.close();partial.replace(self.cached);self.full=self.cached.open('rb')
                except BaseException:
                    self.full.close();self.full=None
                    if partial:partial.unlink(missing_ok=True)
                    raise
                return
            expected=f'bytes {start}-{end-1}/{self.size}'
            if response.status!=206 or response.headers.get('Content-Range')!=expected:raise ValueError('服务器返回的安装包范围不匹配')
            data=response.read(end-start+1);self.received+=len(data)
            if len(data)!=end-start:raise ValueError('安装包范围下载不完整')
            self.blocks.append((start,data));self.blocks=self.blocks[-4:]

    def read(self,size=-1):
        count=max(0,self.size-self.position) if size<0 else min(size,max(0,self.size-self.position))
        if not count:return b''
        start=self.position;end=start+count
        if not self.full and not any(a<=start and end<=a+len(block) for a,block in self.blocks):
            self.prefetch(start,min(self.size,max(end,start+128*1024)))
        if self.full:self.full.seek(start);data=self.full.read(count)
        else:data=next(block[start-a:end-a] for a,block in self.blocks if a<=start and end<=a+len(block))
        self.position+=len(data);return data

    def close(self):
        if self.full:self.full.close();self.full=None
        self.blocks=[];super().close()


def open_archive(client,asset):
    reader=RangeReader(client.request,asset,client.cache_dir)
    try:
        if not re.fullmatch(r'sha256:[0-9a-f]{64}',asset.get('digest') or ''):raise ValueError('GitHub 未提供安装包 SHA256，请稍后重试')
        reader.seek(-48,2);footer=reader.read(48)
        length=struct.unpack('<q',footer[8:16])[0]
        if footer[:8]!=b'PBSETUP1' or not 0<length<reader.size-48:raise ValueError('安装包页脚无效')
        bundle=ZipFile(reader);entries=bundle.infolist()
        if len(entries)>100000 or len({e.filename for e in entries})!=len(entries):raise ValueError('安装包文件重复或过多')
        start=reader.size-48-length
        if any(e.header_offset<start or e.header_offset+e.compress_size>reader.size-48 for e in entries):raise ValueError('安装包 ZIP 范围越界')
        return reader,bundle
    except BaseException:reader.close();raise


def manifest_from_installer(client,release):
    from .updates import validate_manifest
    version=release['tag_name'].removeprefix('v');name=f'PaperBridge-Setup-{version}-Windows-x64.exe'
    client.asset_url(release,name)
    asset=next(a for a in release['assets'] if a['name']==name)
    reader,bundle=open_archive(client,asset)
    try:
        entry=bundle.getinfo('bundle-manifest.json')
        if entry.file_size>16*1024*1024:raise ValueError('安装包清单过大')
        raw=bundle.read(entry);hashes=json.loads(raw)
        if not isinstance(hashes,dict):raise ValueError('安装包校验清单无效')
        hashes['bundle-manifest.json']=hashlib.sha256(raw).hexdigest()
        if set(hashes)!={e.filename for e in bundle.infolist()}:raise ValueError('安装包清单与 ZIP 文件不一致')
        files={name:{'sha256':digest,'size':bundle.getinfo(name).file_size,'component':'installer',
                     'compressed_size':bundle.getinfo(name).compress_size} for name,digest in hashes.items()}
        result={'schema':1,'minimum_updater':1,'version':version,'addon_id':ADDON,'platform':'windows-x64',
                'files':files,'components':{'installer':{'format':'installer','asset':name,'tag':release['tag_name'],
                'size':asset['size'],'sha256':asset['digest'].removeprefix('sha256:')}}}
        return validate_manifest(result)
    finally:bundle.close();reader.close()


def prepare(client,manifest,current,destination,log):
    from .updates import file_hash,normalized_config,safe_name
    current=Path(current).resolve();destination=Path(destination).resolve()
    if destination.exists():raise ValueError('更新准备目录必须不存在')
    destination.mkdir(parents=True);files=manifest['files'];reused={};needed=[]
    required=sum(row['size'] for row in files.values())*2+manifest['components']['installer']['size']+64*1024*1024
    if shutil.disk_usage(destination).free<required:raise RuntimeError('升级磁盘空间不足，请释放引擎安装磁盘空间。')
    log('正在校验可复用的本地引擎文件…')
    def inspect(pair):
        name,row=pair;value=normalized_config(name,row)
        if value is not None:return name,value
        try:
            path=checked_child(current,name)
            if path.is_file() and path.stat().st_size==row['size'] and file_hash(path)==row['sha256']:return name,path
        except (OSError,ValueError):pass
        return name,None
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name,value in pool.map(inspect,files.items()):
            if value is None:needed.append(name)
            else:reused[name]=value
    for name,value in reused.items():
        target=checked_child(destination,name);target.parent.mkdir(parents=True,exist_ok=True)
        if isinstance(value,bytes):target.write_bytes(value)
        else:shutil.copyfile(value,target)
    item=manifest['components']['installer'];release=client.release(item['tag'])
    asset=next(a for a in release['assets'] if a['name']==item['asset'])
    if asset.get('digest')!='sha256:'+item['sha256']:raise ValueError('发布安装包在检查更新后发生变化')
    reader,bundle=open_archive(client,asset)
    try:
        entries=sorted((bundle.getinfo(n) for n in needed),key=lambda e:e.header_offset)
        log(f'从一键安装包按需读取 {len(entries)} 个变化文件；网络不支持范围请求时自动下载完整包。')
        spans=[]
        for entry in entries:
            end=entry.header_offset+30+len(entry.filename.encode('utf-8'))+len(entry.extra)+entry.compress_size
            if spans and entry.header_offset-spans[-1][1]<8192 and end-spans[-1][0]<8*1024*1024:spans[-1][1]=end
            else:spans.append([entry.header_offset,end])
        # Warm small contiguous regions once instead of one HTTP request per file.
        for start,end in spans:
            if end-start<=8*1024*1024:reader.prefetch(start,end)
            for entry in entries:
                if not start<=entry.header_offset<end:continue
                name=safe_name(entry.filename);row=files[name]
                if entry.is_dir() or entry.file_size!=row['size'] or stat.S_IFMT(entry.external_attr>>16)==stat.S_IFLNK:raise ValueError('安装包文件类型或大小无效')
                target=checked_child(destination,name);target.parent.mkdir(parents=True,exist_ok=True)
                with bundle.open(entry) as source,target.open('xb') as output:shutil.copyfileobj(source,output)
                if file_hash(target)!=row['sha256']:raise ValueError('安装包文件校验失败：'+name)
        actual=verify_payload(destination)
        if actual!=manifest['version']:raise ValueError('安装包与发布版本不一致')
        return {'payload':str(destination),'version':actual,'downloaded_bytes':reader.received,'reused_files':len(reused),
                'components':['installer'],'full_download_fallback':reader.full is not None}
    finally:bundle.close();reader.close()
