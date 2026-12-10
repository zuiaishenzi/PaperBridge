"""Publish these component assets with a GitHub Release; no credentials needed."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from installer.updates import ADDON,MANIFEST,validate_manifest


def component(name):
    for prefix,key in (('.runtime/python/','python'),('.runtime/pdf2zh/','packages'),
                       ('.runtime/export-libs/','pdf-export'),('.runtime/babeldoc-home/','resources')):
        if name.startswith(prefix):return key
    return 'application'


def build(stage,output,previous=None,log=print):
    stage=Path(stage);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    hashes=json.loads((stage/'bundle-manifest.json').read_text(encoding='utf-8'))
    hashes['bundle-manifest.json']=hashlib.sha256((stage/'bundle-manifest.json').read_bytes()).hexdigest()
    files={name:{'sha256':digest,'size':(stage/name).stat().st_size,'component':component(name)} for name,digest in sorted(hashes.items())}
    release_version=json.loads((stage/'zotero/manifest.json').read_text(encoding='utf-8'))['version']
    old=json.loads(Path(previous).read_text(encoding='utf-8')) if previous else None
    if old:validate_manifest(old)
    def pack(key):
        rows={n:r for n,r in files.items() if r['component']==key}
        old_rows={n:r for n,r in old['files'].items() if r['component']==key} if old else {}
        if rows==old_rows:
            item=old['components'][key];log('Reusing release asset: '+item['asset']);return key,item
        identity=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()[:16]
        asset='paperbridge-'+key+'-'+identity+'.zip';target=output/asset
        log('Building update component: '+key)
        with ZipFile(target,'w',ZIP_DEFLATED,compresslevel=5) as archive:
            for name in rows:archive.write(stage/name,name)
        with target.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        return key,{'asset':asset,'tag':'v'+release_version,'sha256':digest,'size':target.stat().st_size}
    with ThreadPoolExecutor(max_workers=3) as pool:
        components=dict(pool.map(pack,sorted({r['component'] for r in files.values()})))
    manifest={'schema':1,'minimum_updater':1,'version':release_version,'addon_id':ADDON,'platform':'windows-x64',
              'files':files,'components':components}
    validate_manifest(manifest)
    (output/MANIFEST).write_text(json.dumps(manifest,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    log(json.dumps({'release_tag':'v'+release_version,'output':str(output),'components':{k:v['size'] for k,v in components.items()}}))
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--stage',required=True);parser.add_argument('--output',required=True);parser.add_argument('--previous')
    args=parser.parse_args();build(args.stage,args.output,args.previous)
