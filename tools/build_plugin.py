from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
manifest = json.loads((ROOT/'zotero'/'manifest.json').read_text(encoding='utf-8'))
target = ROOT / 'dist' / f"paperbridge-zotero-{manifest['version']}.xpi"
target.parent.mkdir(parents=True, exist_ok=True)
assert manifest['applications']['zotero']['id']
assert manifest['applications']['zotero'].get('update_url'), 'Zotero 10.0.6 requires update_url'
with ZipFile(target, 'w', ZIP_DEFLATED) as archive:
    for notice in ('LICENSE','THIRD_PARTY_NOTICES.md','THIRD_PARTY_COMPONENTS.json','THIRD_PARTY_SOURCE_INDEX.json'):
        archive.write(ROOT/notice,notice)
    for file in (ROOT/'zotero').rglob('*'):
        if file.is_file(): archive.write(file, file.relative_to(ROOT/'zotero').as_posix())
    python=ROOT/'.venv/Scripts/pythonw.exe'
    if not python.exists():python=Path(sys.executable).with_name('pythonw.exe')
    if not python.exists():python=Path(sys.executable)
    archive.writestr('runtime.json',json.dumps({'engine_root':str(ROOT),'python':str(python)},ensure_ascii=False))
print(target)
