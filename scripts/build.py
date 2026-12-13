"""Build a desktop app plus one console bridge for Chrome and MCP."""
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from font_checker import __version__
from build_extension import main as build_extension


def main():
    system = platform.system()
    if system not in {"Darwin", "Windows"}:
        raise SystemExit("请在 Windows 或 macOS 上构建对应安装包。")
    build_extension()
    env = dict(os.environ)
    env.setdefault("PYINSTALLER_CONFIG_DIR", str(ROOT / "build" / "pyinstaller-cache"))
    common = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
              "--paths", str(ROOT), "--collect-submodules", "uvicorn",
              "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"),
              "--specpath", str(ROOT / "build"),
              "--add-data", str(ROOT / "font_checker" / "static") + os.pathsep + "font_checker/static"]
    desktop = common + ["--name", "PPTFontChecker"]
    if system == "Darwin":
        desktop += ["--windowed", "--osx-bundle-identifier", "local.pptfontchecker.app"]
    else:
        desktop += ["--noconsole"]
    subprocess.run(desktop + [str(ROOT / "scripts" / "desktop_entry.py")], cwd=ROOT, env=env, check=True)
    bridge = common + ["--name", "PPTFontCheckerBridge", "--console", "--collect-submodules", "mcp.server.fastmcp",
                       "--collect-data", "mcp", "--copy-metadata", "mcp", "--collect-data", "jsonschema_specifications"]
    subprocess.run(bridge + [str(ROOT / "scripts" / "bridge_entry.py")], cwd=ROOT, env=env, check=True)
    name = f"ppt-font-checker-{__version__}-{system.lower()}-{platform.machine()}"
    kit = ROOT / "build" / name
    if kit.exists():
        shutil.rmtree(kit)
    kit.mkdir()
    shutil.copytree(ROOT / "extension", kit / "extension")
    shutil.copytree(ROOT / "dist" / "PPTFontCheckerBridge", kit / "PPTFontCheckerBridge", symlinks=True)
    desktop_name = "PPTFontChecker.app" if system == "Darwin" else "PPTFontChecker"
    shutil.copytree(ROOT / "dist" / desktop_name, kit / desktop_name, symlinks=True)
    for file in ("README.md", "INTEGRATIONS.md", "安装Chrome连接.command", "安装Chrome连接.cmd"):
        shutil.copy2(ROOT / file, kit / file)
    if system == "Darwin":
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(kit), str(ROOT / "dist" / (name + ".zip"))], check=True)
    else:
        shutil.make_archive(str(ROOT / "dist" / name), "zip", kit.parent, kit.name)
    print("完整发行包：", ROOT / "dist" / (name + ".zip"))


if __name__ == "__main__":
    main()
