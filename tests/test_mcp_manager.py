import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from font_checker import mcp_manager as manager
from font_checker.runtime import bridge_command
from font_checker.server import create_app


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"PPT_FONT_CHECKER_HOME": str(self.root/"data"),
                                                 "CODEX_HOME": str(self.root/"codex")}))
        self.files = {key: manager.Client(key, self.root/name, True) for key, name in [
            ("codex", "config.toml"), ("claude", "claude_desktop_config.json"), ("cursor", "mcp.json")]}
        self.enterContext(patch.object(manager, "clients", return_value=self.files))

    def info(self, key):
        return next(x for x in manager.overview()["clients"] if x["id"] == key)

    def change(self, key, action):
        return manager.change(key, action, self.info(key)["revision"])

    def test_codex_keeps_other_services_comments_and_secret(self):
        path = self.files["codex"].path
        before = b'# my comment\nmodel="x"\n[mcp_servers.ppt-translator]\ncommand="other"\n[mcp_servers.ppt-translator.env]\nPRIVATE="secret-string"\n'
        path.write_bytes(before)
        self.assertNotIn("secret-string", json.dumps(manager.overview()))
        backup = Path(self.change("codex", "register")["backup"])
        self.assertEqual(backup.read_bytes(), before)
        if os.name != 'nt':
            self.assertEqual(backup.stat().st_mode & 0o077, 0)
        self.assertIn("# my comment", path.read_text())
        self.assertEqual(self.info("codex")["status"], "registered")
        self.assertEqual(tomllib.loads(path.read_text())["mcp_servers"][manager.NAME], manager.local_entry())
        self.change("codex", "remove")
        self.assertEqual(tomllib.loads(path.read_text()), tomllib.loads(before.decode()))

    def test_json_round_trip(self):
        for key in ["cursor", "claude"]:
            path = self.files[key].path
            data = {"theme":"青色", "mcpServers":{"other":{"command":"custom","args":["--help"]}}}
            path.write_text(json.dumps(data), "utf-8")
            self.change(key,"register")
            self.assertEqual(self.info(key)["actions"], ["remove"])
            self.change(key,"remove")
            self.assertEqual(json.loads(path.read_bytes()),data)

    def test_new_file_snippets(self):
        view = manager.overview()
        self.assertIn("inspect_fonts", view["prompt"])
        for key, parse in [("codex", tomllib.loads), ("cursor", json.loads)]:
            client = self.files[key]
            self.assertFalse(client.path.exists())
            self.assertIsNone(self.change(key, "register")["backup"])
            self.assertEqual(parse(client.path.read_text("utf-8")), parse(view["toml" if key=="codex" else "config"]))

    def test_stale_or_concurrent_edits(self):
        snapshot = self.info("cursor")
        path = self.files["cursor"].path
        path.write_text('{"new":1}')
        with self.assertRaises(ValueError):
            manager.change("cursor", "register", snapshot["revision"])
        self.assertEqual(path.read_text(),'{"new":1}')
        self.assertFalse(list(self.root.glob("*.bak")))

    def test_custom_and_broken_settings_are_untouched(self):
        for key, raw in [("cursor",'{"mcpServers":{"ppt-font-checker":{"command":"custom"}}}'),
                         ("cursor",'{"mcpServers":null}'), ("cursor",'{"a":1,"a":2}'),
                         ("claude",'[1,2]'), ("codex","[bad"), ("codex",'mcp_servers=1'),
                         ("codex",'[mcp_servers.ppt-font-checker]\nurl="http://localhost"')]:
            path = self.files[key].path
            path.write_text(raw)
            self.assertEqual(self.info(key)["actions"], [])
            for action in ["register", "remove", "update"]:
                with self.assertRaises(ValueError):
                    manager.change(key, action, self.info(key).get("revision", ""))
            self.assertEqual(path.read_text(), raw)

    def test_missing_client_and_bridge(self):
        self.files["cursor"] = manager.Client("Cursor", self.files["cursor"].path, False)
        self.assertEqual(self.info("cursor")["status"], "missing")
        self.assertEqual(self.info("cursor")["actions"], [])
        with patch.object(manager, "local_entry", return_value=None):
            self.assertEqual(self.info("codex")["actions"], [])
            self.assertFalse(manager.overview()["available"])

    def test_update_preserves_disabled_and_extra_options(self):
        path = self.files["codex"].path
        path.write_text(tomllib_to_config(self.root / "old/PPTFontCheckerBridge"),"utf-8")
        self.assertEqual(self.info("codex")["status"],"different")
        self.change("codex","update")
        item = tomllib.loads(path.read_text("utf-8"))["mcp_servers"][manager.NAME]
        self.assertEqual(item["command"],manager.local_entry()["command"])
        self.assertEqual(item["startup_timeout_sec"],60)
        self.assertEqual(self.info("codex")["status"],"disabled")

    def test_session_authentication_and_fixed_targets(self):
        app = create_app()
        with TestClient(app) as api:
            for method, route in [("GET","/api/mcp"), ("POST","/api/mcp/test"), ("POST","/api/mcp/clients/codex")]:
                self.assertEqual(api.request(method,route).status_code,403)
            api.headers["X-Session-Token"] = app.state.token
            view = api.get("/api/mcp").json()
            body = {"operation":"register","revision":view["clients"][0]["revision"]}
            url = "/api/mcp/clients/"
            self.assertEqual(api.post(url+"other", json=body).status_code,400)
            self.assertEqual(api.post(url+"codex", json={**body,"path":"/tmp/other"}).status_code,400)
            self.assertEqual(api.post(url+"codex", json=body).status_code,200)
            self.assertEqual(api.post(url+"codex", json=body).status_code,400)

    def test_stdio_probe_only_starts_bundled_command(self):
        self.files["cursor"].path.write_text('{"mcpServers":{"ppt-font-checker":{"command":"never-run"}}}')
        self.assertEqual(set(manager.test_connection()["tools"]),manager.TOOLS)


def tomllib_to_config(command):
    return ('[mcp_servers.ppt-font-checker]\ncommand='+json.dumps(str(command))+
            '\nargs=["--mcp"]\nenabled=false\nstartup_timeout_sec=60\n')


class PathTests(unittest.TestCase):
    def test_packaged_bridge_selection(self):
        root = Path.cwd().resolve()
        for platform, desktop, bridge in [
            ("darwin","PPTFontChecker.app/Contents/MacOS/PPTFontChecker","PPTFontCheckerBridge"),
            ("win32","PPTFontChecker/PPTFontChecker.exe","PPTFontCheckerBridge.exe")]:
            expected = root/"PPTFontCheckerBridge"/bridge
            for exe in [root/desktop,expected]:
                with patch.object(sys,"frozen",True,create=True), patch.object(sys,"platform",platform), patch.object(sys,"executable",str(exe)):
                    self.assertEqual(bridge_command(),[str(expected)])

    def test_windows_config_locations(self):
        root = Path.cwd().resolve()
        with patch.object(sys,"platform","win32"), patch.object(Path,"home",return_value=root), patch.dict(
                os.environ, {"APPDATA":str(root/"roaming"),"CODEX_HOME":str(root/"custom")}):
            paths = manager.clients()
            self.assertEqual(paths["claude"].path,root/"roaming/Claude/claude_desktop_config.json")
            self.assertEqual(paths["cursor"].path,root/".cursor/mcp.json")
            self.assertEqual(paths["codex"].path,root/"custom/config.toml")
