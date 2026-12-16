# Preserved print plans

These are the exact JSON plans used for the tested tonal v4 and the next
features-light v5 experiment. Geometry and all print settings are retained.

- tonal-v4.json:312 lines, locally reinforced start; owner confirmed successful print.
- start-check-v4.json:short six-strand test using that same start profile.
- features-light-v5.json:226 lines in five layers, limited pin contacts,
  solid intermediate rim bands and1mm full annular top cover. Software checked;
  hardware result pending at the time of this commit.

Use an OrcaSlicer export of the1.5mm base ring as described in docs/slicing.md:

```sh
python3 -m bridge_art build --base ring-base-1.5mm.gcode.3mf --plan examples/features-light-v5.json --out prints/features-light-v5.gcode
```

Generated G-code, local slicing profiles, previews and experiment results stay
in ignored experiments/ and prints/ directories. The original image and mask
are in assets/.
