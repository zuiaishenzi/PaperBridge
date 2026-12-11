"""Export only reviewed source/notice paths, never the development workspace."""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
VERSION=json.loads((ROOT/'zotero/manifest.json').read_text(encoding='utf-8'))['version']
TARGET=ROOT/'output'/('public-source-'+VERSION)
ROOT_FILES=('.gitignore','README.md','LICENSE','THIRD_PARTY_NOTICES.md',
    'THIRD_PARTY_COMPONENTS.json','THIRD_PARTY_SOURCE_INDEX.json',
    'engine_worker.py','file_worker.py','launch_service.py','engine-requirements.txt',
    'install_engine.cmd','Publish-GitHub.bat','Clean-Zotero-PaperBridge.bat','BAT工具使用说明.md')
TOOLS=('build_engine_bundle.py','build_installer.py','build_plugin.py','build_update_release.py',
    'setup_portable.py','collect_release_licenses.py','supplement_release_sources.py',
    'export_public_source.py','publish_github.py','cleanup_zotero.py','test_zotero_updates.js','test_zotero_import_cleanup.js','test_zotero_service.cjs',
    'test_zotero_quality_settings.cjs','smoke_professional.py','test_installer_bootstrap.py')


def main():
    if len(sys.argv)>1 and sys.argv[1]=='--chunk':
        chunks=json.loads((ROOT/'output/public-source-chunks.json').read_text(encoding='utf-8'))
        print(json.dumps(chunks[int(sys.argv[2])],ensure_ascii=True));return
    if TARGET.exists():
        if TARGET.is_symlink() or TARGET.is_junction() or TARGET.resolve().parent!=ROOT/'output':raise ValueError('Export path is not a generated output directory')
        shutil.rmtree(TARGET)
    files=[ROOT/n for n in ROOT_FILES]+[ROOT/'tools'/n for n in TOOLS]
    for folder in ('paperbridge','zotero','installer','licenses','tests'):
        files.extend(p for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts
                     and p.suffix not in ('.pyc','.pyo') and p.name!='test_desktop_incremental.py')
    entries=[]
    for source in sorted(set(files)):
        name=source.relative_to(ROOT).as_posix();content=source.read_text(encoding='utf-8-sig')
        # Fail without logging potential secret values or private document names.
        for pattern in (r'(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}',r'sk-[A-Za-z0-9]{24,}',r'[A-Z]:[/\\]Users[/\\][^/\\]+',r'[A-Z]:[/\\].*?(?:Desktop|storage)[/\\]'):
            if re.search(pattern,content):raise ValueError('Private data candidate; review file: '+name)
        target=TARGET/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(content,encoding='utf-8')
        entries.append({'path':name,'content':content})
    chunks=[];chunk=[];size=0
    for entry in entries:
        # Splitting text keeps command output below truncation limits.
        for part in range(0,max(1,len(entry['content'])),5000):
            piece={'path':entry['path'],'content':entry['content'][part:part+5000]}
            cost=len(json.dumps(piece,ensure_ascii=True))
            if size+cost>20000 and chunk:chunks.append(chunk);chunk=[];size=0
            chunk.append(piece);size+=cost
    if chunk:chunks.append(chunk)
    (ROOT/'output/public-source-chunks.json').write_text(json.dumps(chunks),encoding='utf-8')
    version=json.loads((ROOT/'zotero/manifest.json').read_text(encoding='utf-8'))['version']
    archive=ROOT/'dist'/('PaperBridge-Corresponding-Source-'+version+'.zip')
    index=json.loads((ROOT/'THIRD_PARTY_SOURCE_INDEX.json').read_text(encoding='utf-8'))
    if '--no-archive' in sys.argv:
        print(json.dumps({'files':len(entries),'chunks':len(chunks),'source_tree':str(TARGET)}));return
    with ZipFile(archive,'w',ZIP_DEFLATED,compresslevel=5) as bundle:
        for entry in entries:bundle.write(TARGET/entry['path'],'PaperBridge/'+entry['path'])
        for row in index['sources']:
            if Path(row['file']).name!=row['file']:raise ValueError('Invalid source archive filename')
            source=ROOT/'output/third-party-sources'/row['file']
            with source.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
            if actual!=row['sha256']:raise ValueError('Source hash mismatch: '+source.name)
            bundle.write(source,'third-party-sources/'+source.name)
    report={'files':len(entries),'chunks':len(chunks),'source_archive':str(archive),'bytes':archive.stat().st_size}
    (ROOT/'output/public-source-export.json').write_text(json.dumps(report),encoding='utf-8');print(json.dumps(report))


if __name__=='__main__':main()
