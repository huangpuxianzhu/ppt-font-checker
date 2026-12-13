from pathlib import Path
import os
import sys


def data_dir() -> Path:
    override = os.environ.get("PPT_FONT_CHECKER_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PPTFontChecker"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "PPTFontChecker"
    return Path.home() / ".config" / "ppt-font-checker"
