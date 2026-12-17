"""Local photo pipeline; printer commands remain owned by image_gcode."""
from dataclasses import asdict
import hashlib
import importlib
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .geometry import Settings
from .gcode import load_base
from .image_gcode import combine_image
from .layers import schedule_layers
from .portrait import prepare_target, render

DATA_PATH = Path(__file__).with_name('data')
PROFILE = dict(initial_flow_ratio=1.25, initial_length_mm=15., start_flow_ratio=1.4,
               start_speed_ratio=.8, start_length_mm=2., start_transition_mm=3.,
               max_starts_per_pin=1, max_contacts_per_pin=2,
               solid_rim_between_layers=True, top_cover_mm=1.)


def profiles():
    return json.loads((DATA_PATH/'profiles.json').read_text())


def trusted_base(printer='x1c'):
    registry = profiles()
    if printer not in registry:
        raise ValueError('Для этого принтера пока нет проверенной OrcaSlicer-основы.')
    profile = registry[printer]
    text = load_base(DATA_PATH/profile['filename'])
    if hashlib.sha256(text.encode()).hexdigest() != profile['sha256']:
        raise ValueError('Контрольная сумма OrcaSlicer-основы не совпадает. Восстановите файл из репозитория.')
    return text


def processed_target(image, params, prepared=None):
    square, target, processing = prepared if prepared is not None else prepare_target(image, params.get('crop'))
    processing = dict(processing)
    if processing['gray_limits'][1]-processing['gray_limits'][0] < .01:
        target = np.asarray(square.convert('L').resize((192,192)),dtype=np.float32)/255
    target = np.clip(((target-.5)*params['contrast']+.5)*params.get('brightness', 1), 0, 1).astype(np.float32)
    # Keep the aperture surround white after applying contrast.
    yy, xx = np.mgrid[:192,:192]
    target[(xx-95.5)**2+(yy-95.5)**2 > 95.5**2] = 1
    processing['contrast'] = params['contrast']
    processing['brightness'] = params.get('brightness', 1)
    return target, processing


def generate_variants(image, out, params, progress=lambda stage: None, on_variant=lambda variant: None):
    """Coarse chord studies rendered in black/white; no printer commands."""
    variants = []
    prepared = prepare_target(image, params.get('crop'))
    rows = [('features', 'Детали · светлее', .45), ('features', 'Детали · насыщеннее', .7),
            ('tonal', 'Свет и тень · мягче', .55), ('tonal', 'Свет и тень · глубже', .85),
            ('multiscale', 'Крупное и мелкое', .65)]
    levels = [(1.2, .8, 'Мягкий'), (1.1, 1, 'Светлый'), (1, 1.15, 'Сбалансированный'),
              (.9, 1.4, 'Контрастный'), (.8, 1.7, 'Глубокий')]
    for algorithm, title, density in rows:
        for brightness, contrast, tone in levels:
            index = len(variants)
            progress(f'Рисуем эскиз {index+1} из 25')
            settings = dict(algorithm=algorithm, brightness=brightness, contrast=contrast,
                            density=density, line_limit=260)
            target, _ = processed_target(image, {**params, **settings}, prepared)
            solved = solve_target(target, settings, draft=True)
            # One-bit output contains only opaque black chords on white,
            # without a photographic underlay or simulated gray thread opacity.
            study = Image.new('1', (384,384), 1)
            draw = ImageDraw.Draw(study)
            for a,b in solved['edges']:
                x,y = solved['pins'][a]; u,v = solved['pins'][b]
                draw.line((191.5+x*191.5,191.5+y*191.5,191.5+u*191.5,191.5+v*191.5),fill=0,width=1)
            study.save(out/f'variant-{index:02}.png')
            variants.append(dict(id=index, title=title, tone=tone,
                                 draft_strands=len(solved['edges']), **settings))
            on_variant(variants[-1])
    return dict(variants=variants)


def solve_target(target, params, draft=False):
    if draft:
        target = np.asarray(Image.fromarray(np.uint8(target*255)).resize((64,64),Image.Resampling.BOX),dtype=np.float32)/255
    kwargs = dict(pin_count=80 if draft else 240,
                  line_count=min(160,params['line_limit']) if draft else params['line_limit'], seed=0)
    if params['algorithm'] == 'features':
        kwargs['density_scale'] = params['density']
    else:
        target = 1-(1-target)*params['density']
    return importlib.import_module('algorithms.'+params['algorithm']).solve(target, **kwargs)


def generate(image: Path, out: Path, params: dict, progress=lambda stage: None):
    progress('Подготовка изображения')
    target, processing = processed_target(image, params)
    Image.fromarray(np.uint8(target*255)).save(out/'target.png')
    progress('Подбор реальных хорд')
    result = solve_target(target, params)
    pins, edges = result['pins'], result['edges']
    if not edges:
        raise ValueError('Изображение слишком светлое: алгоритм не нашёл полезных нитей. Измените кадрирование, контраст или плотность.')
    progress('Распределение нитей по уровням')
    groups = schedule_layers(pins, edges, max_edges=80)
    edges = [edge for group in groups for edge in group]
    counts = [len(group) for group in groups]
    printer = params.get('printer','x1c')
    profile = profiles()[printer]
    geometry = {'hanger': True} if profile.get('hanger',False) else {}
    s = Settings(height=1.5, temperature=params.get('bridge_temperature',220), retract=params.get('retract',.4), speed=params.get('bridge_speed',25), **geometry)
    plan = dict(schema=2, printer=profile['label'], nozzle_mm=.4, material='PLA',
                variant=params['algorithm'], settings=asdict(s), pins=pins, edges=edges,
                batch_size=80, layer_counts=counts, preprocessing=processing,
                solver_metrics=result.get('metrics',{}), parameters=params,
                source_sha256=hashlib.sha256(image.read_bytes()).hexdigest(), **PROFILE)
    progress('Превью рассчитанных нитей')
    render(pins, edges, out/'preview.png', diameter=s.strand_diameter, background='#ffffff', **geometry)
    return export_plan(out, plan, params, progress)


def export_plan(out, plan, params, progress=lambda stage: None):
    """Export the already solved chords for the selected printer, without solving again."""
    progress('Готовим GCode для выбранного принтера')
    printer = params.get('printer', 'x1c')
    profile = profiles()[printer]
    s = Settings(height=1.5, temperature=params.get('bridge_temperature',220),
                 retract=params.get('retract',.4), speed=params.get('bridge_speed',25),
                 hanger=profile.get('hanger',False))
    pins, edges, counts = plan['pins'], plan['edges'], plan['layer_counts']
    plan.update(printer=profile['label'], settings=asdict(s), parameters={**plan['parameters'], **params})
    base = trusted_base(printer)
    code, report = combine_image(base,s,pins,edges,batch_size=80,layer_counts=counts,**PROFILE)
    estimate = re.search(r'total estimated time: ([^;\n]+)', base)
    base_seconds = sum(int(n)*{'h':3600,'m':60,'s':1}[u] for n,u in re.findall(r'(\d+)([hms])',estimate[1])) if estimate else None
    report.update(settings=asdict(s), base_gcode_sha256=profile['sha256'],
                  base_slicer_estimated_seconds=base_seconds,
                  rough_total_seconds=round(base_seconds+report['motion_seconds_estimate']) if base_seconds is not None else None,
                  physical_validation='Исходный старт v4 на X1C подтверждён печатью. P1, ушко, изменённые параметры и распределение уровней/пояса/крышка v5 физически не проверены.',
                  rough_total_note='Оценка слайсера для основания + кинематика добавленных перемещений; не измерено на принтере.')
    (out/'print.gcode').write_text(code)
    (out/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    return dict(strands=len(edges),layers=len(counts),total_height_mm=report['max_print_z_mm'],
                estimated_seconds=report['rough_total_seconds'],layer_counts=counts,
                clearance_mm=report['clearance_z_mm'],validation=report['physical_validation'])
