/* Physical-width, reversible opaque chord fitting. Pure JS, also tested in Node. */
export const SIZE = 96;
export const PIN_COUNT = 360;
export const MIN_GAP = Math.ceil(PIN_COUNT * 0.035);
export const pins = Array.from({ length: PIN_COUNT }, (_, i) => {
  const angle = (i * 2 * Math.PI) / PIN_COUNT - Math.PI / 2;
  return [Math.cos(angle), Math.sin(angle)];
});
export const presets = [
  ["features", "Детали · светлее", 0.8],
  ["features", "Детали · насыщеннее", 1],
  ["tonal", "Свет и тень · мягче", 0.7],
  ["tonal", "Свет и тень · глубже", 1],
  ["multiscale", "Крупное и мелкое", 0.9],
]
  .flatMap(([algorithm, title, density]) =>
    [
      [1.2, 0.8, "Мягкий"],
      [1.1, 1, "Светлый"],
      [1, 1.15, "Сбалансированный"],
      [0.9, 1.4, "Контрастный"],
      [0.8, 1.7, "Глубокий"],
    ].map(([brightness, contrast, tone]) => ({
      algorithm,
      title,
      density,
      brightness,
      contrast,
      tone,
      line_limit: 800,
    })),
  )
  .map((preset, id) => ({ ...preset, id }));
const clamp = (x, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x));
let bank;
export function chordBank() {
  if (bank) return bank;
  const positions = pins.map((p) => p.map((v) => ((v + 1) * (SIZE - 1)) / 2));
  const pairs = [],
    starts = [0],
    pixelChunks = [],
    coverageChunks = [];
  const values = new Float64Array(SIZE * SIZE),
    marked = new Uint8Array(values.length);
  const counts = new Uint32Array(values.length);
  const width = (0.3 / 140) * (SIZE - 1);
  for (let a = 0; a < PIN_COUNT; a++)
    for (let b = a + 1; b < PIN_COUNT; b++) {
      if (Math.min(b - a, PIN_COUNT - b + a) < MIN_GAP) continue;
      const [x0, y0] = positions[a],
        [x1, y1] = positions[b];
      const length = Math.hypot(x1 - x0, y1 - y0),
        // A 60° chord is exactly half the diameter. Do not let rounding
        // change its sample count relative to algorithms.coverage.
        n = Math.ceil(length * 2 - 1e-10) + 1;
      const touched = [],
        factor = (width * length) / n;
      for (let i = 0; i < n; i++) {
        const x = x0 + ((x1 - x0) * i) / (n - 1),
          y = y0 + ((y1 - y0) * i) / (n - 1);
        const ix = Math.floor(x),
          iy = Math.floor(y),
          fx = x - ix,
          fy = y - iy;
        for (let dx = 0; dx < 2; dx++)
          for (let dy = 0; dy < 2; dy++) {
            const p =
              clamp(iy + dy, 0, SIZE - 1) * SIZE + clamp(ix + dx, 0, SIZE - 1);
            const c = (dx ? fx : 1 - fx) * (dy ? fy : 1 - fy) * factor;
            if (c <= 0) continue;
            if (!marked[p]) {
              marked[p] = 1;
              touched.push(p);
            }
            values[p] += c;
          }
      }
      touched.sort((a, b) => a - b);
      const cv = new Float32Array(touched.length);
      for (let i = 0; i < touched.length; i++) {
        const p = touched[i];
        cv[i] = values[p];
        values[p] = 0;
        marked[p] = 0;
        counts[p]++;
      }
      pixelChunks.push(new Uint16Array(touched));
      coverageChunks.push(cv);
      pairs.push([a, b]);
      starts.push(starts.at(-1) + touched.length);
    }
  const pixels = new Uint16Array(starts.at(-1)),
    coverage = new Float32Array(pixels.length);
  const offsets = new Uint32Array(counts.length + 1);
  for (let i = 0; i < counts.length; i++)
    offsets[i + 1] = offsets[i] + counts[i];
  const cursor = offsets.slice(),
    owners = new Uint16Array(pixels.length),
    reverseCoverage = new Float32Array(pixels.length);
  for (let i = 0; i < pairs.length; i++) {
    pixels.set(pixelChunks[i], starts[i]);
    coverage.set(coverageChunks[i], starts[i]);
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const at = cursor[pixels[j]]++;
      owners[at] = i;
      reverseCoverage[at] = coverage[j];
    }
  }
  bank = {
    pairs,
    starts: new Uint32Array(starts),
    pixels,
    coverage,
    offsets,
    owners,
    reverseCoverage,
  };
  return bank;
}

// Separable Gaussian convolution on the tiny objective grid, with clamped edges.
export function blur(input, radius) {
  const extent = Math.ceil(radius * 3),
    kernel = [];
  let sum = 0;
  for (let i = -extent; i <= extent; i++) {
    const k = Math.exp((-i * i) / (2 * radius * radius));
    kernel.push(k);
    sum += k;
  }
  const temp = new Float32Array(input.length),
    output = new Float32Array(input.length);
  for (let y = 0; y < SIZE; y++)
    for (let x = 0; x < SIZE; x++) {
      let value = 0;
      for (let k = -extent; k <= extent; k++)
        value +=
          input[y * SIZE + clamp(x + k, 0, SIZE - 1)] * kernel[k + extent];
      temp[y * SIZE + x] = value / sum;
    }
  for (let y = 0; y < SIZE; y++)
    for (let x = 0; x < SIZE; x++) {
      let value = 0;
      for (let k = -extent; k <= extent; k++)
        value +=
          temp[clamp(y + k, 0, SIZE - 1) * SIZE + x] * kernel[k + extent];
      output[y * SIZE + x] = value / sum;
    }
  return output;
}

export function objective(gray, params) {
  // Match the existing 192 -> 96 BOX preparation and aperture masking.
  const target = new Float32Array(SIZE * SIZE);
  for (let y = 0; y < 192; y++)
    for (let x = 0; x < 192; x++) {
      let v = clamp(
        ((gray[y * 192 + x] - 0.5) * params.contrast + 0.5) * params.brightness,
      );
      if ((x - 95.5) ** 2 + (y - 95.5) ** 2 > 95.5 ** 2) v = 1;
      if (params.algorithm !== "features") v = 1 - (1 - v) * params.density;
      target[(y >> 1) * SIZE + (x >> 1)] += v / 4;
    }
  const smooth = blur(target, 0.55),
    broad = blur(target, SIZE / 24),
    fine = blur(target, SIZE / 64);
  const contrastBase = blur(target, SIZE / 48),
    contrast = new Float32Array(target.length);
  const desired = new Float32Array(target.length),
    face = new Float32Array(target.length);
  for (let y = 0; y < SIZE; y++)
    for (let x = 0; x < SIZE; x++) {
      const i = y * SIZE + x,
        xx = (x * 2) / (SIZE - 1) - 1,
        yy = (y * 2) / (SIZE - 1) - 1;
      face[i] = Math.exp(-((xx / 0.65) ** 4 + ((yy - 0.22) / 0.75) ** 4));
      const darkness = Math.max(1 - smooth[i], 0),
        detail = Math.max(broad[i] - smooth[i], 0);
      let d;
      if (params.algorithm === "features")
        d = 0.72 * darkness ** 0.85 + 3.5 * detail;
      else if (params.algorithm === "multiscale")
        d =
          0.85 * darkness ** 0.9 +
          1.8 * detail +
          2 * Math.max(fine[i] - smooth[i], 0);
      else d = darkness ** 0.85 + 0.8 * detail;
      desired[i] =
        xx * xx + yy * yy > 1
          ? 0
          : clamp(
              d *
                (params.algorithm === "features" ? params.density : 1) *
                (0.65 + 0.35 * face[i]),
              0,
              0.95,
            );
      contrast[i] = Math.abs(smooth[i] - contrastBase[i]);
    }
  const neighborhood = blur(contrast, SIZE / 16),
    mass = blur(desired, SIZE / 10);
  const weights = new Float32Array(target.length),
    gain = { features: 2, multiscale: 1.2, tonal: 0.3 }[params.algorithm];
  for (let y = 0; y < SIZE; y++)
    for (let x = 0; x < SIZE; x++) {
      const i = y * SIZE + x,
        xx = (x * 2) / (SIZE - 1) - 1,
        yy = (y * 2) / (SIZE - 1) - 1;
      const rarity = clamp(desired[i] / (0.12 + mass[i]), 0, 3) ** 3;
      weights[i] =
        xx * xx + yy * yy > 1
          ? 0
          : (0.1 + 3 * face[i]) *
            (0.15 + rarity) *
            (1 +
              0.5 *
                gain *
                clamp(contrast[i] / (0.025 + neighborhood[i]), 0, 2));
    }
  return { desired, weights };
}

export function fit(desired, weights, lineLimit = 800) {
  if (!desired.some((v) => v > 0))
    return { pins, edges: [], metrics: { line_count: 0 } };
  const { pairs, starts, pixels, coverage, offsets, owners, reverseCoverage } =
    chordBank();
  const canvas = new Float64Array(desired.length),
    u = new Float64Array(desired.length),
    v = new Float64Array(weights);
  const scores = new Float64Array(pairs.length),
    used = new Uint8Array(pairs.length),
    selected = [];
  for (let i = 0; i < u.length; i++) u[i] = 2 * weights[i] * desired[i];
  for (let i = 0; i < pairs.length; i++) {
    let score = 0;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const p = pixels[j],
        c = coverage[j];
      score += c * (u[p] - c * v[p]);
    }
    scores[i] = score;
  }
  function update(index, remove) {
    for (let j = starts[index]; j < starts[index + 1]; j++) {
      const p = pixels[j],
        c = coverage[j];
      canvas[p] = remove
        ? clamp((canvas[p] - c) / (1 - c))
        : canvas[p] + (1 - canvas[p]) * c;
      const remaining = 1 - canvas[p],
        nu = 2 * weights[p] * (desired[p] - canvas[p]) * remaining,
        nv = weights[p] * remaining * remaining;
      const du = nu - u[p],
        dv = nv - v[p];
      u[p] = nu;
      v[p] = nv;
      for (let k = offsets[p]; k < offsets[p + 1]; k++) {
        const cv = reverseCoverage[k];
        scores[owners[k]] += cv * (du - cv * dv);
      }
    }
  }
  function bestUnused() {
    let best = -1,
      gain = 1e-7;
    for (let i = 0; i < scores.length; i++)
      if (!used[i] && scores[i] > gain) {
        gain = scores[i];
        best = i;
      }
    return best;
  }
  const error = () =>
    canvas.reduce(
      (sum, value, i) => sum + weights[i] * (desired[i] - value) ** 2,
      0,
    );
  const initial = error();
  for (let i = 0; i < lineLimit; i++) {
    const best = bestUnused();
    if (best < 0) break;
    selected.push(best);
    used[best] = 1;
    update(best, false);
  }
  const greedy = error();
  let replacements = 0;
  for (let i = 0; i < selected.length; i++) {
    const previous = selected[i];
    used[previous] = 0;
    update(previous, true);
    const best = bestUnused();
    selected[i] = best;
    if (best >= 0) {
      used[best] = 1;
      update(best, false);
    }
    if (best !== previous) replacements++;
  }
  const edges = selected.filter((i) => i >= 0).map((i) => pairs[i]);
  return {
    pins,
    edges,
    metrics: {
      working_size: SIZE,
      pin_count: PIN_COUNT,
      line_count: edges.length,
      strand_diameter_mm: 0.3,
      replacements,
      initial_weighted_error: initial,
      greedy_weighted_error: greedy,
      final_weighted_error: error(),
    },
  };
}
