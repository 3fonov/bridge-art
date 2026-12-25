"""Millimetre geometry; independent of the printer envelope."""

from dataclasses import asdict, dataclass
import math
from pathlib import Path
import struct


@dataclass(frozen=True)
class Settings:
    diameter: float = 150.0
    border: float = 5.0
    height: float = 3.0
    center_x: float = 128.0
    center_y: float = 128.0
    layer_height: float = 0.15
    strand_diameter: float = 0.3
    anchor_length: float = 3.0
    speed: float = 25.0
    anchor_speed: float = 15.0
    temperature: int = 210
    fan: int = 255
    ramp_height: float = 0.3
    ramp_length: float = 5.0
    retract: float = 0.8
    travel_speed: float = 100.0
    clearance: float = 2.0
    hanger: bool = False
    bed_width: float = 256.0
    bed_depth: float = 256.0
    max_z: float = 250.0
    fan_channel: int = 1
    auxiliary_fan: bool = True

    def validate(self):
        if type(self.hanger) is not bool:
            raise ValueError("hanger must be boolean")
        for key, value in asdict(self).items():
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{key} must be a finite number")
        limits = {
            "diameter": (50, 200), "border": (3, 10), "height": (1, 10),
            "layer_height": (0.1, 0.25), "strand_diameter": (0.15, 0.45),
            "anchor_length": (1, self.border - 0.6), "speed": (5, 80),
            "anchor_speed": (5, 30), "temperature": (190, 230), "fan": (0, 255),
            "ramp_height": (0.05, 1), "ramp_length": (1, 15),
            "retract": (0, 1.5), "travel_speed": (10, 150), "clearance": (1, 10),
        }
        for key, (low, high) in limits.items():
            if not low <= getattr(self, key) <= high:
                raise ValueError(f"{key} must be in [{low}, {high}]")
        if self.fan_channel not in (-1, 1) or type(self.auxiliary_fan) is not bool:
            raise ValueError("Unsupported cooling configuration")
        if not (160 <= self.bed_width <= 500 and 160 <= self.bed_depth <= 500 and 100 <= self.max_z <= 500):
            raise ValueError("Unsupported build volume")
        if self.hanger:
            if self.diameter != 150 or self.border != 5:
                raise ValueError("Eyelet geometry requires the 150/140 mm ring")
            if self.center_y + 83 > self.bed_depth-5:
                raise ValueError("Eyelet must fit the bed with a 5 mm margin")
        if self.border >= self.diameter / 2:
            raise ValueError("Ring must have an opening")
        for center, size in ((self.center_x, self.bed_width), (self.center_y, self.bed_depth)):
            if not self.diameter / 2 + 5 <= center <= size-5 - self.diameter / 2:
                raise ValueError("Ring must fit printer bed with a 5 mm margin")

    @property
    def radius(self):
        return self.diameter / 2 - self.border


def ring_stl(path: Path, s: Settings, segments=360):
    """Closed annulus with outward normals, centred at the STL origin."""
    s.validate()
    if s.hanger:
        # The same audited mesh used by the trusted sliced bases. Scale only Z.
        data=bytearray((Path(__file__).with_name("data")/"ring-hanger.stl").read_bytes())
        count=struct.unpack_from("<I",data,80)[0]
        for index in range(count):
            for offset in (20,32,44):
                position=84+index*50+offset
                z=struct.unpack_from("<f",data,position)[0]
                struct.pack_into("<f",data,position,z*s.height/1.5)
        path.write_bytes(data)
        return
    triangles = []
    for i in range(segments):
        a, b = 2 * math.pi * i / segments, 2 * math.pi * ((i + 1) % segments) / segments
        def point(r, angle, z):
            return (r * math.cos(angle), r * math.sin(angle), z)
        o0, o1 = (point(s.diameter / 2, t, 0) for t in (a, b))
        i0, i1 = (point(s.radius, t, 0) for t in (a, b))
        O0, O1 = (point(s.diameter / 2, t, s.height) for t in (a, b))
        I0, I1 = (point(s.radius, t, s.height) for t in (a, b))
        triangles.extend([
            (o0, o1, O1), (o0, O1, O0), (i0, I0, I1), (i0, I1, i1),
            (O0, O1, I1), (O0, I1, I0), (o0, i1, o1), (o0, i0, i1),
        ])
    with path.open("wb") as f:
        f.write(b"Bridge Art calibration ring (mm)".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(triangles)))
        for a, b, c in triangles:
            u, v = [b[j] - a[j] for j in range(3)], [c[j] - a[j] for j in range(3)]
            n = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            length = math.sqrt(sum(x*x for x in n))
            f.write(struct.pack("<12fH", *(x/length for x in n), *a, *b, *c, 0))


PATTERNS = ("spans-flat", "crossings-flat", "crossings-ramp")


def strands(s: Settings, pattern: str):
    """Each path has two on-rim anchors, with its unsupported part between them."""
    s.validate()
    if pattern not in PATTERNS:
        raise ValueError(f"Unknown pattern: {pattern}")
    z = s.height + s.layer_height
    chords = []
    if pattern == "spans-flat":
        for fraction in (2/7, 4/7, 11/14, 1):
            length = 2 * s.radius * fraction
            offset = math.sqrt(max(0, s.radius**2 - (length/2)**2))
            chords.append(((-length/2, offset), (length/2, offset)))
    else:
        # Six distinct diameters: five subsequent crossings at the centre.
        for i in range(6):
            angle = i * math.pi / 6
            p = (s.radius * math.cos(angle), s.radius * math.sin(angle))
            chords.append((p, (-p[0], -p[1])))
    paths = []
    for a, b in chords:
        length = math.dist(a, b)
        ux, uy = (b[0]-a[0])/length, (b[1]-a[1])/length
        # Extend along the chord until each endpoint lies anchor_length inside the rim.
        target_r = s.radius + s.anchor_length
        dot = a[0]*ux + a[1]*uy
        extension = dot + math.sqrt(dot*dot + target_r**2 - s.radius**2)
        start = (a[0]-extension*ux, a[1]-extension*uy)
        end = (b[0]+extension*ux, b[1]+extension*uy)
        points = [(*start, z), (*a, z)]
        if pattern == "crossings-ramp":
            points.extend([
                (a[0]+ux*s.ramp_length, a[1]+uy*s.ramp_length, z+s.ramp_height),
                (b[0]-ux*s.ramp_length, b[1]-uy*s.ramp_length, z+s.ramp_height),
            ])
        points.extend([(*b, z), (*end, z)])
        paths.append([(x+s.center_x, y+s.center_y, h) for x, y, h in points])
    return paths


def preview_svg(s: Settings, pattern: str):
    paths = strands(s, pattern)
    def coordinates(points):
        return " ".join(f"{x:.3f},{256-y:.3f}" for x, y, _ in points)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 282">',
             '<rect width="256" height="282" fill="#faf8f3"/>',
             f'<circle cx="{s.center_x}" cy="{256-s.center_y}" r="{s.radius+s.border/2}" '
             f'fill="none" stroke="#102c47" stroke-width="{s.border}"/>']
    for i, points in enumerate(paths):
        lines += [f'<polyline points="{coordinates(points)}" fill="none" stroke="#c55a32" stroke-width="0.5"/>',
                  f'<text x="{points[0][0]+1:.2f}" y="{256-points[0][1]-2:.2f}" font-size="3">{i+1}</text>']
    profile = paths[0]
    total = sum(math.dist(a[:2], b[:2]) for a, b in zip(profile, profile[1:]))
    distance, side = 0.0, []
    for i, point in enumerate(profile):
        if i:
            distance += math.dist(profile[i-1][:2], point[:2])
        side.append(f"{20+216*distance/total:.3f},{235-25*(point[2]-profile[0][2]):.3f}")
    side_points = " ".join(side)
    lines += ['<text x="20" y="218" font-family="sans-serif" font-size="4">First strand · side profile (Z exaggerated)</text>',
              f'<polyline points="{side_points}" fill="none" stroke="#c55a32" stroke-width="0.7"/>']
    lines += [f'<text x="15" y="248" font-family="sans-serif" font-size="6">{pattern}</text>',
              '<text x="15" y="259" font-family="sans-serif" font-size="4">Top view · numbers show print order</text>',
              f'<text x="15" y="268" font-family="sans-serif" font-size="4">Z {s.height+s.layer_height:.2f}'
              f'–{max(p[2] for path in paths for p in path):.2f} mm · strand Ø {s.strand_diameter} mm</text>', '</svg>']
    return "\n".join(lines) + "\n"
