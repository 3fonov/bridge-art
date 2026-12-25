"""The shipped WebAssembly runtime must produce byte-identical printer files."""
import json
import math
import subprocess
import unittest

from bridge_art.browser_export import export
from bridge_art.printing import profiles


class BrowserExportTests(unittest.TestCase):
    def test_self_hosted_wasm_matches_native_for_every_printer_without_network(self):
        pins = [[math.cos(i*math.tau/240), math.sin(i*math.tau/240)] for i in range(240)]
        payload = dict(pins=pins, edges=[[0, 120], [15, 135], [120, 45], [45, 180]],
                       parameters=dict(algorithm='features', printer='x1c',
                                       bridge_speed=31, bridge_temperature=212, retract=.65))
        process = subprocess.run(['node', 'scripts/browser_export_fixture.mjs'],
                                 input=json.dumps(payload), text=True, capture_output=True, check=True)
        wasm = json.loads(process.stdout)
        for printer in profiles():
            with self.subTest(printer=printer):
                payload['parameters']['printer'] = printer
                native = json.loads(export(payload))
                self.assertEqual(wasm[printer]['code'], native['code'])
                self.assertEqual(wasm[printer]['plan'], native['plan'])
                self.assertEqual(wasm[printer]['report'], native['report'])
                self.assertEqual(wasm[printer]['result'], native['result'])


if __name__ == '__main__':
    unittest.main()
