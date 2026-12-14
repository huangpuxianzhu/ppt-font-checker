from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from lxml import etree as ET
from pptx import Presentation
from pptx.util import Inches

from font_checker.engine import NS, q
from font_checker.mcp_server import inspect_page_numbers
from font_checker.page_numbers import inspect_bytes
from font_checker.server import create_app
from tests.fixtures import RULES, patch_xml


def numbered_deck(texts, start=1):
    prs = Presentation()
    prs._element.set("firstSlideNum", str(start))
    for value in texts:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        if not value:
            continue
        shapes = slide.shapes
        if value == "group":
            shapes = shapes.add_group_shape().shapes
        shape = shapes.add_textbox(Inches(8), Inches(3 if value == "body" else 7), Inches(1.8), Inches(.3))
        shape.text = str(len(prs.slides)) if value in ("group","body") else value
        if value == "auto":
            run = shape._element.find(".//a:r", NS)
            run.tag = q("a:fld")
            run.set("type","slidenum")
            run.find(q("a:t")).text = "999"
        if value == "hidden":
            slide._element.set("show", "false")
            shape.text = f"Page {len(prs.slides)}"
    data = BytesIO()
    prs.save(data)
    return data.getvalue()


class PageNumberTests(unittest.TestCase):
    def test_default_template_is_not_numbering(self):
        rows = inspect_bytes(numbered_deck(["", "body", "2026", "营业额 4", "120 / 512"]))["items"]
        self.assertEqual([r["status"] for r in rows], ["missing"]*4 + ["review"])

    def test_manual_numbers_and_mismatch(self):
        report = inspect_bytes(numbered_deck(["01","第 2 页","3 / 8","Page 4 of 8","– 5 –","group","９","hidden"]))
        self.assertEqual((report["present"],report["review"],report["missing"]),(7,1,0))
        self.assertTrue(report["items"][-1]["hidden"])
        self.assertEqual(report["items"][6]["value"], "９")

    def test_auto_ignores_field_cache_and_uses_first_number(self):
        rows = inspect_bytes(numbered_deck(["auto","1","auto"],0))["items"]
        self.assertEqual([row["value"] for row in rows],["0","1","2"])

    def test_hidden_off_slide_and_empty_placeholder(self):
        def edit(root):
            shape = root.find(".//p:sp", NS)
            shape.find("p:nvSpPr/p:cNvPr", NS).set("hidden","1")
            extra = deepcopy(shape)
            extra.find("p:nvSpPr/p:cNvPr", NS).set("hidden","0")
            extra.find(".//a:off",NS).set("x","-9000000")
            shape.getparent().append(extra)
            empty = deepcopy(shape)
            empty.find("p:nvSpPr/p:cNvPr", NS).set("hidden","0")
            ET.SubElement(empty.find("p:nvSpPr/p:nvPr", NS), q("p:ph"), type="sldNum")
            empty.find("p:txBody", NS).clear()
            shape.getparent().append(empty)
        data = patch_xml(numbered_deck(["auto"]), "ppt/slides/slide1.xml", edit)
        self.assertEqual(inspect_bytes(data)["missing"],1)

    def test_inherited_field_only_when_visible(self):
        def add_field(root):
            shape = root.xpath('.//p:sp[.//p:ph[@type="sldNum"]]', namespaces=NS)[0]
            ph = shape.find(".//p:ph", NS)
            ph.getparent().remove(ph)
        for part in ["ppt/slideMasters/slideMaster1.xml","ppt/slideLayouts/slideLayout7.xml"]:
            data = patch_xml(numbered_deck(["",""]),part, add_field)
            data = patch_xml(data,"ppt/slides/slide2.xml",lambda root:root.set("showMasterSp","0"))
            rows = inspect_bytes(data)["items"]
            self.assertEqual([r["status"] for r in rows],["present","missing"])

    def test_api_independent_and_shared(self):
        app = create_app()
        file = numbered_deck(["","2","auto","6"])
        params = {"filename":"test.pptx"}
        with TestClient(app) as client:
            self.assertEqual(client.post("/api/page-numbers",params=params,content=file).status_code,403)
            client.headers["X-Session-Token"] = app.state.token
            with patch("font_checker.engine.Deck._collect",side_effect=AssertionError):
                check = client.post("/api/page-numbers",params=params,content=file).json()
            self.assertEqual(len(app.state.sessions),0)
            self.assertEqual((check["present"],check["missing"],check["review"]),(2,1,1))
            original = client.post("/api/open",params=dict(params,rules=json.dumps(RULES)),content=file).json()
            self.assertEqual(original["page_numbers"],check)
            self.assertEqual(client.post("/api/page-numbers",params=params,content=file).json(),check)
            self.assertIn(original["session_id"],app.state.sessions)
            with patch("font_checker.server.MAX_FILE_BYTES",len(file)-1):
                self.assertEqual(client.post("/api/page-numbers",params=params,content=file).status_code,413)

    def test_mcp_filtered_pages_read_only(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"demo.pptx"
            data = numbered_deck(["", "auto", "", "4"])
            path.write_bytes(data)
            result = inspect_page_numbers(str(path),status="missing",limit=1)
            self.assertEqual(result["next_offset"],1)
            self.assertEqual(result["total_matching"],2)
            self.assertEqual(result["items"][0]["number"],1)
            self.assertEqual(path.read_bytes(),data)
            self.assertEqual(list(Path(root).iterdir()),[path])
