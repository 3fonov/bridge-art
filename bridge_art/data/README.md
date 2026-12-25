# Встроенные основы принтеров

`profiles.json` связывает 10 моделей с отдельными G-code основаниями и SHA-256.
Размеры столов, центр, предел Z и канал вентилятора задаются для каждой модели.
Существующие X1C/P1 основы сохранены без переслайсинга.

The application validates the checksum before each job and validates geometry and machine state before splicing. Files are packaged with the Python distribution, so a clean checkout does not depend on ignored experiments. `hanger-outline.json` is the sampled mesh outline used by the actual-strand preview.

The original no-eyelet X1C archive remains in the local experiment directory `experiments/buddha-v2/slicing/ring-base-1.5mm.gcode.3mf`, untouched. Its extracted G-code SHA-256 is `c14f19b548f9dd64cec773bd697fe6200625da23e40881e999ed0d270068c465`; a duplicate copy is not included in the web package.

Only the original X1C bridge start parameters have physical print confirmation. P1 printers, eyelet geometry, changed advanced parameters and the v5 layered cover remain software-checked until physical print results are reported.

Новые модели, источники и переслайсинг: [профили принтеров](../../docs/printers.md).
