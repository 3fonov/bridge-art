# One-time OrcaSlicer setup

Use a task-specific copy of your PLA filament preset; keep your normal preset.

1. Select **Bambu Lab X1 Carbon, 0.4 nozzle**, your actual build plate, and PLA.
2. Import the generated `ring.stl`. Use one ring on one plate, centre at
   **X128 Y128**, Z bottom 0. Keep scale at 100%, outside diameter 150 mm,
   height matching the plan: **1.5 mm for new tests**, 3 mm for original plans.
   Do not orient it on edge.
3. For an exact 1.5 mm base use **0.15 mm layers**, first layer 0.15 mm.
   Original 3 mm plans can use 0.20 mm layers. Disable ironing to save time. Keep a solid
   top surface (at least three top shell layers); three walls are a useful
   starting point. Disable supports, brim, skirt, spiral vase, arc fitting and
   smooth timelapse. Use one filament, no tool changes. Retain relative extrusion.
   Arc fitting may also stay enabled: the builder supports XY I/J arcs and
   non-extruding spiral Z-hop travel. Unsupported arc modes are rejected.
4. In the copied **filament preset → Advanced → Filament end G-code**, prepend
   this standalone comment, leaving the existing end G-code beneath it:

   ```gcode
   ; BRIDGE_ART_INSERT
   ```

   The exact text is also in `filament-end-marker.txt`. Put it at the **start of
   filament end G-code**, not machine end or filament start. Expert mode may be
   needed to expose this field.
5. Slice. Verify an open ring with no material across the centre. Export the
   **sliced plate** as `.gcode.3mf` (or `.gcode` if available). A project 3MF
   without a sliced `Metadata/plate_1.gcode` is not a usable base.
6. Run `build`. The original file is untouched. Check the final `.gcode` in
   a G-code viewer and run the first test from the X1C's microSD card.

Keep the model centre at X128 Y128 even if the exported G-code is shifted by the
profile's `extruder_offset`. The CLI reads that metadata and applies the same
offset to its strands. Do not manually shift the ring to compensate.

The slicer retracts and turns off cooling before filament end G-code. The
insertion block tracks that retraction, lifts before XY travel, moves to the
first anchor, waits for the selected strand temperature and restores part
cooling. It uses absolute XYZ and relative E, and restores the original
retraction debt before the original suffix. Shutdown Z moves below the strand
clearance are raised; homing or relative XYZ moves in shutdown are rejected.

Startup, bed leveling, plate compensation and loading remain from your actual
OrcaSlicer-sliced export. The generator does not construct these from raw profile
templates and does not change installed presets.

References used to establish the envelope (implementation is original):

- [Bambu Studio end-of-print sequence used to investigate the shared G-code workflow](https://github.com/bambulab/BambuStudio/blob/v01.10.02.76/src/libslic3r/GCode.cpp#L2267)
- [Bambu Studio XYZ extrusion writer](https://github.com/bambulab/BambuStudio/blob/v01.10.02.76/src/libslic3r/GCodeWriter.cpp)
- [Prusa bridging guidance](https://help.prusa3d.com/article/poor-bridging_1802)

Simultaneous XYZ extrusion is a representable toolpath. An unsupported
140 mm PLA strand and reliable repeated crossings still need physical testing.

Software integration was checked with the locally installed **OrcaSlicer 2.5.1**:
this project's STL was sliced with X1C/0.4 mm, PLA, 0.20 mm layers, no brim or arc
fitting, and the marker in filament end G-code. Its single-plate sliced 3MF was
used to build all three tests. This was an offline validation using a temporary
settings directory; no installed presets or printer state were changed.
