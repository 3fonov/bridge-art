# Bridge Art

Сайт: [bridge-art.trifonov.studio](https://bridge-art.trifonov.studio).
Пуш в `main` запускает тесты и публикацию через GitHub Actions → git → Dokku.
Подробности: [развёртывание](docs/deployment.md).

## Веб-интерфейс

Локальное приложение: фото → круговой кадр → режим обработки → реальные
непрозрачные нити → полный G-code для карты памяти или USB-флешки.
Доступны 11 моделей Bambu Lab, Creality, Prusa, Elegoo и Anycubic с соплом 0,4 мм для PLA.
У каждой модели собственная основа OrcaSlicer и размещение на столе.
Список и ограничения: [поддерживаемые принтеры](docs/printers.md).
Основание включает одно верхнее ушко с отверстием 5 мм и скруглённым переходом.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[web]'
.venv/bin/python -m bridge_art.web --port 8765
```

Откройте [http://127.0.0.1:8765](http://127.0.0.1:8765).
Фото, подбор трёх вариантов, превью и сборка G-code обрабатываются в браузере
пользователя. Сервер отдаёт только файлы приложения и основы принтеров; фото и
рассчитанные нити на него не отправляются.
Подробности: [настройки, ограничения и воспроизводимость](docs/web.md).

[Сравнение алгоритмов](docs/portrait-comparison.md) — десять методов
на одном кадре, включая подбор по SSIM, яркости и локальному контрасту. Добавьте `?compare=1` к адресу мастерской.
При кадрировании можно выбрать один из трёх режимов. «Фото» сохраняет прежний
подбор по локальному контрасту. «Портрет» усиливает детали в центре кольца.
«Геометрия» выделяет фигуру на однотонном фоне и учитывает её симметрию.
Каждый режим предлагает три эскиза. Прежние 25 вариантов доступны по `?legacy=1`.

Проверенные старт v4 и tonal на X1C имеют физическое подтверждение.
Профили остальных принтеров, ушко и конструкция v5 с поясами/крышкой проверены в ПО;
их физическая проверка ещё предстоит.

Experimental command-line generator for an open-centre, bridge-line artwork:
**150 mm outside diameter, 5 mm radial border, 140 mm opening**.
New experiments use a **1.5 mm base ring**; the original plans retain 3 mm.
First target: **Bambu Lab X1 Carbon, 0.4 mm nozzle, 1.75 mm PLA**.

The original bridge tests were reported broadly successful by the owner, except
that the first strand failed to attach in all variants. The new image prototype
adds on-rim priming and locking circles; these changes still need hardware tests.
Crossings may weld together. The objective is minimum artwork height and print time.

## Image prototype, v2

Latest features test: `experiments/features-v5/index.html` / `features-light.gcode`.
226 chords are distributed over five levels, at most one start and one end per
pin per level. Solid intermediate rim bands support a final1mm annular cover.
The1.5mm base, validated v4 bridge start and open140mm centre are retained.
Total rim height4mm; estimated complete print about59minutes.

Latest tonal print: `experiments/tonal-v4/index.html` / `tonal.gcode`. Following
physical feedback, the first 2 mm now use 20 mm/s and 140% flow, transitioning
back over 3 mm to the tested v3 profile. The 312-chord image geometry is retained.

Three rendering strategies convert images to chords: tonal, feature-weighted
and multiscale detail preparation. They share a global subpixel opaque-area
optimizer with chord replacement. The current browser gallery fits up to
800 chords on 360 pins. It progressively draws accepted chords for each of
three independent fits. The selected chords go directly into print assembly.
See [v2 workflow and print notes](docs/buddha-v2.md) for the earlier experiments.
For the supplied Buddha image, open `experiments/buddha-v2/index.html`; it contains
the comparisons, ready-built G-code and a short priming/locking test.

The image command needs NumPy and Pillow (`pip install '.[images]'`). The original
calibration commands still use only the standard library.

```sh
python3 -m bridge_art portrait --image assets/buddha-original.png --crop 70 170 315 415 --silhouette assets/buddha-silhouette.json --out experiments/buddha-next --lines 600
python3 -m bridge_art build --base experiments/buddha-v2/slicing/ring-base-1.5mm.gcode.3mf --plan experiments/buddha-next/tonal/plan.json --out prints/buddha-tonal.gcode
```

## Run

Python 3.10+; no external runtime dependencies. Run from this directory:

```sh
python3 -m bridge_art prepare --out experiments
open experiments/index.html
```

This creates `ring.stl`, three test plans, numbered SVG previews and a CSV for
recording results. The STL is centred at the origin; OrcaSlicer must place its
centre at **X128 Y128**, with its bottom on the plate.

Follow the [one-time OrcaSlicer setup](docs/slicing.md), slice that ring with
your plate and PLA profile, then export it as `ring-base.gcode.3mf` or plain
`ring-base.gcode`. Keep the original export; each experiment reuses it:

```sh
python3 -m bridge_art build --base ring-base.gcode.3mf --plan experiments/spans-flat.json --out prints/01-spans.gcode
python3 -m bridge_art build --base ring-base.gcode.3mf --plan experiments/crossings-flat.json --out prints/02-crossings.gcode
python3 -m bridge_art build --base ring-base.gcode.3mf --plan experiments/crossings-ramp.json --out prints/03-ramp.gcode
```

Each output is a **complete print**, containing the original ring startup and
layers, custom strands, and adjusted shutdown. Each requires a fresh plate/ring;
do not run a second complete file on an existing print. Inspect the final plain
G-code in a viewer, copy it to microSD and select it on the X1C. A sliced 3MF may
be read as input; output is plain G-code. No printer connection or upload occurs.

## Test order

1. **spans-flat** — four independent parallel chords: 40, 80, 110 and 140 mm
   unsupported lengths on the default ring. With the new 1.5 mm base they pass at Z1.65 mm (old saved plans: Z3.15).
2. **crossings-flat** — six diameters crossing at the centre, all at Z1.65 mm for the new base.
   This deliberately tests repeated welded crossings, including possible buildup
   and nozzle interference. Progress only after the first test succeeds.
3. **crossings-ramp** — the same six diameters. Each strand attaches on the rim
   at Z1.65, rises while extruding over 5 mm to Z1.95, crosses horizontally, then
   descends while extruding over 5 mm and attaches to the far rim at Z1.65.
   This is a shallow up/flat/down experiment, not an accumulated layer stack.

All three use 3 mm radial anchor penetration, 25 mm/s bridge speed, 15 mm/s
anchor speed, 210 °C, full part cooling, auxiliary fan off, and a 0.30 mm target
round strand diameter. These are **initial experimental settings**, not a
validated material profile. The ring retains the base export's bed and filament
settings. Travels retract and lift above the maximum commanded strand height.

Record attachment, sag, breakage, nozzle snags, finished height and actual time
in `observations.csv`. Compare flat/ramped crossings under identical settings.
If a span fails, stop and tune before advancing to repeated crossings. Change
one parameter at a time; each run gets a new directory:

```sh
python3 -m bridge_art prepare --out experiments-speed35 --speed 35
```

Other options: `--temperature`, `--strand-diameter`, `--fan`, `--ramp-height`,
`--ramp-length`. See `python3 -m bridge_art prepare --help`. JSON plans contain
the complete settings used; builds validate their ranges. Use the same sliced
ring only while its geometry and placement still match the plan.

## What is checked

The builder checks X1C/0.4/PLA metadata, the explicit insertion marker, the ring's
extruding paths, position and height, relative extrusion mode and final retraction.
It applies the slicer's XY nozzle offset when aligning strands with the ring;
the plan centre is in model coordinates, not already-offset machine coordinates.
It validates XY arcs with relative I/J centres, including non-extruding spiral
Z-hop travel; original ring arc commands are preserved. Unused PLA presets in
the slicer project are allowed, while actual material changes are rejected.
It rejects nonplanar depositing ring paths, extra objects, brim, supports,
unexpected coordinate resets, incompatible shutdown moves and heater/motor
shutdown before the marker. It restores extrusion/cooling explicitly and raises
shutdown Z moves below the final clearance. It never rewrites the input file or
overwrites an existing output.

These checks do not prove adhesion, cooling, sag, real strand thickness, or
clearance from deformed strands. Same-height crossings intentionally revisit
deposited material. SVGs show commanded geometry rather than a sag simulation.
The report's strand time is a kinematic estimate; ring/startup/heating,
acceleration and firmware overhead are excluded. Original slicer totals and
thumbnails remain ring-only; timed M73 progress updates are removed.

```sh
python3 -m unittest discover -s tests -v
```

Python/JavaScript interoperability tests also require Node.js 20+.
Browser performance checks are described in [docs/browser-performance.md](docs/browser-performance.md).

Next milestones: test v2 attachment/locking and portrait fidelity → refine image
controls. P1 compatibility follows X1C calibration.
