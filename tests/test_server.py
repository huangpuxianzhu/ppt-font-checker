import csv
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from fastapi.testclient import TestClient
from font_checker.server import create_app
from font_checker.engine import Deck
from tests.fixtures import RULES, presentation_bytes


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app();self.client=TestClient(self.app)
        self.client.headers["X-Session-Token"]=self.app.state.token

    def open(self, data=None):
        response=self.client.post("/api/open",params={"filename":"测试.pptx","rules":json.dumps(RULES),"primary":"zh"},content=data or presentation_bytes())
        self.assertEqual(response.status_code,200,response.text)
        payload=response.json();return payload["session_id"],payload

    def action(self,id_,operation,ids=None,**extra):
        return self.client.post(f"/api/sessions/{id_}/actions",json={"operation":operation,"ids":ids or [],**extra})

    def test_full_check_apply_undo_export(self):
        id_,data=self.open();row=data["rows"][0]
        self.assertEqual(data["summary"]["mismatch"],1)
        response=self.action(id_,"apply",[row["id"]]);self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["summary"]["fixed"],1)
        exported=self.client.post(f"/api/sessions/{id_}/export")
        self.assertEqual(exported.status_code,200)
        verification=json.loads(unquote(exported.headers["X-Verification"]))
        self.assertTrue(verification["text_unchanged"])
        self.assertEqual(Deck(exported.content).report(RULES)["rows"][0]["actual"],"Arial")
        reverted=self.action(id_,"undo").json()
        self.assertEqual(reverted["summary"]["fixed"],0)
        self.assertEqual(reverted["summary"]["mismatch"],1)

    def test_ambiguous_language_requires_confirmation(self):
        id_,payload=self.open(presentation_bytes(("東京",)))
        row=payload["rows"][0]
        self.assertEqual(self.action(id_,"apply",[row["id"]]).status_code,400)
        result=self.action(id_,"language",[row["id"]],language="ja")
        self.assertEqual(result.json()["rows"][0]["expected"],"Meiryo")
        self.assertEqual(self.action(id_,"apply",[row["id"]]).status_code,200)

    def test_apply_all_skips_review_and_retained(self):
        id_,payload=self.open(presentation_bytes(("Hello", "東京", "World")))
        retained=payload["rows"][0]["id"]
        self.action(id_,"retain",[retained])
        result=self.action(id_,"apply_all").json()
        self.assertEqual(result["summary"]["fixed"],1)
        self.assertEqual(result["summary"]["retained"],1)
        self.assertEqual(result["summary"]["review"],1)

    def test_failed_batch_is_atomic(self):
        id_,payload=self.open(presentation_bytes(("Hello", "東京")))
        ids=[r["id"] for r in payload["rows"]]
        self.assertEqual(self.action(id_,"apply",ids).status_code,400)
        result=self.client.get(f"/api/sessions/{id_}").json()
        self.assertEqual(result["summary"]["fixed"],0)
        self.assertFalse(result["can_undo"])

    def test_report_utf8_bom_and_formula_escaping(self):
        id_,payload=self.open(presentation_bytes(("=SUM(A1)",)))
        response=self.client.get(f"/api/sessions/{id_}/report")
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        rows=list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertTrue(rows[1][3].startswith("'="))

    def test_csv_reports_skipped_and_both_fonts(self):
        from tests.test_skip_mixed import sample
        id_, _ = self.open(sample())
        response = self.client.get(f"/api/sessions/{id_}/report")
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        number = next(r for r in rows if r["文字"] == "120")
        self.assertEqual(number["状态"], "已跳过")
        self.assertEqual(number["主体字体"], "微软雅黑")
        self.assertEqual(number["当前字体"], "Arial")
        self.assertEqual(number["片段字体类型"], "西文")
        self.assertEqual(number["目标字体"], "")

    def test_token_origin_and_host_guards(self):
        client=TestClient(self.app)
        self.assertEqual(client.post("/api/shutdown").status_code,403)
        self.assertEqual(self.client.post("/api/shutdown",headers={"Origin":"https://example.com"}).status_code,403)
        self.assertEqual(client.get("/",headers={"Host":"evil.example"}).status_code,403)
        self.assertEqual(self.client.get("/").status_code,200)
        self.assertEqual(self.client.get("/static/app.js").status_code,200)
        self.assertEqual(self.client.get("/static/nope.js").status_code,404)

    def test_session_delete_and_bad_file(self):
        id_,_=self.open()
        self.client.delete(f"/api/sessions/{id_}")
        self.assertEqual(self.client.get(f"/api/sessions/{id_}").status_code,404)
        result=self.client.post("/api/open",params={"filename":"bad.pptx","rules":json.dumps(RULES)},content=b"bad")
        self.assertEqual(result.status_code,400)

    def test_preferences_survive_new_server_and_port(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"preferences.json"
            app=create_app(path);client=TestClient(app)
            client.headers["X-Session-Token"]=app.state.token
            response=client.post("/api/open",params={"filename":"test.pptx","rules":json.dumps(RULES),"primary":"ja"},content=presentation_bytes())
            self.assertEqual(response.status_code,200)
            restarted=create_app(path);other=TestClient(restarted)
            other.headers["X-Session-Token"]=restarted.state.token
            saved=other.get("/api/preferences").json()
            self.assertEqual(saved,{"rules":RULES,"primary":"ja"})


if __name__ == "__main__":unittest.main()
