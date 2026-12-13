from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pptx import Presentation
from pptx.util import Inches

from font_checker.engine import Deck, NS
from font_checker.session import Session, apply_action
from font_checker.task_store import TaskStore
from tests.fixtures import font, RULES


def sample(text="字符数：120／512", tag="zh-CN", east="微软雅黑", latin="Arial",
           *, next_line=None, separate=None, table=False):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect = (0, 0, Inches(6), Inches(2))
    if table:
        cells = slide.shapes.add_table(1, 2, *rect).table
        frame = cells.cell(0, 0).text_frame
    else:
        frame = slide.shapes.add_textbox(*rect).text_frame
    run = frame.paragraphs[0].add_run()
    run.text = text
    font(run, latin=latin, east=east, lang=tag)
    if next_line:
        run = frame.add_paragraph().add_run()
        run.text = next_line
        font(run, latin=latin, east=east, lang=tag)
    if separate:
        other = cells.cell(0, 1) if table else slide.shapes.add_textbox(*rect)
        run = other.text_frame.paragraphs[0].add_run()
        run.text = separate
        font(run, lang="en-US")
    stream = BytesIO()
    prs.save(stream)
    return stream.getvalue()


class MixedExemptionTests(unittest.TestCase):
    def test_two_fonts_same_run_preserved_on_bulk_export(self):
        deck = Deck(sample(separate="ChatGLM"))
        session = Session(deck, "test.pptx", RULES)
        rows = session.report()["rows"]
        nums = [r for r in rows if r["numeric"]]
        self.assertEqual([r["text"] for r in nums], ["120","512"])
        for row in nums:
            self.assertEqual((row["body_font"], row["actual"], row["font_slot"]), ("微软雅黑","Arial","latin"))
            self.assertEqual(row["status"], "skipped")
            self.assertFalse(row["fixable"] or row["can_set_target"] or row["expected"])
            for op in ["apply", "set_target"]:
                with self.assertRaises(ValueError):
                    apply_action(session, {"operation":op, "ids":[row["id"]]})
        apply_action(session, {"operation":"apply_all"})
        output, check = deck.export(RULES, session.actions)
        self.assertEqual(check["changed_segments"], 1)
        reopened = Deck(output)
        self.assertEqual(reopened.report(RULES)["rows"][:-1], rows[:-1])
        self.assertEqual(reopened.segments[0].node.findtext("a:t", namespaces=NS), "字符数：120／512")

    def test_theme_faq_and_per_cell_scope(self):
        deck = Deck(sample("FAQ", next_line="管理", latin="+mn-lt", separate="123", table=True))
        rows = deck.report(RULES)["rows"]
        self.assertEqual([r["status"] for r in rows], ["skipped","ok","mismatch"])
        self.assertIn("+mn-lt", rows[0]["font_source"])
        self.assertEqual(rows[0]["body_font"], "微软雅黑")
        self.assertIsNone(rows[-1]["body_font"])

    def test_requires_all_body_text_and_updates_on_undo(self):
        deck = Deck(sample("中文 Top 5", next_line="한국어"))
        session = Session(deck, "test.pptx", RULES)
        rows = session.report()["rows"]
        self.assertEqual(rows[1]["status"], "mismatch")
        self.assertEqual(rows[-1]["language"], "ko")
        updated = apply_action(session, {"operation":"apply","ids":[rows[-1]["id"]]})
        self.assertEqual(updated["summary"]["skipped"], 2)
        self.assertEqual(apply_action(session, {"operation":"undo"})["rows"],rows)

    def test_manual_rules_and_protected_symbols(self):
        for text, lang, tag in [("ラベル", "ja", "ja-JP"), ("모델", "ko", "ko-KR")]:
            deck = Deck(sample(text+" Top 5 | ✓", tag, RULES[lang]))
            rows = deck.report(RULES)["rows"]
            self.assertEqual([r["status"] for r in rows], ["ok", "skipped", "skipped", "review"])
            self.assertEqual(deck.report(RULES, {rows[1]["id"]:{"language":"en"}})["rows"][1]["status"], "ok")
        rows = Deck(sample("中文 AI", latin="Wingdings")).report(RULES)["rows"]
        self.assertEqual(rows[-1]["status"], "review")

    def test_mcp_skipped_filter(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"data.pptx"
            path.write_bytes(sample("候选标签（Top 5）"))
            store = TaskStore(Path(tmp)/"tasks")
            task = store.inspect(str(path), RULES, "zh")["task_id"]
            self.assertEqual(store.read(task)["total_matching"], 0)
            skipped = store.read(task, "skipped")
            self.assertEqual(skipped["summary"]["skipped"], skipped["total_matching"])
            self.assertTrue(any(r["text"].strip()=="Top" for r in skipped["items"]))
