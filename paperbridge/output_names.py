"""Author-year Zotero filenames; desktop retains source-based names."""
import re
from pathlib import Path

YEAR = re.compile(r'(?<!\d)(?:1[5-9]\d{2}|20\d{2}|21\d{2})(?!\d)')

def zotero_stem(conf,source):
    metadata=conf.get('output_metadata') or {}
    stem=Path(source).stem
    found=YEAR.search(stem)
    prefix=stem[:found.start()].strip(' -_–—.') if found else stem
    fallback=re.split(r'\s*(?:和|等|&|,|，|\bet al\b)\s*',prefix,maxsplit=1,flags=re.I)[0].strip(' .-_')
    author=metadata.get('author','').strip() or fallback or '文献'
    author=re.sub(r'[<>:"/\\|?*\x00-\x1f]','-',author).strip(' .-')[:80].rstrip(' .') or '文献'
    year=YEAR.search(metadata.get('year','')) or found
    return author+('-'+year.group() if year else '')

def output_path(conf,source,suffix):
    folder=Path(conf['output_dir'])
    if not conf.get('short_output_names') and not conf.get('avoid_output_overwrite'):
        return folder/(Path(source).stem+'_'+suffix+'.pdf')
    stem=zotero_stem(conf,source)+'-'+suffix if conf.get('short_output_names') else Path(source).stem+'_'+suffix
    candidate=folder/(stem+'.pdf');number=2
    while candidate.exists() or candidate.resolve()==Path(source).resolve():
        candidate=folder/f'{stem} ({number}).pdf';number+=1
    return candidate
