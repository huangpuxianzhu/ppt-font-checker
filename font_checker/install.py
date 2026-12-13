"""User-scoped native host registration; no browser profile editing."""
import json
from pathlib import Path
import shlex
import sys
from .constants import HOST_NAME, EXTENSION_ORIGIN, EXTENSION_ID
from .paths import data_dir
from .runtime import bridge_command


def install_chrome():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).resolve()
    elif sys.platform == "win32":
        raise ValueError("Windows 请使用已打包的 PPTFontCheckerBridge.exe 注册连接组件。")
    else:
        executable = directory / "chrome-native-host"
        root = Path(__file__).resolve().parent.parent
        command = [sys.executable, "-m", "font_checker.bridge"]
        executable.write_text("#!/bin/sh\ncd " + shlex.quote(str(root)) + "\nexec " + shlex.join(command) + ' "$@"\n', "utf-8")
        executable.chmod(0o755)
    manifest = {"name": HOST_NAME, "description": "PPT Font Checker local bridge", "path": str(executable),
                "type": "stdio", "allowed_origins": [EXTENSION_ORIGIN + "/"]}
    if sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts" / (HOST_NAME + ".json")
    elif sys.platform == "win32":
        path = directory / (HOST_NAME + ".json")
    else:
        path = Path.home() / ".config" / "google-chrome" / "NativeMessagingHosts" / (HOST_NAME + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "SOFTWARE\\Google\\Chrome\\NativeMessagingHosts\\" + HOST_NAME) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(path))
    command = bridge_command()
    config_path = directory / "mcp-config.json"
    config_path.write_text(json.dumps({"mcpServers": {"ppt-font-checker": {"command": command[0], "args": command[1:] + ["--mcp"]}}}, ensure_ascii=False, indent=2), "utf-8")
    return {"installed": True, "manifest_path": str(path), "extension_id": EXTENSION_ID, "mcp_config_path": str(config_path)}
