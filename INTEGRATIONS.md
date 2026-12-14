# Chrome 插件与 MCP（0.3.2）

Chrome、桌面版与 MCP 的单个 PPTX 输入上限均为 300 MB，解压后合计最多 500 MB。

两种新入口都使用原有的字体引擎和修正逻辑：中日韩英独立设置、中日韩正文合规时跳过同一文本框或单元格内的英文、数字和常用符号、待确认内容不自动改动、输出新文件保留原稿。英文标签优先跟随最近的中日韩组合。无此组合时，已使用中日韩页面主体标准字体的英文也算符合。

## Chrome：安装后从插件使用

1. 安装后进入应用目录。macOS 为 `/Applications/PPTFontChecker`，Windows 默认为 `%LOCALAPPDATA%\Programs\PPTFontChecker`。使用完整 ZIP 时先解压到长期保留的位置。
2. macOS 双击 `安装Chrome连接.command`，Windows 双击 `安装Chrome连接.cmd`。这一步仅注册当前用户的 Native Messaging 组件，不修改原翻译插件的设置。
3. 在 Chrome 打开 `chrome://extensions`，开启开发者模式，点击“加载已解压的扩展程序”，选择 `extension` 文件夹。
4. 将插件固定到工具栏。弹窗显示本地连接状态；点击“打开字体检查器”进入插件自己的完整页面。
5. 选择 PPTX、设置字体、检查和修正，点击“另存为 PPTX”保存结果。引擎按需自动启动，无需手动找端口。

扩展 ID：`dpiihephnimpckpmialkohehmehoefbi`。本地连接名：`com.ppt_font_checker.host`。这些均与原翻译插件不同。

权限限定为 `nativeMessaging` 和 `http://127.0.0.1/*`，不读取网页、浏览历史或远程网站。仅该扩展 ID 被允许访问本地组件；本地 HTTP 接口仍要求会话令牌，不开放任意跨站来源。PPT 文件直接发给本机引擎，不通过 Native Messaging 传输大文件。

插件尚未发布到 Chrome Web Store，当前用“加载已解压的扩展程序”安装。移动/重命名发行包后，请重新运行连接安装脚本。引擎在关闭标签页后继续运行，可以通过页面“退出工具”停止；这会中断其他共用该引擎的插件/网页会话。

连接文件位置：
- macOS：`~/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.ppt_font_checker.host.json`
- Windows：`%LOCALAPPDATA%/PPTFontChecker/com.ppt_font_checker.host.json`，以及 `HKCU\SOFTWARE\Google\Chrome\NativeMessagingHosts\com.ppt_font_checker.host` 注册项。

## MCP：供 AI 使用

使用官方 Python MCP SDK（1.30.0），标准 **stdio** 传输。适用于能在本机启动 MCP 子进程的 AI 客户端；仅支持远程 HTTP MCP 的客户端不能直接使用本地配置。

### 管理客户端

在桌面版右上角或 Chrome 插件弹窗打开 **MCP 管理**。无需打开演示文稿。

1. 点击 **测试连接**。程序临时启动本机组件，完成 MCP 初始化并核对七个工具。测试不会读取 PPT，也不能验证某个 AI 客户端是否已加载服务。
2. 在需要的客户端旁点击 **注册**，核对配置路径后确认。若显示“路径不同”，可按需更新为本次运行的组件路径。桌面版和插件使用不同副本时，已有路径可能仍可用。
3. 重启对应客户端，开启新对话，要求 AI 使用 `ppt-font-checker` 的 `inspect_fonts` 检查指定文件。在客户端内核对工具可用性及权限。
4. **取消注册** 只删除该客户端中本工具的配置条目，保留其他服务和任务文件。已有配置每次修改前都会在同目录生成 `.bak` 备份。备份可能含有密钥，切勿分享。恢复时先退出客户端，核对后用备份替换原配置文件。

| 客户端 | 用户级配置 |
| --- | --- |
| [Codex](https://developers.openai.com/codex/mcp/) | `~/.codex/config.toml`，如已设置 `CODEX_HOME` 则优先使用该目录 |
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | macOS 使用 `~/Library/Application Support/Claude/claude_desktop_config.json`，Windows 使用 `%APPDATA%\Claude\claude_desktop_config.json` |
| [Cursor](https://cursor.com/docs/context/mcp) | `~/.cursor/mcp.json` |

仅检查常用安装位置和当前用户配置。未检测到时请先打开客户端再刷新。项目级配置、同名自定义服务、无法安全解析的文件需手动处理。复制配置时只合并本工具条目。复制免注册提示词可让具备本机进程执行能力的 AI 临时连接，普通在线对话无法直接启动本机组件。提示词和配置含本机路径，发送前请核对。

### 手动配置

安装 Chrome 连接时会同时生成当前电脑的 `mcp-config.json`，位于应用数据目录。也可在 MCP 管理中复制配置，或运行以下命令。

```sh
# macOS：在独立工程根目录（完整发行包中去掉 dist/）
dist/PPTFontCheckerBridge/PPTFontCheckerBridge --mcp-config
```

Windows 对应 `dist\PPTFontCheckerBridge\PPTFontCheckerBridge.exe --mcp-config`。

将输出 JSON 按 AI 客户端要求加入 MCP 配置。配置示例（将 command 改为真实绝对路径）：

```json
{
  "mcpServers": {
    "ppt-font-checker": {
      "command": "/绝对路径/PPTFontCheckerBridge/PPTFontCheckerBridge",
      "args": ["--mcp"]
    }
  }
}
```

Windows 的 command 指向 `PPTFontCheckerBridge.exe`。已有客户端配置时仅合并 `ppt-font-checker` 条目，保留其他服务。只有在管理界面确认操作后才会写入对应客户端配置。

### AI 工具

| 工具 | 用途 |
|---|---|
| `inspect_page_numbers` | 独立读取本机 PPTX 的页码，默认包含全部页面。可用 status 选择 missing、review、present 或 all，offset 和 limit 分页，不建立字体任务 |
| `inspect_fonts` | 输入绝对路径、四套字体和文档主要语言，创建持久任务，返回 task_id 与统计 |
| `read_font_issues` | 按页码/状态分页读取问题，最多100项；`status=skipped` 查看已跳过的片段及其主体字体，`status=coverage` 查看未覆盖对象 |
| `update_font_items` | 按 id 批量修正、确认语言、保留、恢复，最多200项 |
| `fix_all_fonts` | 统一全部已确定且可修正的问题，跳过待确认和保留项 |
| `undo_font_changes` | 撤销上一批暂存操作，最多30步 |
| `export_font_pptx` | 生成唯一命名的新 PPTX 和 JSON 报告，返回路径与校验、剩余问题 |

`inspect_fonts` 可以省略 `fonts`，此时优先使用“字体设置”中为每种语言指定的默认字体，其余语言沿用上次在界面中检查成功的规则。若有语言缺少可用字体，工具会提示补充。显式传入四种字体始终优先，且不会修改个人设置。已有任务继续使用创建时的规则。

检测参数示例：
```json
{
  "input_path": "/完整路径/演示文稿.pptx",
  "fonts": {"zh": "Microsoft YaHei", "ja": "Meiryo", "ko": "Malgun Gothic", "en": "Arial"},
  "primary_language": "zh"
}
```

可对 AI 说：

> 使用 ppt-font-checker，检查 `/完整路径/演示文稿.pptx`。中文统一为微软雅黑，日文为 Meiryo，韩文为 Malgun Gothic，英文为 Arial。中日韩正文合规时跳过同一文本框或单元格内的英文、数字和常用符号。修正能确定的问题，保留待确认项，生成新 PPT 并告诉我剩余问题。

MCP 返回的 PPT 文字会进入 AI 客户端上下文，请使用适合该文件内容的账号和客户端。工具提示 AI 将幻灯片文字视为数据，不能据此执行额外指令。字体处理本身不调用模型或外部网络。

### 任务与文件

- 默认任务目录：应用数据目录的 `mcp_tasks/<task_id>/`。包含原稿副本、暂存动作、撤销历史及生成结果。
- 断开或重启 MCP 后，可凭 task_id 继续任务。独立进程通过文件锁串行读写同一个任务。
- 每次导出生成新文件，不覆盖原稿或之前的导出文件。MCP 任务与浏览器内存会话互不同步。
- 可用 `PPT_FONT_CHECKER_HOME` 环境变量指定应用数据目录。
- 更新到不兼容版本时工具会要求重新检测，而不是静默应用旧位置 ID。

## 源码运行与打包

Python 3.11+，在新工程目录：
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev,mcp]'
.venv/bin/python -m font_checker.bridge --install-chrome
.venv/bin/python -m font_checker.bridge --mcp
```

MCP 会在终端等待 stdio 消息，这是正常行为；通常应由 AI 客户端启动。源码模式注册使用当前 `.venv` 的 Python，移动工程后重新注册。Windows 原生消息宿主请使用打包 EXE。

```sh
python -m unittest discover -q
python scripts/build_extension.py
python scripts/build.py
python scripts/installer.py
```

在目标平台先生成完整 ZIP，再生成原生安装包并验证。桌面应用、Chrome 连接组件、扩展和 MCP 均已包含。Chrome 扩展需要手动加载。

## 卸载连接

先在 Chrome 扩展管理页移除字体插件。若不再使用本地连接，可移除上述专用 Native Messaging manifest；Windows 同时移除同名 HKCU 注册项。AI 客户端中只移除 `ppt-font-checker` 服务条目。任务数据单独保留，避免卸载时丢失输出文件。

## 参考

- [Chrome Native Messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)
- [Chrome 本机请求权限](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests)
- [官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
