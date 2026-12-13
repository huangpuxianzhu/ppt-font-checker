from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from font_checker.constants import FILE_TOO_LARGE, MAX_FILE_BYTES
from font_checker.engine import Deck, MAX_UNPACKED_BYTES
from font_checker.server import create_app
from font_checker.task_store import TaskStore
from tests.fixtures import RULES, presentation_bytes


class SizeTests(unittest.TestCase):
    def setUp(self):
        app = create_app()
        self.client = TestClient(app, headers={"X-Session-Token": app.state.token})
        self.params = {"filename": "test.pptx", "rules": json.dumps(RULES)}

    def test_shared_limit(self):
        self.assertEqual(MAX_FILE_BYTES, 300 * 1024**2)
        self.assertEqual(MAX_UNPACKED_BYTES, 500 * 1024**2)
        workspace = Path(__file__).resolve().parents[1] / "extension/workspace.html"
        for html in (self.client.get("/").text, workspace.read_text(encoding="utf-8")):
            self.assertIn('id="max-file-mb">300</span> MB', html)
        self.assertIn("300 MB", FILE_TOO_LARGE)

    def test_server_limits_header_and_stream(self):
        body = presentation_bytes()
        result = self.client.post("/api/open", params=self.params, content=body,
                                  headers={"Content-Length": str(MAX_FILE_BYTES + 1)})
        self.assertEqual(result.status_code, 413)
        self.assertEqual(result.json()["detail"], FILE_TOO_LARGE)
        with patch("font_checker.server.MAX_FILE_BYTES", len(body)):
            result = self.client.post("/api/open", params=self.params, content=body)
            self.assertEqual(result.status_code, 200)
            result = self.client.post("/api/open", params=self.params, content=iter([body, b"x"]))
            self.assertEqual(result.status_code, 413)

    def test_mcp_rejects_oversize_before_read(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"large.pptx"
            path.touch()
            with patch("font_checker.task_store.MAX_FILE_BYTES", 0):
                path.write_bytes(b"x")
                with self.assertRaisesRegex(ValueError, "300 MB"):
                    TaskStore().inspect(str(path), RULES, "zh")

    def test_repeat_export_at_limit_preserves_media(self):
        source = BytesIO(presentation_bytes())
        media = b"media" * 300000
        with ZipFile(source, "a") as archive:
            archive.writestr("ppt/media/sample.bin", media)
        body = source.getvalue()
        with patch("font_checker.engine.MAX_FILE_BYTES", len(body)):
            with self.assertRaisesRegex(ValueError, "300 MB"):
                Deck(body + b"x")
            deck = Deck(body)
            row = deck.report(RULES)["rows"][0]
            for _ in range(2):
                output, check = deck.export(RULES, {row["id"]: {"apply": True}})
                self.assertTrue(check["verified"])
                with ZipFile(BytesIO(output)) as result:
                    self.assertEqual(result.read("ppt/media/sample.bin"), media)
        with patch("font_checker.engine.MAX_UNPACKED_BYTES", len(media)):
            with self.assertRaisesRegex(ValueError, "解压后"):
                Deck(body)
