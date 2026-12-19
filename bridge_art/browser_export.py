"""Runs unchanged print validation and assembly inside Pyodide, without images."""
from pathlib import Path
import json

from .image_gcode import validate_chords
from .layers import schedule_layers
from .printing import export_plan


def export(payload):
    pins, edges = payload['pins'], payload['edges']
    validate_chords(pins, edges)
    groups = schedule_layers(pins, edges, max_edges=80)
    plan = dict(schema=2, pins=pins, edges=[edge for group in groups for edge in group],
                layer_counts=[len(group) for group in groups], parameters=payload['parameters'],
                variant=payload['parameters']['algorithm'], solver_metrics=payload.get('metrics', {}))
    out = Path('/tmp/bridge-art-export')
    out.mkdir(exist_ok=True)
    result = export_plan(out, plan, payload['parameters'])
    response = dict(result=result, code=(out/'print.gcode').read_text(),
                    plan=json.loads((out/'plan.json').read_text()),
                    report=json.loads((out/'report.json').read_text()))
    for path in out.iterdir():
        path.unlink()
    return json.dumps(response, ensure_ascii=False)
