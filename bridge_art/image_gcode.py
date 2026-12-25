"""Ramped image chords, rim priming and two locking circles per batch."""

import math
import re
from collections import Counter

from .geometry import Settings
from .gcode import BEGIN, END, split_base, patch_shutdown, cooling


def chord_path(s, first, last, z):
    a = (s.center_x+first[0]*s.radius, s.center_y-first[1]*s.radius, z)
    b = (s.center_x+last[0]*s.radius, s.center_y-last[1]*s.radius, z)
    distance = math.dist(a, b)
    if distance <= 2*s.ramp_length:
        raise ValueError("Chord is too short for the selected risers")
    ux, uy = (b[0]-a[0])/distance, (b[1]-a[1])/distance
    radius = s.radius+s.anchor_length
    return [
        (s.center_x+first[0]*radius, s.center_y-first[1]*radius, z), a,
        (a[0]+ux*s.ramp_length, a[1]+uy*s.ramp_length, z+s.ramp_height),
        (b[0]-ux*s.ramp_length, b[1]-uy*s.ramp_length, z+s.ramp_height), b,
        (s.center_x+last[0]*radius, s.center_y-last[1]*radius, z),
    ]


def validate_chords(pins, edges):
    if not 16 <= len(pins) <= 1000 or not 1 <= len(edges) <= 5000:
        raise ValueError("Expected 16–1000 pins and 1–5000 chords")
    for pin in pins:
        if len(pin) != 2 or not all(math.isfinite(x) for x in pin) or abs(math.hypot(*pin)-1) > 0.00001:
            raise ValueError("All pins must lie on the unit circle")
    for edge in edges:
        if len(edge) != 2 or any(type(i) is not int or not 0 <= i < len(pins) for i in edge) or edge[0] == edge[1]:
            raise ValueError("Invalid chord endpoint indices")


def bridge_moves(path, initial_flow_ratio=1.0, initial_length_mm=15.0,
                 start_flow_ratio=1.0, start_speed_ratio=1.0,
                 start_length_mm=2.0, start_transition_mm=3.0):
    """Optionally boost the start of a bridge, independent of XY direction."""
    if not math.isfinite(initial_flow_ratio) or not 1 <= initial_flow_ratio <= 1.5:
        raise ValueError("Initial flow ratio must be 1–1.5")
    if not math.isfinite(initial_length_mm) or not 1 <= initial_length_mm <= 20:
        raise ValueError("Initial length must be 1–20 mm")
    for name,value,low,high in (("Start flow ratio",start_flow_ratio,1,1.5),
                                ("Start speed ratio",start_speed_ratio,0.5,1),
                                ("Start length",start_length_mm,0.5,5),
                                ("Start transition",start_transition_mm,0.5,10)):
        if not math.isfinite(value) or not low<=value<=high:
            raise ValueError(f"{name} must be {low}–{high}")
    local_start = start_flow_ratio>1 or start_speed_ratio<1
    travelled = 0.0
    for i,(a,b) in enumerate(zip(path,path[1:])):
        anchor = i == 0 or i == len(path)-2
        if anchor:
            yield b, initial_flow_ratio if i == 0 else 1.0, True, 1.0
            continue
        length = math.dist(a,b)
        active_length = max(initial_length_mm if initial_flow_ratio>1 else 0,
                            start_length_mm+start_transition_mm if local_start else 0)
        split=max(0.0,min(length,active_length-travelled))
        cuts=[0.0,length]
        if split>0:
            count=max(1,math.ceil(split/(0.5 if local_start else 1.0)))
            cuts.extend(split*j/count for j in range(1,count+1))
            boundaries=(start_length_mm,start_length_mm+start_transition_mm,initial_length_mm) if local_start else (initial_length_mm,)
            for boundary in boundaries:
                if 0<boundary-travelled<length:
                    cuts.append(boundary-travelled)
        cuts=sorted(set(cuts))
        for start,end in zip(cuts,cuts[1:]):
            if end-start<1e-9:
                continue
            mid_distance=travelled+(start+end)/2
            scale=1+(initial_flow_ratio-1)*max(0,min(1,1-mid_distance/initial_length_mm))
            weight=max(0,min(1,1-(mid_distance-start_length_mm)/start_transition_mm)) if local_start else 0
            scale+=max(0,start_flow_ratio-scale)*weight
            speed_scale=1-(1-start_speed_ratio)*weight
            point=tuple(a[k]+(b[k]-a[k])*end/length for k in range(3))
            yield point,scale,False,speed_scale
        travelled+=length


def image_block(s, pins, edges, state, batch_size=200, initial_flow_ratio=1.0, initial_length_mm=15.0,
                start_flow_ratio=1.0, start_speed_ratio=1.0,
                start_length_mm=2.0, start_transition_mm=3.0,
                layer_counts=None, max_starts_per_pin=None, max_contacts_per_pin=None,
                solid_rim_between_layers=False, top_cover_mm=0.0):
    s.validate()
    validate_chords(pins, edges)
    # Validate experiment parameters even if the first path would fail later.
    list(bridge_moves(chord_path(s,pins[edges[0][0]],pins[edges[0][1]],s.height+s.layer_height),
                      initial_flow_ratio,initial_length_mm,start_flow_ratio,start_speed_ratio,
                      start_length_mm,start_transition_mm))
    if type(batch_size) is not int or not 1 <= batch_size <= 200:
        raise ValueError("Batch size must be 1–200")
    if layer_counts is None:
        layer_counts=[min(batch_size,len(edges)-i) for i in range(0,len(edges),batch_size)]
    if not isinstance(layer_counts,list) or not layer_counts or any(type(n) is not int or not 1<=n<=batch_size for n in layer_counts) or sum(layer_counts)!=len(edges):
        raise ValueError("Layer counts must partition every chord within the layer capacity")
    for limit in (max_starts_per_pin,max_contacts_per_pin):
        if limit is not None and (type(limit) is not int or not 1<=limit<=200):
            raise ValueError("Pin limits must be 1–200")
    if type(solid_rim_between_layers) is not bool:
        raise ValueError("Solid-rim flag must be boolean")
    if solid_rim_between_layers and 2*s.layer_height>.300001:
        raise ValueError("Solid rim layers require bridge layer height at most 0.15 mm")
    if not math.isfinite(top_cover_mm) or not 0<=top_cover_mm<=2 or abs(top_cover_mm/.2-round(top_cover_mm/.2))>1e-6:
        raise ValueError("Top cover must be 0–2 mm in 0.2 mm increments")
    if top_cover_mm and not solid_rim_between_layers:
        raise ValueError("A full top cover requires solid supporting rim layers")
    groups=[];offset=0
    for count in layer_counts:
        group=edges[offset:offset+count];offset+=count
        starts=Counter(a for a,b in group);contacts=Counter(v for edge in group for v in edge)
        if max_starts_per_pin is not None and max(starts.values())>max_starts_per_pin:
            raise ValueError("Layer exceeds start limit at a pin")
        if max_contacts_per_pin is not None and max(contacts.values())>max_contacts_per_pin:
            raise ValueError("Layer exceeds contact limit at a pin")
        groups.append(group)
    batches = len(groups)
    # Each batch deposits endpoints, then a layer of two concentric locking tracks.
    # The next batch lands on those raised tracks, not on unsupported high anchors.
    max_anchor_z = s.height+s.layer_height+(batches-1)*2*s.layer_height
    rim_top=s.height+batches*2*s.layer_height
    max_print_z = max(max_anchor_z+max(s.ramp_height, s.layer_height),rim_top+top_cover_mm)
    clear_z = round(max(max_print_z+s.clearance, state.z), 3)
    if clear_z>s.max_z:
        raise ValueError("Generated print exceeds printer Z range")
    lines = [BEGIN, "; profile = risers-with-rim-locks-v2", "M400", "G90", "M83",
             "M220 S100", "M221 S100", "M204 S500", f"G1 Z{clear_z:.3f} F900"]
    if start_flow_ratio>1 or start_speed_ratio<1:
        lines.append(f"; LOCAL_START flow={start_flow_ratio:.3f} speed_ratio={start_speed_ratio:.3f} length_mm={start_length_mm:g} transition_mm={start_transition_mm:g}")
    current = (state.x, state.y, clear_z)
    debt = state.debt
    filament = motion_seconds = 0.0
    travel_count = 0
    sections = []
    cover_sections=[]
    feed_area = math.pi*(1.75/2)**2
    rim_area = (0.45-s.layer_height)*s.layer_height+math.pi*(s.layer_height/2)**2
    strand_area = math.pi*(s.strand_diameter/2)**2

    def extrusion(point, area, speed):
        nonlocal current, filament, motion_seconds
        distance = math.dist(current, point)
        amount = distance*area/feed_area
        lines.append(f"G1 X{point[0]:.3f} Y{point[1]:.3f} Z{point[2]:.3f} E{amount:.5f} F{speed*60:.0f}")
        filament += amount
        motion_seconds += distance/speed
        current = point

    def retract(target):
        nonlocal debt, motion_seconds
        if abs(debt-target)>1e-8:
            lines.append(f"G1 E{debt-target:.5f} F1800")
            motion_seconds += abs(debt-target)/30
        debt = target

    def travel(point):
        nonlocal current, motion_seconds, travel_count
        retract(s.retract)
        lines.extend([f"G1 Z{clear_z:.3f} F900",
                      f"G1 X{point[0]:.3f} Y{point[1]:.3f} F{s.travel_speed*60:.0f}",
                      f"G1 Z{point[2]:.3f} F900"])
        motion_seconds += abs(current[2]-clear_z)/15+math.dist(current[:2],point[:2])/s.travel_speed+abs(clear_z-point[2])/15
        current = point
        travel_count += 1
        retract(0)

    def circle_points(radius, z, end_angle=2*math.pi, start_angle=0, segments=360):
        return [(s.center_x+radius*math.cos(start_angle+(end_angle-start_angle)*i/segments),
                 s.center_y+radius*math.sin(start_angle+(end_angle-start_angle)*i/segments),z) for i in range(segments+1)]

    def solid_rim(z, layer_height, width, phase, layer_number):
        # Overlapping concentric beads fill all 5 mm of the annulus. Every
        # intermediate band is a full 0.30 mm bead above the previous solid band,
        # supporting the final cover across its entire width.
        count=math.ceil((s.border-width)/(width*.95))+1
        area=(width-layer_height)*layer_height+math.pi*(layer_height/2)**2
        angle=(layer_number*.61803398875%1)*2*math.pi
        lines.append(f"; {phase} layer={layer_number} z={z:.3f} height={layer_height:.3f} tracks={count}")
        for i in range(count):
            radius=s.radius+width/2+(s.border-width)*i/(count-1)
            circle=circle_points(radius,z,end_angle=angle+2*math.pi,start_angle=angle)
            if i==0:travel(circle[0])
            else:extrusion(circle[0],area,25)
            speed=25 if i in (0,count-1) else 50
            for point in circle[1:]:extrusion(point,area,speed)
        return count

    printed=0
    for batch in range(batches):
        z = s.height+s.layer_height+batch*2*s.layer_height
        group = groups[batch]
        first = chord_path(s,pins[group[0][0]],pins[group[0][1]],z)[0]
        angle = math.atan2(first[1]-s.center_y,first[0]-s.center_x)
        radius = s.radius+s.anchor_length
        primer = circle_points(radius,z,angle,angle-12/radius,48)
        # Heat above the rim before lowering; then extrude 12 mm continuously
        # along supported rim and directly into the first anchor, without a retract.
        retract(s.retract)
        lines += [f"G1 Z{clear_z:.3f} F900",
                  f"G1 X{primer[0][0]:.3f} Y{primer[0][1]:.3f} F{s.travel_speed*60:.0f}",
                  f"M109 S{s.temperature}"] + cooling(s, 0)
        current = (primer[0][0],primer[0][1],clear_z)
        lines.append(f"; RIM_PRIME batch={batch+1} length_mm=12")
        travel(primer[0])
        for point in primer[1:]:
            extrusion(point,rim_area*1.1,8)
        lines.append(cooling(s, s.fan)[0])
        for number, (a,b) in enumerate(group,printed+1):
            path = chord_path(s,pins[a],pins[b],z)
            lines.append(f"; STRAND {number} batch={batch+1}")
            if math.dist(current,path[0])>0.001:
                travel(path[0])
            for point,scale,anchor,speed_scale in bridge_moves(path,initial_flow_ratio,initial_length_mm,
                    start_flow_ratio,start_speed_ratio,start_length_mm,start_transition_mm):
                extrusion(point,(rim_area if anchor else strand_area)*scale,8 if anchor else s.speed*speed_scale)
        printed+=len(group)
        lock_z = z+s.layer_height
        # Outer track supports the next batch's anchors; inner track traps the
        # other end of the radial anchor strokes. Both remain on solid ring.
        if solid_rim_between_layers:
            solid_rim(lock_z,2*s.layer_height,.5,"SOLID_RIM",batch+1)
        else:
            for number,radius in enumerate((s.radius+s.anchor_length,s.radius+1),1):
                lines.append(f"; LOCK_CIRCLE batch={batch+1} pass={number} radius={radius:.3f}")
                circle = circle_points(radius,lock_z)
                travel(circle[0])
                for point in circle[1:]:
                    extrusion(point,rim_area,s.anchor_speed)
        starts=Counter(a for a,b in group);contacts=Counter(v for edge in group for v in edge)
        sections.append({"batch":batch+1,"strands":len(group),"anchor_z_mm":round(z,3),
                         "bridge_z_mm":round(z+s.ramp_height,3),"lock_z_mm":round(lock_z,3),
                         "max_starts_per_pin":max(starts.values()),"max_contacts_per_pin":max(contacts.values())})
    if top_cover_mm:
        lines.append(f"; TOP_COVER_BEGIN thickness_mm={top_cover_mm:g} bottom_z={rim_top:.3f}")
        for layer in range(1,round(top_cover_mm/.2)+1):
            z=rim_top+.2*layer
            tracks=solid_rim(z,.2,.45,"TOP_COVER",layer)
            cover_sections.append({"layer":layer,"z_mm":round(z,3),"height_mm":.2,"tracks":tracks})
        lines.append("; TOP_COVER_END")
    retract(state.debt)
    lines += [f"G1 Z{clear_z:.3f} F900","G92 E0","M400",END]
    return lines, {"profile":"risers-with-rim-locks-v2","strands":len(edges),"batches":sections,
                   "base_height_mm":s.height,"max_print_z_mm":round(max_print_z,3),
                   "locking_circles":0 if solid_rim_between_layers else 2*batches,"rim_prime_length_per_batch_mm":12,
                   "solid_rim_between_layers":solid_rim_between_layers,"rim_top_before_cover_mm":round(rim_top,3),
                   "top_cover_mm":top_cover_mm,"top_cover_layers":cover_sections,
                   "initial_flow_ratio":initial_flow_ratio,"initial_length_mm":initial_length_mm,
                   "start_flow_ratio":start_flow_ratio,"start_speed_ratio":start_speed_ratio,
                   "start_length_mm":start_length_mm,"start_transition_mm":start_transition_mm,
                   "strand_filament_mm":round(filament,2),"motion_seconds_estimate":round(motion_seconds,1),
                   "estimate_excludes":"base ring, heating, acceleration and firmware overhead",
                   "clearance_z_mm":clear_z,"retracted_travels":travel_count,
                   "physical_validation":"v2 priming, caps and dense image network require a print test"}


def combine_image(text, s, pins, edges, batch_size=200, initial_flow_ratio=1.0, initial_length_mm=15.0,
                  start_flow_ratio=1.0, start_speed_ratio=1.0,
                  start_length_mm=2.0, start_transition_mm=3.0,
                  layer_counts=None,max_starts_per_pin=None,max_contacts_per_pin=None,
                  solid_rim_between_layers=False,top_cover_mm=0.0):
    prefix,suffix,state,machine = split_base(text,s)
    block,report = image_block(machine,pins,edges,state,batch_size,initial_flow_ratio,initial_length_mm,
                              start_flow_ratio,start_speed_ratio,start_length_mm,start_transition_mm,
                              layer_counts,max_starts_per_pin,max_contacts_per_pin,solid_rim_between_layers,top_cover_mm)
    suffix,changes = patch_shutdown(suffix,report["clearance_z_mm"],machine.max_z)
    report.update({"shutdown_z_moves_adjusted":changes,"gcode_ring_center_mm":[machine.center_x,machine.center_y]})
    return "\n".join(line for line in prefix+block+suffix if not re.match(r"\s*M73(?:\s|$)",line))+"\n",report
