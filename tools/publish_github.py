"""Publish reviewed source plus ONE installer; authenticate through GitHub CLI."""
import argparse
import hashlib
import json
import re
import shlex
import shutil
import struct
import subprocess
import sys
import urllib.request
from pathlib import Path
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
REPOSITORY='zuiaishenzi/PaperBridge'


def run(args,**kwargs):
    return subprocess.run([str(a) for a in args],check=True,**kwargs)


def capture(args,**kwargs):
    return run(args,stdout=subprocess.PIPE,encoding='utf-8',**kwargs).stdout.strip()


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def read_url(url,limit):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'PaperBridge-Publisher'}),timeout=60) as response:data=response.read(limit+1)
    if len(data)>limit:raise ValueError('GitHub download exceeded expected size')
    return data


def ensure_gh():
    installed=shutil.which('gh')
    if installed:return Path(installed)
    cache=ROOT/'output/github-cli';receipt=cache/'verified.json'
    if receipt.exists():
        saved=json.loads(receipt.read_text(encoding='utf-8'));exe=cache/saved['exe']
        if exe.is_relative_to(cache) and exe.is_file() and sha(exe)==saved['sha256']:return exe
    print('Downloading official GitHub CLI (first use only)...',flush=True)
    release=json.loads(read_url('https://api.github.com/repos/cli/cli/releases/latest',1024*1024))
    asset=next(a for a in release['assets'] if a['name'].endswith('_windows_amd64.zip'))
    sums=next(a for a in release['assets'] if a['name'].endswith('_checksums.txt'))
    expected=next(line.split()[0] for line in read_url(sums['browser_download_url'],1024*1024).decode().splitlines() if line.split()[-1]==asset['name'])
    data=read_url(asset['browser_download_url'],128*1024*1024)
    if hashlib.sha256(data).hexdigest()!=expected:raise ValueError('GitHub CLI checksum mismatch')
    import io
    cache.mkdir(parents=True,exist_ok=True)
    with ZipFile(io.BytesIO(data)) as bundle:
        for entry in bundle.infolist():
            target=(cache/entry.filename).resolve()
            if not target.is_relative_to(cache.resolve()) or '\\' in entry.filename:raise ValueError('Unsafe GitHub CLI ZIP path')
        bundle.extractall(cache)
    exe=next(cache.rglob('bin/gh.exe'))
    receipt.write_text(json.dumps({'exe':exe.relative_to(cache).as_posix(),'sha256':sha(exe)}),encoding='utf-8')
    return exe


def verify_installer(path,version):
    with path.open('rb') as stream:
        stream.seek(-48,2);footer=stream.read(48)
        if footer[:8]!=b'PBSETUP1':raise ValueError('Installer footer missing')
        length=struct.unpack('<q',footer[8:16])[0]
        if not 0<length<path.stat().st_size-48:raise ValueError('Installer payload size invalid')
        stream.seek(path.stat().st_size-48-length);digest=hashlib.sha256();remaining=length
        while remaining:
            block=stream.read(min(1024*1024,remaining))
            if not block:raise ValueError('Installer was truncated during verification')
            digest.update(block);remaining-=len(block)
        if digest.digest()!=footer[16:]:raise ValueError('Installer payload checksum mismatch')
    with ZipFile(path) as archive:
        if json.loads(archive.read('zotero/manifest.json'))['version']!=version:raise ValueError('Installer version mismatch')
        for name in archive.namelist():
            if name.startswith(('paperbridge/','zotero/','installer/')) or name in ('README.md','LICENSE','THIRD_PARTY_NOTICES.md','THIRD_PARTY_COMPONENTS.json','THIRD_PARTY_SOURCE_INDEX.json','engine_worker.py','file_worker.py','launch_service.py'):
                local=ROOT/name
                if local.is_file() and archive.read(name)!=local.read_bytes():raise ValueError('Installer is stale; rebuild before publishing: '+name)


def find_release(gh,tag):
    # /releases/tags/{tag} returns published releases only. An authenticated
    # list also includes our drafts and lets an interrupted upload resume.
    page=1
    while True:
        releases=json.loads(capture([gh,'api',f'repos/{REPOSITORY}/releases?per_page=100&page={page}']))
        if not isinstance(releases,list):raise ValueError('Invalid GitHub release list')
        matches=[r for r in releases if r.get('tag_name')==tag]
        if len(matches)>1:raise RuntimeError('Multiple releases use this tag; inspect drafts before retrying.')
        if matches:return matches[0]
        if len(releases)<100:return None
        page+=1


def verify_asset(release,installer,digest):
    assets=release.get('assets',[])
    if (len(assets)!=1 or assets[0].get('name')!=installer.name or assets[0].get('digest')!='sha256:'+digest
        or assets[0].get('size')!=installer.stat().st_size or assets[0].get('state')!='uploaded'):
        raise RuntimeError('Uploaded installer verification failed; release remains a draft. No asset was replaced.')


def verify_source_ref(git_run,installer,ref,index):
    # Uploader/BAT fixes can change auxiliary files after a draft was uploaded.
    # Reuse the immutable source branch only if ALL packaged source/legal files
    # and pinned dependency archives still match the already uploaded installer.
    normalize=lambda text:text.lstrip('\ufeff').replace('\r\n','\n').strip()
    with ZipFile(installer) as archive:
        for name in archive.namelist():
            if name.startswith(('paperbridge/','zotero/','installer/')) or name in ('README.md','LICENSE','THIRD_PARTY_NOTICES.md','THIRD_PARTY_COMPONENTS.json','THIRD_PARTY_SOURCE_INDEX.json','engine_worker.py','file_worker.py','launch_service.py'):
                expected=normalize(archive.read(name).decode('utf-8-sig'))
                if normalize(git_run('show',ref+':'+name,captured=True))!=expected:raise RuntimeError('Existing source branch does not match the installer: '+name)
    for row in index['sources']:
        expected=git_run('hash-object',str(ROOT/'output/third-party-sources'/row['file']),captured=True)
        actual=git_run('rev-parse',ref+':third-party-sources/'+row['file'],captured=True)
        if actual!=expected:raise RuntimeError('Existing dependency source differs: '+row['file'])


def migrate_legacy_releases(gh,git_run,checkout):
    """Preserve exact legacy source BEFORE removing non-installer attachments."""
    page=1
    while True:
        releases=json.loads(capture([gh,'api',f'repos/{REPOSITORY}/releases?per_page=100&page={page}']))
        for release in releases:
            tag=release['tag_name']
            if release['draft'] or not re.fullmatch(r'v\d+(?:\.\d+){1,3}',tag):continue
            installer=f'PaperBridge-Setup-{tag[1:]}-Windows-x64.exe'
            extra=[a for a in release['assets'] if a['name']!=installer]
            if not extra:continue
            if not any(a['name']==installer and a.get('state')=='uploaded' for a in release['assets']):raise ValueError('Legacy release has no verified installer; preserving attachments: '+tag)
            print('Migrating legacy sources before simplifying attachments: '+tag,flush=True)
            git_run('fetch','origin','tag',tag,'--depth','1');git_run('reset','--hard','FETCH_HEAD')
            index=json.loads((checkout/'THIRD_PARTY_SOURCE_INDEX.json').read_text(encoding='utf-8'))
            third=checkout/'third-party-sources';third.mkdir(exist_ok=True)
            for row in index['sources']:
                if Path(row['file']).name!=row['file']:raise ValueError('Invalid legacy source filename')
                archive=ROOT/'output/third-party-sources'/row['file']
                if archive.stat().st_size>=100*1024*1024 or sha(archive)!=row['sha256']:raise ValueError('Missing legacy source; attachments have NOT been deleted: '+row['file'])
                shutil.copyfile(archive,third/row['file'])
            git_run('add','third-party-sources')
            if git_run('diff','--cached','--name-only',captured=True):git_run('commit','-m','Preserve corresponding source for '+tag)
            branch='source-'+tag
            if git_run('ls-remote','--heads','origin',branch,captured=True):
                git_run('fetch','origin',branch)
                if git_run('rev-parse','HEAD^{tree}',captured=True)!=git_run('rev-parse','FETCH_HEAD^{tree}',captured=True):raise ValueError('Existing legacy source differs; attachments retained: '+tag)
            else:git_run('push','origin','HEAD:refs/heads/'+branch)
            run([gh,'api',f'repos/{REPOSITORY}/git/ref/heads/{branch}'],stdout=subprocess.DEVNULL)
            url='https://github.com/'+REPOSITORY+'/archive/refs/heads/'+branch+'.zip'
            body=release.get('body') or ''
            if url not in body:body+='\n\n附件已整理为仅保留一键安装包；原源码附件改为[完整对应源码分支 ZIP]('+url+')。旧组件升级格式已迁移，1.0.29 及更早版本请运行新版一键安装包一次。\n'
            notes=ROOT/'output'/('legacy-notes-'+tag+'.md');notes.write_text(body,encoding='utf-8')
            run([gh,'release','edit',tag,'--repo',REPOSITORY,'--notes-file',notes])
            for asset in extra:run([gh,'api','--method','DELETE',f'repos/{REPOSITORY}/releases/assets/{asset["id"]}'],stdout=subprocess.DEVNULL)
        if len(releases)<100:break
        page+=1


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--dry-run',action='store_true');args=parser.parse_args()
    version=json.loads((ROOT/'zotero/manifest.json').read_text(encoding='utf-8'))['version'];tag='v'+version;branch='source-v'+version
    installer=ROOT/'dist'/f'PaperBridge-Setup-{version}-Windows-x64.exe'
    verify_installer(installer,version)
    run([sys.executable,ROOT/'tools/export_public_source.py','--no-archive'],cwd=ROOT)
    source=ROOT/'output'/('public-source-'+version)
    index=json.loads((ROOT/'THIRD_PARTY_SOURCE_INDEX.json').read_text(encoding='utf-8'))
    for row in index['sources']:
        if Path(row['file']).name!=row['file']:raise ValueError('Invalid corresponding source filename')
        archive=ROOT/'output/third-party-sources'/row['file']
        if archive.stat().st_size>=100*1024*1024 or sha(archive)!=row['sha256']:raise ValueError('Missing, oversized or invalid corresponding source: '+row['file'])
    digest=sha(installer)
    print(json.dumps({'repository':REPOSITORY,'tag':tag,'source_branch':branch,'release_assets':[installer.name],'sha256':digest,'dry_run':args.dry_run}),flush=True)
    if args.dry_run:return
    gh=ensure_gh();git=shutil.which('git')
    if not git:raise RuntimeError('Please install Git for Windows from https://git-scm.com/download/win and run this BAT again.')
    if subprocess.run([str(gh),'auth','status','--hostname','github.com'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
        print('First publication requires GitHub sign-in. Follow GitHub CLI instructions; never paste tokens into this BAT.',flush=True)
        run([gh,'auth','login','--hostname','github.com','--git-protocol','https','--web'])
    user=json.loads(capture([gh,'api','user']))
    if user['login'].casefold()!=REPOSITORY.split('/')[0].casefold():raise RuntimeError('Sign into the zuiaishenzi GitHub account with gh auth switch, then retry.')
    release=find_release(gh,tag)
    if release and not release['draft']:
        verify_asset(release,installer,digest)
        print('This exact installer is already published: '+release['html_url'])
    elif release and release.get('assets'):
        verify_asset(release,installer,digest)
        print('Resuming verified draft; the installer will NOT be uploaded again.',flush=True)
    checkout=ROOT/'output/github-publish-checkout';marker=checkout/'.paperbridge-publisher'
    if checkout.exists() and not marker.exists():raise ValueError('Refusing to modify an unowned publication checkout')
    if checkout.resolve().parent!=ROOT/'output' or checkout.is_symlink() or checkout.is_junction():raise ValueError('Unsafe publication checkout')
    checkout.mkdir(exist_ok=True);marker.write_text('PaperBridge generated publication checkout',encoding='ascii')
    helper='!'+shlex.quote(gh.as_posix())+' auth git-credential'
    def git_run(*values,captured=False):
        argv=[git,'-c','credential.helper=','-c','credential.helper='+helper,'-c','user.name='+user['login'],
              '-c',f'user.email={user["id"]}+{user["login"]}@users.noreply.github.com',*values]
        return capture(argv,cwd=checkout) if captured else run(argv,cwd=checkout)
    if not (checkout/'.git').exists():
        git_run('init');git_run('remote','add','origin','https://github.com/'+REPOSITORY+'.git')
    if git_run('config','--get','remote.origin.url',captured=True)!='https://github.com/'+REPOSITORY+'.git':raise ValueError('Publisher remote does not match official repository')
    git_run('fetch','origin','main');git_run('reset','--hard','origin/main')
    for file in source.rglob('*'):
        if file.is_file():
            target=checkout/file.relative_to(source);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,target)
    git_run('add','--all','--','.',':!.paperbridge-publisher')
    if git_run('diff','--cached','--name-only',captured=True):git_run('commit','-m','Publish PaperBridge '+version+' source')
    main_commit=git_run('rev-parse','HEAD',captured=True)
    git_run('push','origin','HEAD:refs/heads/main')
    if release and not release['draft']:
        # Auxiliary BAT/tools/docs can be updated on main without rewriting an
        # already published installer, tag, or corresponding-source branch.
        migrate_legacy_releases(gh,git_run,checkout);return
    # Source archives remain outside Releases. Git reuses these unchanged blobs
    # on subsequent runs; no force-push or deletion of published source occurs.
    third=checkout/'third-party-sources';third.mkdir(exist_ok=True)
    for row in index['sources']:shutil.copyfile(ROOT/'output/third-party-sources'/row['file'],third/row['file'])
    git_run('add','third-party-sources');git_run('commit','-m','Corresponding third-party source for '+version)
    if git_run('ls-remote','--heads','origin',branch,captured=True):
        git_run('fetch','origin',branch)
        if git_run('rev-parse','HEAD^{tree}',captured=True)!=git_run('rev-parse','FETCH_HEAD^{tree}',captured=True):
            verify_source_ref(git_run,installer,'FETCH_HEAD',index)
            print('Existing corresponding source verified against installer; keeping its branch unchanged.',flush=True)
    else:git_run('push','origin','HEAD:refs/heads/'+branch)
    source_url='https://github.com/'+REPOSITORY+'/archive/refs/heads/'+branch+'.zip'
    notes=ROOT/'output'/('release-notes-'+version+'.md')
    notes.write_text(f'''个人自用实验版，尚不成熟，可能出现漏译、误译、公式、排版、选区或跳转问题。请保留原 PDF、备份 Zotero，并核对重要内容。维护有限，按现状提供，无担保；依法不能排除的责任不受本说明排除。

下载唯一附件 `{installer.name}`，关闭 Zotero 后运行即可安装或升级。更新源已固定为本仓库，无需填写。1.0.29 及更早版本首次迁移需运行此安装包；此后在线更新从同一 EXE 按需读取变化文件，网络不支持范围下载时回退到完整下载安装包。保留设置、密钥和缓存，新版验证成功后才清理受管理旧版。

基于 PDFMathTranslate-next / BabelDOC，并参考 zotero-pdf2zh；并非上游官方发行版。PaperBridge 依 AGPL-3.0 提供，第三方各自许可不变。

[完整对应源码（本项目代码、构建脚本和匹配版本依赖源码）]({source_url}) · [来源、许可证、隐私和费用说明](https://github.com/{REPOSITORY}/tree/{branch})

本包不包含用户密钥、文献、配置或翻译缓存。待译文本及启用扫描符号复核时的疑难正文裁剪图，会发送给用户配置的模型服务，可能产生费用。

安装包 SHA256：`{digest}`
''',encoding='utf-8')
    if not release:
        run([gh,'release','create',tag,'--repo',REPOSITORY,'--target',main_commit,'--title','PaperBridge '+version+' · 个人自用实验版','--notes-file',notes,'--draft'])
        release=find_release(gh,tag)
        if not release:raise RuntimeError('Draft created but not yet visible. Retry this BAT; existing uploads will be reused.')
    else:
        if any(a['name']!=installer.name or a.get('digest')!='sha256:'+digest for a in release['assets']):raise RuntimeError('Draft contains unexpected assets. Inspect it before retrying.')
        run([gh,'release','edit',tag,'--repo',REPOSITORY,'--notes-file',notes])
    if not release['assets']:run([gh,'release','upload',tag,installer,'--repo',REPOSITORY])
    uploaded=json.loads(capture([gh,'api',f'repos/{REPOSITORY}/releases/{release["id"]}']))
    verify_asset(uploaded,installer,digest)
    run([gh,'api',f'repos/{REPOSITORY}/git/ref/heads/{branch}'],stdout=subprocess.DEVNULL)
    run([gh,'release','edit',tag,'--repo',REPOSITORY,'--draft=false','--latest'])
    migrate_legacy_releases(gh,git_run,checkout)
    print('Published: https://github.com/'+REPOSITORY+'/releases/tag/'+tag,flush=True)


if __name__=='__main__':
    try:main()
    except (Exception,KeyboardInterrupt) as exc:
        print('Publication stopped: '+str(exc),file=sys.stderr);sys.exit(1)
