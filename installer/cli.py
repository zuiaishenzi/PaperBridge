"""Bundled-Python entry point used by the graphical Windows installer."""
import sys
sys.dont_write_bytecode=True
import argparse
import json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from installer.core import Installer,discover


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--discover',action='store_true')
    parser.add_argument('--root');parser.add_argument('--profile');parser.add_argument('--zotero');parser.add_argument('--output')
    args=parser.parse_args()
    if args.discover:result=discover()
    else:result=Installer(Path(__file__).resolve().parents[1],args.root,args.profile,args.zotero,log=lambda s:print(s,flush=True)).install()
    if args.output:Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    else:print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    try:main()
    except Exception as exc:print('安装未完成：'+str(exc),flush=True);sys.exit(1)
