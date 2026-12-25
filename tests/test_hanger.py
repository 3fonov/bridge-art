"""Audit the committed eyelet mesh without a runtime Shapely dependency."""
from collections import Counter, defaultdict
import math
from pathlib import Path
import struct
import unittest


class HangerMeshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Path('assets/slicing/ring-hanger.stl').read_bytes()
        count = struct.unpack_from('<I', data, 80)[0]
        if len(data) != 84 + count*50:
            raise AssertionError('Invalid binary STL size')
        cls.triangles = []
        for offset in range(84, len(data), 50):
            values = struct.unpack_from('<12fH', data, offset)
            cls.triangles.append([tuple(round(x, 5) for x in values[j:j+3]) for j in (3, 6, 9)])

    def test_closed_connected_manifold_with_two_holes(self):
        edges = Counter()
        oriented = Counter()
        neighbors = defaultdict(set)
        vertices = set()
        volume = 0
        for a,b,c in self.triangles:
            vertices.update((a,b,c))
            for u,v in ((a,b),(b,c),(c,a)):
                self.assertNotEqual(u,v)
                edges[tuple(sorted((u,v)))] += 1
                oriented[(u,v)] += 1
                neighbors[u].add(v); neighbors[v].add(u)
            volume += (a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6
        self.assertEqual(set(edges.values()), {2})
        self.assertTrue(all(oriented[(u,v)] == oriented[(v,u)] for u,v in oriented))
        visited = set(); stack = [next(iter(vertices))]
        while stack:
            vertex = stack.pop()
            if vertex in visited: continue
            visited.add(vertex); stack.extend(neighbors[vertex]-visited)
        self.assertEqual(visited, vertices)
        self.assertEqual(len(vertices)-len(edges)+len(self.triangles), -2)
        self.assertGreater(volume, math.pi*(75**2-70**2)*1.5)
        self.assertLess(volume, (math.pi*(75**2-70**2)+math.pi*5.5**2)*1.5)
        self.assertEqual({p[2] for p in vertices}, {0,1.5})

    def test_top_boundaries_have_140mm_aperture_and_5mm_eyelet(self):
        top = [t for t in self.triangles if all(p[2] == 1.5 for p in t)]
        edges = Counter(tuple(sorted((a,b))) for t in top for a,b in zip(t,t[1:]+t[:1]))
        adjacency = defaultdict(set)
        for (a,b), count in edges.items():
            if count == 1: adjacency[a].add(b); adjacency[b].add(a)
        self.assertEqual({len(n) for n in adjacency.values()}, {2})
        unseen = set(adjacency); loops=[]
        while unseen:
            group=set();stack=[next(iter(unseen))]
            while stack:
                p=stack.pop()
                if p in group: continue
                group.add(p);stack.extend(adjacency[p]-group)
            unseen-=group;loops.append(group)
        self.assertEqual(len(loops),3)
        aperture = next(loop for loop in loops if all(abs(math.hypot(p[0],p[1])-70)<.001 for p in loop))
        eyelet = next(loop for loop in loops if all(abs(math.hypot(p[0],p[1]-77.5)-2.5)<.001 for p in loop))
        self.assertGreater(len(aperture),100)
        self.assertAlmostEqual(max(p[0] for p in eyelet)-min(p[0] for p in eyelet),5,places=3)
        outer=next(loop for loop in loops if loop is not aperture and loop is not eyelet)
        self.assertAlmostEqual(max(p[1] for p in outer),83,places=2)
        # A sharp boolean union has no contour outside both source circles.
        # These shoulder vertices verify the rounded junction actually exists.
        shoulder=[p for p in outer if math.hypot(p[0],p[1])>75.01 and math.hypot(p[0],p[1]-77.5)>5.51]
        self.assertGreater(len(shoulder),20)


    def test_stl_export_uses_eyelet_mesh(self):
        import tempfile
        from bridge_art.geometry import Settings, ring_stl
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'ring.stl'
            ring_stl(target,Settings(height=1.5,hanger=True))
            self.assertEqual(target.read_bytes(),Path('assets/slicing/ring-hanger.stl').read_bytes())
        with self.assertRaises(ValueError):
            Settings(diameter=160,hanger=True).validate()
        with self.assertRaises(ValueError):
            Settings(center_y=175,hanger=True).validate()

    def test_real_printer_bases_keep_offsets_and_clear_shutdown(self):
        from bridge_art.geometry import Settings
        from bridge_art.gcode import END, command
        from bridge_art.image_gcode import combine_image
        from bridge_art.web_pipeline import profiles, trusted_base
        settings=Settings(height=1.5,temperature=220,retract=.4,hanger=True)
        pins=[[math.cos(i*math.pi/12),math.sin(i*math.pi/12)] for i in range(24)]
        self.assertEqual(len(profiles()), 10)
        for key, profile in profiles().items():
            with self.subTest(printer=key):
                base=trusted_base(key)
                settings=Settings(height=1.5,temperature=220,retract=.4,hanger=True, center_x=profile.get('center_x',128),center_y=profile.get('center_y',128),bed_width=profile.get('bed_width',256),bed_depth=profile.get('bed_depth',256))
                self.assertIn('; printer_model = '+profile['label'],base)
                code,report=combine_image(base,settings,pins,[[0,12]],solid_rim_between_layers=True,top_cover_mm=1)
                self.assertEqual(report['gcode_ring_center_mm'],[profile.get('center_x',128),profile.get('center_y',128)-(2 if key in ('x1c','p1s','p1p') else 0)])
                self.assertEqual(report['max_print_z_mm'],2.8)
                self.assertEqual(len(report['top_cover_layers']),5)
                for line in code.split(END)[1].splitlines():
                    cmd,words=command(line)
                    if cmd in ('G0','G1') and 'Z' in words:
                        self.assertGreaterEqual(words['Z'],report['clearance_z_mm'])


if __name__ == '__main__': unittest.main()
