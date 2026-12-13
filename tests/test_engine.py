import unittest
from io import BytesIO
from zipfile import ZipFile
from lxml import etree as ET
from pptx import Presentation
from font_checker.engine import Deck, NS, q, split_text, validate_rules
from tests.fixtures import assert_uniform_fonts, RULES, presentation_bytes, patch_xml

SLIDE = "ppt/slides/slide1.xml"


class FontEngineTests(unittest.TestCase):
    def test_four_languages_split_and_numbers(self):
        pieces = split_text("中文 English 123 日本語テスト 한국어", "中文 English 123 日本語テスト 한국어", None, "zh")
        self.assertEqual("".join(p["text"] for p in pieces), "中文 English 123 日本語テスト 한국어")
        self.assertEqual({p["language"] for p in pieces}, {None, "en", "ja", "ko"})
        self.assertTrue(any(p["suggested_language"] == "zh" for p in pieces))

    def test_ambiguous_han_stays_review(self):
        deck = Deck(presentation_bytes(("東京",)), "ja")
        row = deck.report(RULES)["rows"][0]
        self.assertEqual(row["status"], "review")
        self.assertIsNone(row["language"])
        self.assertEqual(row["suggested_language"], "ja")
        confirmed = deck.report(RULES, {row["id"]: {"language": "ja"}})["rows"][0]
        self.assertEqual(confirmed["expected"], "Meiryo")
        self.assertTrue(confirmed["fixable"])

    def test_han_uses_explicit_language(self):
        for tag, lang in [("zh-CN", "zh"), ("ja-JP", "ja"), ("ko-KR", "ko")]:
            row = Deck(presentation_bytes(("東京",), language=tag)).report(RULES)["rows"][0]
            self.assertEqual(row["language"], lang)

    def test_direct_east_asian_not_latin(self):
        row = Deck(presentation_bytes(("中文",), language="zh-CN")).report(RULES)["rows"][0]
        self.assertEqual(row["actual"], "Wrong East")

    def test_mixed_run_selected_only_and_styles_preserved(self):
        original = presentation_bytes(("中文 English 日本語テスト 한국어",), language="zh-CN")
        deck = Deck(original)
        rows = deck.report(RULES)["rows"]
        chosen = next(row for row in rows if "English" in row["text"])
        output, verification = deck.export(RULES, {chosen["id"]: {"apply": True}})
        self.assertTrue(verification["verified"])
        after = Deck(output).report(RULES)
        self.assertEqual(next(r for r in after["rows"] if "English" in r["text"])["actual"], RULES["zh"])
        self.assertTrue(all(r["actual"] == "Wrong East" for r in after["rows"] if "English" not in r["text"]))
        with ZipFile(BytesIO(original)) as before_zip, ZipFile(BytesIO(output)) as after_zip:
            self.assertEqual(before_zip.namelist(), after_zip.namelist())
            for name in before_zip.namelist():
                if name != SLIDE:
                    self.assertEqual(before_zip.read(name), after_zip.read(name), name)
            tree = ET.fromstring(after_zip.read(SLIDE))
            props = tree.xpath("//a:r/a:rPr", namespaces=NS)
            self.assertTrue(all(p.get("sz") == "2000" and p.get("b") == "1" for p in props))
            self.assertTrue(all(p.find("a:solidFill/a:srgbClr", NS).get("val") == "123456" for p in props))
        self.assertEqual(len(Presentation(BytesIO(output)).slides), 1)

    def test_multiple_runs_do_not_shift_target_indexes(self):
        deck = Deck(presentation_bytes(("ABC 中文", " DEF 中文", " GHI 中文"), language="zh-CN"))
        rows = deck.report(RULES)["rows"]
        actions = {r["id"]: {"apply": True} for r in rows}
        output, _ = deck.export(RULES, actions)
        assert_uniform_fonts(self, Deck(output).report(RULES)["rows"])

    def test_group_and_table_locations(self):
        group = Deck(presentation_bytes(grouped=True)).report(RULES)["rows"][0]
        cell = Deck(presentation_bytes(table=True)).report(RULES)["rows"][0]
        self.assertIn(" / ", group["object_name"])
        self.assertIn("R1C1", cell["location"])
        deck = Deck(presentation_bytes(table=True))
        row = deck.report(RULES)["rows"][0]
        output, _ = deck.export(RULES, {row["id"]: {"apply": True}})
        self.assertEqual(Deck(output).report(RULES)["rows"][0]["actual"], "Arial")

    def test_paragraph_inheritance(self):
        def edit(tree):
            run = tree.find(".//a:r", NS)
            props = run.find("a:rPr", NS)
            props.remove(props.find("a:latin", NS))
            pp = ET.Element(q("a:pPr")); default=ET.SubElement(pp,q("a:defRPr")); ET.SubElement(default,q("a:latin")).set("typeface","Paragraph Font")
            run.getparent().insert(0,pp)
        row = Deck(patch_xml(presentation_bytes(), SLIDE, edit)).report(RULES)["rows"][0]
        self.assertEqual(row["actual"], "Paragraph Font")
        self.assertEqual(row["font_source"], "段落默认")

    def test_theme_latin_resolution(self):
        def edit(tree):
            tree.find(".//a:r/a:rPr/a:latin",NS).set("typeface","+mn-lt")
        data=patch_xml(presentation_bytes(),SLIDE,edit)
        deck=Deck(data)
        expected=deck.xml("ppt/theme/theme1.xml").find("a:themeElements/a:fontScheme/a:minorFont/a:latin",NS).get("typeface")
        self.assertEqual(deck.report(RULES)["rows"][0]["actual"],expected)

    def test_theme_east_asian_language_mapping(self):
        def edit(tree): tree.find(".//a:r/a:rPr/a:ea",NS).set("typeface","+mn-ea")
        for tag, script in [("zh-CN","Hans"),("zh-TW","Hant"),("ja-JP","Jpan"),("ko-KR","Hang")]:
            deck=Deck(patch_xml(presentation_bytes(("東京",),language=tag),SLIDE,edit))
            fonts=deck.xml("ppt/theme/theme1.xml").findall("a:themeElements/a:fontScheme/a:minorFont/a:font",NS)
            expected=next(f.get("typeface") for f in fonts if f.get("script")==script)
            self.assertEqual(deck.report(RULES)["rows"][0]["actual"],expected)

    def test_master_inheritance(self):
        def edit(tree):
            props=tree.find(".//a:r/a:rPr",NS);props.remove(props.find("a:latin",NS))
        deck=Deck(patch_xml(presentation_bytes(),SLIDE,edit))
        row=deck.report(RULES)["rows"][0]
        self.assertTrue(row["actual"])
        self.assertIn("母版",row["font_source"])

    def test_unknown_font_not_passed_and_explicit_repair(self):
        def edit(tree):
            props=tree.find(".//a:r/a:rPr",NS);props.remove(props.find("a:latin",NS))
        deck=Deck(patch_xml(presentation_bytes(table=True),SLIDE,edit))
        row=deck.report(RULES)["rows"][0]
        self.assertEqual(row["status"],"review")
        self.assertFalse(row["fixable"])
        action={row["id"]:{"language":"en","apply":True}}
        output,_=deck.export(RULES,action)
        self.assertEqual(Deck(output).report(RULES)["rows"][0]["actual"],"Arial")

    def test_retain_does_not_change_file(self):
        original=presentation_bytes();deck=Deck(original);row=deck.report(RULES)["rows"][0]
        actions={row["id"]:{"retain":True}}
        output,verification=deck.export(RULES,actions)
        self.assertEqual(verification["retained"],1)
        self.assertEqual(verification["changed_segments"],0)
        with ZipFile(BytesIO(original)) as a,ZipFile(BytesIO(output)) as b:
            self.assertTrue(all(a.read(name)==b.read(name) for name in a.namelist()))

    def test_fields_and_symbols_cannot_auto_fix(self):
        def edit(tree):
            run=tree.find(".//a:r",NS);run.tag=q("a:fld");run.set("id","{123}");run.set("type","slidenum")
        row=Deck(patch_xml(presentation_bytes(),SLIDE,edit)).report(RULES)["rows"][0]
        self.assertFalse(row["fixable"])
        self.assertEqual(row["status"],"review")
        deck=Deck(presentation_bytes(("★",)))
        row=deck.report(RULES)["rows"][0]
        with self.assertRaises(ValueError):deck.export(RULES,{row["id"]:{"language":"en","apply":True}})

    def test_hidden_slide_included(self):
        data=patch_xml(presentation_bytes(),SLIDE,lambda t:t.set("show","0"))
        result=Deck(data).report(RULES)
        self.assertTrue(result["slides"][0]["hidden"])
        self.assertTrue(result["rows"])

    def test_hyperlink_survives_splitting_and_font_order(self):
        def edit(tree):
            props=tree.find(".//a:r/a:rPr",NS);link=ET.SubElement(props,q("a:hlinkClick"));link.set(q("r:id"),"rId99")
        deck=Deck(patch_xml(presentation_bytes(("中文 English",),language="zh-CN"),SLIDE,edit))
        row=next(r for r in deck.report(RULES)["rows"] if "English" in r["text"])
        output,_=deck.export(RULES,{row["id"]:{"apply":True}})
        root=Deck(output).xml(SLIDE)
        for props in root.findall(".//a:r/a:rPr",NS):
            self.assertEqual(props.find("a:hlinkClick",NS).get(q("r:id")),"rId99")
            self.assertGreater(list(props).index(props.find("a:hlinkClick",NS)),list(props).index(props.find("a:ea",NS)))

    def test_invalid_zip_and_rules(self):
        with self.assertRaises(ValueError):Deck(b"not a zip")
        with self.assertRaises(ValueError):validate_rules({"zh":"test"})
        with self.assertRaises(ValueError):validate_rules({**RULES,"en":"+mn-lt"})

    def test_no_change_export_still_opens(self):
        deck=Deck(presentation_bytes());data,_=deck.export(RULES,{})
        self.assertEqual(len(Presentation(BytesIO(data)).slides),1)


if __name__ == "__main__": unittest.main()
