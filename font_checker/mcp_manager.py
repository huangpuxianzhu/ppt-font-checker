"""Manage only this application's stdio entry in user-level MCP settings."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib

import tomlkit

from .file_lock import exclusive_file_lock
from .paths import data_dir
from .runtime import bridge_command

NAME = "ppt-font-checker"
TOOLS = {"get_font_settings", "inspect_page_numbers", "inspect_fonts", "read_font_issues", "update_font_items", "fix_all_fonts",
         "undo_font_changes", "export_font_pptx"}


@dataclass(frozen=True)
class Client:
    name: str
    path: Path
    detected: bool

    @property
    def key(self):
        return "mcp_servers" if self.path.suffix == ".toml" else "mcpServers"


def clients():
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    cursor = home / ".cursor"
    if sys.platform == "win32":
        support = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
        programs = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local") / "Programs"
        apps = {"cursor": programs / "Cursor/Cursor.exe", "claude": programs / "Claude/Claude.exe",
                "codex": programs / "Codex/Codex.exe"}
    else:
        support = home / "Library/Application Support" if sys.platform == "darwin" else home / ".config"
        apps = {name.lower(): Path("/Applications") / (name + ".app") for name in ("Codex", "Claude", "Cursor")}

    def detected(key, directory):
        app = apps[key]
        return (directory.is_dir() or app.exists() or (home / "Applications" / app.name).exists()
                or (key != "claude" and bool(shutil.which(key))))

    return {
        "codex": Client("Codex", codex / "config.toml", detected("codex", codex)),
        "claude": Client("Claude Desktop", support / "Claude/claude_desktop_config.json",
                         detected("claude", support / "Claude")),
        "cursor": Client("Cursor", cursor / "mcp.json", detected("cursor", cursor) or (support / "Cursor").is_dir()),
    }


def local_entry():
    command = bridge_command()
    if not Path(command[0]).is_file() or not os.access(command[0], os.X_OK):
        return None
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("mcp") is None:
        return None
    return {"command": command[0], "args": command[1:] + ["--mcp"]}


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def parse(client, raw):
    text = raw.decode("utf-8-sig")
    if client.key == "mcp_servers":
        tomllib.loads(text)
        doc = tomlkit.parse(text)
    else:
        doc = json.loads(text, object_pairs_hook=unique_keys) if text.strip() else {}
    if not isinstance(doc, dict) or not isinstance(doc.get(client.key, {}), dict):
        raise ValueError("Unexpected config structure")
    return doc


def read_config(path):
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("Unsafe config path")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Unsupported file")
    return path.read_bytes()


def state(key, client, entry):
    info = dict(id=key, name=client.name, path=str(client.path), actions=[])
    try:
        raw = read_config(client.path)
        doc = parse(client, raw or b"")
    except (OSError, ValueError, TypeError, RecursionError, tomlkit.exceptions.TOMLKitError):
        info.update(status="error", label="配置无法安全读取，请手动检查")
        return info, None, None
    digest = hashlib.sha256(str(client.path).encode() + (b"0" if raw is None else b"1" + raw))
    info["revision"] = digest.hexdigest()
    servers = doc.get(client.key, {})
    if NAME not in servers:
        if client.detected or raw is not None:
            info.update(status="absent", label="未注册", actions=["register"] if entry else [])
        else:
            info.update(status="missing", label="未检测到客户端")
    else:
        item = servers[NAME]
        command = item.get("command") if isinstance(item, dict) else None
        args = item.get("args") if isinstance(item, dict) else None
        owned = (isinstance(command, str) and Path(command).is_absolute()
                 and Path(command).name in {"PPTFontCheckerBridge", "PPTFontCheckerBridge.exe"}
                 and args == ["--mcp"])
        if isinstance(item, dict) and ("url" in item or "type" in item and item["type"] != "stdio"):
            owned = False
        elif entry and command == entry["command"] and args == entry["args"]:
            disabled = item.get("enabled") is False or item.get("disabled") is True
            info.update(status="disabled" if disabled else "registered",
                        label="已注册 · 已停用" if disabled else "已注册", actions=["remove"])
            return info, doc, raw
        if owned:
            info.update(status="different", label="已注册 · 路径不同",
                        actions=["update", "remove"] if entry else ["remove"])
        else:
            info.update(status="conflict", label="同名自定义配置，请手动处理")
    return info, doc, raw


def overview():
    entry = local_entry()
    result = {"clients": [state(key, client, entry)[0] for key, client in clients().items()],
              "available": bool(entry)}
    if entry:
        config = json.dumps({"mcpServers": {NAME: entry}}, indent=2, ensure_ascii=False)
        result.update(config=config, toml=tomlkit.dumps({"mcp_servers": {NAME: entry}}),
                      prompt=("请临时使用本机 PPT 字体检查器的 MCP 服务。不要修改客户端配置或长期注册。"
                              "如果你可以运行本机进程，请用 MCP stdio 客户端按下面的 command 和 args 启动服务，"
                              "完成初始化并列出工具。请先确认 PPTX 的绝对路径，再用 inspect_fonts 检查字体，"
                              "汇总问题，未经我确认不要修正或导出。结束后关闭临时进程。"
                              "如果无法访问本机或启动进程，请直接说明。\n" + config))
    return result


def save_sibling(path, data, suffix):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".ppt-font-checker-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        return Path(name)
    except OSError:
        Path(name).unlink(missing_ok=True)
        raise


def change(key, operation, revision):
    client = clients().get(key)
    if not client:
        raise ValueError("不支持此客户端。")
    try:
        directory = data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        with exclusive_file_lock(directory / "mcp-settings.lock"):
            entry = local_entry()
            info, doc, raw = state(key, client, entry)
            if revision != info.get("revision") or operation not in info["actions"]:
                raise ValueError("配置或状态已变化，请刷新后再操作。")
            if client.key not in doc:
                doc[client.key] = {}
            servers = doc[client.key]
            if operation == "remove":
                del servers[NAME]
            elif operation == "update":
                servers[NAME].update(entry)
            else:
                servers[NAME] = entry
            if client.key == "mcp_servers":
                encoded = tomlkit.dumps(doc).encode()
            else:
                encoded = (json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
            if parse(client, encoded) != doc:
                raise ValueError("配置校验未通过，未保存。")
            path = client.path
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = save_sibling(path, encoded, ".tmp")
            try:
                backup = save_sibling(path, raw, ".bak") if raw is not None else None
                if read_config(path) != raw:
                    raise ValueError("配置已被其他程序更改，请刷新。")
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
            return {"backup": str(backup) if backup else None}
    except (OSError, ValueError, TypeError, RecursionError, tomlkit.exceptions.TOMLKitError):
        raise ValueError("未写入配置。请刷新状态并检查文件格式及写入权限。") from None


def test_connection():
    """Check the bundled local service, never a command from a client's config."""
    entry = local_entry()
    if not entry:
        raise ValueError("未找到本机 MCP 组件，请检查安装目录。")
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1", PYTHONUTF8="1")
    try:
        with subprocess.Popen([entry["command"], *entry["args"]], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            timer = threading.Timer(15, proc.kill)
            timer.start()
            try:
                def send(method, request_id=None, params=None):
                    message = {"jsonrpc": "2.0", "method": method}
                    if params is not None:
                        message["params"] = params
                    if request_id is not None:
                        message["id"] = request_id
                    proc.stdin.write(json.dumps(message).encode() + b"\n")
                    proc.stdin.flush()
                    if request_id is not None:
                        while True:
                            reply = json.loads(proc.stdout.readline(1024 * 1024))
                            if reply.get("id") == request_id:
                                return reply["result"]

                send("initialize", 1, {"protocolVersion": "2025-11-25", "capabilities": {},
                                      "clientInfo": {"name": NAME, "version": "1"}})
                send("notifications/initialized")
                result = send("tools/list", 2)
                tools = {tool["name"] for tool in result["tools"]}
                if not TOOLS.issubset(tools):
                    raise ValueError("Missing tools")
                return {"tools": sorted(TOOLS)}
            finally:
                try:
                    proc.stdin.close()
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                finally:
                    timer.cancel()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("连接测试失败。请检查本地组件是否完整、是否有运行权限，再重试。") from None
