"""Trusted print assembly, shared by CLI, host checks and the browser runtime."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re

from .geometry import Settings
from .gcode import load_base
from .image_gcode import combine_image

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


def export_plan(out, plan, params, progress=lambda stage: None):
    """Export the already solved chords for the selected printer, without solving again."""
    progress('Готовим GCode для выбранного принтера')
    printer = params.get('printer', 'x1c')
    profile = profiles()[printer]
    s = Settings(height=1.5, temperature=params.get('bridge_temperature',220),
                 retract=params.get('retract',.4), speed=params.get('bridge_speed',25),
                 hanger=profile.get('hanger',False),
                 center_x=profile.get('center_x',128), center_y=profile.get('center_y',128),
                 bed_width=profile.get('bed_width',256), bed_depth=profile.get('bed_depth',256),
                 max_z=profile.get('max_z',250), fan_channel=profile.get('fan_channel',1),
                 auxiliary_fan=profile.get('auxiliary_fan',True))
    pins, edges, counts = plan['pins'], plan['edges'], plan['layer_counts']
    plan.update(printer=profile['label'], settings=asdict(s), parameters={**plan['parameters'], **params})
    base = trusted_base(printer)
    code, report = combine_image(base,s,pins,edges,batch_size=80,layer_counts=counts,**PROFILE)
    estimate = re.search(r'total estimated time: ([^;\n]+)', base)
    base_seconds = sum(int(n)*{'h':3600,'m':60,'s':1}[u] for n,u in re.findall(r'(\d+)([hms])',estimate[1])) if estimate else None
    report.update(settings=asdict(s), base_gcode_sha256=profile['sha256'],
                  base_slicer_estimated_seconds=base_seconds,
                  rough_total_seconds=round(base_seconds+report['motion_seconds_estimate']) if base_seconds is not None else None,
                  physical_validation='Исходный старт v4 на X1C подтверждён печатью. Другие принтеры, ушко, изменённые параметры и распределение уровней/пояса/крышка v5 физически не проверены.',
                  rough_total_note='Оценка слайсера для основания + кинематика добавленных перемещений; не измерено на принтере.')
    (out/'print.gcode').write_text(code)
    (out/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2))
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    return dict(strands=len(edges),layers=len(counts),total_height_mm=report['max_print_z_mm'],
                estimated_seconds=report['rough_total_seconds'],layer_counts=counts,
                clearance_mm=report['clearance_z_mm'],validation=report['physical_validation'])
