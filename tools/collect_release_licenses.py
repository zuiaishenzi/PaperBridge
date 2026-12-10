"""Collect shipped notices and exact upstream source archives for publication.

No installed user configuration or credentials are read. Sources are downloaded
from official PyPI/GitHub/Hugging Face/NAVER endpoints and SHA256 is recorded.
"""
import argparse
import hashlib
import json
import re
import shutil
import struct
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.parser import Parser
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE='.runtime/python/cpython-3.12.15-windows-x86_64-none'


def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def download(url,target,expected=None):
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and target.stat().st_size>0 and (expected is None or digest(target)==expected):return target
    request=urllib.request.Request(url,headers={'User-Agent':'PaperBridge-source-and-license-collector'})
    temporary=target.with_name(target.name+'.part')
    with urllib.request.urlopen(request,timeout=45) as source,temporary.open('wb') as output:
        shutil.copyfileobj(source,output)
        length=source.headers.get('Content-Length')
        if length and output.tell()!=int(length):raise ValueError('Incomplete upstream download: '+target.name)
    if expected and digest(temporary)!=expected:raise ValueError('Upstream source hash mismatch: '+target.name)
    temporary.replace(target)
    return target


class PlainText(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.skipped=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skipped+=1
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skipped=max(0,self.skipped-1)
    def handle_data(self,data):
        if not self.skipped and data.strip():self.parts.append(data.strip())


def font_names(path):
    data=path.read_bytes();count=struct.unpack_from('>H',data,4)[0]
    tables=[struct.unpack_from('>4sIII',data,12+i*16) for i in range(count)]
    start=next(t[2] for t in tables if t[0]==b'name');_,count,strings=struct.unpack_from('>HHH',data,start)
    result={str(i):[] for i in (0,13,14)}
    for i in range(count):
        platform,encoding,language,ident,length,offset=struct.unpack_from('>HHHHHH',data,start+6+i*12)
        if str(ident) not in result:continue
        raw=data[start+strings+offset:start+strings+offset+length]
        text=raw.decode('utf-16-be' if platform in (0,3) else 'mac_roman',errors='replace')
        if text not in result[str(ident)]:result[str(ident)].append(text)
    return result


def collect(stage,fetch=True):
    stage=Path(stage);licenses=ROOT/'licenses';licenses.mkdir(exist_ok=True);rows=[]
    locations=[('.runtime/pdf2zh/Lib/site-packages','layout'),('.runtime/export-libs','export')]
    for relative,environment in locations:
        for directory in sorted((stage/relative).glob('*.dist-info')):
            metadata=Parser().parsestr((directory/'METADATA').read_text(encoding='utf-8',errors='replace'))
            name,version=metadata['Name'],metadata['Version']
            license_value=metadata.get('License-Expression') or metadata.get('License') or '; '.join(v for v in metadata.get_all('Classifier',[]) if v.startswith('License'))
            copied=[]
            for file in directory.rglob('*'):
                if not file.is_file() or not re.search(r'license|copying|notice|authors',file.name,re.I):continue
                target=licenses/'python-packages'/environment/directory.name/file.relative_to(directory)
                target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,target)
                copied.append(target.relative_to(ROOT).as_posix())
            if name.lower()=='socksio' and any('MIT License' in (ROOT/f).read_text(errors='replace') for f in copied):license_value='MIT'
            rows.append({'name':name,'version':version,'environment':environment,'license_metadata':str(license_value or 'NOASSERTION'),
                'project_urls':metadata.get_all('Project-URL',[])+(['Homepage, '+metadata['Home-page']] if metadata.get('Home-page') else []),'license_files':copied})
    shutil.copyfile(stage/BASE/'LICENSE.txt',licenses/'CPython-LICENSE.txt')
    fonts=[]
    for file in sorted((stage/'.runtime/babeldoc-home/.cache/babeldoc/fonts').glob('*.ttf')):
        names=font_names(file);target=licenses/'fonts'/(file.name+'.txt');target.parent.mkdir(exist_ok=True)
        target.write_text(file.name+'\n\n'+'\n\n'.join('\n'.join(names[str(i)]) for i in (0,13,14))+'\n\nSee OFL-1.1.txt; MaruBuri also has the NAVER notice.\n',encoding='utf-8')
        fonts.append({'file':file.name,'sha256':digest(file),'license':'OFL-1.1','embedded_notices':names})
    result={'generated':'2026-12-10','python_version':'3.12.15','distributions':rows,'fonts':fonts}
    (ROOT/'THIRD_PARTY_COMPONENTS.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    if not fetch:return result
    urls={
        'fonts/OFL-1.1.txt':'https://raw.githubusercontent.com/fontworks-fonts/Klee/master/OFL.txt',
        'fonts/GoNoto-upstream-README.md':'https://raw.githubusercontent.com/satbyy/go-noto-universal/master/README.md',
        'fonts/SourceHan-upstream-LICENSE.txt':'https://raw.githubusercontent.com/adobe-fonts/source-han-serif/release/LICENSE.txt',
        'fonts/LXGW-GB-OFL.txt':'https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB/main/OFL.txt',
        'fonts/LXGW-TC-OFL.txt':'https://raw.githubusercontent.com/lxgw/LxgwWenkaiTC/main/OFL.txt',
        'models/ONNX-model-card.md':'https://huggingface.co/wybxc/DocLayout-YOLO-DocStructBench-onnx/raw/main/README.md',
        'models/original-model-card.md':'https://huggingface.co/juliozhao/DocLayout-YOLO-DocStructBench/raw/main/README.md',
        'models/DocLayout-YOLO-LICENSE':'https://raw.githubusercontent.com/opendatalab/DocLayout-YOLO/main/LICENSE',
        'models/Apache-2.0.txt':'https://www.apache.org/licenses/LICENSE-2.0.txt',
        'cmap/Adobe-CMap-LICENSE.md':'https://raw.githubusercontent.com/adobe-type-tools/cmap-resources/master/LICENSE.md',
        'tiktoken/LICENSE':'https://raw.githubusercontent.com/openai/tiktoken/main/LICENSE',
    }
    def notice(item):
        name,url=item;path=download(url,licenses/name);return {'file':path.relative_to(ROOT).as_posix(),'url':url,'sha256':digest(path)}
    with ThreadPoolExecutor(max_workers=4) as pool:provenance=list(pool.map(notice,urls.items()))
    url='https://help.naver.com/service/30016/contents/18088?osType=PC'
    html=download(url,ROOT/'output/legal/naver-font-license.html').read_text(encoding='utf-8')
    parser=PlainText();parser.feed(html);text='\n\n'.join(parser.parts)
    if 'MaruBuri' not in text or 'OPEN FONT LICENSE' not in text:raise ValueError('NAVER font licensing notice could not be verified')
    path=licenses/'fonts/NAVER-MaruBuri-notice.txt';path.write_text('Source: '+url+'\nRetrieved: 2026-12-10\n\n'+text,encoding='utf-8')
    provenance.append({'file':path.relative_to(ROOT).as_posix(),'url':url,'sha256':digest(path)})
    source_dir=ROOT/'output/third-party-sources';source_dir.mkdir(parents=True,exist_ok=True)
    source_rows=[]
    required={(r['name'],r['version']) for r in rows if any(t in r['license_metadata'].lower() for t in ('gpl','mpl'))}
    def source(item):
        name,version=item
        with urllib.request.urlopen('https://pypi.org/pypi/'+name+'/'+version+'/json',timeout=60) as response:metadata=json.load(response)
        candidates=[r for r in metadata['urls'] if r['packagetype']=='sdist']
        if len(candidates)!=1:raise ValueError('Exact source distribution missing: '+name+' '+version)
        row=candidates[0];path=download(row['url'],source_dir/row['filename'],row['digests']['sha256'])
        print('Source verified: '+path.name,flush=True)
        return {'name':name,'version':version,'file':path.name,'url':row['url'],'sha256':digest(path)}
    with ThreadPoolExecutor(max_workers=3) as pool:source_rows=list(pool.map(source,sorted(required)))
    for version in ('1.25.2','1.28.2'):
        url='https://mupdf.com/downloads/archive/mupdf-'+version+'-source.tar.gz'
        path=download(url,source_dir/('mupdf-'+version+'-source.tar.gz'))
        import tarfile
        with tarfile.open(path) as archive:
            if not any('/source/' in name and name.endswith('.c') for name in archive.getnames()):raise ValueError('MuPDF source archive incomplete')
        source_rows.append({'name':'MuPDF','version':version,'file':path.name,'url':url,'sha256':digest(path)})
        print('Source verified: '+path.name,flush=True)
    (ROOT/'THIRD_PARTY_SOURCE_INDEX.json').write_text(json.dumps({'sources':source_rows,'notices':provenance},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'distributions':len(rows),'fonts':len(fonts),'notice_downloads':len(provenance),'source_archives':len(source_rows)}),flush=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage',required=True);parser.add_argument('--no-download',action='store_true')
    args=parser.parse_args();collect(args.stage,not args.no_download)
