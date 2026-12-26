"""Public synthetic fixtures only. The four local photographs stay outside Git."""
import json
import subprocess
import unittest

import numpy as np

from scripts.portrait_score import PORTRAITS, score
from test_portrait_solver import portrait_target


class PortraitComparisonTests(unittest.TestCase):
    def test_face_centred_and_fills_ninety_percent(self):
        for portrait in PORTRAITS:
            x, y, right, bottom = portrait.crop
            self.assertEqual(right-x, bottom-y)
            self.assertAlmostEqual((portrait.chin-portrait.forehead)/(right-x), .9, delta=.005)
            self.assertLessEqual(abs(right+x-2*portrait.center_x), 1)
            self.assertLessEqual(abs(y+bottom-portrait.forehead-portrait.chin), 1)

    def test_score_rewards_position_and_contrast(self):
        target = portrait_target()
        boxes = [(56, 70, 87, 100), (100, 70, 135, 100),
                 (82, 90, 110, 125), (72, 125, 125, 152)]
        self.assertAlmostEqual(score(target, target, boxes)['score'], 100)
        shifted = score(target, np.roll(target, 10, axis=1), boxes)
        faded = score(target, .7 + target * .3, boxes)
        for result in (shifted, faded):
            self.assertLess(result['score'], 90)
            self.assertLess(result['features'], 90)
        self.assertAlmostEqual(score(target, 1-target, boxes)['contours'], 0)

    def test_new_methods_are_distinct_bounded_and_repeatable(self):
        # Exercise the same entry point as the gallery with a small chord budget.
        program = """
          import { comparisons, solveVariant } from './bridge_art/static/comparison.js';
          import { solvePortrait } from './bridge_art/static/portrait-methods.js';
          import assert from 'node:assert/strict';
          import { readFileSync } from 'node:fs';
          const gray = Float32Array.from(JSON.parse(readFileSync(0,'utf8')));
          const white = new Float32Array(gray.length).fill(1);
          assert.equal(comparisons.length, 8);
          assert.throws(() => solvePortrait(gray, 'unknown'));
          assert.throws(() => solvePortrait(gray, 'focus', 801));
          assert.throws(() => solvePortrait([0], 'focus'));
          for (const preset of comparisons.slice(3)) {
            const params = {...preset, line_limit: 75};
            assert.deepEqual(solveVariant(white, params).edges, []);
            const result = solveVariant(gray, params);
            assert.deepEqual(result, solveVariant(gray, params));
            console.log(JSON.stringify(result));
          }
        """
        run = subprocess.run(['node', '--input-type=module', '-e', program],
                             input=json.dumps(portrait_target().ravel().tolist()),
                             text=True, stdout=subprocess.PIPE, check=True)
        methods = set()
        for line in run.stdout.splitlines():
            result = json.loads(line)
            self.assertEqual(len(result['pins']), 360)
            edges = frozenset(tuple(sorted(edge)) for edge in result['edges'])
            self.assertEqual(len(edges), len(result['edges']))
            self.assertEqual(len(edges), result['metrics']['line_count'])
            self.assertTrue(0 < len(edges) <= 75)
            self.assertTrue(all(0 <= a < b < 360 and min(b-a, 360-b+a) >= 13 for a, b in edges))
            methods.add(edges)
        self.assertEqual(len(methods), 5)
