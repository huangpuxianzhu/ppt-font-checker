@echo off
cd /d "%~dp0"
if exist "PPTFontCheckerBridge\PPTFontCheckerBridge.exe" (
  "PPTFontCheckerBridge\PPTFontCheckerBridge.exe" --install-chrome
) else if exist "dist\PPTFontCheckerBridge\PPTFontCheckerBridge.exe" (
  "dist\PPTFontCheckerBridge\PPTFontCheckerBridge.exe" --install-chrome
) else (
  echo Bridge not found. Extract the complete Windows release first.
  pause
  exit /b 1
)
echo Load the extension folder at chrome://extensions after successful installation.
pause
