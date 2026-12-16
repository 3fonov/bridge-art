# Buddha image experiments, v2

The owner reported that the first three bridge tests generally worked, but the
first strand failed to attach in every variant. Requested changes: lower the
ring to 1.5 mm, prefer extruding ramps, lock endpoints with two circles, and
compare three independently developed image-to-line approaches.

## Printable files

Open `experiments/buddha-v2/index.html` for the full gallery.

1. `experiments/buddha-v2/00-prime-and-lock.gcode`: four ramped chords with
   unsupported spans approximately 43, 82, 109 and 140 mm. This isolates the new
   first-line attachment and locking moves before committing to a portrait.
2. `experiments/buddha-v2/final/tonal/print.gcode`: tonal portrait.
3. `experiments/buddha-v2/final/features/print.gcode`: stronger feature contrast.
4. `experiments/buddha-v2/final/multiscale/print.gcode`: multiscale portrait.

Each is a complete fresh print including its own ring, startup and shutdown.
Copy plain G-code to microSD and start on the X1C with PLA in AMS A1, as in the
original export. Do not slice the generated G-code again.

## Geometry and first-line attachment

The base ring is 150/140 mm in diameter and exactly 1.5 mm tall. Its source was
resliced in OrcaSlicer 2.5.1 using the owner's saved X1C/PLA settings where they
map to the exported profile, with 0.15 mm layers, three walls, three top/bottom
layers, no brim/support and no ironing. This is a new slice, not a truncated
3 mm G-code file. All task-specific slicing profiles are in `slicing/`; installed
presets were not edited. Orca estimates the base at 17m28s, versus 29m06s for the
owner's old 3 mm export. These are slicer estimates rather than measured times.

Each batch starts with 12 mm of extrusion on the supported rim, at 8 mm/s with
the part fan off. It flows directly into the first anchor without a retraction.
Cooling then returns to full for the airborne strands. Anchor strokes use
8 mm/s, bridges 25 mm/s and 220 °C PLA, matching the owner's source temperature.
Travel retraction is 0.4 mm; the source's retraction debt is restored for shutdown.

A strand rises 0.30 mm over 5 mm while extruding, crosses horizontally, then
descends over 5 mm to attach to the opposite rim. These are ramps, not printed
vertical posts. No guarantee is made that the physical filament follows the
commanded profile exactly.

After up to 200 lines, two concentric tracks at radii 73 and 71 mm trap the
radial anchor strokes. The outer track also supports the next batch's anchors.
Each batch adds 0.30 mm of rim height including endpoints and locking tracks.
Thus **1.5 mm means the base**, not the final height after strands and locks.
The report lists each batch's Z levels and the final height. Travels and the
original shutdown clear the maximum commanded height.

## Three independent approaches

- `algorithms/tonal.py`: perceptual tonal error and facial-interior weighting.
- `algorithms/features.py`: global, feature-weighted selection with stronger
  contrast and subsequent endpoint ordering.
- `algorithms/multiscale.py`: three resolutions, local contrast and facial weights.

All share one source image, crop, manually defined background silhouette, contrast
stretch, 240 rim anchors, a 600-line ceiling and a nominal opaque 0.30 mm strand
width. They may stop earlier when additional lines worsen their objective. Their
internal objective values are not compared directly: the common metric uses
the blurred physical-width raster against the common target.

The first full-head comparison spent too many chords on silhouette and hair.
A tighter face crop gives clearer facial structure, so its three variants were
built for printing. Full-head previews remain in `head-final/` for comparison.
The source and all crop/mask settings are retained for reproducibility.

Image resemblance remains approximate. These are geometric image checks, not
hardware validation: dense welded intersections can still sag, pile up or snag
the nozzle. The first-line priming and locking changes also need a physical test.

## Verification

Run `python3 -m unittest discover -s tests -v`. Checks cover the original envelope,
arc-fitted source paths, XY offsets, ring geometry, extrusion state, ramp moves,
continuous priming into the first line, on-rim locking, supported batch heights
and shutdown clearance. The final job audit additionally checks the actual
exported files against their selected chord plans and reports.
