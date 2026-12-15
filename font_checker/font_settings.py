"""Per-language choices shared by the desktop app, Chrome and MCP."""
import json
from pathlib import Path

from .engine import LANGUAGES, validate_font_name, validate_rules

BUILTINS = [
    "Microsoft YaHei", "SimSun", "Meiryo", "Yu Gothic", "Malgun Gothic",
    "Arial", "Aptos", "Calibri", "Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans CJK KR",
]


def empty_settings():
    return {lang: {"default": "", "options": []} for lang in LANGUAGES}


def validate_settings(settings):
    if not isinstance(settings, dict) or settings.keys() != LANGUAGES.keys():
        raise ValueError("请提供四种语言的字体设置。")
    clean = empty_settings()
    for lang, item in settings.items():
        if not isinstance(item, dict) or set(item) != {"default", "options"} or not isinstance(item["options"], list):
            raise ValueError("字体设置格式不正确。")
        names = {name.casefold(): name for name in BUILTINS}
        for value in item["options"]:
            name = validate_font_name(value)
            if name.casefold() in names:
                raise ValueError(f"{LANGUAGES[lang]}候选中已有该字体。")
            names[name.casefold()] = name
            clean[lang]["options"].append(name)
        if item["default"] != "":
            default = validate_font_name(item["default"])
            if default.casefold() not in names:
                raise ValueError("请选择候选列表中的默认字体。")
            clean[lang]["default"] = names[default.casefold()]
    return clean


def read_settings(path: Path):
    try:
        return validate_settings(json.loads(path.read_text("utf-8")))
    except FileNotFoundError:
        return empty_settings()
    except (ValueError, OSError) as exc:
        raise ValueError("无法读取 fonts.json，请检查文件内容及读取权限。") from exc


def default_rules(directory: Path):
    return resolve_rules(directory)


def resolve_rules(directory: Path, overrides: dict | None = None):
    provided = {lang: name for lang, name in (overrides or {}).items() if name is not None}
    if set(provided) == set(LANGUAGES):
        return validate_rules(provided)
    settings = read_settings(directory / "fonts.json")
    rules = {lang: provided.get(lang) or settings[lang]["default"] for lang in LANGUAGES}
    if not all(rules.values()):
        try:
            saved = json.loads((directory / "preferences.json").read_text("utf-8"))
            last = validate_rules(saved["rules"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError("请先设置四种默认字体，或为 inspect_fonts 指定 fonts 参数。") from exc
        rules = {lang: name or last[lang] for lang, name in rules.items()}
    return validate_rules(rules)


def font_settings_snapshot(directory: Path):
    settings = read_settings(directory / "fonts.json")
    last_rules = None
    last_primary = None
    try:
        saved = json.loads((directory / "preferences.json").read_text("utf-8"))
        last_rules = validate_rules(saved["rules"])
        if saved.get("primary") in LANGUAGES:
            last_primary = saved["primary"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    effective = {lang: settings[lang]["default"] or (last_rules[lang] if last_rules else "") for lang in LANGUAGES}
    return {
        "effective_defaults": effective,
        "ready": all(effective.values()),
        "last_primary_language": last_primary,
        "fonts": settings,
        "builtins": BUILTINS,
    }
