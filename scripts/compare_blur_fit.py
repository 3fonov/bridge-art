"""Reproduce the ninth method and a matched-input control against the saved eight."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .blur_comparison import PORTRAITS, SCALES, rank_portraits, read_gray, sheet
from .compare_portraits import export_render


def generate(root, out, control=False, *, contrast=False):
    inputs = [dict(key=p.key, gray=read_gray(root/p.key/'crop.png').ravel().tolist())
              for p in PORTRAITS]
    command = ['node', Path(__file__).with_name('compare_portraits.mjs')]
    if not control:
        command.append('--local-contrast' if contrast else '--blur')
    run = subprocess.run(command, input=json.dumps(inputs), text=True, stdout=subprocess.PIPE, check=True)
    records = []
    for line in run.stdout.splitlines():
        row, _ = export_render(json.loads(line), out)
        records.append(row)
    (out/'plans.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))


def highlights(out, ranking, images, new, *, previous_method=None):
    """Compare with a fixed reference or the previous winner for each image."""
    page = Image.new('RGB', (1080, 1164), 'white')
    draw = ImageDraw.Draw(page)
    font_path = Path(__file__).parents[1]/'bridge_art/static/inter-variable.ttf'

    def label(x, y, text, size, bold=False, color='#163a5f'):
        font = ImageFont.truetype(str(font_path), size)
        font.set_variation_by_axes([14, 650 if bold else 480])
        draw.text((x, y), text, font=font, anchor='mm', fill=color)

    def decimal(value):
        return f'{value:.2f}'.replace('.', ',')

    green = '#08694c'
    left = '№9 · Сходство' if previous_method else 'Лучший из восьми'
    right = '№10 · Контраст' if previous_method else 'Новый метод'
    for i, title in enumerate(['Оригинал', left, right, 'Нити без размытия']):
        label(135+i*270, 31, title, 23, True, green if i==2 else '#163a5f')
    mask = Image.new('L', (880, 880))
    ImageDraw.Draw(mask).ellipse((0, 0, 879, 879), fill=255)
    mask = mask.resize((220, 220), Image.Resampling.LANCZOS)
    for i, portrait in enumerate(PORTRAITS):
        top = 58+276*i
        key = portrait.key
        draw.line((16, top, 1064, top), fill='#d5dee6', width=2)
        old = previous_method or max((r for r in ranking if r is not new),
                                     key=lambda r: r['portraits'][key]['score'])
        previous = old['portraits'][key]['score']
        result = new['portraits'][key]
        for j, name in enumerate(['original', old['method'], new['method']]):
            pixels = np.rint(images[key, name, 3]*255).clip(0,255).astype('uint8')
            thumb = Image.fromarray(pixels).crop((2,2,190,190)).resize((220,220), Image.Resampling.LANCZOS)
            page.paste(thumb, (25+270*j, top+9), mask)
        with Image.open(out/'new'/key/new['method']/'preview.png') as image:
            page.paste(image.resize((234,234), Image.Resampling.LANCZOS), (828, top+2))
        label(135, top+250, portrait.title, 20, True)
        label(405, top+242, decimal(previous), 22, True)
        subtitle = "Контраст " + decimal(old['portraits'][key]['contrast']) if previous_method else old['title']
        label(405, top+264, subtitle, 16)
        label(675, top+242, decimal(result['score']), 22, True, green)
        change = f"{result['score']-previous:+.2f}".replace('.', ',')
        subtitle = "Контраст " + decimal(result['contrast']) if previous_method else change
        label(675, top+264, subtitle, 16, True, green)
        label(945, top+250, f"{result['lines']} нитей", 20)
    page.save(out/'comparison.png')


def compare(root, control):
    dest = root/'blur-fit'
    old = dest/'control' if control else root
    new = dest/'new'
    previous = json.loads((old/('plans.json' if control else 'results.json')).read_text())
    current = json.loads((new/'plans.json').read_text())
    titles = {r['method']: r['title'] for r in previous + current}
    expected = {(p.key, method) for p in PORTRAITS for method in titles}
    actual = {(row['image'], row['method']) for row in previous + current}
    if len(titles) != 9 or expected != actual or len(previous + current) != len(expected):
        raise ValueError('Missing portrait results')
    folders = {m: new if m == 'blur' else old for m in titles}
    ranking, images = rank_portraits(root, titles, folders)
    for row in previous + current:
        entry = next(r for r in ranking if r['method'] == row['method'])
        entry['portraits'][row['image']].update({k: row[k] for k in ('lines', 'layers', 'metres')})
    out = old if control else dest
    (out/'results.json').write_text(json.dumps(ranking, ensure_ascii=False, indent=2))
    print('Same input' if control else 'Saved originals')
    for r in ranking:
        print(r['title'], round(r['score'], 3), *(round(p['score'], 2) for p in r['portraits'].values()))
    added = next(r for r in ranking if r['method'] == 'blur')
    baseline = [r for r in ranking if r is not added]
    if not control:
        highlights(out, ranking, images, added)
    label = 'контрольного' if control else 'прежнего'
    for sigma, _ in SCALES:
        pages = [sheet(images, [added, *baseline[i:i+4]], sigma,
                       heading=f'Новый метод и места {i+1}–{i+4} {label} рейтинга')
                 for i in (0, 4)]
        combined = Image.new('RGB', (pages[0].width, 2*pages[0].height), 'white')
        for i, page in enumerate(pages):
            combined.paste(page, (0, i*page.height))
        combined.save(out/f'sigma-{sigma}.png')
    sheet(images, [added, *baseline[:3]], 3,
          heading='Новый метод и три лидера среди остальных').save(out/'overview.png')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('experiments/portraits'))
    parser.add_argument('--control', action='store_true', help='Also refit the old methods on raw grayscale')
    parser.add_argument('--report-only', action='store_true', help='Reuse saved plans and previews')
    args = parser.parse_args()
    if not args.report_only:
        generate(args.root, args.root/'blur-fit/new', False)
    compare(args.root, False)
    if args.control:
        if not args.report_only:
            generate(args.root, args.root/'blur-fit/control', True)
        compare(args.root, True)
