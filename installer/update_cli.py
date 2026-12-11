"""Prepare updates with the old interpreter; commit with the NEW payload Python."""
import argparse
import json
import sys
import secrets
import shutil
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from installer.core import OWNER,read_json,write_json,filesystem_path
from installer.updates import Github,version,component_plan


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--engine',required=True);parser.add_argument('--profile',required=True)
    parser.add_argument('--repository',default='zuiaishenzi/PaperBridge');parser.add_argument('--output',required=True)
    parser.add_argument('--tag');parser.add_argument('--work');parser.add_argument('--prepare',action='store_true')
    args=parser.parse_args();current=Path(args.engine).resolve();profile=Path(args.profile).resolve()
    receipt=read_json(current/'installed-by-paperbridge.json',{})
    root=Path(receipt.get('root','')).resolve()
    if receipt.get('owner')!=OWNER or current.parent!=root/'versions':raise ValueError('请先用一键安装程序安装引擎，再使用在线升级。')
    state=read_json(root/'installation.json',{})
    bindings=[Path(value).resolve() for key,value in state.get('profiles',{}).items() if Path(key).resolve()==profile]
    if current not in bindings:raise ValueError('当前配置与受管理引擎不匹配，请重新打开 Zotero 后再更新。')
    repo='zuiaishenzi/PaperBridge';client=Github(repo,cache_dir=Path(args.output).parent)
    write_json(profile/'paperbridge/update-source.json',{'repository':repo})
    manifest,release=client.manifest(args.tag)
    current_version=read_json(current/'zotero/manifest.json')['version']
    newer=version(manifest['version'])>version(current_version)
    if args.prepare:
        if not newer:raise ValueError('目标不是更新的版本，无需升级。')
        if not args.tag or not args.work:raise ValueError('必须指定已确认的发布标签和工作目录')
        work=Path(args.work).resolve()
        if work.parent!=root/'update-work' or work.name in ('.','..'):raise ValueError('更新工作目录越界')
        attempt=work/('attempt-'+secrets.token_hex(8))
        try:result=client.prepare(manifest,current,attempt/'payload',lambda s:print(s,flush=True))
        except BaseException:
            if attempt.exists() and not linked_attempt(attempt):shutil.rmtree(filesystem_path(attempt))
            raise
    else:
        result={'current_version':current_version,'version':manifest['version'],'available':newer,
                'tag':release['tag_name'],'repository':repo,'notes':str(release.get('body') or '')[:2000],
                **component_plan(manifest,current)}
    write_json(Path(args.output),result)


def linked_attempt(path):
    from installer.core import linked
    return linked(path) or any(linked(p) for p in filesystem_path(path).rglob('*'))


if __name__=='__main__':
    try:main()
    except Exception as exc:print('更新未完成：'+str(exc),flush=True);sys.exit(1)
