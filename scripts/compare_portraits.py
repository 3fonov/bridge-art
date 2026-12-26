"""Run from the repo root with python -m scripts.compare_portraits."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from PIL import Image

from bridge_art.image_gcode import validate_chords
from bridge_art.layers import schedule_layers
from bridge_art.portrait import render, preview_svg
from bridge_art.printing import export_plan
from .portrait_score import PORTRAITS, score
from .portrait_report import report


def export_render(item, out):
    pins, edges = item['pins'], item['edges']
    validate_chords(pins, edges)
    unique = {tuple(sorted(pair)) for pair in edges}
    if (len(pins) != 360 or len(edges) > 800 or len(unique) != len(edges)
            or any(min(b-a, 360-b+a) < 13 for a, b in unique)):
        raise ValueError('Invalid portrait geometry')
    layers = schedule_layers(pins, edges)
    folder = out / item['key'] / item.get('style', item['algorithm'])
    folder.mkdir(parents=True, exist_ok=True)
    plan = dict(schema=2, variant=item['algorithm'], pins=pins,
                edges=[edge for layer in layers for edge in layer],
                layer_counts=list(map(len, layers)), solver_metrics=item['metrics'],
                parameters={k: item[k] for k in ('algorithm', 'brightness', 'contrast', 'density',
                                                 'line_limit', 'style', 'gamma', 'detail') if k in item})
    # Validate exactly these edges with the production export path. Keep only the plan.
    with tempfile.TemporaryDirectory() as temp:
        export_plan(Path(temp), plan, {'printer': 'x1c'})
    (folder/'plan.json').write_text(json.dumps(plan, ensure_ascii=False))
    (folder/'preview.svg').write_text(preview_svg(pins, edges))
    raster = render(pins, edges, folder/'preview.png', background='white')
    aperture = raster.crop((60, 60, 900, 900)).convert('L').resize((192, 192), Image.Resampling.LANCZOS)
    length = sum(math.dist(pins[a], pins[b]) * .07 for a, b in edges)
    return dict(image=item['key'], method=item['algorithm'], title=item['title'],
                group=item['tone'], lines=len(edges), layers=len(layers), metres=length), aperture


def evaluate(item, target, boxes, out):
    row, aperture = export_render(item, out)
    return {**row, **score(target, np.asarray(aperture, dtype=float)/255, boxes)}


def run(source, out):
    out.mkdir(parents=True, exist_ok=True)
    targets, inputs, rows = {}, [], []
    for portrait in PORTRAITS:
        folder = out / portrait.key
        folder.mkdir(exist_ok=True)
        square, target, boxes = portrait.prepare(source)
        square.save(folder/'crop.png')
        Image.fromarray(np.uint8(target*255)).save(folder/'target.png')
        (folder/'regions.json').write_text(json.dumps(dict(crop=portrait.crop, boxes=boxes)))
        targets[portrait.key] = target, boxes
        inputs.append(dict(key=portrait.key, gray=target.ravel().tolist()))
    process = subprocess.run(['node', Path(__file__).with_suffix('.mjs')], input=json.dumps(inputs),
                             text=True, stdout=subprocess.PIPE, check=True)
    for line in process.stdout.splitlines():
        item = json.loads(line)
        row = evaluate(item, *targets[item['key']], out)
        print(f"{row['image']:10} {row['method']:14} {row['score']:5.1f} "
              f"{row['features']:5.1f} {row['contours']:5.1f} {row['tone']:5.1f} "
              f"{row['lines']:3} {row['layers']:2}", flush=True)
        rows.append(row)
    (out/"results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    report(out, rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path.home()/'Downloads')
    parser.add_argument('--out', type=Path, default=Path('experiments/portraits'))
    args = parser.parse_args()
    run(args.source, args.out)
