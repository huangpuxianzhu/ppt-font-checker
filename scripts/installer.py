"""Package a clean scripts/build.py kit as a native installer and test its payload."""
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from font_checker import __version__ as VERSION

OUTPUT = ROOT / "dist"


def run(*cmd, **kwargs):
    subprocess.run([str(part) for part in cmd], check=True, **kwargs)


def mac(kit, temp):
    payload = temp / "payload"
    shutil.copytree(kit, payload, symlinks=True, ignore=shutil.ignore_patterns("*.cmd", ".DS_Store"))
    components = temp / "components.plist"
    run("pkgbuild", "--analyze", "--root", payload, components)
    bundles = plistlib.loads(components.read_bytes())
    for bundle in bundles:
        bundle["BundleIsRelocatable"] = False
        bundle["BundleIsVersionChecked"] = False
        bundle["BundleOverwriteAction"] = "upgrade"
    components.write_bytes(plistlib.dumps(bundles))
    package = OUTPUT / f"PPTFontChecker-{VERSION}-macOS-arm64.pkg"
    run("pkgbuild", "--root", payload, "--component-plist", components,
        "--identifier", "com.huangpuxianzhu.pptfontchecker", "--version", VERSION,
        "--install-location", "/Applications/PPTFontChecker", package)
    run("pkgutil", "--expand-full", package, temp / "expanded")
    installed = temp / "expanded" / "Payload"
    desktop = installed / "PPTFontChecker.app/Contents/MacOS/PPTFontChecker"
    bridge = installed / "PPTFontCheckerBridge/PPTFontCheckerBridge"
    run("lipo", desktop, "-verify_arch", "arm64")
    run("lipo", bridge, "-verify_arch", "arm64")
    if not os.access(installed / "安装Chrome连接.command", os.X_OK):
        raise RuntimeError("Chrome connection installer is missing or not executable")
    return package, installed, desktop, bridge


def windows(kit, temp):
    compiler = shutil.which("ISCC.exe")
    if not compiler:
        compiler = Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6/ISCC.exe"
    name = f"PPTFontChecker-{VERSION}-Windows-x64-Setup"
    run(compiler, "/Qp", f"/DKit={kit}", f"/DVersion={VERSION}", f"/O{OUTPUT}",
        f"/F{name}", ROOT / "scripts/windows.iss")
    package = OUTPUT / (name + ".exe")
    installed = temp / "Installed App"
    options = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    run(package, *options, f"/DIR={installed}", "/NOICONS")
    if not (installed / "安装Chrome连接.cmd").is_file():
        raise RuntimeError("Missing Chrome connection installer")
    return (package, installed, installed / "PPTFontChecker/PPTFontChecker.exe",
            installed / "PPTFontCheckerBridge/PPTFontCheckerBridge.exe")


def verify_desktop(binary, temp):
    directory = temp / "test-profile"
    env = dict(os.environ, PPT_FONT_CHECKER_HOME=str(directory))
    process = subprocess.Popen([str(binary), "--no-browser"], env=env)
    try:
        for _ in range(200):
            if process.poll() is not None:
                raise RuntimeError(f"Desktop quit unexpectedly: {process.returncode}")
            if (directory / "connection.json").exists():
                record = json.loads((directory / "connection.json").read_text("utf-8"))
                url = "http://127.0.0.1:" + str(record["port"])
                headers = {"X-Session-Token": record["token"]}
                try:
                    with urlopen(Request(url + "/api/health", headers=headers), timeout=3) as res:
                        assert json.load(res)["version"] == VERSION
                    break
                except OSError:
                    pass
            time.sleep(0.15)
        else:
            raise RuntimeError("Desktop startup timed out")
        with urlopen(url + "/", timeout=5) as res:
            assert b'/static/app.js' in res.read()
        with urlopen(Request(url + "/api/mcp/test", headers=headers, method="POST"), timeout=25) as res:
            assert len(json.load(res)["tools"]) == 7
        with urlopen(Request(url + "/api/shutdown", headers=headers, method="POST"), timeout=5):
            pass
        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


def main():
    system, machine = platform.system(), platform.machine()
    kit = ROOT / "build" / f"ppt-font-checker-{VERSION}-{system.lower()}-{machine}"
    with tempfile.TemporaryDirectory(prefix="ppt-release-") as work:
        temp = Path(work)
        if system == "Darwin" and machine == "arm64":
            package, installed, desktop, bridge = mac(kit, temp)
        elif system == "Windows" and machine.lower() in ("amd64", "x86_64"):
            package, installed, desktop, bridge = windows(kit, temp)
        else:
            raise SystemExit(f"Unsupported installer architecture: {system} {machine}")
        try:
            manifest = json.loads((installed / "extension/manifest.json").read_text("utf-8"))
            assert manifest["version"] == VERSION
            assert (installed / "extension/workspace.html").is_file()
            verify_desktop(desktop, temp)
            run(sys.executable, ROOT / "scripts/verify_bundle.py", bridge)
        finally:
            if system == "Windows":
                run(installed / "unins000.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
        print("Verified installer:", package)


if __name__ == "__main__":
    main()
