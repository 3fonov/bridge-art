from collections import Counter
import math
import unittest

from bridge_art.gcode import BEGIN,END,State,command
from bridge_art.geometry import Settings
from bridge_art.image_gcode import image_block,combine_image
from bridge_art.layers import schedule_layers
from test_bridge_art import sliced_ring


def pins():
    return [[math.cos(i*math.pi/12),math.sin(i*math.pi/12)] for i in range(24)]


class LayersAndCoverTests(unittest.TestCase):
    def test_hot_anchor_is_spread_without_losing_or_duplicating_chords(self):
        original=[[0,i] for i in range(6,18)]+[[i,i+6] for i in range(1,6)]
        layers=schedule_layers(pins(),original,max_edges=7)
        self.assertGreaterEqual(len(layers),6)
        self.assertEqual(Counter(tuple(sorted(e)) for group in layers for e in group),
                         Counter(tuple(sorted(e)) for e in original))
        self.assertEqual(layers,schedule_layers(pins(),original,max_edges=7))
        for group in layers:
            self.assertLessEqual(len(group),7)
            self.assertLessEqual(max(Counter(a for a,b in group).values()),1)
            self.assertLessEqual(max(Counter(b for a,b in group).values()),1)
            self.assertLessEqual(max(Counter(v for e in group for v in e).values()),2)

    def test_exact_one_mm_cover_is_last_and_only_covers_annulus(self):
        s=Settings(height=1.5)
        code,report=combine_image(sliced_ring(s),s,pins(),[[0,12],[12,3]],layer_counts=[1,1],
                                  max_starts_per_pin=1,max_contacts_per_pin=2,
                                  solid_rim_between_layers=True,top_cover_mm=1)
        phase=code.split(BEGIN)[1].split(END)[0]
        self.assertEqual(len(report['top_cover_layers']),5)
        self.assertEqual(report['max_print_z_mm'],3.1)
        self.assertEqual(report['rim_top_before_cover_mm'],2.1)
        self.assertEqual(report['top_cover_layers'][-1]['z_mm'],3.1)
        self.assertEqual(phase.count('; SOLID_RIM '),2)
        self.assertGreater(phase.index('; TOP_COVER_BEGIN'),phase.index('; STRAND 2'))
        in_cover=False;zs=set();radii=[]
        for line in phase.splitlines():
            if line.startswith('; TOP_COVER_BEGIN'):in_cover=True
            cmd,w=command(line)
            if in_cover and cmd=='G1' and w.get('E',0)>0 and 'X' in w:
                zs.add(w['Z']);radii.append(math.hypot(w['X']-128,w['Y']-128))
        self.assertEqual(zs,{2.3,2.5,2.7,2.9,3.1})
        self.assertAlmostEqual(min(radii),70.225,delta=.002)
        self.assertAlmostEqual(max(radii),74.775,delta=.002)
        for line in code.split(END)[1].splitlines():
            cmd,w=command(line)
            if cmd=='G1' and 'Z' in w:self.assertGreaterEqual(w['Z'],report['clearance_z_mm'])

    def test_layer_limits_and_cover_support_are_enforced(self):
        s=Settings(height=1.5);edges=[[0,12],[0,6]]
        invalid=[{'layer_counts':[1]}, {'layer_counts':[0,2]},
                 {'layer_counts':[2],'max_starts_per_pin':1},
                 {'layer_counts':[2],'max_contacts_per_pin':1},
                 {'top_cover_mm':1}, {'solid_rim_between_layers':True,'top_cover_mm':.25}]
        for opts in invalid:
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                image_block(s,pins(),edges,State(),**opts)

    def test_solid_rim_and_cover_material_is_accounted_for(self):
        s=Settings(height=1.5)
        lines,report=image_block(s,pins(),[[0,12]],State(debt=.8),
                                 solid_rim_between_layers=True,top_cover_mm=1)
        total=sum(command(l)[1].get('E',0) for l in lines if command(l)[0]=='G1')
        self.assertAlmostEqual(total,report['strand_filament_mm'],delta=.05)
        self.assertEqual(report['locking_circles'],0)
        self.assertEqual(report['top_cover_mm'],1)


if __name__=='__main__':unittest.main()
