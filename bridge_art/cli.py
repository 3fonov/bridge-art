import argparse
from dataclasses import asdict
import hashlib
import json
import re
from pathlib import Path
import zipfile

from .gcode import MARKER, combine, load_base
from .geometry import PATTERNS, Settings, preview_svg, ring_stl, strands


def write_new(path: Path, contents: str):
    with path.open("x", encoding="utf-8") as file:
        file.write(contents)


def prepare(args):
    s = Settings(**{key: getattr(args, key) for key in (
        "height", "speed", "temperature", "strand_diameter", "ramp_height", "ramp_length", "fan")})
    s.validate()
    out = args.out
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Output directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    ring_stl(out / "ring.stl", s)
    for pattern in PATTERNS:
        plan = {"schema": 1, "printer": "Bambu Lab X1 Carbon", "nozzle_mm": 0.4,
                "material": "PLA", "pattern": pattern, "settings": asdict(s)}
        write_new(out / f"{pattern}.json", json.dumps(plan, indent=2)+"\n")
        write_new(out / f"{pattern}.svg", preview_svg(s, pattern))
    write_new(out / "filament-end-marker.txt", MARKER+"\n")
    write_new(out / "observations.csv",
              "pattern,speed_mm_s,temperature_c,strand_diameter_mm,ramp_height_mm,"
              "all_anchors_attached,broken_strands,max_sag_mm,nozzle_snags,finished_height_mm,"
              "actual_total_minutes,notes\n" + "".join(
                  f"{p},{s.speed},{s.temperature},{s.strand_diameter},{s.ramp_height if p.endswith('ramp') else 0},,,,,,,,\n"
                  for p in PATTERNS))
    write_new(out / "index.html", gallery(s))
    print(f"Created {out}/ring.stl, three plans, previews and observations.csv")
    print("Next: slice ring.stl using docs/slicing.md, then run build with that base export.")


def gallery(s):
    cards = "".join(f'<article><img src="{p}.svg" alt="{p} top view"><h2>{p}</h2>'
                    f'<p>{len(strands(s, p))} strands · '
                    f'Z {s.height+s.layer_height:.2f}–{max(x[2] for path in strands(s, p) for x in path):.2f} mm</p>'
                    f'<a href="{p}.json">Plan</a></article>' for p in PATTERNS)
    return f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bridge Art · calibration</title><style>
body{{font:16px/1.6 system-ui,sans-serif;background:#faf8f3;color:#102c47;margin:40px auto;padding:0 24px;max-width:1100px}}
h1{{font-size:clamp(32px,5vw,56px);line-height:1.1}}main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:24px}}
article{{border:1px solid #d5d5cf;padding:16px;border-radius:12px}}img{{width:100%}}h2{{font-size:20px}}a{{color:#102c47}}
</style><h1>Bridge Art / print experiments</h1>
<p>X1 Carbon · 0.4 mm nozzle · PLA<br>150 mm outside diameter · 140 mm opening · {s.height:g} mm rim height</p>
<p>Print in this order. Flat crossings deliberately share one nozzle height; ramped strands rise while extruding,
cross the opening higher, then descend to attach to the same rim. These are commanded paths, not predictions of sag.</p>
<main>{cards}</main><p>Unprinted experiments. Record physical results in <a href="observations.csv">observations.csv</a>.
Change one parameter at a time. Image conversion is the next milestone.</p></html>'''


def build(args):
    plan = json.loads(args.plan.read_text())
    if not isinstance(plan, dict) or plan.get("schema") not in (1,2) or plan.get("printer") not in ("Bambu Lab X1 Carbon", "Bambu Lab P1S", "Bambu Lab P1P") or plan.get("nozzle_mm") != 0.4 or plan.get("material") != "PLA":
        raise ValueError("Unsupported plan schema or printer configuration")
    s = Settings(**plan["settings"])
    base = load_base(args.base)
    if plan["schema"] == 2:
        from .image_gcode import combine_image
        code,report = combine_image(base,s,plan["pins"],plan["edges"],plan.get("batch_size",200),
                                   plan.get("initial_flow_ratio",1.0),plan.get("initial_length_mm",15.0),
                                   plan.get("start_flow_ratio",1.0),plan.get("start_speed_ratio",1.0),
                                   plan.get("start_length_mm",2.0),plan.get("start_transition_mm",3.0),
                                   plan.get("layer_counts"),plan.get("max_starts_per_pin"),plan.get("max_contacts_per_pin"),
                                   plan.get("solid_rim_between_layers",False),plan.get("top_cover_mm",0.0))
    else:
        code, report = combine(base, s, plan["pattern"])
    report.update({"settings": asdict(s), "source": str(args.base),
                   "base_gcode_sha256": hashlib.sha256(base.encode()).hexdigest()})
    estimate=re.search(r"total estimated time: ([^;\n]+)",base)
    if estimate:
        seconds=sum(int(number)*{"h":3600,"m":60,"s":1}[unit] for number,unit in re.findall(r"(\d+)([hms])",estimate[1]))
        report["base_slicer_estimated_seconds"]=seconds
        report["rough_total_seconds"]=round(seconds+report.get("motion_seconds_estimate",report.get("strand_motion_seconds_estimate",0)))
        report["rough_total_note"]="slicer estimate for base plus custom kinematic motion; not measured on hardware"
    if args.out.suffix.lower() != ".gcode":
        raise ValueError("Output must be a plain .gcode file (not an unchanged 3MF archive)")
    report_path = args.out.with_suffix(".report.json")
    if args.out.exists() or report_path.exists():
        raise ValueError("Output G-code or report already exists; choose a new output name")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_new(args.out, code)
    write_new(report_path, json.dumps(report, indent=2)+"\n")
    print(f"Created {args.out} and {report_path.name}")
    z=report.get('max_print_z_mm',report.get('max_strand_z_mm'))
    seconds=report.get('motion_seconds_estimate',report.get('strand_motion_seconds_estimate'))
    print(f"{report['strands']} strands; maximum commanded Z {z:.2f} mm; "
          f"custom motion ~{seconds:.0f} s (excludes ring, heating and overhead).")
    print("Software-checked experimental G-code. Hardware print quality has not been validated.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bridge Art: experimental X1C ring bridge calibration")
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="create ring STL, test plans, SVG previews and result sheet")
    prep.add_argument("--out", type=Path, default=Path("experiments"))
    prep.add_argument("--height", type=float, default=1.5, help="base ring height mm (default: 1.5)")
    prep.add_argument("--speed", type=float, default=25, help="bridge speed in mm/s (default: 25)")
    prep.add_argument("--temperature", type=int, default=210, help="strand nozzle temperature °C (default: 210)")
    prep.add_argument("--strand-diameter", type=float, default=0.3, help="round strand target diameter mm (default: 0.3)")
    prep.add_argument("--ramp-height", type=float, default=0.3, help="rise above rim pass height mm (default: 0.3)")
    prep.add_argument("--ramp-length", type=float, default=5, help="horizontal length of each extruded ramp mm (default: 5)")
    prep.add_argument("--fan", type=int, default=255, help="part cooling PWM, 0–255 (default: 255)")
    prep.set_defaults(run=prepare)
    splice = commands.add_parser("build", help="insert a test into the marked, sliced ring export")
    splice.add_argument("--base", type=Path, required=True, help="OrcaSlicer .gcode or single-plate sliced .3mf")
    splice.add_argument("--plan", type=Path, required=True, help="one JSON plan created by prepare")
    splice.add_argument("--out", type=Path, required=True, help="new .gcode output path")
    splice.set_defaults(run=build)
    portrait=commands.add_parser("portrait",help="compare three independent image-to-chord algorithms")
    portrait.add_argument("--image",type=Path,required=True)
    portrait.add_argument("--out",type=Path,required=True)
    portrait.add_argument("--crop",type=int,nargs=4,metavar=("LEFT","TOP","RIGHT","BOTTOM"))
    portrait.add_argument("--silhouette",type=Path,help="JSON polygon in original image coordinates")
    portrait.add_argument("--lines",type=int,default=600)
    def run_portrait(args):
        from .portrait import run_portrait
        run_portrait(args)
    portrait.set_defaults(run=run_portrait)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, f"bridge-art: {error}\n")


if __name__ == "__main__":
    main()
