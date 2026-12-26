"""Cross-check browser optimization against the independent NumPy evaluator."""
import json
import subprocess
import unittest

import numpy as np

from scripts.blur_comparison import SCALES, blur_disk, measure
from scripts.compare_contrast import WEIGHT, contrast_score
from test_portrait_solver import portrait_target


class BlurFitTests(unittest.TestCase):
    def test_every_added_thread_improves_the_three_scale_score(self):
        for contrast in (False, True):
            with self.subTest(contrast=contrast):
                self.check_fit(contrast)

    def test_gallery_tones_refit_and_keep_original_method(self):
        script = """
          import assert from 'node:assert/strict';
          import { readFileSync } from 'node:fs';
          import { toneTarget } from './bridge_art/static/blur-fit.js';
          import { tones, solveVariant, contrastPreset } from './bridge_art/static/comparison.js';
          const target = Float32Array.from(JSON.parse(readFileSync(0,'utf8')));
          const before = target.slice();
          const uniform = new Float32Array(target.length).fill(0.5);
          const fits = tones.map((preset,i) => {
            assert.equal(preset.id,i);
            const gray = toneTarget(target,preset);
            assert.ok(gray.every(v=>v>=0 && v<=1));
            const field = toneTarget(uniform,preset);
            assert.ok(Math.abs(field[96*192+96]-0.5**preset.gamma)<1e-6);
            const result = solveVariant(target,{...preset,line_limit:12});
            assert.deepEqual(result,solveVariant(gray,{...contrastPreset,line_limit:12}));
            return result.edges;
          });
          assert.equal(new Set(fits.map(edges=>JSON.stringify(edges))).size,3);
          assert.deepEqual(fits[1],solveVariant(target,{...contrastPreset,line_limit:12}).edges);
          assert.deepEqual(target,before);
        """
        subprocess.run(['node', '--input-type=module', '-e', script], check=True,
                       input=json.dumps(portrait_target().ravel().tolist()), text=True)

    def test_signed_contrast_rewards_the_correct_feature_polarity(self):
        target = portrait_target()
        bands = [blur_disk(target, s) for s in (1.5, 6)]
        self.assertAlmostEqual(contrast_score(bands, bands), 100)
        self.assertGreater(contrast_score(bands, [im*.5 for im in bands]),
                           contrast_score(bands, [1-im for im in bands]))

    def check_fit(self, contrast):
        target = portrait_target()
        script = """
          import assert from 'node:assert/strict';
          import { readFileSync } from 'node:fs';
          import { solveBlur, blurObjective } from './bridge_art/static/blur-fit.js';
          import { solveVariant, blurPreset, contrastPreset } from './bridge_art/static/comparison.js';
          const contrast = process.argv[1] === "on";
          const preset = contrast ? contrastPreset : blurPreset;
          const target = Float32Array.from(JSON.parse(readFileSync(0,'utf8')));
          const white = new Float32Array(target.length).fill(1);
          assert.deepEqual(solveVariant(white, preset).edges, []);
          assert.throws(() => solveBlur(target, 801));
          assert.throws(() => solveBlur([NaN]));
          const steps = [];
          const fit = solveBlur(target, 12, (n, score, image, pair, progress) => {
            steps.push({n, score, pair, progress, image: Array.from(image)});
          }, contrast);
          assert.deepEqual(fit, solveVariant(target, {...preset, line_limit:12}));
          const score = blurObjective(target, contrast);
          assert.ok(Math.abs(score(target)-100)<1e-8);
          console.log(JSON.stringify({fit,steps}));
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script, 'on' if contrast else 'off'],
                             input=json.dumps(target.ravel().tolist()), text=True,
                             stdout=subprocess.PIPE, check=True)
        data = json.loads(run.stdout)
        fit = data['fit']
        edges = {tuple(sorted(pair)) for pair in fit['edges']}
        self.assertEqual(len(fit['pins']), 360)
        self.assertEqual(fit['edges'], [step['pair'] for step in data['steps']])
        progress = [step['progress'] for step in data['steps']]
        self.assertTrue(all(0 < p < 1 for p in progress))
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(len(edges), 12)
        self.assertEqual(len(data['steps']), 12)
        self.assertTrue(all(0 <= a < b < 360 and min(b-a, 360-b+a) >= 13 for a, b in edges))
        reference = [(blur_disk(target, s), s, w) for s, w in SCALES]
        previous = fit['metrics']['initial_score']
        for n, step in enumerate(data['steps'], 1):
            self.assertEqual(step['n'], n)
            canvas = np.array(step['image']).reshape(target.shape)
            blurred = [blur_disk(canvas, s) for s, w in SCALES]
            expected = sum(w * measure(a, b)['score'] for (a, _, w), b in zip(reference, blurred))
            if contrast:
                local = contrast_score([a for a, _, _ in reference], blurred)
                expected = (1-WEIGHT)*expected + WEIGHT*local
            self.assertAlmostEqual(expected, step['score'], places=8)
            self.assertGreater(expected, previous)
            previous = expected
        self.assertAlmostEqual(previous, fit['metrics']['final_score'], places=8)
