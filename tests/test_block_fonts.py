import unittest
from io import BytesIO

from pptx import Presentation
from pptx.util import Inches

from font_checker.engine import Deck
from font_checker.session import Session, apply_action
from tests.fixtures import assert_uniform_fonts, RULES, font, presentation_bytes


def add_text(paragraph, text, language, face):
    run = paragraph.add_run()
    run.text = text
    font(run, latin=face, east=face, lang=language)


def make_deck(prs):
    out = BytesIO()
    prs.save(out)
    return Deck(out.getvalue(), "zh")


class BlockFontTests(unittest.TestCase):
    def test_long_english_products_and_signs_follow_cjk(self):
        for title, tag, code in [("模型", "zh-CN", "zh"), ("テスト", "ja-JP", "ja"),
                                 ("모델", "ko-KR", "ko")]:
            with self.subTest(code=code):
                deck = Deck(presentation_bytes((title + " OpenAI API / v2.0｜+20%",), language=tag))
                rows = deck.report(RULES)["rows"]
                self.assertTrue(all(r["expected"] == RULES[code] for r in rows))
                latin = [r for r in rows if r["embedded_latin"]]
                self.assertTrue(latin)
                self.assertTrue(all(r["actual"] == "Wrong Latin" for r in latin))
                output, check = deck.export(RULES, {r["id"]: {"apply": True} for r in rows})
                self.assertTrue(check["text_unchanged"])
                assert_uniform_fonts(self, Deck(output).report(RULES)["rows"])

    def test_uniform_box_and_separate_english_box(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        for code in ["ja", "en"]:
            frame = slide.shapes.add_textbox(0, 0, Inches(4), Inches(2)).text_frame
            add_text(frame.paragraphs[0], "Business plan +18%", "en-US", RULES[code])
            add_text(frame.add_paragraph(), "｜", "en-US", RULES[code])
            if code == "ja":
                add_text(frame.add_paragraph(), "年度の計画", "ja-JP", RULES[code])
        rows = make_deck(prs).report(RULES)["rows"]
        assert_uniform_fonts(self, rows)
        titles = [r for r in rows if "Business" in r["text"]]
        self.assertEqual([r["language"] for r in titles], ["ja", "en"])
        self.assertIn("文本框", titles[0]["language_source"])
        self.assertFalse(titles[1]["embedded_latin"])

    def test_each_cell_has_its_own_subject(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        table = slide.shapes.add_table(1, 3, 0, 0, Inches(8), Inches(1)).table
        for i, (label, tag, lang) in enumerate([("收入", "zh-CN", "zh"), ("매출", "ko-KR", "ko"),
                                               ("Revenue", "en-US", "en")]):
            frame = table.cell(0, i).text_frame
            add_text(frame.paragraphs[0], label, tag, RULES[lang])
            add_text(frame.add_paragraph(), "KPI / 2026", "en-US", RULES[lang])
        rows = make_deck(prs).report(RULES)["rows"]
        assert_uniform_fonts(self, rows)
        kpis = [r for r in rows if "KPI" in r["text"]]
        self.assertEqual([r["language"] for r in kpis], ["zh", "ko", "en"])
        self.assertIn("单元格", kpis[0]["language_source"])

    def test_manual_choice_and_undo(self):
        deck = Deck(presentation_bytes(("東京", "AI", "|", "2026"), language="zh-CN"))
        session = Session(deck, "sample.pptx", RULES)
        han, latin, _, _ = session.report()["rows"]
        changed = apply_action(session, {"operation":"language", "ids":[han["id"]], "language":"ja"})
        self.assertTrue(all(r["language"] == "ja" for r in changed["rows"]))
        override = apply_action(session, {"operation":"language", "ids":[latin["id"]], "language":"en"})
        self.assertEqual([r["language"] for r in override["rows"]], ["ja", "en", "ja", "ja"])
        self.assertFalse(override["rows"][1]["embedded_latin"])
        restored = apply_action(session, {"operation":"undo"})
        self.assertEqual(restored["rows"], changed["rows"])

    def test_dominant_cjk_only_affects_followers(self):
        deck = Deck(presentation_bytes(("中文标题", "가", "KPI", "%"), language="zh-CN"))
        self.assertEqual([r["language"] for r in deck.report(RULES)["rows"]], ["zh", "ko", "zh", "zh"])
