"""Configure the bundled runtime after extraction, without downloads or keys."""
import json
import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def main():
    root = Path(__file__).resolve().parent
    base = root / '.runtime/python/cpython-3.12.15-windows-x86_64-none'
    env = root / '.runtime/pdf2zh'
    # uv's venv executables embed an absolute base-Python path and ignore home
    # when spawning. CPython's redirectors resolve home from pyvenv.cfg instead.
    for name in ('python.exe', 'pythonw.exe'):
        shutil.copy2(base / 'Lib/venv/scripts/nt' / name, env / 'Scripts' / name)
    (env / 'pyvenv.cfg').write_text(
        f'home = {base}\ninclude-system-site-packages = false\nversion = 3.12.15\n',
        encoding='utf-8',
    )
    python = env / 'Scripts/python.exe'
    subprocess.run([str(python), '-c',
                    'import sys; from pathlib import Path; '
                    f'assert Path(sys.base_prefix).resolve() == Path({str(base)!r}).resolve(); '
                    f'assert Path(sys.prefix).resolve() == Path({str(env)!r}).resolve()'],
                   cwd=root, check=True)
    subprocess.run([str(python), '-c',
                    'import pymupdf, urllib3; '
                    'from paperbridge.server import Bridge; '
                    'from paperbridge.professional import available; assert available(); '
                    'print("Runtime imports OK")'], cwd=root, check=True)
    subprocess.run([str(python), str(root / 'engine_worker.py'), '--version'],
                   cwd=root, check=True)
    manifest = json.loads((root / 'zotero/manifest.json').read_text(encoding='utf-8'))
    plugin = root / f"paperbridge-zotero-{manifest['version']}.xpi"
    with ZipFile(plugin, 'w', ZIP_DEFLATED) as archive:
        for source in (root / 'zotero').rglob('*'):
            if source.is_file():
                archive.write(source, source.relative_to(root / 'zotero').as_posix())
        for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_COMPONENTS.json', 'THIRD_PARTY_SOURCE_INDEX.json'):
            archive.write(root / name, name)
        archive.writestr('runtime.json', json.dumps({
            'engine_root': str(root), 'python': str(python.with_name('pythonw.exe')),
        }, ensure_ascii=False))
    print(f'Plugin ready: {plugin}')


if __name__ == '__main__':
    main()
