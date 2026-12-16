"""Regression tests for inheritance, apply_all consistency, page numbers, and safety."""
import io
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from font_checker.engine import Deck
from font_checker.font_settings import empty_settings, font_settings_snapshot, resolve_rules
from font_checker.page_numbers import inspect_bytes
from font_checker.runtime import write_connection
from font_checker.session import Session, apply_action
from font_checker.task_store import TaskStore

RULES = {"zh": "Microsoft YaHei", "ja": "Meiryo", "ko": "Malgun Gothic", "en": "Arial"}


def _build_pptx(slide_xml, layout_xml=None, master_xml=None):
    if layout_xml is None:
        layout_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>'
        )
    if master_xml is None:
        master_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr/></p:spTree></p:cSld></p:sldMaster>'
        )
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/>'
            '</p:presentation>',
        )
        z.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
            '</Relationships>',
        )
        z.writestr("ppt/slides/slide1.xml", slide_xml)
        z.writestr(
            "ppt/slides/_rels/slide1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
            '</Relationships>',
        )
        z.writestr("ppt/slideLayouts/slideLayout1.xml", layout_xml)
        z.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
            '</Relationships>',
        )
        z.writestr("ppt/slideMasters/slideMaster1.xml", master_xml)
    return buf.getvalue()


class RegressionTests(unittest.TestCase):
    def test_idxless_placeholder_matches_by_type_not_zero(self):
        layout = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle><a:lvl1pPr><a:defRPr><a:ea typeface="TitleFont"/></a:defRPr></a:lvl1pPr></a:lstStyle><a:p/></p:txBody></p:sp>'
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr/><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle><a:lvl1pPr><a:defRPr><a:ea typeface="Microsoft YaHei"/></a:defRPr></a:lvl1pPr></a:lstStyle><a:p/></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sldLayout>'
        )
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr/><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="zh-CN"/><a:t>正文测试</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        row = Deck(_build_pptx(slide, layout)).report(RULES)["rows"][0]
        self.assertEqual(row["actual"], "Microsoft YaHei")
        self.assertEqual(row["status"], "ok")

    def test_apply_all_respects_body_skip_policy_and_single_undo(self):
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p>'
            '<a:r><a:rPr lang="zh-CN"><a:ea typeface="SimHei"/><a:latin typeface="Calibri"/></a:rPr><a:t>中文标题 API</a:t></a:r>'
            '</a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        session = Session(Deck(_build_pptx(slide)), "test.pptx", RULES)
        after = apply_action(session, {"operation": "apply_all"})
        self.assertEqual([(r["text"], r["status"]) for r in after["rows"]], [("中文标题 ", "fixed"), ("API", "skipped")])
        reverted = apply_action(session, {"operation": "undo"})
        self.assertEqual(reverted["summary"]["fixed"], 0)
        self.assertEqual(reverted["summary"]["mismatch"], 2)

    def test_task_store_supports_set_target_for_unknown_font(self):
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="zh-CN"/><a:t>未知字体中文</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "unknown.pptx"
            path.write_bytes(_build_pptx(slide))
            store = TaskStore(Path(tmp) / "tasks")
            task = store.inspect(str(path), RULES, "zh")["task_id"]
            item = store.read(task)["items"][0]
            self.assertTrue(item["can_set_target"])
            updated = store.update(task, "set_target", [item["id"]])
            self.assertEqual(updated["summary"]["fixed"], 1)
            exported = store.export(task)
            self.assertTrue(exported["verification"]["verified"])

    def test_footer_placeholder_inheriting_xfrm_is_detected(self):
        layout = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Footer"/><p:cNvSpPr/><p:nvPr><p:ph type="ftr" idx="11"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="3000000" y="6300000"/><a:ext cx="2000000" cy="400000"/></a:xfrm></p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sldLayout>'
        )
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Footer"/><p:cNvSpPr/><p:nvPr><p:ph type="ftr" idx="11"/></p:nvPr></p:nvSpPr>'
            '<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>1</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        item = inspect_bytes(_build_pptx(slide, layout))["items"][0]
        self.assertEqual(item["status"], "present")
        self.assertEqual(item["value"], "1")

    def test_malformed_lvl_does_not_crash(self):
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr lvl=""/><a:r><a:rPr lang="zh-CN"><a:ea typeface="SimHei"/></a:rPr><a:t>测试</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        rows = Deck(_build_pptx(slide)).report(RULES)["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actual"], "SimHei")

    def test_write_connection_sets_0600_mode(self):
        if os.name == "nt":
            return
        with TemporaryDirectory() as tmp:
            old = os.environ.get("PPT_FONT_CHECKER_HOME")
            os.environ["PPT_FONT_CHECKER_HOME"] = tmp
            try:
                write_connection(12345, "secret-token")
                mode = stat.S_IMODE((Path(tmp) / "connection.json").stat().st_mode)
                self.assertEqual(mode, 0o600)
            finally:
                if old is None:
                    os.environ.pop("PPT_FONT_CHECKER_HOME", None)
                else:
                    os.environ["PPT_FONT_CHECKER_HOME"] = old

    def test_partial_font_override_and_settings_snapshot(self):
        import json
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            settings = empty_settings()
            settings["zh"] = {"default": "SimSun", "options": []}
            settings["en"] = {"default": "Custom Sans", "options": ["Custom Sans"]}
            (folder / "fonts.json").write_text(json.dumps(settings), "utf-8")
            (folder / "preferences.json").write_text(json.dumps({"rules": RULES, "primary": "ja"}), "utf-8")

            snap = font_settings_snapshot(folder)
            self.assertTrue(snap["ready"])
            self.assertEqual(snap["last_primary_language"], "ja")
            self.assertEqual(snap["effective_defaults"], {**RULES, "zh": "SimSun", "en": "Custom Sans"})

            # Partial override only replaces zh; other languages keep saved defaults, and files are untouched.
            merged = resolve_rules(folder, {"zh": "Noto Sans CJK SC"})
            self.assertEqual(merged, {**RULES, "zh": "Noto Sans CJK SC", "en": "Custom Sans"})
            self.assertEqual(font_settings_snapshot(folder)["effective_defaults"]["zh"], "SimSun")

            # Full override works even in an empty config directory.
            with TemporaryDirectory() as empty_dir:
                self.assertEqual(resolve_rules(Path(empty_dir), RULES), RULES)
                self.assertFalse(font_settings_snapshot(Path(empty_dir))["ready"])

    def test_kana_context_overrides_stale_zh_lang_tag(self):
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/>'
            '<a:p><a:r><a:rPr lang="zh-CN"><a:ea typeface="微软雅黑"/><a:latin typeface="微软雅黑"/></a:rPr>'
            '<a:t>製品 | 機能アーキテクチャ</a:t></a:r></a:p>'
            '<a:p><a:r><a:rPr lang="zh-CN"><a:ea typeface="微软雅黑"/><a:latin typeface="微软雅黑"/></a:rPr>'
            '<a:t>機能概要</a:t></a:r></a:p>'
            '</p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        deck = Deck(_build_pptx(slide), primary="ja")
        session = Session(deck, "ja_translated.pptx", RULES)
        rows = session.report()["rows"]
        self.assertTrue(all(r["language"] == "ja" for r in rows), [(r["text"], r["language"], r["language_source"]) for r in rows])
        self.assertTrue(all(r["expected"] == RULES["ja"] for r in rows))
        apply_action(session, {"operation": "apply_all"})
        out, ver = deck.export(RULES, session.actions)
        self.assertTrue(ver["verified"])
        reopened = Deck(out, primary="ja")
        self.assertEqual(reopened.report(RULES)["summary"]["mismatch"], 0)
        text_langs = [
            (r.findtext("a:t", default="", namespaces={"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}),
             r.find("a:rPr", {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}).get("lang"))
            for r in reopened.xml("ppt/slides/slide1.xml").xpath("//a:r", namespaces={"a": "http://schemas.openxmlformats.org/drawingml/2006/main"})
        ]
        cjk_langs = [lang for text, lang in text_langs if text.strip() != "|"]
        self.assertEqual(cjk_langs, ["ja-JP", "ja-JP", "ja-JP"])

    def test_separate_hangul_run_does_not_override_zh_han_in_zh_primary(self):
        slide = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p>'
            '<a:r><a:rPr lang="zh-CN"><a:ea typeface="SimHei"/></a:rPr><a:t>中文标题</a:t></a:r>'
            '<a:r><a:rPr lang="zh-CN"><a:ea typeface="SimHei"/></a:rPr><a:t>가</a:t></a:r>'
            '<a:r><a:rPr lang="zh-CN"><a:latin typeface="Calibri"/></a:rPr><a:t>KPI</a:t></a:r>'
            '<a:r><a:rPr lang="zh-CN"><a:latin typeface="Calibri"/></a:rPr><a:t>%</a:t></a:r>'
            '</a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        rows = Deck(_build_pptx(slide), primary="zh").report(RULES)["rows"]
        self.assertEqual([r["language"] for r in rows], ["zh", "ko", "zh", "zh"])


if __name__ == "__main__":
    unittest.main()
