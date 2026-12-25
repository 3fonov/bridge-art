from collections import Counter
from dataclasses import replace
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

from bridge_art.gcode import BEGIN, END, MARKER, State, arc_points, combine, command, load_base, split_base, strand_block
from bridge_art.geometry import PATTERNS, Settings, ring_stl, strands


def sliced_ring(s=Settings(), debt=0.8):
    """Synthetic envelope, not a printable machine startup."""
    lines = ["; OrcaSlicer test fixture - NOT A PRINT FILE", "G90", "M83", "G92 E0"]
    for z in (0.2, s.height):
        lines += ["; CHANGE_LAYER", f"G1 Z{z}"]
        for r in (s.radius+0.2, s.diameter/2-0.2):
            points = [(s.center_x+r*math.cos(i*math.pi/32), s.center_y+r*math.sin(i*math.pi/32)) for i in range(65)]
            lines += [f"G0 X{points[0][0]} Y{points[0][1]}"]
            lines.extend(f"G1 X{x} Y{y} E0.2 F1500" for x, y in points[1:])
    lines += [f"G1 E{-debt} F1800", "M106 S0", "M981 S0 P20000", MARKER,
              "M400", "G92 E0", "G1 E-0.8 F1800", f"G1 Z{s.height+0.5} F900",
              "G1 X65 Y245 F12000", "G1 Y265 F3000", "M140 S0", "M106 S0", "M104 S0",
              "M17 S", "M17 Z0.4", f"G1 Z{s.height+100} F600", f"G1 Z{s.height+98}",
              "M17 R", "M73 P100 R0", "; EXECUTABLE_BLOCK_END",
              "; printer_model = Bambu Lab X1 Carbon", "; nozzle_diameter = 0.4", "; filament_type = PLA", "; extruder_offset = 0x0"]
    return "\n".join(lines)+"\n"


class GeometryTests(unittest.TestCase):
    def test_closed_positive_volume_ring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"ring.stl"
            ring_stl(path, Settings())
            data = path.read_bytes()
        count = struct.unpack_from("<I", data, 80)[0]
        self.assertEqual(len(data), 84+50*count)
        edges, volume = Counter(), 0
        for offset in range(84, len(data), 50):
            values = struct.unpack_from("<12fH", data, offset)
            a, b, c = [tuple(round(x, 5) for x in values[start:start+3]) for start in (3,6,9)]
            for u, v in ((a,b),(b,c),(c,a)):
                edges[tuple(sorted((u,v)))] += 1
            volume += (a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6
        self.assertEqual(set(edges.values()), {2})
        self.assertAlmostEqual(volume, math.pi*(75**2-70**2)*3, delta=1)

    def test_chord_lengths_and_rim_anchors(self):
        s = Settings()
        paths = strands(s, "spans-flat")
        for path, expected in zip(paths, (40,80,110,140)):
            self.assertAlmostEqual(math.dist(path[1],path[-2]), expected)
            for endpoint in (path[0],path[-1]):
                self.assertAlmostEqual(math.hypot(endpoint[0]-128,endpoint[1]-128), 73)

    def test_ramps_extrude_up_then_down_to_rim(self):
        s = Settings()
        for path in strands(s,"crossings-ramp"):
            self.assertGreater(path[2][2], path[1][2])
            self.assertLess(path[-2][2], path[-3][2])
            self.assertEqual(path[0][2], path[-1][2])
            self.assertAlmostEqual(max(p[2] for p in path),3.45)

    def test_reject_invalid_settings(self):
        for key,value in (("speed",float("nan")),("temperature",250),("ramp_height",-1),("center_x",40),("anchor_length",5)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                replace(Settings(),**{key:value}).validate()


class GcodeTests(unittest.TestCase):
    def test_unused_pla_preset_is_accepted_without_tool_changes(self):
        out,_ = combine(sliced_ring().replace("filament_type = PLA", "filament_type = PLA;PLA"), Settings(), "spans-flat")
        self.assertIn(BEGIN,out)

    def test_clockwise_counterclockwise_and_helical_arcs(self):
        start, end = (1,0,3), (-1,0,3)
        for cmd, expected_y in (("G3",1),("G2",-1)):
            points = arc_points(cmd,{"I":-1,"J":0},start,end)
            middle = points[len(points)//2]
            self.assertAlmostEqual(middle[0],0,delta=0.05)
            self.assertAlmostEqual(middle[1],expected_y,delta=0.01)
        points = arc_points("G3",{"I":-1,"J":0,"P":1},start,(1,0,3.4))
        self.assertEqual(points[-1],(1,0,3.4))
        self.assertGreater(len(points),50)

    def test_full_circle_deposition_validated_and_preserved(self):
        extra = "G0 X202.8 Y128\nG3 I-74.8 J0 E1\nG2 I-74.8 J0 E1\n"
        out,_ = combine(sliced_ring().replace(MARKER,extra+MARKER),Settings(),"spans-flat")
        self.assertIn(extra,out)
        # A full circle through the empty centre must not escape endpoint-only checks.
        bad = "G0 X202.8 Y128\nG3 I-37.4 J0 E1\n"
        with self.assertRaises(ValueError):
            combine(sliced_ring().replace(MARKER,bad+MARKER),Settings(),"spans-flat")
        with self.assertRaises(ValueError):
            combine(sliced_ring().replace(MARKER,"G3 I-74.8 J0 Z3.2 E1\n"+MARKER),Settings(),"spans-flat")

    def test_insertion_and_shutdown_never_descend_below_clearance(self):
        for pattern in PATTERNS:
            with self.subTest(pattern=pattern):
                out, report = combine(sliced_ring(), Settings(), pattern)
                self.assertEqual(out.count(BEGIN),1)
                self.assertEqual(out.count(END),1)
                self.assertNotIn(MARKER,out)
                self.assertNotIn("M73 P100",out)
                shutdown = out.split(END)[1]
                for line in shutdown.splitlines():
                    cmd, w = command(line)
                    if cmd in ("G0","G1") and "Z" in w:
                        self.assertGreaterEqual(w["Z"],report["clearance_z_mm"]-0.001)
                self.assertIn("M104 S0",shutdown)
                self.assertEqual(report["shutdown_z_moves_adjusted"],1)

    def test_debt_restored_and_real_extrusion_matches_report(self):
        for initial in (0,0.8,1.2):
            for pattern in PATTERNS:
                _,_,state,_ = split_base(sliced_ring(debt=initial),Settings())
                self.assertAlmostEqual(state.debt,initial)
                block,report = strand_block(Settings(),pattern,state)
                e = sum(command(line)[1].get("E",0) for line in block if command(line)[0]=="G1")
                # All pure retraction/unretraction moves cancel across the entire block.
                self.assertAlmostEqual(e,report["strand_filament_mm"],delta=0.001)

    def test_slicer_nozzle_offset_is_applied_to_generated_paths(self):
        base = sliced_ring(replace(Settings(),center_y=126)).replace("extruder_offset = 0x0","extruder_offset = 0x2")
        out,report = combine(base,Settings(),"crossings-flat")
        self.assertEqual(report["gcode_ring_center_mm"],[128,126])
        self.assertIn("G1 X201.000 Y126.000",out)

    def test_simultaneous_xyz_extrusion_uses_3d_distance(self):
        s = Settings()
        block,_ = strand_block(s,"crossings-ramp",State())
        commands = [command(line) for line in block]
        ramp = next(w for cmd,w in commands if cmd=="G1" and w.get("Z")==3.45 and "E" in w)
        expected = math.hypot(s.ramp_length,s.ramp_height)*(s.strand_diameter/1.75)**2
        self.assertAlmostEqual(ramp["E"],expected,delta=0.00001)

    def test_reject_unmarked_or_already_modified_file(self):
        for text in (sliced_ring().replace(MARKER,""), sliced_ring()+MARKER, BEGIN+sliced_ring()):
            with self.assertRaises(ValueError):
                combine(text,Settings(),"spans-flat")

    def test_reject_wrong_printer_nozzle_material_geometry(self):
        base = sliced_ring()
        bad = [base.replace("Bambu Lab X1 Carbon","Unknown printer"),
               base.replace("nozzle_diameter = 0.4","nozzle_diameter = 0.6"),
               base.replace("filament_type = PLA","filament_type = PETG"),
               sliced_ring(replace(Settings(),center_x=120)),
               sliced_ring(replace(Settings(),height=2.8)),
               base.replace(MARKER,"G1 X128 Y128 E2\n"+MARKER)]
        for text in bad:
            with self.assertRaises(ValueError):
                combine(text,Settings(),"spans-flat")

    def test_p1_models_use_the_same_geometry_validation(self):
        for printer in ("Bambu Lab P1S", "Bambu Lab P1P"):
            with self.subTest(printer=printer):
                base = sliced_ring().replace("Bambu Lab X1 Carbon", printer)
                code, report = combine(base, Settings(), "spans-flat")
                self.assertIn("M104 S0", code)
                self.assertEqual(report["gcode_ring_center_mm"], [128, 128])
                with self.assertRaises(ValueError):
                    combine(base.replace("nozzle_diameter = 0.4", "nozzle_diameter = 0.6"), Settings(), "spans-flat")

    def test_reject_unsafe_modes_shutdown_and_heater_boundary(self):
        for inserted in ("G91", "G28", "G92 Z0", "G2 X200 Y128 I1 J2", "M104 S0", "M84"):
            with self.subTest(inserted=inserted), self.assertRaises(ValueError):
                combine(sliced_ring().replace(MARKER,inserted+"\n"+MARKER),Settings(),"spans-flat")
        for cmd in ("G91", "G28", "G92 Z0", "G1 Z300", "G1 Z{max_layer_z}"):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                combine(sliced_ring().replace(MARKER,MARKER+"\n"+cmd),Settings(),"spans-flat")

    def test_3mf_single_plate_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"ring.gcode.3mf"
            with zipfile.ZipFile(path,"w") as archive:
                archive.writestr("Metadata/plate_1.gcode",sliced_ring())
            self.assertEqual(load_base(path),sliced_ring())
            with zipfile.ZipFile(path,"a") as archive:
                archive.writestr("Metadata/plate_2.gcode",sliced_ring())
            with self.assertRaises(ValueError):
                load_base(path)


class CliTests(unittest.TestCase):
    def test_prepare_build_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = [sys.executable,"-m","bridge_art"]
            result = subprocess.run(args+["prepare","--out",str(root/"plans")],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue((root/"plans"/"index.html").exists())
            base = root/"base.gcode"
            base.write_text(sliced_ring(replace(Settings(),height=1.5)))
            cmd = args+["build","--base",str(base),"--plan",str(root/"plans"/"spans-flat.json"),"--out",str(root/"out.gcode")]
            result = subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads((root/"out.report.json").read_text())["strands"],4)
            original = (root/"out.gcode").read_bytes()
            result = subprocess.run(cmd,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual((root/"out.gcode").read_bytes(),original)


if __name__ == "__main__":
    unittest.main()
