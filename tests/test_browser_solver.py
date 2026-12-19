"""Compare the browser solver against the independent NumPy implementation."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import ImageFilter

from algorithms.coverage import chord_bank, fit
from bridge_art.portrait import render
from test_portrait_solver import portrait_target


class BrowserSolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.target = portrait_target()
        process = subprocess.run(['node', 'scripts/browser_solver_fixture.mjs'],
            input=json.dumps(dict(gray=cls.target.ravel().tolist(), line_limit=800)),
            text=True, capture_output=True, check=True)
        cls.browser = json.loads(process.stdout)

    def test_subpixel_geometry_matches_python_bank(self):
        bank = chord_bank(96, 240)
        self.assertEqual(self.browser['pairs'], bank.pairs.tolist())
        area = np.add.reduceat(bank.coverage, bank.starts[:-1])
        np.testing.assert_allclose(self.browser['areas'], area, rtol=2e-6)

    def test_chord_selection_matches_reference_for_same_objective(self):
        for solved in self.browser['output']:
            with self.subTest(algorithm=solved['algorithm']):
                desired = np.array(solved['desired'], dtype=np.float32)
                weights = np.array(solved['weights'], dtype=np.float32)
                with patch('algorithms.coverage.portrait_objective', return_value=(desired, weights, weights > 0)):
                    reference = fit(self.target, 240, 800)
                # Float64 updates can choose different near-tied chords than
                # NumPy's float32 raster. Compare independently reconstructed
                # objective error, allowing 1% at this symmetric fixture.
                canvas = np.zeros(96 * 96)
                bank = chord_bank(96, 240)
                rows = {tuple(edge): i for i, edge in enumerate(bank.pairs.tolist())}
                for edge in solved['edges']:
                    i = rows[tuple(edge)]
                    section = slice(bank.starts[i], bank.starts[i + 1])
                    px, cv = bank.pixels[section], bank.coverage[section].astype(float)
                    canvas[px] += (1 - canvas[px]) * cv
                actual_error = float(np.sum(weights * (desired - canvas) ** 2))
                self.assertAlmostEqual(actual_error, solved['metrics']['final_weighted_error'], delta=.001)
                self.assertLessEqual(actual_error, reference['metrics']['final_weighted_error'] * 1.01)
                actual = {tuple(edge) for edge in solved['edges']}
                self.assertEqual(len(actual), len(solved['edges']))
                self.assertLessEqual(solved['metrics']['final_weighted_error'], solved['metrics']['greedy_weighted_error'] + .001)

    def test_browser_features_retain_weak_mouth(self):
        solved = self.browser['output'][0]
        with tempfile.TemporaryDirectory() as folder:
            physical = render(solved['pins'], solved['edges'], Path(folder)/'preview.png', background='white')
        aperture = physical.crop((60, 60, 900, 900)).convert('L').resize((192, 192))
        image = np.asarray(aperture.filter(ImageFilter.GaussianBlur(1)), dtype=np.float32) / 255
        self.assertGreater(float(image[110:120, 102:120].mean() - image[139:146, 84:112].mean()), .15)


if __name__ == '__main__':
    unittest.main()
