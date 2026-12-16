from dataclasses import replace
import math
import unittest

from bridge_art.gcode import BEGIN,END,State,command
from bridge_art.geometry import Settings
from bridge_art.image_gcode import bridge_moves,chord_path,combine_image,image_block,validate_chords
from test_bridge_art import sliced_ring


def pins():
    return [[math.cos(i*math.pi/12),math.sin(i*math.pi/12)] for i in range(24)]


class ImagePrintTests(unittest.TestCase):
    def test_prime_flows_into_first_line_without_retract(self):
        block,report=image_block(Settings(height=1.5),pins(),[[0,12],[12,3]],State(debt=0.8))
        prime=next(i for i,line in enumerate(block) if line.startswith('; RIM_PRIME'))
        first=next(i for i,line in enumerate(block) if line.startswith('; STRAND 1'))
        # Priming itself unretracts once at its beginning, then flows continuously.
        extrusion=[command(line) for line in block[prime:first]]
        self.assertGreater(sum(cmd=='G1' and w.get('E',0)>0 and 'X' in w for cmd,w in extrusion),30)
        self.assertFalse(any(cmd=='G1' and w.get('E',0)<0 for cmd,w in extrusion))
        second=next(i for i,line in enumerate(block) if line.startswith('; STRAND 2'))
        self.assertFalse(any(command(line)[1].get('E',0)<0 for line in block[first:second]))
        self.assertEqual(report['locking_circles'],2)

    def test_batch_layers_supported_by_locking_tracks(self):
        block,report=image_block(Settings(height=1.5),pins(),[[0,12],[12,3],[3,15]],State(),batch_size=2)
        self.assertEqual(report['locking_circles'],4)
        self.assertAlmostEqual(report['batches'][0]['lock_z_mm'],1.8)
        self.assertAlmostEqual(report['batches'][1]['anchor_z_mm'],1.95)
        self.assertAlmostEqual(report['max_print_z_mm'],2.25)
        self.assertEqual(sum(line.startswith('; LOCK_CIRCLE') for line in block),4)

    def test_physical_coordinate_flip_and_risers(self):
        s=Settings(height=1.5)
        path=chord_path(s,[0,-1],[0,1],1.65)
        self.assertEqual(path[0][1],201)
        self.assertEqual(path[-1][1],55)
        self.assertGreater(path[2][2],path[1][2])
        self.assertLess(path[-2][2],path[-3][2])
        self.assertEqual(path[0][2],path[-1][2])

    def test_caps_stay_on_rim_and_shutdown_clears_network(self):
        s=Settings(height=1.5)
        text,report=combine_image(sliced_ring(s),s,pins(),[[0,12]])
        block=text.split(BEGIN)[1].split(END)[0]
        cap=False
        for line in block.splitlines():
            if line.startswith('; LOCK_CIRCLE'):cap=True
            cmd,w=command(line)
            if cap and cmd=='G1' and w.get('E',0)>0 and 'X' in w:
                self.assertGreaterEqual(math.hypot(w['X']-128,w['Y']-128),70.9)
                self.assertLessEqual(math.hypot(w['X']-128,w['Y']-128),73.1)
        for line in text.split(END)[1].splitlines():
            cmd,w=command(line)
            if cmd=='G1' and 'Z' in w:
                self.assertGreaterEqual(w['Z'],report['clearance_z_mm'])

    def test_extrusion_balance_includes_prime_and_caps(self):
        for debt in (0,0.4,0.8):
            lines,report=image_block(Settings(height=1.5),pins(),[[0,12]],State(debt=debt))
            total=sum(command(line)[1].get('E',0) for line in lines if command(line)[0]=='G1')
            self.assertAlmostEqual(total,report['strand_filament_mm'],delta=0.01)

    def test_invalid_image_geometry_rejected(self):
        with self.assertRaises(ValueError):validate_chords([[0,0]]*24,[[0,12]])
        with self.assertRaises(ValueError):validate_chords(pins(),[[0,100]])
        with self.assertRaises(ValueError):image_block(Settings(),pins(),[[0,12]],State(),batch_size=201)
        with self.assertRaises(ValueError):chord_path(Settings(),[1,0],[1,0],3.15)

    def test_initial_flow_boost_follows_start_in_both_directions(self):
        s=Settings(height=1.5)
        for first,last in (([-1,0],[1,0]),([1,0],[-1,0])):
            path=chord_path(s,first,last,1.65)
            moves=list(bridge_moves(path,1.25,15))
            self.assertEqual(moves[0],(path[1],1.25,True,1.0))
            self.assertEqual(moves[-1],(path[-1],1.0,True,1.0))
            scales=[scale for _,scale,anchor,_ in moves if not anchor]
            self.assertGreater(scales[0],1.24)
            self.assertEqual(scales[-1],1.0)
            self.assertTrue(all(a>=b for a,b in zip(scales,scales[1:])))
            # Boosted segments remain within the first 15 mm after leaving the rim.
            last_boost=[point for point,scale,anchor,_ in moves if not anchor and scale>1][-1]
            self.assertLessEqual(math.dist(last_boost,path[1]),15.01)

    def test_initial_boost_extrusion_balance_and_parameter_bounds(self):
        normal,normal_report=image_block(Settings(height=1.5),pins(),[[0,12]],State(debt=.8))
        boosted,report=image_block(Settings(height=1.5),pins(),[[0,12]],State(debt=.8),initial_flow_ratio=1.25)
        self.assertGreater(report['strand_filament_mm'],normal_report['strand_filament_mm'])
        total=sum(command(line)[1].get('E',0) for line in boosted if command(line)[0]=='G1')
        self.assertAlmostEqual(total,report['strand_filament_mm'],delta=.01)
        self.assertEqual(report['max_print_z_mm'],normal_report['max_print_z_mm'])
        path=chord_path(Settings(),[-1,0],[1,0],3.15)
        for ratio,length in ((0.8,15),(2,15),(1.25,0),(float('nan'),15)):
            with self.assertRaises(ValueError):list(bridge_moves(path,ratio,length))

    def test_local_start_holds_two_mm_then_restores_speed_and_flow(self):
        for first,last in (([-1,0],[1,0]),([1,0],[-1,0])):
            path=chord_path(Settings(height=1.5),first,last,1.65)
            moves=list(bridge_moves(path,1.25,15,1.4,.8,2,3))
            previous=path[0];distance=0
            for point,flow,anchor,speed in moves:
                if anchor:
                    self.assertEqual(speed,1)
                    previous=point
                    continue
                length=math.dist(previous,point)
                if distance+length<=2.000001:
                    self.assertAlmostEqual(flow,1.4)
                    self.assertAlmostEqual(speed,.8)
                if distance>=5-1e-6:
                    self.assertEqual(speed,1)
                if distance>=15-1e-6:
                    self.assertEqual(flow,1)
                distance+=length
                previous=point
            self.assertAlmostEqual(distance,140+2*(math.hypot(5,.3)-5))

    def test_local_start_changes_material_and_time_without_changing_geometry(self):
        s=Settings(height=1.5)
        _,before=image_block(s,pins(),[[0,12]],State(),initial_flow_ratio=1.25)
        lines,after=image_block(s,pins(),[[0,12]],State(),initial_flow_ratio=1.25,
                                 start_flow_ratio=1.4,start_speed_ratio=.8)
        self.assertGreater(after['strand_filament_mm'],before['strand_filament_mm'])
        self.assertGreater(after['motion_seconds_estimate'],before['motion_seconds_estimate'])
        self.assertEqual(after['max_print_z_mm'],before['max_print_z_mm'])
        e=sum(command(line)[1].get('E',0) for line in lines if command(line)[0]=='G1')
        self.assertAlmostEqual(e,after['strand_filament_mm'],delta=.01)
        path=chord_path(s,[-1,0],[1,0],1.65)
        for options in ({'start_speed_ratio':0},{'start_flow_ratio':2},{'start_length_mm':0},{'start_transition_mm':float('nan')}):
            with self.assertRaises(ValueError):list(bridge_moves(path,**options))


if __name__=='__main__':unittest.main()
