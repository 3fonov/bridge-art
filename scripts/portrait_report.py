"""Local comparison sheets. All images and links stay under the experiment folder."""
import json
from pathlib import Path
from statistics import mean

from PIL import Image, ImageDraw, ImageFont

from .portrait_score import PORTRAITS


def decimal(value):
    return f'{value:.1f}'.replace('.', ',')


def sheet(out, groups, filename):
    ink, muted, accent = '#163a5f', '#556c82', '#08694c'
    width, header, height = 1432, 114, 284
    image = Image.new('RGB', (width, header + (1 + len(groups))*height + 28), 'white')
    draw = ImageDraw.Draw(image)
    font_path = Path(__file__).parents[1]/'bridge_art/static/inter-variable.ttf'

    def label(x, y, text, size, color=ink, bold=False, anchor='lm'):
        font = ImageFont.truetype(str(font_path), size)
        font.set_variation_by_axes([14, 650 if bold else 450])
        draw.text((x, y), text, font=font, anchor=anchor, fill=color)

    label(32, 44, 'Bridge Art    /    Портреты из нитей', 36, bold=True)
    label(32, 88, 'Окно Ø140 мм     ·     нить Ø0,30 мм     ·     240 точек     ·     до 800 линий', 21, muted)
    for i, group in enumerate([None, *groups]):
        y = header + height*i
        draw.line((32, y, width-32, y), fill='#d5dee6', width=2)
        if group is None:
            label(32, y+120, 'Исходный кадр', 25, bold=True)
            label(32, y+158, 'Лицо по центру', 20, muted)
            label(32, y+186, '90% диаметра', 20, muted)
        else:
            title = group[0]['title'].replace('По направлению штрихов', 'По направлению\nштрихов')
            label(32, y+61, group[0]['group'].upper(), 17, muted)
            for k, line in enumerate(title.splitlines()):
                label(32, y+100+k*29, line, 22, bold=True)
            label(32, y+181, decimal(mean(r['score'] for r in group)), 42, accent, True)
            label(32, y+224, 'в среднем из 100', 18, muted)
        for j, portrait in enumerate(PORTRAITS):
            cx = 433 + j*277
            folder = out/portrait.key
            if group is None:
                mask = Image.new('L', (840, 840))
                ImageDraw.Draw(mask).ellipse((0, 0, 839, 839), fill=255)
                crop = Image.open(folder/'crop.png').resize((210, 210), Image.Resampling.LANCZOS)
                image.paste(crop, (cx-105, y+20), mask.resize(crop.size, Image.Resampling.LANCZOS))
                caption = portrait.title
            else:
                row = group[j]
                preview = Image.open(folder/row['method']/'preview.png')
                image.paste(preview.resize((240, 240), Image.Resampling.LANCZOS), (cx-120, y+5))
                caption = f"{decimal(row['score'])}   ·   {row['lines']} нитей"
            label(cx, y+258, caption, 19, anchor='mm', bold=group is None)
    image.save(out/filename, quality=95, subsampling=0)


def report(out, rows):
    groups = {}
    for row in rows:
        groups.setdefault(row['method'], []).append(row)
    if len(groups) != 8 or any([r['image'] for r in g] != [p.key for p in PORTRAITS]
                               for g in groups.values()):
        raise ValueError('Incomplete portrait comparison')
    ranked = sorted(groups.values(), key=lambda g: -mean(r['score'] for r in g))
    sheet(out, ranked, 'all.jpg')
    old = next(g for g in ranked if g[0]['group'] == 'Исходный')
    sheet(out, [old, *[g for g in ranked if g[0]['group'] == 'Новый'][:2]], 'overview.jpg')
    template = Path(__file__).with_suffix('.html').read_text()
    titles = {p.key: p.title for p in PORTRAITS}
    page = template.replace('/*TITLES*/', json.dumps(titles, ensure_ascii=False))
    page = page.replace('/*ROWS*/', json.dumps(ranked, ensure_ascii=False))
    (out/'index.html').write_text(page)
