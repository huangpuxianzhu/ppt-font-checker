from contextlib import asynccontextmanager
from io import BytesIO
import base64
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from font_checker.constants import EXTENSION_ID, EXTENSION_ORIGIN
from font_checker.native_host import read_message, write_message, handle_message
from font_checker.server import create_app
from font_checker.task_store import TaskStore
from font_checker.engine import Deck
from tests.fixtures import RULES, presentation_bytes

ROOT=Path(__file__).resolve().parents[1]


class ExtensionTests(unittest.TestCase):
    def test_extension_identity_and_least_permissions(self):
        manifest=json.loads((ROOT/'extension/manifest.json').read_text())
        digest=hashlib.sha256(base64.b64decode(manifest['key'])).hexdigest()[:32]
        self.assertEqual(''.join(chr(ord('a')+int(n,16)) for n in digest),EXTENSION_ID)
        self.assertEqual(manifest['permissions'],['nativeMessaging'])
        self.assertEqual(manifest['host_permissions'],['http://127.0.0.1/*'])
        self.assertNotIn('content_scripts',manifest)

    def test_extension_origin_requires_token(self):
        app=create_app();client=TestClient(app)
        origin={'Origin':EXTENSION_ORIGIN}
        self.assertEqual(client.get('/api/health',headers=origin).status_code,403)
        response=client.get('/api/health',headers={**origin,'X-Session-Token':app.state.token})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Access-Control-Allow-Origin'],EXTENSION_ORIGIN)
        self.assertEqual(client.get('/api/health',headers={'Origin':'chrome-extension://'+'a'*32,'X-Session-Token':app.state.token}).status_code,403)
        self.assertEqual(client.options('/api/open',headers={**origin,'Access-Control-Request-Method':'POST'}).status_code,204)

    def test_native_protocol_roundtrip_and_rejection(self):
        stream=BytesIO();write_message(stream,{'type':'ping','text':'中文'})
        self.assertEqual(read_message(BytesIO(stream.getvalue())),{'type':'ping','text':'中文'})
        self.assertIsNone(read_message(BytesIO()))
        for payload in (b'\x01',struct.pack('=I',1024*1024+1),struct.pack('=I',2)+b'[]'):
            with self.assertRaises(ValueError):read_message(BytesIO(payload))
        with self.assertRaises(ValueError):handle_message({'type':'execute','command':'ignored'})

    def test_native_subprocess_has_clean_stdout(self):
        stream=BytesIO();write_message(stream,{'type':'ping'})
        result=subprocess.run([sys.executable,'-m','font_checker.bridge',EXTENSION_ORIGIN+'/'],input=stream.getvalue(),capture_output=True,cwd=ROOT,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        response=read_message(BytesIO(result.stdout))
        self.assertEqual(response['application'],'ppt-font-checker')
        self.assertTrue(response['ok'])

    def test_extension_ui_is_shared(self):
        self.assertEqual((ROOT/'extension/app.js').read_bytes(),(ROOT/'font_checker/static/app.js').read_bytes())
        html=(ROOT/'extension/workspace.html').read_text()
        self.assertIn('src="bridge.js"',html)
        self.assertNotIn('/static/',html)


class PersistentTaskTests(unittest.TestCase):
    def test_resume_and_unique_exports(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'source.pptx';original=presentation_bytes();path.write_bytes(original)
            store=TaskStore(Path(directory)/'tasks');task=store.inspect(str(path),RULES,'zh')['task_id']
            store.update(task,'apply_all')
            resumed=TaskStore(Path(directory)/'tasks')
            self.assertEqual(resumed.read(task)['summary']['fixed'],1)
            first=resumed.export(task);second=resumed.export(task)
            self.assertNotEqual(first['output_path'],second['output_path'])
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(Deck(Path(first['output_path']).read_bytes()).report(RULES)['summary']['mismatch'],0)
            self.assertEqual(resumed.update(task,'undo')['summary']['fixed'],0)

    def test_invalid_task_and_atomic_batch(self):
        with TemporaryDirectory() as directory:
            store=TaskStore(Path(directory)/'tasks')
            with self.assertRaises(ValueError):store.read('../outside')
            path=Path(directory)/'source.pptx';path.write_bytes(presentation_bytes(('Hello','東京')))
            task=store.inspect(str(path),RULES,'zh')['task_id'];items=store.read(task)['items']
            with self.assertRaises(ValueError):store.update(task,'apply',[r['id'] for r in items])
            self.assertFalse(store.read(task)['can_undo'])
            with self.assertRaises(ValueError):store.read(task,limit=101)


class MCPProtocolTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def connect(self, home):
        environment={**os.environ,'PPT_FONT_CHECKER_HOME':str(home)}
        params=StdioServerParameters(command=sys.executable,args=['-m','font_checker.bridge','--mcp'],env=environment,cwd=str(ROOT))
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                yield client

    def payload(self,result):
        self.assertFalse(result.isError, result.content)
        return result.structuredContent or json.loads(result.content[0].text)

    async def test_stdio_discovery_fix_resume_and_export(self):
        with TemporaryDirectory() as directory:
            home=Path(directory)/'appdata';path=Path(directory)/'source.pptx'
            original=presentation_bytes(('中文 120',),language='zh-CN');path.write_bytes(original)
            async with self.connect(home) as client:
                listing=await client.list_tools()
                self.assertEqual({tool.name for tool in listing.tools},{'get_font_settings','inspect_page_numbers','inspect_fonts','read_font_issues','update_font_items','fix_all_fonts','undo_font_changes','export_font_pptx'})
                inspected=self.payload(await client.call_tool('inspect_fonts',{'input_path':str(path),'fonts':RULES}))
                task=inspected['task_id']
                page=self.payload(await client.call_tool('read_font_issues',{'task_id':task,'limit':1}))
                self.assertIsNotNone(page['next_offset'])
                invalid=await client.call_tool('update_font_items',{'task_id':task,'operation':'apply','item_ids':['unknown']})
                self.assertTrue(invalid.isError)
                fixed=self.payload(await client.call_tool('fix_all_fonts',{'task_id':task}))
                self.assertEqual(fixed['summary']['mismatch'],0)
                undo=self.payload(await client.call_tool('undo_font_changes',{'task_id':task}))
                self.assertGreater(undo['summary']['mismatch'],0)
                self.payload(await client.call_tool('fix_all_fonts',{'task_id':task}))
            async with self.connect(home) as client:
                resumed=self.payload(await client.call_tool('read_font_issues',{'task_id':task,'status':'skipped'}))
                numeric=next(row for row in resumed['items'] if row['numeric'])
                self.assertEqual(numeric['body_font'],RULES['zh'])
                exported=self.payload(await client.call_tool('export_font_pptx',{'task_id':task}))
                self.assertTrue(exported['verification']['verified'])
                self.assertEqual(Deck(Path(exported['output_path']).read_bytes()).report(RULES)['summary']['mismatch'],0)
                self.assertEqual(path.read_bytes(),original)

    async def test_mcp_can_use_or_override_ui_defaults(self):
        from font_checker.font_settings import empty_settings
        with TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / 'example.pptx'
            path.write_bytes(presentation_bytes())
            settings = empty_settings()
            settings['en'] = {'default':'Example Sans', 'options':['Example Sans']}
            (home/'fonts.json').write_text(json.dumps(settings))
            (home/'preferences.json').write_text(json.dumps({'rules':RULES}))
            async with self.connect(home) as client:
                args = {'input_path':str(path)}
                settings_info = self.payload(await client.call_tool('get_font_settings', {}))
                self.assertTrue(settings_info['ready'])
                self.assertEqual(settings_info['effective_defaults'], {**RULES, 'en':'Example Sans'})
                implicit = self.payload(await client.call_tool('inspect_fonts', args))
                partial = self.payload(await client.call_tool('inspect_fonts', {**args,'fonts':{'zh':'SimSun'}}))
                explicit = self.payload(await client.call_tool('inspect_fonts', {**args,'fonts':RULES}))
                self.assertEqual(implicit['rules'], {**RULES, 'en':'Example Sans'})
                self.assertEqual(partial['rules'], {**RULES, 'zh':'SimSun', 'en':'Example Sans'})
                self.assertEqual(explicit['rules'], RULES)

    async def test_ambiguous_han_not_auto_fixed(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'source.pptx';path.write_bytes(presentation_bytes(('東京',)))
            async with self.connect(Path(directory)/'data') as client:
                task=self.payload(await client.call_tool('inspect_fonts',{'input_path':str(path),'fonts':RULES}))['task_id']
                result=self.payload(await client.call_tool('fix_all_fonts',{'task_id':task}))
                self.assertFalse(result['changed'])
                row=self.payload(await client.call_tool('read_font_issues',{'task_id':task}))['items'][0]
                self.payload(await client.call_tool('update_font_items',{'task_id':task,'operation':'language','item_ids':[row['id']],'language':'ja'}))
                fixed=self.payload(await client.call_tool('fix_all_fonts',{'task_id':task}))
                self.assertEqual(fixed['summary']['fixed'],1)


class InstallerTests(unittest.TestCase):
    def test_mac_registration_is_scoped_to_own_host(self):
        from font_checker.install import install_chrome
        with TemporaryDirectory() as directory:
            home=Path(directory);binary=home/'PPTFontCheckerBridge';binary.write_text('test')
            with patch.dict(os.environ,{'PPT_FONT_CHECKER_HOME':str(home/'appdata')}), patch('pathlib.Path.home',return_value=home), patch.object(sys,'platform','darwin'), patch.object(sys,'frozen',True,create=True), patch.object(sys,'executable',str(binary)):
                result=install_chrome()
            manifest=json.loads(Path(result['manifest_path']).read_text())
            self.assertEqual(manifest['allowed_origins'],[EXTENSION_ORIGIN+'/'])
            self.assertEqual(manifest['path'],str(binary.resolve()))
            expected = home / 'Library/Application Support/Google/Chrome/NativeMessagingHosts/com.ppt_font_checker.host.json'
            self.assertEqual(Path(result['manifest_path']), expected)
            config=json.loads(Path(result['mcp_config_path']).read_text())
            self.assertEqual(config['mcpServers']['ppt-font-checker']['args'],['--mcp'])
