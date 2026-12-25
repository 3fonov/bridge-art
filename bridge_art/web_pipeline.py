"""Local photo pipeline; printer commands remain owned by image_gcode."""
from dataclasses import asdict
import hashlib
import importlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .geometry import Settings
from .layers import schedule_layers
from .portrait import prepare_target, render

from .printing import PROFILE, profiles, trusted_base, export_plan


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
    """Final-quality chord studies at physical strand width; no printer commands."""
    variants = []
    prepared = prepare_target(image, params.get('crop'))
    rows = [('features', 'Детали · светлее', .8), ('features', 'Детали · насыщеннее', 1.),
            ('tonal', 'Свет и тень · мягче', .7), ('tonal', 'Свет и тень · глубже', 1.),
            ('multiscale', 'Крупное и мелкое', .9)]
    levels = [(1.2, .8, 'Мягкий'), (1.1, 1, 'Светлый'), (1, 1.15, 'Сбалансированный'),
              (.9, 1.4, 'Контрастный'), (.8, 1.7, 'Глубокий')]
    for algorithm, title, density in rows:
        for brightness, contrast, tone in levels:
            index = len(variants)
            progress(f'Рисуем эскиз {index+1} из 25')
            settings = dict(algorithm=algorithm, brightness=brightness, contrast=contrast,
                            density=density, line_limit=800)
            target, _ = processed_target(image, {**params, **settings}, prepared)
            solved = solve_target(target, settings, draft=True)
            edges = [edge for group in schedule_layers(solved['pins'], solved['edges'], max_edges=80)
                     for edge in group]
            # Same geometry and renderer as the selected result. Antialiasing
            # averages opaque physical-width strands, without a photo underlay.
            render(solved['pins'], edges, out/f'variant-{index:02}.png',
                   background='#ffffff', hanger=True)
            variants.append(dict(id=index, title=title, tone=tone,
                                 draft_strands=len(solved['edges']), **settings))
            on_variant(variants[-1])
    return dict(variants=variants)


def solve_target(target, params, draft=False):
    # Kept for callers of the former draft API. Gallery and export must agree:
    # reducing the pin/line budgets here hid facial features in every thumbnail.
    kwargs = dict(pin_count=240, line_count=params['line_limit'], seed=0)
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
    s = Settings(center_x=profile.get('center_x',128), center_y=profile.get('center_y',128), bed_width=profile.get('bed_width',256), bed_depth=profile.get('bed_depth',256), height=1.5, temperature=params.get('bridge_temperature',220), retract=params.get('retract',.4), speed=params.get('bridge_speed',25), **geometry)
    plan = dict(schema=2, printer=profile['label'], nozzle_mm=.4, material='PLA',
                variant=params['algorithm'], settings=asdict(s), pins=pins, edges=edges,
                batch_size=80, layer_counts=counts, preprocessing=processing,
                solver_metrics=result.get('metrics',{}), parameters=params,
                source_sha256=hashlib.sha256(image.read_bytes()).hexdigest(), **PROFILE)
    progress('Превью рассчитанных нитей')
    render(pins, edges, out/'preview.png', diameter=s.strand_diameter, background='#ffffff', **geometry)
    return export_plan(out, plan, params, progress)
