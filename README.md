# PPT 字体检查与统一 0.3.2

独立的单机工具，支持桌面、Chrome 插件和 MCP 三个入口。支持中文、日文、韩文、英文分别设置目标字体。选择 PPTX 后，检查文本框、表格、组合形状中的文字，逐条或批量修正，另存为新的 PPTX。

本工程与 `ppt-translator` 分开；运行代码不导入、不读取原工程，不需要原工程的配置或 Codex。新增的字体检查插件使用独立 ID 和本地连接名，可与原翻译插件并存。沿用原项目的文本遍历与问题定位思路，重新实现四语言字体解析和局部 XML 修改。

## 页码检查

在“检查项目”中选择“页码检查”，选取 PPTX 后点击“检查页码”。也可以先检查字体，再直接切换到页码结果。两项检查相互独立，切换项目会保留已暂存的字体修改。页码报告可单独导出为 CSV。

- 默认包含封面和隐藏页。可以跳过首页或隐藏页，跳过时保留原文稿编号。预期编号使用文稿的起始编号和实际幻灯片顺序。
- 识别自动页码、明确的文字页码（如“第 3 页”）和页面边缘的独立数字（如“03”“3/12”）。与文稿顺序不同的候选数字列为待确认。模板上未在本页启用的预留占位符不算页码。
- “未检测到”表示文件中没有识别到符合规则的页码。不会自动补号或修改编号。图片、特殊艺术字、遮挡、颜色和实际渲染需人工核对。

## Chrome 插件与 AI / MCP

在桌面版右上角或 Chrome 插件弹窗打开 **MCP 管理**。无需选择 PPT 即可测试本机服务、查看注册状态、注册或取消注册。支持 Codex、Claude Desktop 和 Cursor，也可复制 JSON、TOML 配置或免注册提示词。注册前会请求确认并备份已有配置。

包含 Chrome Manifest V3 扩展、本地 Native Messaging 连接组件和 7 个 MCP 工具。插件在独立的 Chrome 标签页中提供完整界面，MCP 可供支持本机 stdio 的 AI 客户端调用。插件/桌面会话与 MCP 任务各自独立，复用同一套检测和修正逻辑。安装步骤、权限及工具说明见 [INTEGRATIONS.md](INTEGRATIONS.md)。

## 安装与启动

在 [GitHub Releases](https://github.com/huangpuxianzhu/ppt-font-checker/releases) 选择对应平台的安装包。两种安装包都包含桌面应用、Chrome 扩展和 MCP 组件，无需另装 Python。

| 平台 | 安装包 | 启动方式 |
| --- | --- | --- |
| macOS · Apple Silicon | `macOS-arm64.pkg` 结尾 | 安装后打开 `/Applications/PPTFontChecker/PPTFontChecker.app` |
| Windows 10/11 · x64 | `Windows-x64-Setup.exe` 结尾 | 按当前用户安装，在开始菜单打开 PPT Font Checker |

- macOS 安装包未经 Apple Developer ID 签名和公证，Windows 安装包未做 Authenticode 签名。系统可能显示安全提示或阻止运行。发布页提供 SHA-256 校验文件。
- 启动后默认浏览器会打开本机页面。工具仅监听 `127.0.0.1`，可离线使用。退出时点击右上角“退出工具”，关闭网页不会停止服务。刷新或退出前请保存修改。
- Chrome 和 MCP 按需配置，安装器不会更改浏览器或 AI 客户端的设置。详见 [连接说明](INTEGRATIONS.md)。

## 使用流程

1. 选择一份 `.pptx`，最大 300 MB（314,572,800 字节）。为限制内存占用，PPTX 内部文件解压后合计最多 500 MB，条目数最多 20,000。
2. 分别设置中、日、韩、英四种目标字体。点击输入框或右侧箭头即可看到个人候选和 11 个内置候选，当前选项带有勾选标记。直接输入可筛选或自填字体名，也可用方向键选择、回车确认、Esc 收起。候选列表不代表本机已安装的字体。
3. 设置文档主要语言，点击“检查字体”。主要语言用于无法判断的汉字语言建议，也作为无上下文纯数字的字体规则；不会强制把汉字判为该语言。
4. 根据页码和状态筛选。每行可查看完整段落、对象名称、表格行列、字体来源。
5. 对“待确认”的汉字选择语言；语言已确定但原字体来源不明时，点击“设为目标字体”，也可勾选多条后使用“统一所选项”。“统一全部可修正项”仍跳过这些待确认项。特殊符号、符号字体、其他语种、动态字段暂不修改。
6. 使用“修正”“统一所选项”，或“统一全部可修正项”。全量修正针对整份文件，不受当前筛选影响，跳过待确认项、保留项。
7. 特殊内容可标为“保留原样”，报告会记录例外。支持撤销最近 30 次操作、恢复单项。
8. “另存为 PPTX”交由浏览器下载保存，默认名称为 `原文件名_字体统一.pptx`。程序不会覆盖输入文件；浏览器的实际保存目录取决于下载设置。
9. 在 PowerPoint 中打开输出文件检查换行和排版；更换字体可能改变文字宽度，本版不调整字号或文本框尺寸。

## 字体设置

点击“文件与字体规则”右侧的“字体设置”，选择语言，输入字体全名并点击“添加”。新增字体会出现在该语言候选列表前面。可以分别选择默认字体，也可以点击“将当前四项设为默认”。点击“保存设置”后生效，取消或按 Esc 放弃这次编辑。移除个人候选前请先取消它的默认设置。

选择“沿用上次检查”可保留原来的记忆方式。同一语言指定默认字体后，临时检查不会覆盖它。保存设置会保留当前已检查的结果和暂存修改，此时下次打开页面再使用新默认值。添加字体只记录名称，系统字体需另行安装。

Chrome 和桌面版共用本机数据目录。个人候选及默认字体写入 `fonts.json`，上次成功检查的规则保存在同目录的 `preferences.json`。两个设置文件都不保存 PPT 内容或历史报告。

- macOS：`~/Library/Application Support/PPTFontChecker/preferences.json`
- Windows：`%LOCALAPPDATA%/PPTFontChecker/preferences.json`

## 检测与修改范围

支持：
- 所有幻灯片，包含隐藏页；文本框、表格、嵌套组合形状。
- 按文本框或单元格判断，跨段落生效。中日韩正文全部合规时，跳过同一文本框或单元格内的英文、数字和常用符号。点击“已跳过”可对照主体字体与片段自身的西文或东亚字体。批量修正保留这些片段。正文尚未合规时，混排片段跟随其中字数最多的中日韩语言。即使英文缩写更长也一样。中日韩文字各自保留对应的字体规则。独立英文文本框优先跟随最近含中日韩正文的组合，按组内字数最多的中日韩语言选取目标字体。无此组合时，若本页中日韩正文字数超过英文字数，已使用该页主体标准字体的英文也算符合。其余独立英文及纯英文单元格沿用英文字体。仅有数字和符号时依次参考所在表格和文档主要语言。手动指定的片段优先。
- 汉字先参考中日韩主语言标记和同段假名或韩文。若无这些线索，再读取中日韩备用语言标记（altLang）。混有数字或常用符号且仍缺少线索时参考中日韩文档主要语言。纯汉字有歧义时保留待确认。普通文字带有额外的符号字体声明时，仍按东亚或西文字体检查。图标、表情及专用符号字体不参与自动修正。
- 文字直接字体、段落默认字体、列表样式、匹配占位符、版式、母版文字样式、演示文稿默认样式及主题 major/minor 字体映射。
- 东亚 `ea` 和西文 `latin` 字体分开读取；中英文名称的少量明确别名视作相同字体。
- 只修改选中文字片段的字体；必要时拆分文字 run，保留字号、粗体、斜体、颜色、超链接和其他原有属性。人工指定语言后修正时，将相应语言标记写入该片段。
- 仅重写发生修改的 slide XML。其他 ZIP 部件的内容字节保持原样，包括图片、图表、母版、主题、嵌入对象和备注。
- 导出后重新读取 PPTX，校验文字与页数不变，并按文字位置独立验证目标字体写入结果。

明确边界：
- 只支持普通、未加密的 `.pptx`。旧版 `.ppt`、宏文件、Strict OOXML 和带数字签名的文件不支持。
- 图片文字、图表、SmartArt、嵌入对象、公式、动态字段、项目符号和母版/版式独立文字不完整覆盖；能定位的未覆盖对象显示在结果中。备注不检查。
- 表格条件样式或主题覆盖无法可靠解析时，列为“待确认”，不猜测字体。
- 不检查字体是否安装、字体是否有对应字形、嵌入字体可用性或 PowerPoint 实际替代渲染效果；不自动安装或嵌入字体。
- 不提供整页预览、自动排版、批量文件、翻译、云端或账号功能。
- 状态计数按连续的文字片段统计，不是按字符数；不同原始格式的片段可能分别列出。
- 用户手动指定的语言优先用于本次修正。后续重新导入仍按文字脚本识别；例如把英文字符人为指定为日文，重新导入会再次按英文规则检查。

“已检查范围内通过”只代表支持范围内的字体设置符合规则，不表示未覆盖内容或实际渲染已经验证。

## 源码运行

Python 3.11 或更新版本。

macOS：
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev,mcp]'
.venv/bin/python -m font_checker
```

Windows PowerShell：
```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,mcp]"
.venv\Scripts\python.exe -m font_checker
```

可选参数：`--no-browser` 不自动打开网页，`--port 8767` 指定端口（默认自动分配）。工具仅允许本机 Host 和同源请求，修改接口需要本次启动的会话令牌。

## 测试与打包

```sh
python -m unittest discover -v
python scripts/build.py
python scripts/installer.py
```

在目标平台使用上面创建的虚拟环境。第一步打包使用 PyInstaller 生成应用和 ZIP。第二步生成安装器并验证安装内容，需要 Apple Silicon Mac 上的 Xcode 命令行工具，或 Windows x64 上的 Inno Setup 6.3+。输出在 `dist/`。

GitHub Actions 的构建工作流默认仅构建和验证。在 main 分支手动运行并选中 publish，或以 `release: v版本号` 为完整提交标题将对应的 `releases/v版本号.md` 推送到 main，才会在两端验证成功后创建公开 Release。请确保版本与 `font_checker/__init__.py` 一致。

`examples/四语言字体测试.pptx` 是合成的演示文件，方便试用。测试覆盖混排选择性修改、继承字体、表格和组合形状、歧义语言、保留与撤销、输出可重新打开、未修改部件内容不变及本地接口。

## 目录

```text
font_checker/
  engine.py        PPTX 解析、字体规则、局部修改和导出校验
  server.py        本地接口、暂存修改、撤销、CSV 报告
  __main__.py      单机启动与浏览器打开
  static/          独立 HTML / CSS / JavaScript 界面
  bridge.py        Chrome/MCP 命令入口
  native_host.py   Chrome Native Messaging 协议
  mcp_manager.py   客户端配置、备份与本机连接测试
  mcp_server.py    7 个 MCP 工具（stdio）
  task_store.py    MCP 任务持久化和跨进程锁
extension/        Chrome MV3 插件与完整操作页面
scripts/          双平台打包入口
tests/            自动化测试与合成文件
examples/         试用 PPTX
.github/workflows/ 双平台构建工作流
```

## 实现参考

- [DrawingML 东亚字体](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.drawing.eastasianfont)
- [DrawingML 主题字体引用](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.drawing.fontreference)
- [python-pptx 字体继承语义](https://python-pptx.readthedocs.io/en/latest/api/text.html)
- [PyInstaller 构建说明](https://pyinstaller.org/en/stable/usage.html)
