@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "CLEAN_PYTHON=%~dp0.runtime\python\cpython-3.12.15-windows-x86_64-none\python.exe"
if exist "%CLEAN_PYTHON%" goto cleanup
set "CLEAN_PYTHON=python"
:cleanup
"%CLEAN_PYTHON%" -X utf8 "%~dp0tools\cleanup_zotero.py" --interactive %*
if errorlevel 1 (
  echo.
  echo Cleanup was not completed. Review the message above.
  pause
  exit /b 1
)
echo.
echo Done. Review the saved cleanup list for details.
pause
