"""Regression checks at the gallery/solver seam; no private photo fixture."""
import unittest
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from bridge_art.web_pipeline import solve_target
from algorithms.coverage import chord_bank
from bridge_art.portrait import render


def portrait_target():
    image = Image.new('L', (192, 192), 245)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 60, 32, 165), fill=25)  # competing dark background
    draw.ellipse((38, 14, 156, 174), fill=215)
    draw.pieslice((38, 14, 156, 120), 180, 360, fill=45)
    draw.ellipse((58, 77, 84, 93), fill=55)
    draw.ellipse((104, 77, 130, 93), fill=55)
    draw.line((93, 94, 87, 121, 99, 123), fill=140, width=3)
    draw.arc((76, 124, 120, 147), 5, 170, fill=105, width=4)
    return np.asarray(image, dtype=np.float32) / 255


class PortraitSolverTests(unittest.TestCase):
    def test_weak_mouth_survives_a_dark_background_in_physical_preview(self):
        result = solve_target(portrait_target(), dict(algorithm='features', line_limit=800, density=.85))
        with tempfile.TemporaryDirectory() as folder:
            physical = render(result['pins'], result['edges'], Path(folder)/'preview.png', background='white')
        aperture = physical.crop((60,60,900,900)).convert('L').resize((192,192))
        image = np.asarray(aperture.filter(ImageFilter.GaussianBlur(1)), dtype=np.float32) / 255
        cheek = image[110:120,102:120].mean()
        mouth = image[139:146,84:112].mean()
        # The former 160-line gallery gave only .072 contrast on this fixture;
        # the dark surround swallowed the weaker facial feature.
        self.assertGreater(float(cheek - mouth), .15)

    def test_subpixel_chord_area_matches_physical_width(self):
        bank = chord_bank(64, 64)
        area = np.add.reduceat(bank.coverage, bank.starts[:-1])
        np.testing.assert_allclose(area, bank.lengths * (.3 / 140 * 63), rtol=1e-6)
        # Rotating a chord by 90 degrees must not change its physical area.
        rows = {tuple(edge): i for i, edge in enumerate(bank.pairs.tolist())}
        a, b = rows[(0, 25)], rows[(16, 41)]
        self.assertAlmostEqual(float(area[a]), float(area[b]), places=5)
        self.assertFalse(bank.coverage.flags.writeable)

    def test_refitting_reduces_error_without_duplicate_or_invalid_chords(self):
        target = portrait_target()
        for algorithm in ('features', 'tonal', 'multiscale'):
            with self.subTest(algorithm=algorithm):
                result = solve_target(target, dict(algorithm=algorithm, line_limit=220, density=.85))
                edges, metrics = result['edges'], result['metrics']
                canonical = {tuple(sorted(edge)) for edge in edges}
                self.assertEqual(len(edges), len(canonical))
                self.assertLessEqual(len(edges), 220)
                self.assertTrue(all(0 <= a < 240 and 0 <= b < 240 and a != b for a, b in edges))
                self.assertLessEqual(metrics['final_weighted_error'], metrics['greedy_weighted_error'] + .001)
                self.assertLess(metrics['greedy_weighted_error'], metrics['initial_weighted_error'])

    def test_white_and_invalid_targets(self):
        from algorithms import features, tonal, multiscale
        for solver in (features.solve, tonal.solve, multiscale.solve):
            with self.subTest(solver=solver.__module__):
                self.assertEqual(solver(np.ones((64,64)))['edges'], [])
                for bad in (np.full((64,64),np.nan), np.zeros((12,12)), np.ones((64,32)), np.full((64,64),1.1)):
                    with self.assertRaises(ValueError): solver(bad)

    def test_gallery_and_selected_result_have_identical_chords(self):
        target = portrait_target()
        for algorithm in ('features', 'tonal', 'multiscale'):
            params = dict(algorithm=algorithm, line_limit=400, density=.85)
            with self.subTest(algorithm=algorithm):
                gallery = solve_target(target, params, draft=True)
                selected = solve_target(target, params)
                self.assertEqual(gallery['pins'], selected['pins'])
                self.assertEqual(gallery['edges'], selected['edges'])
                self.assertGreater(len(gallery['edges']), 160)


if __name__ == '__main__':
    unittest.main()
