@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
echo PaperBridge publisher: https://github.com/zuiaishenzi/PaperBridge
echo Release assets: the current all-in-one installer only. Corresponding source is published separately.
set "PYTHONUTF8=1"
set "PUBLISH_PYTHON=%~dp0.runtime\python\cpython-3.12.15-windows-x86_64-none\python.exe"
if exist "%PUBLISH_PYTHON%" goto publish
set "PUBLISH_PYTHON=python"
:publish
"%PUBLISH_PYTHON%" -X utf8 "%~dp0tools\publish_github.py" %*
if errorlevel 1 (
  echo.
  echo Publication failed. See the message above. No token is stored by this BAT.
  pause
  exit /b 1
)
echo.
if /I "%~1"=="--dry-run" (echo Validation finished. Nothing was uploaded.) else (echo Done. The Release contains only the all-in-one installer.)
pause
