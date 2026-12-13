#!/bin/zsh
cd "${0:A:h}"
if [[ -x "dist/PPTFontChecker.app/Contents/MacOS/PPTFontChecker" ]]; then
  open "dist/PPTFontChecker.app"
elif [[ -x ".venv/bin/python" ]]; then
  exec .venv/bin/python -m font_checker
else
  echo "请先使用打包好的 PPTFontChecker.app，或按 README.md 创建 .venv 并安装依赖。"
  read "reply?按回车关闭"
fi
