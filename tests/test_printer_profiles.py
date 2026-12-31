"""Проверки границ и команд для всех встроенных профилей принтеров."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from bridge_art.geometry import Settings
from bridge_art.gcode import BEGIN, END, command, patch_shutdown
from bridge_art.printing import profiles, export_plan, trusted_base


class PrinterProfileTests(unittest.TestCase):
    def test_kobra_x_uses_stock_start_and_textured_plate(self):
        profile = profiles()['kobra-x']
        self.assertEqual(profile['label'], 'Anycubic Kobra X')
        self.assertEqual((profile['center_x'], profile['center_y']), (130, 130))
        code = trusted_base('kobra-x')
        start, shutdown = code.split('; BRIDGE_ART_INSERT\n')
        self.assertIn('; curr_bed_type = Textured PEI Plate', code)
        self.assertIn('G9111 bedTemp=60 extruderTemp=215\n', start)
        self.assertIn('M140 S60', start)
        self.assertIn('M140 S0', shutdown)
        self.assertIn('M104 S0', shutdown)

    def test_complete_exports_fit_selected_bed_and_use_its_cooling(self):
        pins = [[math.cos(i*math.tau/24), math.sin(i*math.tau/24)] for i in range(24)]
        for key, profile in profiles().items():
            with self.subTest(printer=key), tempfile.TemporaryDirectory() as folder:
                plan = dict(pins=pins, edges=[[0,12],[6,18]], layer_counts=[1,1], parameters={})
                export_plan(Path(folder), plan, dict(printer=key, algorithm='features'))
                code = (Path(folder)/'print.gcode').read_text()
                block = code.split(BEGIN)[1].split(END)[0]
                for line in block.splitlines():
                    cmd, words = command(line)
                    if cmd in ('G0','G1'):
                        for axis, limit in [('X',profile.get('bed_width',256)),('Y',profile.get('bed_depth',256)),('Z',profile.get('max_z',250))]:
                            if axis in words:
                                self.assertGreaterEqual(words[axis], 0)
                                self.assertLessEqual(words[axis], limit)
                if profile.get('fan_channel',1) == -1:
                    self.assertIn('M106 S255', block)
                    self.assertNotIn('M106 P', block)
                    self.assertNotIn('M620', code)
                    self.assertNotIn('M1002', code)
                else:
                    self.assertIn('M106 P1 S255', block)
                report=json.loads((Path(folder)/'report.json').read_text())
                self.assertEqual(report['base_gcode_sha256'],profile['sha256'])
                self.assertGreater(report['base_slicer_estimated_seconds'], 0)
                self.assertGreater(report['rough_total_seconds'], report['base_slicer_estimated_seconds'])
                self.assertIn('физически не проверены', report['physical_validation'])

    def test_small_bed_checks_eyelet_and_shutdown_height(self):
        Settings(center_x=90,center_y=90,bed_width=180,bed_depth=180,hanger=True).validate()
        with self.assertRaises(ValueError):
            Settings(center_x=90,center_y=95,bed_width=180,bed_depth=180,hanger=True).validate()
        with self.assertRaises(ValueError):
            patch_shutdown(['G1 Z181','M104 S0'], 5, max_z=180)
        suffix,_=patch_shutdown(['G1 Z2','M104 S0'], 5, max_z=180)
        self.assertIn('Z5.000',suffix[0])
