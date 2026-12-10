"""Hidden Zotero worker entry point. Loads no Tk desktop window."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'.deps'),str(ROOT)]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--session-file',required=True)
    args=parser.parse_args()
    try:
        from paperbridge.managed_service import serve_session
        serve_session(args.session_file)
    except Exception as exc:
        ready=Path(args.session_file).with_suffix('.ready.json')
        ready.write_text(json.dumps({'status':'error','message':str(exc)},ensure_ascii=False),encoding='utf-8')

if __name__=='__main__':main()
