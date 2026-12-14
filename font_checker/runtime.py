"""Local service discovery for the Chrome native messaging bridge."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from . import __version__
from .paths import data_dir
from .task_store import save_json
from .file_lock import exclusive_file_lock


def bridge_command():
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if exe.stem == "PPTFontCheckerBridge":
            return [str(exe)]
        kit = exe.parents[3] if sys.platform == "darwin" else exe.parents[1]
        name = "PPTFontCheckerBridge" + (".exe" if sys.platform == "win32" else "")
        return [str(kit / "PPTFontCheckerBridge" / name)]
    script = Path(__file__).resolve().parents[1] / "scripts" / "bridge_entry.py"
    if script.is_file():
        return [sys.executable, str(script)]
    return [sys.executable, "-m", "font_checker.bridge"]


def current_connection(directory=None):
    directory = Path(directory) if directory else data_dir()
    try:
        record = json.loads((directory / "connection.json").read_text("utf-8"))
        port = record["port"]
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(record["token"], str):
            return None
        base = f"http://127.0.0.1:{port}"
        request = Request(base + "/api/health", headers={"X-Session-Token": record["token"]})
        with urlopen(request, timeout=1) as response:
            health = json.load(response)
        if health.get("application") != "ppt-font-checker" or health.get("version") != __version__:
            return None
        return {"base": base, "token": record["token"], "version": __version__}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_connection(port, token):
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    record = directory / "connection.json"
    save_json(record, {"port": port, "token": token, "pid": os.getpid(), "version": __version__}, mode=0o600)


def remove_connection(token):
    path = data_dir() / "connection.json"
    try:
        if json.loads(path.read_text("utf-8")).get("token") == token:
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def ensure_service():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(directory / "launch.lock"):
        existing = current_connection(directory)
        if existing:
            return existing
        options = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
        environment = dict(os.environ)
        environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        command = bridge_command() + ["--serve"]
        log_path = directory / "service.log"
        try:
            if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                log_path.replace(log_path.with_suffix(".log.1"))
        except OSError:
            pass
        with log_path.open("ab") as log:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=log, env=environment, cwd=str(Path(__file__).resolve().parent.parent), **options)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            connection = current_connection(directory)
            if connection:
                return connection
            if process.poll() is not None:
                raise ValueError("本地引擎启动失败。请重新安装连接组件，或查看本机 service.log。")
            time.sleep(0.1)
        raise ValueError("本地引擎启动超时，请重新打开插件。")
