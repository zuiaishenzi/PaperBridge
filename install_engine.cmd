@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "UV_PYTHON_INSTALL_DIR=%CD%\.runtime\python"
set "UV_CACHE_DIR=%CD%\.runtime\uv-cache"
where uv >nul 2>nul
if errorlevel 1 (
  echo 请先安装 uv，然后重新运行此文件。
  pause
  exit /b 1
)
uv python install 3.12
if errorlevel 1 goto failed
if not exist .runtime\pdf2zh\Scripts\python.exe (
  uv venv .runtime\pdf2zh --python 3.12
  if errorlevel 1 goto failed
)
uv pip install --python .runtime\pdf2zh\Scripts\python.exe -r engine-requirements.txt
if errorlevel 1 goto failed
uv pip install --python .runtime\pdf2zh\Scripts\python.exe --target .runtime\export-libs PyMuPDF==1.28.2
if errorlevel 1 goto failed
.runtime\pdf2zh\Scripts\python.exe engine_worker.py --prepare
if errorlevel 1 goto failed
echo 专业引擎准备完成。
pause
exit /b 0
:failed
echo 专业引擎安装失败，请检查网络并重试。
pause
exit /b 1
