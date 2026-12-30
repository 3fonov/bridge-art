"""The web host only serves code and trusted printer assets, never images/jobs."""
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from bridge_art.web import create_app, RUNTIME_FILES
from bridge_art.printing import profiles


class WebTests(unittest.TestCase):
    def setUp(self):
        self.context = TestClient(create_app())
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def test_browser_config_and_runtime(self):
        config = self.client.get('/api/config').json()
        self.assertTrue(config['base_ready'])
        self.assertEqual(config['computation'], 'browser')
        runtime = Path(__file__).parents[1] / 'bridge_art' / 'static' / 'vendor' / 'pyodide'
        self.assertEqual(config['export_sizes']['runtime'], sum(
            (runtime / f).stat().st_size for f in ('pyodide.asm.wasm', 'python_stdlib.zip')))
        for filename in RUNTIME_FILES:
            response = self.client.get('/runtime/' + filename)
            self.assertEqual(response.status_code, 200)
            compile(response.text, filename, 'exec')
        for filename in ('solver-worker.js', 'export-worker.js', 'solver.js', 'render.js',
                         'comparison.js', 'portrait-methods.js', 'blur-fit.js', 'weighted-fit.js',
                         'vendor/pyodide/pyodide.mjs', 'vendor/pyodide/python_stdlib.zip'):
            response = self.client.get('/' + filename)
            self.assertEqual(response.status_code, 200, filename)
            self.assertGreater(len(response.content), 100)
        wasm = self.client.get('/vendor/pyodide/pyodide.asm.wasm')
        self.assertEqual(wasm.content[:4], b'\x00asm')
        self.assertEqual(wasm.headers['content-type'], 'application/wasm')

    def test_all_printer_bases_have_registered_checksum(self):
        sizes = self.client.get('/api/config').json()['export_sizes']
        for profile in profiles().values():
            response = self.client.get('/data/' + profile['filename'])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(hashlib.sha256(response.content).hexdigest(), profile['sha256'])
            self.assertEqual(sizes[profile['filename']], len(response.content))
        self.assertTrue(self.client.get('/data/hanger-outline.json').json())

    def test_photo_and_job_endpoints_are_removed(self):
        for url in ('/api/variants', '/api/jobs', '/api/jobs/a/exports'):
            self.assertEqual(self.client.post(url, content=b'photo').status_code, 405)
        for url in ('/runtime/web.py', '/runtime/../web.py', '/data/../web.py', '/api/jobs/a'):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_public_host_requires_configuration_and_same_origin(self):
        site = 'https://bridge-art.ru'
        alias = 'https://bridge-art.trifonov.studio'
        self.assertEqual(self.client.get(site + '/api/config').status_code, 400)
        with patch.dict('os.environ', {'BRIDGE_ART_ALLOWED_HOSTS': 'bridge-art.trifonov.studio,bridge-art.ru'}):
            app = create_app()
        with TestClient(app, base_url=site) as client:
            self.assertTrue(client.get('/api/config').json()['base_ready'])
            self.assertEqual(client.get(alias + '/api/config', headers={'origin': alias}).status_code, 200)
            self.assertEqual(client.get('/api/config', headers={'origin': alias}).status_code, 403)
            self.assertEqual(client.get('/api/config', headers={'origin': site}).status_code, 200)
            self.assertEqual(client.get('/api/config', headers={'origin': 'https://evil.example'}).status_code, 403)
            self.assertEqual(client.get('https://evil.example/api/config').status_code, 400)


if __name__ == '__main__':
    unittest.main()
