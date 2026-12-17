# Trusted sliced bases

`profiles.json` maps each printer (X1 Carbon, P1S, P1P) to its own OrcaSlicer G-code base and SHA-256 checksum. Each base includes the 150/140 mm ring, 1.5 mm foundation, one rounded top eyelet with a 5 mm hole, `; BRIDGE_ART_INSERT`, and matching machine startup/shutdown. These bases were sliced from the corresponding Orca machine profiles, rather than changing the printer name in X1C commands.

The application validates the checksum before each job and validates geometry and machine state before splicing. Files are packaged with the Python distribution, so a clean checkout does not depend on ignored experiments. `hanger-outline.json` is the sampled mesh outline used by the actual-strand preview.

The original no-eyelet X1C archive remains in the local experiment directory `experiments/buddha-v2/slicing/ring-base-1.5mm.gcode.3mf`, untouched. Its extracted G-code SHA-256 is `c14f19b548f9dd64cec773bd697fe6200625da23e40881e999ed0d270068c465`; a duplicate copy is not included in the web package.

Only the original X1C bridge start parameters have physical print confirmation. P1 printers, eyelet geometry, changed advanced parameters and the v5 layered cover remain software-checked until physical print results are reported.
