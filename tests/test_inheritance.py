import unittest
from io import BytesIO
from zipfile import ZipFile
from copy import deepcopy
from lxml import etree as ET
from pptx import Presentation
from font_checker.engine import Deck, NS, q
from tests.fixtures import RULES, presentation_bytes, patch_xml

SLIDE="ppt/slides/slide1.xml"


class InheritanceAndCoverageTests(unittest.TestCase):
    def test_layout_placeholder_font(self):
        prs=Presentation();slide=prs.slides.add_slide(prs.slide_layouts[0]);slide.shapes.title.text="Title"
        prs.slide_layouts[0].placeholders[0].text_frame.paragraphs[0].font.name="Layout Font"
        stream=BytesIO();prs.save(stream)
        row=Deck(stream.getvalue()).report(RULES)["rows"][0]
        self.assertEqual(row["actual"],"Layout Font")
        self.assertIn("占位符",row["font_source"])

    def test_manual_han_language_survives_export(self):
        deck=Deck(presentation_bytes(("東京",)))
        row=deck.report(RULES)["rows"][0]
        output,_=deck.export(RULES,{row["id"]:{"language":"ja","apply":True}})
        reopened=Deck(output).report(RULES)["rows"][0]
        self.assertEqual(reopened["language"],"ja")
        self.assertEqual(reopened["status"],"ok")

    def test_japanese_phrase_merged(self):
        rows=Deck(presentation_bytes(("日本市場の成長を確認します。",),language="ja-JP")).report(RULES)["rows"]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["language"],"ja")

    def test_bullets_are_reported(self):
        def edit(root):
            paragraph=root.find(".//a:p",NS)
            props=ET.Element(q("a:pPr"));ET.SubElement(props,q("a:buChar")).set("char","•");paragraph.insert(0,props)
        result=Deck(patch_xml(presentation_bytes(),SLIDE,edit)).report(RULES)
        self.assertTrue(any("项目符号" in item["reason"] for item in result["coverage"]))

    def test_graphic_frame_is_reported_and_preserved(self):
        def edit(root):
            tree=root.find("p:cSld/p:spTree",NS);frame=ET.SubElement(tree,q("p:graphicFrame"));graphic=ET.SubElement(frame,q("a:graphic"));ET.SubElement(graphic,q("a:graphicData")).set("uri","http://schemas.openxmlformats.org/drawingml/2006/chart")
        data=patch_xml(presentation_bytes(),SLIDE,edit)
        deck=Deck(data);result=deck.report(RULES)
        self.assertTrue(any("SmartArt" in item["reason"] for item in result["coverage"]))
        actions={row["id"]:{"apply":True} for row in result["rows"]}
        output,_=deck.export(RULES,actions)
        self.assertEqual(ET.tostring(deck.xml(SLIDE).find(".//p:graphicFrame",NS)),ET.tostring(Deck(output).xml(SLIDE).find(".//p:graphicFrame",NS)))

    def test_master_standalone_text_is_coverage_warning(self):
        data=presentation_bytes();deck=Deck(data);shape=deepcopy(deck.xml(SLIDE).find("p:cSld/p:spTree/p:sp",NS))
        data=patch_xml(data,"ppt/slideMasters/slideMaster1.xml",lambda root:root.find("p:cSld/p:spTree",NS).append(shape))
        self.assertTrue(any(row["object_name"]=="母版" for row in Deck(data).report(RULES)["coverage"]))

    def test_symbol_font_not_mistaken_for_english(self):
        def edit(root):root.find(".//a:r/a:rPr/a:latin",NS).set("typeface","Wingdings")
        deck=Deck(patch_xml(presentation_bytes(),SLIDE,edit))
        row=deck.report(RULES)["rows"][0]
        self.assertEqual(row["status"],"review")
        self.assertFalse(row["fixable"])
        self.assertFalse(row["editable"])

    def test_font_aliases(self):
        def edit(root):root.find(".//a:r/a:rPr/a:ea",NS).set("typeface","微软雅黑")
        row=Deck(patch_xml(presentation_bytes(("中文",),language="zh-CN"),SLIDE,edit)).report(RULES)["rows"][0]
        self.assertEqual(row["status"],"ok")

    def test_zero_text_does_not_claim_pass(self):
        prs=Presentation();prs.slides.add_slide(prs.slide_layouts[6]);stream=BytesIO();prs.save(stream)
        result=Deck(stream.getvalue()).report(RULES)
        self.assertIn("未发现",result["summary"]["verdict"])

    def test_dtd_is_rejected(self):
        out=BytesIO()
        with ZipFile(BytesIO(presentation_bytes())) as src,ZipFile(out,"w") as dst:
            for item in src.infolist():
                raw=src.read(item.filename)
                if item.filename==SLIDE:
                    raw=raw.replace(b"?>",b'?>\n<!DOCTYPE p:sld [<!ENTITY x "x">]>',1)
                dst.writestr(item,raw)
        with self.assertRaises(ValueError):Deck(out.getvalue())
