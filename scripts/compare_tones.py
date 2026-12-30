"""Generate and validate the gallery presets against the original four crops."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess

from .blur_comparison import PORTRAITS, read_gray
from .compare_portraits import export_render


def generate(root, out, focused=False):
    def portrait(p):
        data = [dict(key=p.key, gray=read_gray(root/p.key/'crop.png').ravel().tolist())]
        command = ['node', Path(__file__).with_name('compare_portraits.mjs'), '--tones']
        if focused:
            command.append('--portrait')
        run = subprocess.run(command, input=json.dumps(data), text=True, stdout=subprocess.PIPE, check=True)
        records = []
        for line in run.stdout.splitlines():
            item = json.loads(line)
            row, _ = export_render(item, out)
            records.append({**row, 'method': item['style']})
            print(row['image'], item['style'], row['lines'], flush=True)
        return records

    with ThreadPoolExecutor(max_workers=4) as pool:
        records = [row for rows in pool.map(portrait, PORTRAITS) for row in rows]
    (out/'plans.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))


def report(root, out, focused=False):
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    from .compare_contrast import score_plans

    records = json.loads((out/'plans.json').read_text())
    titles = {r['method']: r['title'] for r in records}
    styles = ('soft', 'portrait', 'strong') if focused else ('light', 'natural', 'dark')
    expected = {(p.key, name) for p in PORTRAITS for name in styles}
    if len(records) != len(expected) or {(r['image'], r['method']) for r in records} != expected:
        raise ValueError('Expected three gallery variants per portrait')
    ranking, images = score_plans(root, titles, {m: out for m in titles}, records)
    (out/'results.json').write_text(json.dumps(ranking, ensure_ascii=False, indent=2))
    for row in ranking:
        print(row['method'], *(round(row[k], 2) for k in ('score', 'contrast', 'features', 'lines')))
    counts = {(r['image'], r['method']): r['lines'] for r in records}
    font_path = Path(__file__).parents[1]/'bridge_art/static/inter-variable.ttf'
    for blurred in (True, False):
        size = 236 if blurred else 440
        col, row = size+30, size+64
        page = Image.new('RGB', (4*col, 62+4*row), 'white')
        draw = ImageDraw.Draw(page)

        def label(x, y, text, pt, bold=False):
            font = ImageFont.truetype(str(font_path), pt)
            font.set_variation_by_axes([14, 640 if bold else 460])
            draw.text((x, y), text, fill='#163a5f', font=font, anchor='mm')

        mask = Image.new('L', (size*4, size*4))
        ImageDraw.Draw(mask).ellipse((0, 0, size*4-1, size*4-1), fill=255)
        mask = mask.resize((size, size), Image.Resampling.LANCZOS)
        for j, (name, title) in enumerate({'original': 'Оригинал', **titles}.items()):
            x = col*j+col//2
            label(x, 30, title, 24 if blurred else 30, True)
            for i, portrait in enumerate(PORTRAITS):
                key = portrait.key
                y = 62+i*row
                draw.line((col*j, y, col*(j+1), y), fill='#dbe2ea', width=2)
                if blurred:
                    pixels = np.rint(images[key, name, 3]*255).clip(0, 255).astype('uint8')
                    tile = Image.fromarray(pixels).crop((2, 2, 190, 190))
                elif name == 'original':
                    tile = Image.open(root/key/'crop.png').convert('L')
                else:
                    with Image.open(out/key/name/'preview.png') as image:
                        tile = image.crop((60, 60, 900, 900))
                page.paste(tile.resize((size, size), Image.Resampling.LANCZOS), (x-size//2, y+13), mask)
                if name == 'original':
                    caption = portrait.title
                else:
                    n = counts[key, name]
                    unit = 'нитей' if 11 <= n % 100 <= 14 else {1:'нить', 2:'нити', 3:'нити', 4:'нити'}.get(n%10, 'нитей')
                    caption = f'{n} {unit}'
                label(x, y+size+38, caption, 19 if blurred else 23, name=='original')
        page.save(out/('comparison.png' if blurred else 'threads.png'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('experiments/portraits'))
    parser.add_argument('--report-only', action='store_true')
    parser.add_argument('--portrait', action='store_true', help='Use the portrait gallery')
    args = parser.parse_args()
    out = args.root/('portrait-tones' if args.portrait else 'tones')
    if not args.report_only:
        generate(args.root, out, args.portrait)
    report(args.root, out, args.portrait)
