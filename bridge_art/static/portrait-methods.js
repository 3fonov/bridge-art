// Experimental inverse rendering on the browser's physical chord dictionary.
// Input is the whole crop. No information about the evaluation regions is used.
import { blur, chordBank, pins, SIZE } from "./solver.js";

const count = SIZE * SIZE;
const clamp = (x) => Math.min(1, Math.max(0, x));

// Work in optical depth so that crossing strands add approximately linearly.
// Downweight the rim, where all chords have to terminate.
function prepare(gray) {
  const darkness = new Float32Array(count);
  for (let y = 0; y < 2 * SIZE; y++)
    for (let x = 0; x < 2 * SIZE; x++) {
      if ((x - 95.5) ** 2 + (y - 95.5) ** 2 > 95.5 ** 2) continue;
      darkness[(y >> 1) * SIZE + (x >> 1)] += (1 - gray[y * 2 * SIZE + x]) / 4;
    }

  const tone = blur(darkness, 0.65);
  const local = blur(darkness, 3.2);
  const depth = new Float32Array(count);
  const weight = new Float32Array(count);
  for (let p = 0; p < count; p++) {
    const x = (2 * (p % SIZE)) / (SIZE - 1) - 1;
    const y = (2 * Math.floor(p / SIZE)) / (SIZE - 1) - 1;
    const r2 = x * x + y * y;
    const detail = tone[p] - local[p];
    const center = Math.exp(-((x / 0.69) ** 4 + (y / 0.81) ** 4));
    weight[p] =
      clamp((1 - r2) * 7) *
      (0.12 + center) *
      (1 + 6 * Math.abs(detail) + 1.6 * tone[p]);
    depth[p] = -Math.log(1 - 0.91 * clamp(tone[p] + 0.48 * detail));
  }
  return { tone, depth, weight };
}

// A and Aᵀ without ever materializing the dense pixel-by-chord matrix.
function project(coefficients) {
  const { starts, pixels, coverage } = chordBank();
  const field = new Float64Array(count);
  for (let i = 0; i < coefficients.length; i++) {
    const value = coefficients[i];
    if (!value) continue;
    for (let j = starts[i]; j < starts[i + 1]; j++)
      field[pixels[j]] += coverage[j] * value;
  }
  return field;
}

function backProject(field) {
  const { pairs, starts, pixels, coverage } = chordBank();
  const values = new Float64Array(pairs.length);
  for (let i = 0; i < values.length; i++)
    for (let j = starts[i]; j < starts[i + 1]; j++)
      values[i] += coverage[j] * field[pixels[j]];
  return values;
}

// Matching pursuit. Each addition subtracts its exact contribution to the
// weighted linear least-squares gain of every intersecting chord.
function pursuit({ depth, weight }, limit) {
  const { starts, pixels, coverage, offsets, owners, reverseCoverage } =
    chordBank();
  const gains = backProject(depth.map((d, p) => d * weight[p]));
  for (let i = 0; i < gains.length; i++)
    for (let j = starts[i]; j < starts[i + 1]; j++)
      gains[i] -= 0.5 * weight[pixels[j]] * coverage[j] ** 2;
  const chosen = [];
  while (chosen.length < limit) {
    let best = -1,
      max = 1e-7;
    for (let i = 0; i < gains.length; i++)
      if (gains[i] > max) {
        best = i;
        max = gains[i];
      }
    if (best < 0) break;
    chosen.push(best);
    gains[best] = -Infinity;
    for (let j = starts[best]; j < starts[best + 1]; j++) {
      const p = pixels[j],
        delta = weight[p] * coverage[j];
      for (let k = offsets[p]; k < offsets[p + 1]; k++)
        gains[owners[k]] -= delta * reverseCoverage[k];
    }
  }
  return chosen;
}

// Turn fractional coefficients into distinct opaque chords. Process the most
// confident ones first, carrying the local rounding error to later decisions.
function quantize(coefficients, weight, limit) {
  const { starts, pixels, coverage } = chordBank();
  const order = Array.from(coefficients.keys()).filter(
    (i) => coefficients[i] > 0,
  );
  order.sort((a, b) => coefficients[b] - coefficients[a]);
  const error = new Float64Array(count),
    chosen = [];
  for (const i of order) {
    let gain = 0;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const p = pixels[j],
        c = coverage[j];
      error[p] += coefficients[i] * c;
      gain += weight[p] * c * (2 * error[p] - c);
    }
    if (gain <= 0) continue;
    chosen.push(i);
    if (chosen.length === limit) break;
    for (let j = starts[i]; j < starts[i + 1]; j++)
      error[pixels[j]] -= coverage[j];
  }
  return chosen;
}

// Accelerated projected gradient for 0 <= x <= 1. Row sums of AᵀWA give
// a diagonal majorizer because all entries are non-negative.
function projected({ depth, weight }, limit) {
  const x = new Float64Array(chordBank().pairs.length),
    y = x.slice();
  const rows = project(x.slice().fill(1));
  const scale = backProject(rows.map((s, p) => s * weight[p]));
  for (let step = 0; step < 48; step++) {
    const residual = project(y);
    for (let p = 0; p < count; p++)
      residual[p] = (depth[p] - residual[p]) * weight[p];
    const direction = backProject(residual);
    for (let i = 0; i < x.length; i++) {
      const next = clamp(y[i] + direction[i] / (scale[i] + 1e-7));
      y[i] = next + (step / (step + 3)) * (next - x[i]);
      x[i] = next;
    }
  }
  return quantize(x, weight, limit);
}

// Multiplicative Poisson reconstruction. Each line receives a weighted
// average of target / prediction along its footprint, instead of a gradient.
function poisson({ depth, weight }, limit) {
  const norm = backProject(weight);
  const x = new Float64Array(norm.length).fill(limit / norm.length);
  for (let step = 0; step < 32; step++) {
    const ratio = project(x);
    for (let p = 0; p < count; p++)
      ratio[p] = (weight[p] * depth[p]) / (ratio[p] + 1e-6);
    const correction = backProject(ratio);
    for (let i = 0; i < x.length; i++)
      x[i] = clamp((x[i] * correction[i]) / (norm[i] + 1e-6));
  }
  return quantize(x, weight, limit);
}

// Directional ridge coverage. Negative second derivative across a line
// rewards a dark ridge parallel to it. Cap the benefit of deep shadows
// so a small isolated feature can compete with a solid mass.
function ridges({ tone, weight }, limit) {
  const { starts, pixels, coverage, pairs } = chordBank();
  const preference = new Float32Array(pixels.length);
  const smooth = blur(tone, 1);
  const remaining = new Float32Array(count).fill(1);
  const chosen = [];
  for (let i = 0; i < pairs.length; i++) {
    const [a, b] = pairs[i];
    const nx = pins[a][1] - pins[b][1],
      ny = pins[b][0] - pins[a][0];
    const norm = nx * nx + ny * ny;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const p = pixels[j];
      if (!weight[p]) continue;
      const xx = smooth[p - 1] + smooth[p + 1] - 2 * smooth[p];
      const yy = smooth[p - SIZE] + smooth[p + SIZE] - 2 * smooth[p];
      const xy =
        (smooth[p - SIZE - 1] +
          smooth[p + SIZE + 1] -
          smooth[p - SIZE + 1] -
          smooth[p + SIZE - 1]) /
        4;
      const curvature = (nx * nx * xx + ny * ny * yy + 2 * nx * ny * xy) / norm;
      preference[j] = 0.9 * clamp(tone[p] - 3 * curvature);
    }
  }
  // Adding a chord can only decrease each candidate's score. Store upper
  // bounds in a tournament tree and refresh only the provisional winner.
  function score(i) {
    let value = 0;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const p = pixels[j],
        c = coverage[j];
      const gap = preference[j] - 1 + remaining[p] * (1 - 0.5 * c);
      value += weight[p] * c * Math.min(gap, 0.32);
    }
    return value;
  }
  const base = 2 ** Math.ceil(Math.log2(pairs.length));
  const tree = new Float64Array(2 * base);
  for (let i = 0; i < pairs.length; i++) tree[base + i] = score(i);
  for (let i = base - 1; i > 0; i--)
    tree[i] = Math.max(tree[2 * i], tree[2 * i + 1]);
  while (chosen.length < limit && tree[1] > 1e-6) {
    let node = 1;
    while (node < base)
      node = tree[node] === tree[2 * node] ? 2 * node : 2 * node + 1;
    const i = node - base,
      value = score(i);
    if (value === tree[node]) {
      chosen.push(i);
      for (let j = starts[i]; j < starts[i + 1]; j++)
        remaining[pixels[j]] *= 1 - coverage[j];
      tree[node] = 0;
    } else tree[node] = value;
    for (node >>= 1; node; node >>= 1)
      tree[node] = Math.max(tree[2 * node], tree[2 * node + 1]);
  }
  return chosen;
}

// Binary coordinate descent on the *blurred* opaque rendering. Try removing
// or inserting a whole chord. Reuse a sparse 3x3 binomial footprint for the
// exact change in loss, including overlaps between adjacent samples.
function focus(input, limit) {
  const { tone, weight } = input;
  const local = blur(tone, 5);
  const target = tone.map((v, p) => clamp(v + 0.65 * (v - local[p])));
  for (let p = 0; p < count; p++)
    weight[p] *= 1 + (5 * Math.max(0, tone[p] - local[p])) / (0.25 + local[p]);
  const { pairs, starts, pixels, coverage } = chordBank();
  const active = new Uint8Array(pairs.length);
  const transmission = new Float64Array(count).fill(1);
  const residual = Float64Array.from(blur(target, 0.8));
  const change = new Float64Array(count),
    touched = new Uint16Array(count);
  const initial = pursuit(input, limit);
  let lines = 0;

  function toggle(i, force = false) {
    const remove = active[i];
    if (!remove && lines === limit) return;
    let n = 0;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const p = pixels[j],
        c = coverage[j];
      const delta = (transmission[p] * (remove ? -c / (1 - c) : c)) / 16;
      for (let dy = -1; dy <= 1; dy++)
        for (let dx = -1; dx <= 1; dx++) {
          const q = p + dy * SIZE + dx;
          // Outer row and column have zero evaluation weight.
          if (q < 0 || q >= count || !weight[q]) continue;
          if (!change[q]) touched[n++] = q;
          change[q] += delta * (dy ? 1 : 2) * (dx ? 1 : 2);
        }
    }
    let gain = 0;
    for (let j = 0; j < n; j++) {
      const p = touched[j];
      gain += weight[p] * change[p] * (2 * residual[p] - change[p]);
    }
    const accept = force || gain > 1e-7;
    for (let j = 0; j < n; j++) {
      const p = touched[j];
      if (accept) residual[p] -= change[p];
      change[p] = 0;
    }
    if (!accept) return;
    for (let j = starts[i]; j < starts[i + 1]; j++) {
      const c = coverage[j];
      transmission[pixels[j]] *= remove ? 1 / (1 - c) : 1 - c;
    }
    active[i] ^= 1;
    lines += remove ? -1 : 1;
  }
  for (const i of initial) toggle(i, true);
  // Deterministic shuffle to avoid giving consecutive pins priority.
  const order = Array.from(pairs.keys());
  let seed = 113;
  for (let i = order.length - 1; i > 0; i--) {
    seed = (seed * 16807) % 2147483647;
    const j = seed % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  for (let pass = 0; pass < 4; pass++) {
    for (const i of order) if (active[i]) toggle(i);
    for (const i of order) if (!active[i]) toggle(i);
  }
  return order.filter((i) => active[i]);
}

export const methods = [
  ["pursuit", "Оптическая плотность", pursuit],
  ["projected", "Проекция весов", projected],
  ["poisson", "Пуассон", poisson],
  ["ridges", "По направлению штрихов", ridges],
  ["focus", "Вид издалека", focus],
];

export function solvePortrait(gray, algorithm, limit = 800) {
  const method = methods.find(([name]) => name === algorithm);
  if (!method || !Number.isInteger(limit) || limit < 1 || limit > 800)
    throw new RangeError("Invalid portrait method or line limit");
  if (
    gray.length !== count * 4 ||
    gray.some((v) => !Number.isFinite(v) || v < 0 || v > 1)
  )
    throw new RangeError("Expected 192×192 grayscale values in [0,1]");
  const input = prepare(gray);
  const ids = input.tone.some((v) => v > 0) ? method[2](input, limit) : [];
  const edges = ids.map((i) => chordBank().pairs[i]);
  return {
    pins,
    edges,
    metrics: {
      algorithm,
      working_size: SIZE,
      pin_count: pins.length,
      line_count: edges.length,
      strand_diameter_mm: 0.3,
    },
  };
}
