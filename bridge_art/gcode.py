"""Conservative splicing of a controlled OrcaSlicer ring export."""

from dataclasses import dataclass, replace
import math
import json
from pathlib import Path
import re
import zipfile

from .geometry import Settings, strands

MARKER = "; BRIDGE_ART_INSERT"
BEGIN = "; BRIDGE_ART_BEGIN"
END = "; BRIDGE_ART_END"
WORD = re.compile(r"([A-Za-z])([-+]?(?:\d+(?:\.\d*)?|\.\d+))")


def slicer_time_seconds(text):
    """Read OrcaSlicer's total time or its normal-mode estimate."""
    estimate = re.search(r"total estimated time: ([^;\n]+)", text)
    if not estimate:
        estimate = re.search(r"^; estimated printing time \(normal mode\) = ([^;\n]+)", text, re.M)
    parts = re.findall(r"(\d+)([hms])", estimate[1]) if estimate else []
    if not parts:
        return None
    return sum(int(n) * {"h": 3600, "m": 60, "s": 1}[unit] for n, unit in parts)


def command(line):
    code = line.split(";", 1)[0].strip()
    if not code:
        return "", {}
    if any(c in code for c in "{}[]*"):
        raise ValueError("Unresolved slicer expressions or checksummed G-code are unsupported")
    macro = code.split()[0].upper()
    if macro in ('START_PRINT', 'SET_GCODE_VARIABLE', 'SET_VELOCITY_LIMIT', 'BED_MESH_CALIBRATE', 'SET_PRESSURE_ADVANCE'):
        return macro, {}
    match = re.match(r"([GMT]\d+(?:\.\d+)?)\b", code, re.I)
    if not match:
        raise ValueError(f"Unsupported command syntax: {code[:80]}")
    return match[1].upper(), {k.upper(): float(v) for k, v in WORD.findall(code[match.end():])}


def arc_points(cmd, words, start, end):
    """Sample XY arcs for geometry checks only; preserve the original G-code."""
    if "R" in words or not ("I" in words or "J" in words) or words.get("P", 1) != 1:
        raise ValueError("Only single-turn XY arcs with relative I/J centres are supported")
    cx, cy = start[0]+words.get("I", 0), start[1]+words.get("J", 0)
    radius = math.hypot(start[0]-cx, start[1]-cy)
    if radius < 0.001 or abs(math.hypot(end[0]-cx, end[1]-cy)-radius) > 0.05:
        raise ValueError("Invalid arc radius or endpoint")
    a = math.atan2(start[1]-cy, start[0]-cx)
    b = math.atan2(end[1]-cy, end[0]-cx)
    sweep = (b-a) % (2*math.pi) if cmd == "G3" else -((a-b) % (2*math.pi))
    if math.dist(start[:2], end[:2]) < 0.001:
        sweep = 2*math.pi if cmd == "G3" else -2*math.pi
    # At most 0.02 mm chord error; sample the endpoint exactly as emitted.
    step = min(math.pi/36, 2*math.acos(max(-1, 1-0.02/radius)))
    count = max(1, math.ceil(abs(sweep)/step))
    if count > 20000:
        raise ValueError("Arc exceeds supported validation resolution")
    points = [start]
    for i in range(1, count):
        angle = a+sweep*i/count
        points.append((cx+radius*math.cos(angle), cy+radius*math.sin(angle),
                       start[2]+(end[2]-start[2])*i/count))
    return points+[end]


def load_base(path: Path):
    if path.suffix.lower() == ".3mf":
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", name)]
            if len(names) != 1:
                raise ValueError("Base 3MF must contain exactly one sliced plate")
            info = archive.getinfo(names[0])
            if info.file_size > 100_000_000:
                raise ValueError("Base G-code exceeds 100 MB")
            return archive.read(names[0]).decode("utf-8-sig")
    if path.stat().st_size > 100_000_000:
        raise ValueError("Base G-code exceeds 100 MB")
    return path.read_text(encoding="utf-8-sig")


@dataclass
class State:
    x: float = 0
    y: float = 0
    z: float = 0
    e: float = 0
    relative_e: bool = True
    absolute_xyz: bool = True
    debt: float = 0


def split_base(text: str, s: Settings):
    if BEGIN in text:
        raise ValueError("Base already contains bridge-art strands")
    lines = text.splitlines()
    indices = [i for i, line in enumerate(lines) if line.strip() == MARKER]
    if len(indices) != 1:
        raise ValueError(f"Expected exactly one standalone '{MARKER}' before filament shutdown; found {len(indices)}")
    cut = indices[0]
    prefix, suffix = lines[:cut], lines[cut+1:]
    def metadata(key):
        match = re.search(rf"^;\s*{key}\s*=\s*(.*?)\s*$", text, re.M)
        if not match:
            raise ValueError(f"Missing slicer metadata: {key}")
        return match[1].strip('"')
    registry = json.loads((Path(__file__).with_name('data')/'profiles.json').read_text())
    profile = next((p for p in registry.values() if p.get('model', p['label']) == metadata("printer_model")), None)
    if profile is None:
        raise ValueError("Unsupported printer profile")
    s = replace(s, bed_width=profile.get('bed_width',256), bed_depth=profile.get('bed_depth',256),
                max_z=profile.get('max_z',250), fan_channel=profile.get('fan_channel',1),
                auxiliary_fan=profile.get('auxiliary_fan',True))
    s.validate()
    if metadata("nozzle_diameter") != "0.4":
        raise ValueError("Use a single 0.4 mm nozzle profile")
    if any(value.strip().strip('"') != "PLA" for value in metadata("filament_type").split(";")):
        raise ValueError("Use PLA filament profiles; unused PLA presets are allowed")
    offset = re.fullmatch(r"([-+\d.]+)x([-+\d.]+)", metadata("extruder_offset"))
    if not offset:
        raise ValueError("Expected one XY extruder offset in slicer metadata")
    offset_x, offset_y = (float(value) for value in offset.groups())
    if not all(math.isfinite(value) and abs(value) <= 5 for value in (offset_x, offset_y)):
        raise ValueError("Unexpected extruder offset")
    # Slicers subtract the nozzle offset when converting model coordinates to G-code.
    s = replace(s, center_x=s.center_x-offset_x, center_y=s.center_y-offset_y)
    state = State()
    in_body = False
    deposited = []
    max_z = 0
    for line in prefix:
        if re.match(r";\s*(?:CHANGE_LAYER|LAYER_CHANGE)\s*$", line):
            in_body = True
        cmd, words = command(line)
        if cmd in ("G18", "G19", "G90.1"):
            raise ValueError("Only XY arcs with relative I/J centres are supported")
        if cmd == "G90":
            state.absolute_xyz = True
        elif cmd == "G91":
            if in_body:
                raise ValueError("Relative XYZ moves in ring body are unsupported")
            state.absolute_xyz = False
        elif cmd in ("M82", "M83"):
            state.relative_e = cmd == "M83"
        elif cmd == "G92":
            if in_body and any(k in words for k in "XYZ"):
                raise ValueError("Coordinate resets in ring body are unsupported")
            for axis in "XYZE":
                if axis in words:
                    setattr(state, axis.lower(), words[axis])
        elif cmd in ("G0", "G1", "G2", "G3"):
            old = (state.x, state.y, state.z)
            for axis in "XYZ":
                if axis in words:
                    value = words[axis] + (0 if state.absolute_xyz else getattr(state, axis.lower()))
                    setattr(state, axis.lower(), value)
            delta_e = words.get("E", 0) if state.relative_e else words.get("E", state.e) - state.e
            if "E" in words:
                state.e = state.e + delta_e
            if in_body:
                net = max(0, delta_e - state.debt)
                state.debt = max(0, state.debt - delta_e)
                now = (state.x, state.y, state.z)
                points = arc_points(cmd, words, old, now) if cmd in ("G2", "G3") else [old, now]
                if net > 1e-6 and (cmd in ("G2", "G3") or math.dist(old[:2], now[:2]) > 1e-6):
                    # Check depositing arcs and lines against the expected annulus.
                    for first, last in zip(points, points[1:]):
                        a = (first[0]-s.center_x, first[1]-s.center_y)
                        b = (last[0]-s.center_x, last[1]-s.center_y)
                        dx, dy = b[0]-a[0], b[1]-a[1]
                        length2 = dx*dx+dy*dy
                        t = max(0, min(1, -(a[0]*dx+a[1]*dy)/length2)) if length2 else 0
                        nearest = math.hypot(a[0]+t*dx, a[1]+t*dy)
                        farthest = max(math.hypot(*a), math.hypot(*b))
                        # The optional top eyelet has a 5 mm hole at Y+77.5,
                        # outer radius5.5 and a2mm rounded junction. Sample every
                        # 0.25mm to check the exact bounded extra region.
                        def allowed(point):
                            x,y=point
                            radial=math.hypot(x,y)
                            if s.radius-.75 <= radial <= s.diameter/2+.75:
                                return True
                            return (s.hanger and radial>=s.radius-.75
                                    and abs(x)<=8 and s.diameter/2-2<=y<=83.75
                                    and math.hypot(x,y-77.5)>=1.75)
                        samples=max(1,math.ceil(math.dist(a,b)/.25)) if s.hanger else 1
                        valid=all(allowed((a[0]+dx*j/samples,a[1]+dy*j/samples)) for j in range(samples+1)) if s.hanger else (nearest>=s.radius-.75 and farthest<=s.diameter/2+.75)
                        if not valid:
                            raise ValueError("Base contains extrusion outside the expected ring; check centering, brim, supports and objects")
                    if abs(old[2]-now[2]) > 0.01:
                        raise ValueError("Base must use planar layers (disable spiral vase)")
                    deposited.extend(points)
                    max_z = max(max_z, now[2])
        if in_body:
            if cmd in ("START_PRINT", "SET_GCODE_VARIABLE", "BED_MESH_CALIBRATE", "G10", "G11", "G20", "G28", "G29", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "M620", "M621") or cmd.startswith("T"):
                raise ValueError(f"Unsupported {cmd} in ring body; use one filament and no smooth timelapse")
            if cmd in ("M104", "M109", "M140", "M190") and words.get("S") == 0:
                raise ValueError("Insertion marker is after heater shutdown")
            if cmd in ("M18", "M84"):
                raise ValueError("Insertion marker is after motor shutdown")
    if not deposited or abs(max_z-s.height) > 0.03:
        raise ValueError(f"Expected a {s.height:g} mm tall sliced ring; observed {max_z:g} mm")
    for index, center in ((0, s.center_x), (1, s.center_y)):
        values = [point[index] for point in deposited]
        expected_max = center + (83 if s.hanger and index==1 else s.diameter/2)
        if abs(min(values) - (center-s.diameter/2)) > 0.9 or abs(max(values)-expected_max) > 0.9:
            raise ValueError("Base ring diameter or centre does not match the plan")
    if not state.absolute_xyz:
        raise ValueError("Insertion requires absolute XYZ mode")
    if not state.relative_e:
        raise ValueError("Use relative extrusion mode (M83)")
    if state.debt > 2:
        raise ValueError("Unexpected retraction at insertion; expected at most 2 mm")
    if not (0 <= state.x <= s.bed_width and 0 <= state.y <= s.bed_depth and 0 <= state.z <= s.height+5):
        raise ValueError("Unexpected insertion position")
    return prefix, suffix, state, s


def cooling(s, speed):
    commands = [f"M106 P{s.fan_channel} S{speed}" if s.fan_channel >= 0 else f"M106 S{speed}"]
    return commands + (["M106 P2 S0"] if s.auxiliary_fan else [])


def strand_block(s: Settings, pattern: str, state: State):
    paths = strands(s, pattern)
    max_z = max(p[2] for path in paths for p in path)
    clearance_z = round(max(max_z+s.clearance, state.z), 3)
    result = [BEGIN, f"; pattern = {pattern}", "; Experimental: physical print not validated", "M400", "G90", "M83",
              "M220 S100", "M221 S100", "M204 S500", f"G1 Z{clearance_z:.3f} F900"]
    # Finish at the same retraction debt that the original suffix expects.
    if state.debt != s.retract:
        result.append(f"G1 E{state.debt-s.retract:.5f} F1800")
    result += [f"G1 X{paths[0][0][0]:.3f} Y{paths[0][0][1]:.3f} F{s.travel_speed*60:.0f}",
               f"M109 S{s.temperature}"] + cooling(s, s.fan)
    filament_mm = 0.0
    motion_seconds = 0.0
    current = (paths[0][0][0], paths[0][0][1], clearance_z)
    for number, path in enumerate(paths, 1):
        result += [f"; STRAND {number}", f"G1 Z{clearance_z:.3f} F900",
                   f"G1 X{path[0][0]:.3f} Y{path[0][1]:.3f} F{s.travel_speed*60:.0f}",
                   f"G1 Z{path[0][2]:.3f} F900"]
        motion_seconds += abs(current[2]-clearance_z)/15 + math.dist(current[:2], path[0][:2])/s.travel_speed + (clearance_z-path[0][2])/15
        if s.retract:
            result.append(f"G1 E{s.retract:.5f} F1800")
        for i, (a, b) in enumerate(zip(path, path[1:])):
            anchor = i == 0 or i == len(path)-2
            # Round airborne strand; flattened rounded-rectangle bead on the rim.
            area = (0.45-s.layer_height)*s.layer_height + math.pi*(s.layer_height/2)**2 if anchor else math.pi*(s.strand_diameter/2)**2
            extrusion = math.dist(a, b) * area / (math.pi*(1.75/2)**2)
            speed = s.anchor_speed if anchor else s.speed
            result.append(f"G1 X{b[0]:.3f} Y{b[1]:.3f} Z{b[2]:.3f} E{extrusion:.5f} F{speed*60:.0f}")
            filament_mm += extrusion
            motion_seconds += math.dist(a, b)/speed
        if s.retract:
            result.append(f"G1 E{-s.retract:.5f} F1800")
        motion_seconds += 2*s.retract/30
        current = path[-1]
    result += [f"G1 Z{clearance_z:.3f} F900"]
    if s.retract != state.debt:
        result += [f"G1 E{s.retract-state.debt:.5f} F1800"]
    result += ["G92 E0", "M400", END]
    return result, {
        "pattern": pattern, "strands": len(paths), "max_strand_z_mm": round(max_z, 4),
        "strand_filament_mm": round(filament_mm, 3),
        "strand_motion_seconds_estimate": round(motion_seconds, 1),
        "estimate_excludes": "ring, startup, heating, acceleration, final park and firmware overhead",
        "clearance_z_mm": clearance_z,
        "physical_validation": "not tested on hardware",
    }


def patch_shutdown(lines, floor, max_z=250):
    """Never let suffix descend below strand clearance, even in later park moves."""
    result, changes = [], 0
    for line in lines:
        cmd, words = command(line)
        if cmd in ("G91", "G28", "G29", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G20") or (cmd == "G92" and any(a in words for a in "XYZ")):
            raise ValueError(f"Unsupported shutdown motion: {cmd}")
        if cmd in ("G2", "G3"):
            raise ValueError("Arcs in shutdown are unsupported")
        if cmd in ("G0", "G1") and "Z" in words:
            if words["Z"] > max_z:
                raise ValueError("Shutdown Z exceeds printer range")
            if words["Z"] < floor:
                code, separator, comment = line.partition(";")
                code = re.sub(r"\bZ[-+]?(?:\d+(?:\.\d*)?|\.\d+)", f"Z{floor:.3f}", code, count=1, flags=re.I)
                line = code.rstrip() + " ; bridge-art clearance" + (f"; {comment}" if separator else "")
                changes += 1
        result.append(line)
    if not any(command(line)[0] == "M104" and command(line)[1].get("S") == 0 for line in lines):
        raise ValueError("Base has no hotend shutdown after insertion marker")
    return result, changes


def combine(text: str, s: Settings, pattern: str):
    s.validate()
    prefix, suffix, state, machine_settings = split_base(text, s)
    block, report = strand_block(machine_settings, pattern, state)
    report["gcode_ring_center_mm"] = [machine_settings.center_x, machine_settings.center_y]
    suffix, changes = patch_shutdown(suffix, report["clearance_z_mm"], machine_settings.max_z)
    report["shutdown_z_moves_adjusted"] = changes
    # Firmware's old time estimates omit the custom paths; suppress progress updates.
    output = [line for line in prefix+block+suffix if not re.match(r"\s*M73(?:\s|$)", line)]
    return "\n".join(output)+"\n", report
