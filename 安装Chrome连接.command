#!/bin/zsh
cd "${0:A:h}"
if [[ -x "PPTFontCheckerBridge/PPTFontCheckerBridge" ]]; then
  ./PPTFontCheckerBridge/PPTFontCheckerBridge --install-chrome
elif [[ -x "dist/PPTFontCheckerBridge/PPTFontCheckerBridge" ]]; then
  ./dist/PPTFontCheckerBridge/PPTFontCheckerBridge --install-chrome
elif [[ -x ".venv/bin/python" ]]; then
  ./.venv/bin/python -m font_checker.bridge --install-chrome
else
  echo "未找到本地连接组件。请先解压完整 macOS 发行包。"
  read "reply?按回车关闭"
  exit 1
fi
if [[ $? -ne 0 ]]; then
  echo "安装失败，请检查以上错误。"
else
  echo "连接组件已安装。请在 Chrome 的 chrome://extensions 中加载 extension 文件夹。"
fi
read "reply?按回车关闭"
