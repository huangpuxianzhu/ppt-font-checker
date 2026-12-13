import unittest
from io import BytesIO
from pptx import Presentation
from pptx.util import Inches
from font_checker.engine import Deck
from tests.fixtures import RULES, font, presentation_bytes


class NumberFontTests(unittest.TestCase):
    def test_numbers_follow_manual_body_language_correction(self):
        deck=Deck(presentation_bytes(("東京 2026",)))
        rows=deck.report(RULES)["rows"]
        han=next(r for r in rows if not r["numeric"])
        number=next(r for r in rows if r["numeric"])
        actions={han["id"]:{"language":"ja","apply":True},number["id"]:{"apply":True}}
        report=deck.report(RULES,actions)
        self.assertTrue(all(r["expected"]==RULES["ja"] for r in report["rows"]))
        output,_=deck.export(RULES,actions)
        self.assertEqual(Deck(output).report(RULES)["summary"]["mismatch"],0)

    def test_numbers_follow_chinese_body_not_english(self):
        deck=Deck(presentation_bytes(("营业收入 2026 年增长 18%",),language="zh-CN"))
        rows=deck.report(RULES)["rows"]
        numbers=[r for r in rows if r["numeric"]]
        self.assertEqual(len(numbers),2)
        self.assertTrue(all(r["language"]=="zh" and r["expected"]=="Microsoft YaHei" for r in numbers))
        output,_=deck.export(RULES,{r["id"]:{"apply":True} for r in rows})
        after=Deck(output).report(RULES)
        self.assertEqual(after["summary"]["mismatch"],0)

    def test_numeric_only_uses_document_primary_not_run_tag(self):
        for primary in ("zh","ja","ko","en"):
            row=Deck(presentation_bytes(("2026",),language="en-US"),primary).report(RULES)["rows"][0]
            self.assertEqual(row["expected"],RULES[primary])
            self.assertEqual(row["actual"],"Wrong Latin")

    def test_mixed_english_does_not_take_over_dominant_chinese(self):
        rows=Deck(presentation_bytes(("本季度营业收入持续稳定增长 KPI 2026",),language="zh-CN")).report(RULES)["rows"]
        self.assertEqual(next(r for r in rows if r["numeric"])["expected"],RULES["zh"])
        self.assertEqual(next(r for r in rows if "KPI" in r["text"])["expected"],RULES["zh"])

    def test_japanese_and_korean_numbers_follow_body(self):
        for text,tag,language in [("売上は 120 億円です","ja-JP","ja"),("한국 매출 120 증가","ko-KR","ko")]:
            numbers=[r for r in Deck(presentation_bytes((text,),language=tag)).report(RULES)["rows"] if r["numeric"]]
            self.assertTrue(numbers)
            self.assertTrue(all(r["expected"]==RULES[language] for r in numbers))

    def test_numeric_paragraph_follows_textbox(self):
        prs=Presentation();slide=prs.slides.add_slide(prs.slide_layouts[6]);shape=slide.shapes.add_textbox(Inches(1),Inches(1),Inches(6),Inches(3))
        run=shape.text_frame.paragraphs[0].add_run();run.text="売上の推移";font(run,lang="ja-JP")
        run=shape.text_frame.add_paragraph().add_run();run.text="2026";font(run,lang="en-US")
        stream=BytesIO();prs.save(stream)
        row=next(r for r in Deck(stream.getvalue(),"zh").report(RULES)["rows"] if r["numeric"])
        self.assertEqual(row["expected"],RULES["ja"])

    def test_numeric_cell_follows_table(self):
        prs=Presentation();slide=prs.slides.add_slide(prs.slide_layouts[6]);table=slide.shapes.add_table(2,1,Inches(1),Inches(1),Inches(6),Inches(3)).table
        for cell,text,tag in [(table.cell(0,0),"매출 증가","ko-KR"),(table.cell(1,0),"120","en-US")]:
            run=cell.text_frame.paragraphs[0].add_run();run.text=text;font(run,lang=tag)
        stream=BytesIO();prs.save(stream)
        row=next(r for r in Deck(stream.getvalue(),"zh").report(RULES)["rows"] if r["numeric"])
        self.assertEqual(row["expected"],RULES["ko"])

    def test_full_width_numbers_use_east_asian_font_slot(self):
        row=Deck(presentation_bytes(("２０２６",)),"zh").report(RULES)["rows"][0]
        self.assertEqual(row["actual"],"Wrong East")
        self.assertEqual(row["expected"],RULES["zh"])

    def test_percent_and_sign_follow_numeric_body(self):
        rows=Deck(presentation_bytes(("收入增长 +18%",),language="zh-CN")).report(RULES)["rows"]
        row=next(r for r in rows if r["numeric"])
        self.assertEqual(row["text"],"+18%")
        self.assertEqual(row["expected"],RULES["zh"])
