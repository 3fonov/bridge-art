"""Public gallery contracts on synthetic inputs, without personal photographs."""
import json
import subprocess
import unittest

import numpy as np

from scripts.blur_comparison import DISK, blur_disk
from test_portrait_solver import portrait_target


class SpecializedModesTests(unittest.TestCase):
    def test_portrait_score_on_real_thread_coverage(self):
        script = """
          import assert from 'node:assert/strict';
          import { readFileSync } from 'node:fs';
          import { portraitTones, solveVariant } from './bridge_art/static/comparison.js';
          const gray = Float32Array.from(JSON.parse(readFileSync(0,'utf8')));
          const before = gray.slice(), steps = [];
          const plans = portraitTones.map((preset,i) => {
            assert.equal(preset.id,i);
            const fit = solveVariant(gray, {...preset,line_limit:10}, (n,score,canvas,pair) => {
              if(i===1) steps.push({score, image:Array.from(canvas), pair});
            });
            assert.equal(fit.metrics.algorithm,'portrait');
            assert.equal(fit.edges.length,10);
            return fit.edges;
          });
          assert.equal(new Set(plans.map(p=>JSON.stringify(p))).size,3);
          assert.deepEqual(plans[1],steps.map(s=>s.pair));
          assert.deepEqual(before,gray);
          console.log(JSON.stringify(steps));
        """
        target = portrait_target()
        result = subprocess.run(['node', '--input-type=module', '-e', script], check=True,
                                input=json.dumps(target.ravel().tolist()), text=True,
                                stdout=subprocess.PIPE)
        gray = (target.astype(float)**1.2).astype(np.float32)
        fine, broad = (blur_disk(gray, s) for s in (1.15, 8))
        sd = np.sqrt(np.maximum(0, blur_disk(fine**2, 8) - blur_disk(fine, 8)**2))
        boost = 2*np.minimum(1, .1/(sd+.02))*(fine-broad)
        y, x = np.ogrid[:192, :192]
        weights = DISK * (1 + 22*np.exp(-((x-95.5)**2+(y-95.5)**2)/(2*33**2)))
        previous = -np.inf
        for step in json.loads(result.stdout):
            canvas = np.asarray(step['image']).reshape(192, 192)
            f, b = (blur_disk(canvas, s) for s in (1.15, 8))
            loss = (f-fine-.4*boost)**2 + (f-b-(fine-broad)-boost)**2
            score = 100*(1-np.sqrt(np.average(loss, weights=weights)))
            self.assertAlmostEqual(score, step['score'], places=7)
            self.assertGreater(score, previous)
            previous = score

    def test_geometric_symmetry_progress_and_physical_limits(self):
        script = """
          import assert from 'node:assert/strict';
          import { geometryTones, solveVariant } from './bridge_art/static/comparison.js';
          const white = new Float32Array(192**2).fill(1);
          const triangle = white.map((v,p) => {
            const x=p%192, y=p/192|0;
            return y<152 && Math.abs(x-95.5)<(y-20)*.5 ? 0 : 1;
          });
          const mirror = ([a,b]) => [(360-a)%360,(360-b)%360].sort((a,b)=>a-b).join();
          const plans = geometryTones.map((preset,i) => {
            assert.equal(preset.id,i);
            assert.deepEqual(solveVariant(white,preset).edges,[]);
            const live = [];
            let progress = 0;
            const fit = solveVariant(triangle,{...preset,line_limit:51},
              (n,score,canvas,pair,fraction)=>{
                live.push(pair);
                assert.equal(n,live.length);
                assert.ok(fraction>=progress && fraction<1);
                progress=fraction;
              });
            assert.equal(fit.metrics.algorithm,'geometry');
            assert.ok(fit.metrics.mirrored);
            assert.deepEqual(live,fit.edges);
            const keys = new Set(live.map(e=>e.join()));
            assert.ok(keys.size>0 && keys.size<=51 && keys.size===live.length);
            for(const [a,b] of live) {
              assert.ok(0<=a && a<b && b<360 && Math.min(b-a,360-b+a)>=13);
              assert.ok(keys.has(mirror([a,b])));
            }
            return fit.edges;
          });
          assert.equal(new Set(plans.map(p=>JSON.stringify(p))).size,3);
          const inverted = triangle.map(v=>1-v);
          assert.deepEqual(solveVariant(inverted,{...geometryTones[0],line_limit:51}).edges,plans[0]);
          const left = triangle.map((v,p)=>p%192<96?v:1);
          const asym = solveVariant(left,{...geometryTones[1],line_limit:9});
          assert.ok(!asym.metrics.mirrored && asym.edges.length>0);
          assert.ok(asym.edges.some(e=>!asym.edges.some(other=>other.join()===mirror(e))));
          const small = white.map((v,p)=>+(Math.abs(p%192-95.5)>10 || Math.abs((p/192|0)-95.5)>10));
          assert.ok(solveVariant(small,geometryTones[0]).edges.length>0);
          assert.throws(()=>solveVariant([NaN],geometryTones[0]),RangeError);
        """
        subprocess.run(['node', '--input-type=module', '-e', script], check=True)
