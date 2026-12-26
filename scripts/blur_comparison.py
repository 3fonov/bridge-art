"""Re-score the saved opaque portraits without refitting lines or using face landmarks."""
import argparse
import json
from pathlib import Path
from statistics import mean

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .portrait_report import decimal
from .portrait_score import INTERIOR, PORTRAITS

SCALES = ((1.5, .25), (3, .50), (6, .25))
Y, X = np.ogrid[:192, :192]
# Leave a small margin for the antialiasing of the physical rim.
DISK = (X - 95.5)**2 + (Y - 95.5)**2 <= 94**2


def gaussian(values, sigma, radius=None):
    if radius is None:
        radius = int(np.ceil(4 * sigma))
    kernel = np.exp(-.5 * (np.arange(-radius, radius+1) / sigma)**2)
    kernel /= kernel.sum()
    for axis in (0, 1):
        values = np.apply_along_axis(np.convolve, axis, values, kernel, 'same')
    return values


def blur_disk(gray, sigma):
    # Renormalize at the boundary, excluding the ring and the square corners.
    area = gaussian(DISK.astype(float), sigma)
    return gaussian(gray * DISK, sigma) / np.where(area > 0, area, 1)


def measure(a, b):
    """Mean local SSIM using an 11x11 Gaussian window and population moments."""
    def local(field):
        return gaussian(field, 1.5, radius=5)[INTERIOR]

    ma, mb = local(a), local(b)
    var_a, var_b = local(a*a) - ma*ma, local(b*b) - mb*mb
    covariance = local(a*b) - ma*mb
    luminance = (2*ma*mb + .01**2) / (ma*ma + mb*mb + .01**2)
    structure = (2*covariance + .03**2) / (var_a + var_b + .03**2)
    ssim = float(np.mean(luminance * structure))
    rmse = float(np.sqrt(np.mean((a[INTERIOR] - b[INTERIOR])**2)))
    return dict(ssim=ssim, rmse=rmse, score=50 * (ssim + 1 - rmse))


def read_gray(path, preview=False):
    with Image.open(path) as image:
        if preview:
            if image.size != (960, 960):
                raise ValueError(f'Unexpected render size in {path}')
            image = image.crop((60, 60, 900, 900))
        return np.asarray(image.convert('L').resize((192, 192), Image.Resampling.LANCZOS),
                          dtype=float) / 255


def rank_portraits(root, titles, folders):
    results, images = {}, {}
    for portrait in PORTRAITS:
        folder = root/portrait.key
        sources = {'original': read_gray(folder/'crop.png')}
        sources.update({m: read_gray(folders[m]/portrait.key/m/'preview.png', True) for m in titles})
        for sigma, weight in SCALES:
            for name, source in sources.items():
                images[portrait.key, name, sigma] = blur_disk(source, sigma)
        for name in titles:
            by_scale = [dict(sigma=s, weight=w, **measure(images[portrait.key, 'original', s],
                                                         images[portrait.key, name, s]))
                        for s, w in SCALES]
            totals = {k: sum(r['weight'] * r[k] for r in by_scale) for k in ('ssim', 'rmse', 'score')}
            results.setdefault(name, {})[portrait.key] = dict(**totals, scales=by_scale)
    ranking = []
    for name, group in results.items():
        averages = {k: mean(r[k] for r in group.values()) for k in ('ssim', 'rmse', 'score')}
        ranking.append(dict(method=name, title=titles[name], **averages, portraits=group))
    ranking.sort(key=lambda r: -r['score'])
    return ranking, images


def run(root):
    rows = json.loads((root/'results.json').read_text())
    titles = {r['method']: r['title'] for r in rows}
    pairs = {(p.key, method) for p in PORTRAITS for method in titles}
    if len(titles) != 8 or len(rows) != len(pairs) or pairs != {(r['image'], r['method']) for r in rows}:
        raise ValueError('Expected eight distinct results per portrait')
    out = root/'blur'
    out.mkdir(exist_ok=True)
    ranking, images = rank_portraits(root, titles, {m: root for m in titles})
    (out/'results.json').write_text(json.dumps(ranking, ensure_ascii=False, indent=2))
    for row in ranking:
        print(row['title'], *(decimal(r['score']) for r in row['portraits'].values()),
              decimal(row['score']), round(row['ssim'], 4), round(row['rmse'], 4))
    for sigma, _ in SCALES:
        pages = [sheet(images, ranking[start:start+4], sigma, start) for start in (0, 4)]
        combined = Image.new('RGB', (pages[0].width, pages[0].height*2), 'white')
        for i, page in enumerate(pages):
            combined.paste(page, (0, i*page.height))
            if sigma == 3:
                page.save(out/f'group-{i+1}.png')
        combined.save(out/f'sigma-{sigma}.png')


def sheet(images, rows, sigma, start=0, heading=None):
    ink, green, muted = '#163a5f', '#06735a', '#54677c'
    width, header, height = 228*(len(rows)+1), 164, 238
    page = Image.new('RGB', (width, header + height*4), 'white')
    draw = ImageDraw.Draw(page)
    font_path = Path(__file__).parents[1]/'bridge_art/static/inter-variable.ttf'

    def label(x, y, text, size, color=ink, bold=False, anchor='mm'):
        font = ImageFont.truetype(str(font_path), size)
        font.set_variation_by_axes([14, 660 if bold else 480])
        draw.text((x, y), text, font=font, anchor=anchor, fill=color)

    label(22, 32, heading or f'Места {start+1}–{start+4}   /   Сходство с оригиналом', 28, bold=True, anchor='lm')
    label(width-24, 32, f'Вид при σ = {str(sigma).replace(".", ",")} пкс  ·  Баллы за все три σ', 20, muted, anchor='rm')
    label(114, 110, 'Оригинал', 23, bold=True)
    mask = Image.new('L', (768, 768))
    ImageDraw.Draw(mask).ellipse((8, 8, 759, 759), fill=255)
    mask = mask.resize((192, 192), Image.Resampling.LANCZOS)
    for j, row in enumerate(rows, 1):
        cx = 114 + 228*j
        title = row['title'].replace('По направлению штрихов', 'По направлению\nштрихов')
        title = title.replace('Оптическая плотность', 'Оптическая\nплотность')
        title = title.replace('Подбор по сходству', 'Подбор по\nсходству')
        lines = title.splitlines()
        for k, line in enumerate(lines):
            label(cx, 92 + (k-(len(lines)-1)/2)*23, line, 20, bold=True)
        label(cx, 136, f"{row['score']:.2f} в среднем".replace('.', ','), 18, green)
    for i, portrait in enumerate(PORTRAITS):
        top = header + i*height
        draw.line((20, top, width-20, top), fill='#d4dfe8', width=2)
        for j, row in enumerate([None, *rows]):
            cx = 114 + 228*j
            key = row['method'] if row else 'original'
            gray = images[portrait.key, key, sigma]
            thumb = Image.fromarray(np.rint(gray*255).clip(0, 255).astype('uint8'))
            page.paste(thumb, (cx-96, top+8), mask)
            caption = decimal(row['portraits'][portrait.key]['score']) if row else portrait.title
            label(cx, top+216, caption, 21, ink if row else muted, bool(row))
    return page


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('experiments/portraits'))
    run(parser.parse_args().root)
