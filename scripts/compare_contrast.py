"""Re-score the same ten line sets with and without local contrast."""
import argparse
import json
from pathlib import Path
from statistics import mean

import numpy as np

from .blur_comparison import INTERIOR, PORTRAITS, rank_portraits, read_gray, sheet
from .compare_blur_fit import generate, highlights
from .portrait_score import score as feature_score

WEIGHT = .10


def contrast_score(reference, candidate):
    """Signed difference of normalized blurs at sigma 1.5 and 6."""
    x = (reference[0] - reference[-1])[INTERIOR]
    y = (candidate[0] - candidate[-1])[INTERIOR]
    floor = .02**2
    return float(100 * (2*np.mean(x*y) + floor) / (np.mean(x*x + y*y) + floor))


def score_plans(root, titles, folders, records):
    ranking, images = rank_portraits(root, titles, folders)
    for row in ranking:
        name = row['method']
        for key, stats in row['portraits'].items():
            def scales(method):
                return [images[key, method, s] for s in (1.5, 6)]
            stats['contrast'] = contrast_score(scales('original'), scales(name))
            stats['base'] = stats['score']
            stats['score'] = (1-WEIGHT)*stats['base'] + WEIGHT*stats['contrast']
            # An independent check. The optimizer has no access to the four boxes.
            boxes = json.loads((root/key/'regions.json').read_text())['boxes']
            raw = read_gray(root/key/'crop.png')
            preview = read_gray(folders[name]/key/name/'preview.png', True)
            details = feature_score(raw, preview, boxes)
            stats.update(features=details['features'], regions=details['regions'])
            stats['lines'] = next(r['lines'] for r in records if r['method']==name and r['image']==key)
        for k in ('contrast', 'base', 'score', 'features', 'lines'):
            row[k] = mean(r[k] for r in row['portraits'].values())
    ranking.sort(key=lambda r: -r['score'])
    return ranking, images


def report(root):
    out = root/'local-contrast'
    old = root/'blur-fit'/'new'
    previous = json.loads((root/'results.json').read_text())
    records = previous + json.loads((old/'plans.json').read_text()) + json.loads((out/'new'/'plans.json').read_text())
    titles = {r['method']: r['title'] for r in records}
    folders = {r['method']: root for r in previous}
    folders.update({'blur': old, 'local-contrast': out/'new'})
    if len(titles) != 10 or len({(r['image'], r['method']) for r in records}) != 40:
        raise ValueError('Expected ten methods and four images')
    ranking, images = score_plans(root, titles, folders, records)
    (out/'results.json').write_text(json.dumps(ranking, ensure_ascii=False, indent=2))
    by_name = {r['method']:r for r in ranking}
    highlights(out, ranking, images, by_name['local-contrast'], previous_method=by_name['blur'])
    for s in (1.5, 3, 6):
        sheet(images, ranking[:5], s, heading='Пять лучших по общей оценке').save(out/f'sigma-{s}.png')
    for row in ranking:
        print(row['method'], *(round(row[k],2) for k in ('base','contrast','score','features','lines')))
        if row['method'] in ('blur','local-contrast'):
            for key, r in row['portraits'].items():
                print(' ',key, *(round(r[k],2) for k in ('base','contrast','score','features','lines')),
                      [round(v,1) for v in r['regions']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('experiments/portraits'))
    parser.add_argument('--report-only', action='store_true')
    args = parser.parse_args()
    if not args.report_only:
        generate(args.root, args.root/'local-contrast/new', contrast=True)
    report(args.root)
