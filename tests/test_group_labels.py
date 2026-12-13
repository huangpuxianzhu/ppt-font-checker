import unittest
from io import BytesIO

from pptx import Presentation
from pptx.util import Inches

from font_checker.engine import Deck
from font_checker.session import Session, apply_action
from tests.fixtures import RULES, font


def box(shapes, text, face, tag="en-US"):
    frame = shapes.add_textbox(0, 0, Inches(4), Inches(1)).text_frame
    run = frame.paragraphs[0].add_run()
    run.text = text
    font(run, latin=face, east=face, lang=tag)


def deck_of(prs):
    out = BytesIO()
    prs.save(out)
    return Deck(out.getvalue())


class GroupLabelTests(unittest.TestCase):
    def setUp(self):
        self.prs = Presentation()
        self.shapes = self.prs.slides.add_slide(self.prs.slide_layouts[6]).shapes

    def test_short_group_heading_and_longer_english_labels(self):
        for title, face, lang, tag in [("大模型", "微软雅黑", "zh", "zh-CN"),
                                       ("モデル", "メイリオ", "ja", "ja-JP"),
                                       ("모델", "Malgun Gothic", "ko", "ko-KR")]:
            group = self.shapes.add_group_shape().shapes
            for name in ("ChatGLM", "Qwen", "DeepSeek", "P-tuning 2.0"):
                box(group, name, face)
            box(group, title, face, tag)
        rows = deck_of(self.prs).report(RULES)["rows"]
        self.assertTrue(all(r["status"] == "ok" for r in rows))
        labels = [r for r in rows if r["text"] == "ChatGLM"]
        self.assertEqual([r["language"] for r in labels], ["zh", "ja", "ko"])
        self.assertTrue(all("组合" in r["language_source"] for r in labels))

    def test_closest_group_wins_and_wrong_font_is_repaired(self):
        outer = self.shapes.add_group_shape().shapes
        box(outer, "本季度营业收入", RULES["zh"], "zh-CN")
        inner = outer.add_group_shape().shapes
        box(inner, "業績です", RULES["ja"], "ja-JP")
        box(inner.add_group_shape().shapes, "KPI", "Incorrect")
        box(outer, "APIs", "微软雅黑")
        deck = deck_of(self.prs)
        session = Session(deck, "test.pptx", RULES)
        rows = session.report()["rows"]
        self.assertEqual((rows[2]["expected"], rows[2]["status"]), (RULES["ja"], "mismatch"))
        self.assertEqual(rows[3]["status"], "ok")
        apply_action(session, {"operation":"apply_all"})
        output, check = deck.export(RULES, session.actions)
        self.assertEqual(check["changed_segments"], 1)
        after = Deck(output).report(RULES)["rows"]
        self.assertEqual([r["actual"] for r in after[2:]], [RULES["ja"], "微软雅黑"])
        self.assertTrue(all(r["status"] == "ok" for r in after))

    def test_manual_override_takes_priority_and_undo_restores_group(self):
        group = self.shapes.add_group_shape().shapes
        box(group, "模型", RULES["zh"], "zh-CN")
        box(group, "LoRA", "微软雅黑")
        session = Session(deck_of(self.prs), "test.pptx", RULES)
        label = session.report()["rows"][1]
        result = apply_action(session, {"operation":"language", "ids":[label["id"]], "language":"en"})
        self.assertEqual(result["rows"][1]["status"], "mismatch")
        self.assertEqual(apply_action(session, {"operation":"undo"})["rows"][1], label)

    def test_page_hint_never_crosses_slides_or_forces_valid_english(self):
        box(self.shapes, "中文页面上的独立英文标签", "微软雅黑", "zh-CN")
        box(self.shapes, "ABC", "微软雅黑")
        box(self.shapes, "API", RULES["en"])
        slide2 = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        box(slide2.shapes, "ABC", "微软雅黑")
        rows = deck_of(self.prs).report(RULES)["rows"]
        self.assertEqual([r["status"] for r in rows], ["ok","ok","ok","mismatch"])
        self.assertEqual([r["language"] for r in rows], ["zh","zh","en","en"])
        self.assertIn("页面", rows[1]["language_source"])
