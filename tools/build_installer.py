"""Build a single offline Windows Forms EXE; no user data enters the payload."""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_engine_bundle import ROOT,VERSION,prepare_stage,copy_tree,copy_public,strip_desktop,copy_legal,LEGAL_FILES


def main():
    stage=ROOT/'build'/('PaperBridge-Setup-'+VERSION+'-payload')
    if stage.exists():
        if '--repack' not in sys.argv:raise RuntimeError('安装包 staging 已存在；复用已准备的运行时需显式指定 --repack。')
        for name in ('paperbridge','zotero'):copy_public(name,stage/name)
        for name in ('engine_worker.py','file_worker.py','launch_service.py'):
            shutil.copy2(ROOT/name,stage/name)
    else:prepare_stage(stage)
    copy_legal(stage)
    copy_tree(ROOT/'installer',stage/'installer')
    strip_desktop(stage)
    compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/reference:System.Windows.Forms.dll',
                    '/reference:System.Drawing.dll','/reference:System.Web.Extensions.dll',
                    '/out:'+str(stage/'PaperBridge-Update.exe'),str(ROOT/'installer/Updater.cs'),str(ROOT/'installer/LegalNotice.cs')],check=True)
    manifest={name:digest for name,digest in json.loads((stage/'bundle-manifest.json').read_text(encoding='utf-8')).items() if (stage/name).is_file()}
    for name in ('engine_worker.py','file_worker.py','launch_service.py','PaperBridge-Update.exe',*LEGAL_FILES):
        manifest[name]=hashlib.sha256((stage/name).read_bytes()).hexdigest()
    for name in ('paperbridge','zotero','installer','licenses'):
        for file in sorted((stage/name).rglob('*')):
            if file.is_file():manifest[file.relative_to(stage).as_posix()]=hashlib.sha256(file.read_bytes()).hexdigest()
    (stage/'bundle-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    build=ROOT/'output/build-installer';build.mkdir(parents=True,exist_ok=True)
    source=build/'Installer.cs';source.write_text((ROOT/'installer/Installer.cs').read_text(encoding='utf-8').replace('__VERSION__',VERSION),encoding='utf-8-sig')
    compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    stub=build/'bootstrap.exe'
    subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/reference:System.Windows.Forms.dll',
                    '/reference:System.Drawing.dll','/reference:System.Web.Extensions.dll','/reference:System.IO.Compression.dll',
                    '/reference:System.IO.Compression.FileSystem.dll','/out:'+str(stub),str(source),str(ROOT/'installer/LegalNotice.cs')],check=True)
    archive=build/'payload.zip'
    print('Compressing self-contained offline payload...',flush=True)
    with ZipFile(archive,'w',ZIP_DEFLATED,compresslevel=5) as bundle:
        for file in sorted(stage.rglob('*')):
            if file.is_file():bundle.write(file,file.relative_to(stage).as_posix())
    target=ROOT/'dist'/('PaperBridge-Setup-'+VERSION+'-Windows-x64.exe')
    digest=hashlib.sha256()
    with target.open('wb') as output:
        output.write(stub.read_bytes())
        with archive.open('rb') as data:
            while chunk:=data.read(1024*1024):digest.update(chunk);output.write(chunk)
        output.write(b'PBSETUP1'+struct.pack('<q',archive.stat().st_size)+digest.digest())
    checksum=hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix('.exe.sha256').write_text(checksum+'  '+target.name+'\n',encoding='ascii')
    report={'exe':str(target),'bytes':target.stat().st_size,'payload_files':len(manifest),'sha256':checksum,'payload':str(stage)}
    (build/'build.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
