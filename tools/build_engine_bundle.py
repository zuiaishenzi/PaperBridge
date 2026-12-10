"""Build a clean Windows x64 engine bundle from an already prepared runtime."""
import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / 'zotero/manifest.json').read_text(encoding='utf-8'))['version']
NAME = f'PaperBridge-Engine-{VERSION}-Windows-x64'


def copy_tree(source, target, extra_ignores=()):
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(
        '__pycache__', '*.pyc', '*.pyo', '.git', '*.db', '*.db-shm', '*.db-wal', *extra_ignores),
        dirs_exist_ok=True)


DESKTOP_MODULES=('desktop.py','desktop_ui.py','review_ui.py')
TK_COMPONENTS=('tcl','Lib/tkinter','Lib/idlelib','DLLs/_tkinter.pyd','DLLs/tk86t.dll','DLLs/tcl86t.dll','libs/tk86t.lib','libs/tcl86t.lib')
LEGAL_FILES=('README.md','LICENSE','THIRD_PARTY_NOTICES.md','THIRD_PARTY_COMPONENTS.json','THIRD_PARTY_SOURCE_INDEX.json')


def copy_legal(stage):
    for name in LEGAL_FILES:shutil.copy2(ROOT/name,stage/name)
    copy_tree(ROOT/'licenses',stage/'licenses')


def copy_public(name,target):
    copy_tree(ROOT/name,target,DESKTOP_MODULES if name=='paperbridge' else ())


def strip_desktop(stage):
    stage=Path(stage).resolve()
    paths=[stage/'paperbridge'/name for name in DESKTOP_MODULES]
    base=stage/'.runtime/python/cpython-3.12.15-windows-x86_64-none'
    paths.extend(base/relative for relative in TK_COMPONENTS)
    paths.extend(stage/name for name in ('PaperBridge.exe','launch.py','launch_desktop.py'))
    for path in paths:
        if not path.resolve().is_relative_to(stage):raise ValueError('清理目标越界')
        if path.is_dir():shutil.rmtree(path)
        elif path.exists():path.unlink()


def prepare_stage(stage=None):
    stage = stage or ROOT / 'build' / NAME
    if stage.exists():
        raise SystemExit(f'Staging directory already exists: {stage}')
    stage.mkdir(parents=True)
    print('Copying runtime and public assets...', flush=True)
    for name in ('paperbridge', 'zotero'):
        copy_public(name, stage / name)
    for name in ('engine_worker.py', 'file_worker.py', 'launch_service.py', 'engine-requirements.txt',
                 'LICENSE', 'THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT / name, stage / name)
    shutil.copy2(ROOT / 'tools/setup_portable.py', stage / 'setup_portable.py')
    copy_legal(stage)
    base = '.runtime/python/cpython-3.12.15-windows-x86_64-none'
    copy_tree(ROOT / base, stage / base,('tcl','tkinter','idlelib','_tkinter.pyd','tk86t.dll','tcl86t.dll','tk86t.lib','tcl86t.lib'))
    copy_tree(ROOT / '.runtime/pdf2zh/Lib', stage / '.runtime/pdf2zh/Lib')
    copy_tree(ROOT / '.runtime/export-libs', stage / '.runtime/export-libs')
    scripts = stage / '.runtime/pdf2zh/Scripts'
    scripts.mkdir(parents=True)
    for name in ('python.exe', 'pythonw.exe'):
        shutil.copy2(ROOT / base / 'Lib/venv/scripts/nt' / name, scripts / name)
    (stage / '.runtime/pdf2zh/pyvenv.cfg').write_text(
        'include-system-site-packages = false\n', encoding='utf-8')
    assets = '.runtime/babeldoc-home/.cache/babeldoc'
    for name in ('fonts', 'models', 'cmap', 'tiktoken'):
        copy_tree(ROOT / assets / name, stage / assets / name)
    shutil.copy2(ROOT / '.runtime/engine-ready.json', stage / '.runtime/engine-ready.json')
    (stage / 'Setup.cmd').write_text(
        '@echo off\r\ncd /d "%~dp0"\r\n'
        '"%~dp0.runtime\\python\\cpython-3.12.15-windows-x86_64-none\\python.exe" '
        '"%~dp0setup_portable.py"\r\n'
        'if errorlevel 1 (echo Setup failed. & pause & exit /b 1)\r\n'
        'echo Setup complete. Install the generated XPI in Zotero.\r\npause\r\n', encoding='ascii')
    (stage / '使用说明.txt').write_text(
        'PaperBridge 本地翻译引擎（Windows x64）\n\n'
        '1. 将整个文件夹解压到可写目录，不能直接在压缩包内运行。\n'
        '2. 双击 Setup.cmd；无需管理员权限、安装 Python 或下载模型。\n'
        '3. 在 Zotero 插件管理中从文件安装本文件夹内生成的 XPI，然后重启 Zotero。\n'
        '4. 在 Zotero 的 PaperBridge 设置中填写自己的 OpenAI 兼容接口和密钥。\n'
        '5. 右键原始 PDF 选择翻译，服务会自动启动，完成后自动退出。\n\n'
        '移动文件夹后请重新运行 Setup.cmd 并重装生成的 XPI。\n'
        '包内含 Python 3.12、pdf2zh-next 2.9.0、BabelDOC 0.6.2、模型和字体。\n'
        '本包用于 Zotero 默认专业排版引擎；不含桌面程序和旧版 OCR 引擎。\n'
        '排版依赖已包含；实际翻译仍需联网调用所配置的 LLM 服务。\n'
        '不含任何用户密钥、设置、文献、译文或翻译缓存。\n', encoding='utf-8-sig')
    strip_desktop(stage)
    files = sorted(p for p in stage.rglob('*') if p.is_file())
    print(f'Hashing {len(files)} files...', flush=True)
    def fingerprint(path):
        return path.relative_to(stage).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()
    with ThreadPoolExecutor(max_workers=8) as pool:
        manifest = dict(pool.map(fingerprint, files))
    (stage / 'bundle-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return stage


def main():
    stage=prepare_stage()
    manifest=json.loads((stage/'bundle-manifest.json').read_text(encoding='utf-8'))
    archive = ROOT / 'dist' / f'{NAME}.zip'
    archive.parent.mkdir(exist_ok=True)
    print('Compressing release ZIP...', flush=True)
    with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=5) as bundle:
        for file in sorted(stage.rglob('*')):
            if file.is_file():
                bundle.write(file, f'{NAME}/{file.relative_to(stage).as_posix()}')
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(json.dumps({'archive': str(archive), 'bytes': archive.stat().st_size,
                      'files': len(manifest), 'sha256': digest}), flush=True)


if __name__ == '__main__':
    main()
