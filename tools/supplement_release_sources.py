"""Resolve package-root notices and mirror-verified MuPDF source archives."""
import csv
import hashlib
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path
from collect_release_licenses import ROOT,download,digest


def main():
    data=json.loads((ROOT/'THIRD_PARTY_COMPONENTS.json').read_text(encoding='utf-8'))
    index=json.loads((ROOT/'THIRD_PARTY_SOURCE_INDEX.json').read_text(encoding='utf-8'))
    stage=ROOT/'build/PaperBridge-Setup-1.0.28-payload';sources=ROOT/'output/third-party-sources'
    for row in data['distributions']:
        if row['license_files']:continue
        env='.runtime/pdf2zh/Lib/site-packages' if row['environment']=='layout' else '.runtime/export-libs'
        base=stage/env
        directory=next(d for d in base.glob('*.dist-info') if (d/'METADATA').read_text(encoding='utf-8',errors='replace').split('\n') and
            re.search(r'^Name: '+re.escape(row['name'])+r'\s*$',(d/'METADATA').read_text(encoding='utf-8',errors='replace'),re.M|re.I))
        for entry in csv.reader(io.StringIO((directory/'RECORD').read_text(encoding='utf-8'))):
            name=entry[0]
            if not re.search(r'(?:license|copying|notice|authors)',Path(name).name,re.I):continue
            path=(base/name).resolve()
            if not path.is_relative_to(base.resolve()) or not path.is_file():continue
            target=ROOT/'licenses/python-packages'/row['environment']/directory.name/Path(name)
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(path.read_bytes())
            row['license_files'].append(target.relative_to(ROOT).as_posix())
        if row['license_files']:continue
        with urllib.request.urlopen('https://pypi.org/pypi/'+row['name']+'/'+row['version']+'/json',timeout=40) as response:pypi=json.load(response)
        candidates=[f for f in pypi['urls'] if f['packagetype']=='sdist']
        if candidates:
            file=candidates[0];source=download(file['url'],sources/file['filename'],file['digests']['sha256'])
            if not any(x['file']==source.name for x in index['sources']):index['sources'].append({'name':row['name'],'version':row['version'],'file':source.name,'url':file['url'],'sha256':digest(source)})
            with tarfile.open(source) as archive:
                for member in archive.getmembers():
                    if not member.isfile() or not re.fullmatch(r'(?:license|copying|notice|authors)(?:\.[^/]*)?',Path(member.name).name,re.I):continue
                    target=ROOT/'licenses/python-packages'/row['environment']/directory.name/Path(member.name).name
                    target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.extractfile(member).read())
                    row['license_files'].append(target.relative_to(ROOT).as_posix())
        if not row['license_files']:
            fallbacks={
                'tqdm':'https://raw.githubusercontent.com/tqdm/tqdm/v4.70.1/LICENCE',
                'ffmpy':'https://raw.githubusercontent.com/Ch00k/ffmpy/master/LICENSE',
                'flatbuffers':'https://raw.githubusercontent.com/google/flatbuffers/v25.12.19/LICENSE',
                'gradio_client':'https://raw.githubusercontent.com/gradio-app/gradio/gradio%405.45.0/LICENSE',
                'tencentcloud-sdk-python-common':'https://raw.githubusercontent.com/TencentCloud/tencentcloud-sdk-python/master/LICENSE',
                'tencentcloud-sdk-python-tmt':'https://raw.githubusercontent.com/TencentCloud/tencentcloud-sdk-python/master/LICENSE',
            }
            url=fallbacks.get(row['name'])
            if not url:raise ValueError('Missing original notice: '+row['name'])
            target=ROOT/'licenses/python-packages'/row['environment']/directory.name/'UPSTREAM-LICENSE'
            download(url,target);row['license_files'].append(target.relative_to(ROOT).as_posix())
            index['notices'].append({'file':target.relative_to(ROOT).as_posix(),'url':url,'sha256':digest(target),'retrieved':'2026-12-10'})
        print('Supplemented notice: '+row['name'],flush=True)
    (ROOT/'THIRD_PARTY_COMPONENTS.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    for version in ('1.25.2','1.28.2'):
        name='mupdf-'+version+'-source.tar.gz';path=sources/name
        official='https://mupdf.com/downloads/archive/'+name;url=official;verification=None
        if version=='1.28.2':
            manifest_url='https://raw.githubusercontent.com/gentoo/gentoo/master/app-text/mupdf/Manifest'
            with urllib.request.urlopen(manifest_url,timeout=40) as response:manifest=response.read().decode()
            line=next(x for x in manifest.splitlines() if x.startswith('DIST '+name+' '));parts=line.split()
            expected=parts[parts.index('SHA512')+1]
            url='https://mirrors.nju.edu.cn/gentoo/distfiles/93/'+name
            # An earlier interrupted download may have left an empty file.
            if path.exists():
                with path.open('rb') as stream:cached=hashlib.file_digest(stream,'sha512').hexdigest()
                if cached!=expected:path.unlink()
            download(url,path)
            with path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha512').hexdigest()
            if actual!=expected:raise ValueError('MuPDF mirror does not match Gentoo SHA512')
            verification={'manifest_url':manifest_url,'sha512':expected}
        else:download(url,path)
        with tarfile.open(path) as archive:
            members=archive.getnames()
            if not any('/source/fitz/' in n and n.endswith('.c') for n in members):raise ValueError('Incomplete MuPDF source')
        row={'name':'MuPDF','version':version,'file':name,'url':url,'upstream_url':official,'sha256':digest(path)}
        if verification:row['mirror_verification']=verification
        index['sources']=[x for x in index['sources'] if not (x['name']=='MuPDF' and x['version']==version)]+[row]
        print('MuPDF corresponding source verified: '+version,flush=True)
    (ROOT/'THIRD_PARTY_SOURCE_INDEX.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')
    print('All distributions have retained notices; MuPDF sources complete.',flush=True)


if __name__=='__main__':main()
