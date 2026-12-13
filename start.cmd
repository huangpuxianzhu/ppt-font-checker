@echo off
cd /d "%~dp0"
if exist "dist\PPTFontChecker\PPTFontChecker.exe" (
  start "" "dist\PPTFontChecker\PPTFontChecker.exe"
  exit /b
)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m font_checker
  exit /b
)
echo Please run the packaged PPTFontChecker.exe or follow README.md to install dependencies.
pause
