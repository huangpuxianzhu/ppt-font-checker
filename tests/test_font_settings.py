import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from font_checker.constants import EXTENSION_ORIGIN
from font_checker.font_settings import empty_settings, default_rules
from font_checker.server import create_app
from tests.fixtures import RULES, presentation_bytes


def client_for(folder):
    app = create_app(folder / 'preferences.json')
    return TestClient(app, headers={'X-Session-Token': app.state.token, 'Origin': EXTENSION_ORIGIN})


class FontSettingsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.client = client_for(self.folder)
        self.settings = empty_settings()
        self.settings['zh'] = {'default':'自定义字体', 'options':['自定义字体']}

    def test_migration_persistence_and_override(self):
        self.assertEqual(self.client.get('/api/fonts').json()['fonts'], empty_settings())
        self.assertEqual(self.client.post('/api/fonts', json=self.settings).status_code, 200)
        other = client_for(self.folder)
        response = other.post('/api/open', params={'filename':'demo.pptx', 'rules':json.dumps(RULES)}, content=presentation_bytes())
        self.assertEqual(response.json()['rules'], RULES)
        self.assertEqual(default_rules(self.folder), {**RULES, 'zh':'自定义字体'})
        self.assertEqual(client_for(self.folder).get('/api/fonts').json()['fonts'], self.settings)
        self.assertEqual(self.client.post('/api/fonts', json=empty_settings()).status_code, 200)
        self.assertEqual(default_rules(self.folder), RULES)

    def test_explicit_defaults_without_any_check(self):
        with self.assertRaises(ValueError):
            default_rules(self.folder)
        for item in self.settings.values():
            item['default'] = 'Arial'
        self.assertEqual(self.client.post('/api/fonts', json=self.settings).status_code, 200)
        self.assertEqual(default_rules(self.folder), dict.fromkeys(RULES, 'Arial'))

    def test_invalid_settings_do_not_replace_saved_file(self):
        self.client.post('/api/fonts', json=self.settings)
        for name in (' ', '+mn-lt', ' +mj-ea', 'a\nb', 'X'*101, ' aRIAl ', '自定义字体', 123):
            bad = empty_settings()
            bad['en']['options'] = ['自定义字体', name]
            self.assertEqual(self.client.post('/api/fonts', json=bad).status_code, 400)
        bad = empty_settings()
        bad['ko']['default'] = 'missing'
        self.assertEqual(self.client.post('/api/fonts', json=bad).status_code, 400)
        self.assertEqual(self.client.post('/api/fonts', json={}).status_code, 400)
        self.assertEqual(self.client.get('/api/fonts').json()['fonts'], self.settings)

    def test_save_failure_and_access_control(self):
        with patch('font_checker.server.save_json', side_effect=PermissionError):
            self.assertEqual(self.client.post('/api/fonts', json=self.settings).status_code, 500)
        self.assertEqual(self.client.get('/api/fonts').json()['fonts'], empty_settings())
        for header in [{'X-Session-Token':'wrong'}, {'Origin':'https://example.test'}]:
            self.assertEqual(self.client.post('/api/fonts', json=self.settings, headers=header).status_code, 403)

    def test_preserve_session_when_saving(self):
        result = self.client.post('/api/open', params={'filename':'demo.pptx','rules':json.dumps(RULES)}, content=presentation_bytes()).json()
        url = '/api/sessions/' + result['session_id']
        self.client.post(url+'/actions', json={'operation':'apply_all'})
        self.client.post('/api/fonts', json=self.settings)
        session = self.client.get(url).json()
        self.assertEqual(session['rules'], RULES)
        self.assertTrue(session['can_undo'])
