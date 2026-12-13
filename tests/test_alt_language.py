import unittest

from lxml import etree as ET

from font_checker.engine import Deck, NS, q
from tests.fixtures import assert_uniform_fonts, RULES, patch_xml, presentation_bytes


def sample(text, alternate, tag="en-US", theme=False, inherited=False):
    def edit(root):
        run = root.find(".//a:r", NS)
        props = run.find("a:rPr", NS)
        if theme:
            props.find("a:ea", NS).set("typeface", "+mn-ea")
        if inherited:
            para = ET.Element(q("a:pPr"))
            run.getparent().insert(0, para)
            props = ET.SubElement(para, q("a:defRPr"))
        props.set("altLang", alternate)
    return Deck(patch_xml(presentation_bytes((text,), language=tag), "ppt/slides/slide1.xml", edit))


class AlternateLanguageTests(unittest.TestCase):
    def test_east_asian_alternates_for_unmarked_han(self):
        for alternate, expected in [("zh-CN", "zh"), ("ja-JP", "ja"), ("ko-KR", "ko")]:
            for tag in ("en-US", None):
                with self.subTest(alternate=alternate, tag=tag):
                    row = sample("模型", alternate, tag).report(RULES)["rows"][0]
                    self.assertEqual(row["language"], expected)
                    self.assertEqual(row["status"], "mismatch")
                    self.assertIn(alternate, row["language_source"])

    def test_primary_and_context_have_priority(self):
        for text, main, expected in [("東京","ja-JP","ja"), ("東京の天気","en-US","ja"),
                                     ("韓國 서울","en-US","ko"), ("模型","zh-CN","zh")]:
            alt = "ja-JP" if main=="zh-CN" else "zh-CN"
            rows = sample(text, alt, main).report(RULES)["rows"]
            self.assertTrue(all(row["language"] == expected for row in rows))

    def test_inherit_paragraph_alt(self):
        row = sample("接口", "zh-CN", inherited=True).report(RULES)["rows"][0]
        self.assertEqual(row["language"],"zh")
        self.assertIn("备用语言",row["language_source"])

    def test_unrelated_alt_and_icons_stay_unresolved(self):
        self.assertEqual(sample("東京","fr-FR").report(RULES)["rows"][0]["status"],"review")
        for mark in ("✓","◎","△"):
            row = sample(mark,"zh-CN").report(RULES)["rows"][0]
            self.assertFalse(row["editable"])
            self.assertEqual(row["status"],"review")

    def test_mixed_content_and_round_trip(self):
        deck = sample("東京市場 | Q 2026", "ja-JP")
        rows = deck.report(RULES)["rows"]
        for row in rows:
            self.assertEqual(row["language"], "ja")
        out, result = deck.export(RULES, {r["id"]:{"apply":True} for r in rows})
        self.assertTrue(result["verified"])
        assert_uniform_fonts(self, Deck(out).report(RULES)["rows"])

    def test_traditional_chinese_theme(self):
        deck = sample("模型", "zh-TW", theme=True)
        fonts = deck.xml("ppt/theme/theme1.xml").findall("a:themeElements/a:fontScheme/a:minorFont/a:font", NS)
        expected = next(f.get("typeface") for f in fonts if f.get("script")=="Hant")
        self.assertEqual(deck.report(RULES)["rows"][0]["actual"], expected)

    def test_explicit_language_survives_export(self):
        deck = sample("東京","zh-CN")
        row = deck.report(RULES)["rows"][0]
        out, _ = deck.export(RULES, {row["id"]:{"language":"ja","apply":True}})
        after = Deck(out).report(RULES)["rows"][0]
        self.assertEqual((after["language"],after["status"]),("ja","ok"))
