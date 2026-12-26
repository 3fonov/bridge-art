// Direct optimization of the three-scale grayscale score in scripts/blur_comparison.py.
import { chordBank, pins } from "./solver.js";

const N = 192,
  area = N * N;
const field = () => new Float64Array(area);
const disk = field(),
  interior = [];
for (let p = 0; p < area; p++) {
  const d = ((p % N) - 95.5) ** 2 + (Math.floor(p / N) - 95.5) ** 2;
  if (d <= 94 ** 2) disk[p] = 1;
  if (d <= 89 ** 2) interior.push(p);
}

// Separable symmetric Gaussian. Zero padding, then normalization by the
// filtered aperture mask. All scratch space is local to this solver.
function gaussian(sigma, radius = Math.ceil(4 * sigma)) {
  const weights = Array.from({ length: radius + 1 }, (_, i) =>
    Math.exp(-0.5 * (i / sigma) ** 2),
  );
  const sum = 2 * weights.reduce((s, v) => s + v, 0) - 1;
  const temp = field();
  return (input, output) => {
    for (let i = 0; i < area; i++) temp[i] = (input[i] * weights[0]) / sum;
    for (let k = 1; k <= radius; k++) {
      const w = weights[k] / sum;
      for (let y = 0; y < area; y += N) {
        for (let i = y + k; i < y + N - k; i++)
          temp[i] += (input[i - k] + input[i + k]) * w;
        for (let i = y; i < y + k; i++) temp[i] += input[i + k] * w;
        for (let i = y + N - k; i < y + N; i++) temp[i] += input[i - k] * w;
      }
    }
    for (let i = 0; i < area; i++) output[i] = (temp[i] * weights[0]) / sum;
    for (let k = 1; k <= radius; k++) {
      const w = weights[k] / sum,
        off = k * N;
      for (let i = off; i < area - off; i++)
        output[i] += (temp[i - off] + temp[i + off]) * w;
      for (let i = 0; i < off; i++) output[i] += temp[i + off] * w;
      for (let i = area - off; i < area; i++) output[i] += temp[i - off] * w;
    }
  };
}

// Keep the tone adjustment inside the aperture. Blur normalization prevents
// the unused corners of the square from creating a halo along the rim.
function apertureBlur(sigma) {
  const filter = gaussian(sigma),
    norm = field();
  filter(disk, norm);
  function apply(input, out) {
    for (let i = 0; i < area; i++) out[i] = input[i] * disk[i];
    filter(out, out);
    for (let i = 0; i < area; i++) if (norm[i]) out[i] /= norm[i];
  }
  return { apply, filter, norm };
}

export function toneTarget(gray, { gamma = 1, contrast = 1, detail = 0 }) {
  if (gamma === 1 && contrast === 1 && !detail) return gray;
  const fine = field(),
    broad = field();
  if (detail) {
    apertureBlur(1.5).apply(gray, fine);
    apertureBlur(6).apply(gray, broad);
  }
  return Float32Array.from(gray, (v, i) =>
    Math.min(
      1,
      Math.max(
        0,
        0.5 + contrast * (v ** gamma - 0.5) + detail * (fine[i] - broad[i]),
      ),
    ),
  );
}

function scale(target, sigma, weight) {
  const { apply: blur, filter, norm } = apertureBlur(sigma),
    window = gaussian(1.5, 5);
  const a = field(),
    ma = field(),
    va = field();
  const b = field(),
    mb = field(),
    bb = field(),
    ab = field();
  const dm = field(),
    dc = field(),
    dv = field(),
    tmp = field();
  blur(target, a);
  window(a, ma);
  for (let i = 0; i < area; i++) va[i] = a[i] * a[i];
  window(va, va);
  for (const p of interior) va[p] -= ma[p] * ma[p];

  function evaluate(canvas) {
    blur(canvas, b);
    for (let i = 0; i < area; i++) {
      bb[i] = b[i] * b[i];
      ab[i] = a[i] * b[i];
    }
    window(b, mb);
    window(bb, bb);
    window(ab, ab);
    let loss = 0,
      agreement = 0;
    for (const p of interior) {
      const x = ma[p],
        y = mb[p];
      const denL = x * x + y * y + 0.0001,
        denS = va[p] + bb[p] - y * y + 0.0009;
      const L = (2 * x * y + 0.0001) / denL,
        S = (2 * (ab[p] - x * y) + 0.0009) / denS;
      agreement += L * S;
      loss += (a[p] - b[p]) ** 2;
      // Partial derivatives of SSIM w.r.t. E[b], E[ab] and E[b²].
      dm[p] = 2 * ((S * (x - y * L)) / denL + (L * (S * y - x)) / denS);
      dc[p] = (2 * L) / denS;
      dv[p] = (-L * S) / denS;
    }
    const rmse = Math.sqrt(loss / interior.length);
    return {
      score: 50 * weight * (agreement / interior.length + 1 - rmse),
      rmse,
    };
  }

  // Adjoint through local moments, then through the normalized blur.
  // The variance left by a thin line is approximated by the difference
  // of squared Gaussian integrals before and after the SSIM window.
  function accumulate(rmse, gradient, cost, detail) {
    window(dm, tmp);
    window(dc, bb);
    window(dv, ab);
    const inverse = 1 / Math.max(rmse, 1e-6);
    for (let i = 0; i < area; i++) tmp[i] += a[i] * bb[i] + 2 * b[i] * ab[i];
    for (const p of interior) tmp[p] += (a[p] - b[p]) * inverse;
    // The difference of Gaussians has opposite derivatives at its two scales.
    if (detail) {
      const sign = sigma === 1.5 ? 1 : -1;
      for (const p of interior) tmp[p] += (sign * detail[p]) / weight;
    }
    for (let i = 0; i < area; i++) tmp[i] = norm[i] ? tmp[i] / norm[i] : 0;
    filter(tmp, tmp);
    const squared = 1 / (2 * Math.sqrt(Math.PI) * sigma);
    const variance =
      squared - 1 / (2 * Math.sqrt(Math.PI * (sigma * sigma + 2.25)));
    for (let i = 0; i < area; i++) {
      gradient[i] -= weight * tmp[i] * disk[i];
      cost[i] +=
        weight *
        disk[i] *
        (Math.max(0, -ab[i]) * variance + 0.5 * inverse * squared);
    }
  }
  return { evaluate, accumulate, reference: a, rendered: b };
}

// Signed center-surround contrast. A light streak cannot substitute for a
// dark feature. Normalize across the aperture so flat regions cannot swamp
// the details. The floor keeps uniform images well-conditioned.
const contrastWeight = 0.1;
function localContrast(fine, broad) {
  const ref = field(),
    actual = field(),
    detail = field();
  for (const p of interior) ref[p] = fine.reference[p] - broad.reference[p];
  const floor = 0.02 ** 2 * interior.length;
  // Integral of (G1.5 - G6)^2 across a straight thread for the shortlist.
  const energy =
    (1 / 1.5 + 1 / 6 - 2 * Math.sqrt(2 / (1.5 ** 2 + 6 ** 2))) /
    (2 * Math.sqrt(Math.PI));
  return (cost) => {
    let cross = floor,
      norm = floor;
    for (const p of interior) {
      const x = ref[p],
        y = fine.rendered[p] - broad.rendered[p];
      actual[p] = y;
      cross += 2 * x * y;
      norm += x * x + y * y;
    }
    const similarity = cross / norm;
    if (cost) {
      // The base gradient omits the common factor 50 / sample count.
      const gain =
        (((2 * contrastWeight) / (1 - contrastWeight)) * interior.length) /
        norm;
      const penalty = gain * Math.max(0, similarity) * energy;
      for (const p of interior) {
        detail[p] = 2 * gain * (ref[p] - similarity * actual[p]);
        cost[p] += penalty;
      }
    }
    return { similarity, detail };
  };
}

export function blurObjective(target, withContrast = false) {
  const scales = [
    scale(target, 1.5, 0.25),
    scale(target, 3, 0.5),
    scale(target, 6, 0.25),
  ];
  const contrast = withContrast ? localContrast(scales[0], scales[2]) : null;
  return (canvas, gradient, cost) => {
    if (gradient) {
      gradient.fill(0);
      cost.fill(0);
    }
    const evaluations = scales.map((level) => level.evaluate(canvas));
    const total = evaluations.reduce((sum, level) => sum + level.score, 0);
    const local = contrast?.(cost);
    if (gradient) {
      for (const [i, level] of scales.entries())
        level.accumulate(
          evaluations[i].rmse,
          gradient,
          cost,
          i === 1 ? null : local?.detail,
        );
    }
    return local
      ? (1 - contrastWeight) * total + 100 * contrastWeight * local.similarity
      : total;
  };
}

// Ten subpixels per axis. Mark only newly covered samples, so crossing
// opaque threads never darken a sample twice. Failed trials are reversible.
const samples = 10,
  side = N * samples,
  width = (0.3 * N) / 140,
  black = 17 / 255;
function threads() {
  const canvas = field().fill(1),
    covered = new Uint8Array(side * side);
  const changed = new Int32Array(side * 8);
  const ink = (1 - black) / (samples * samples);
  let count = 0;
  function paint([a, b]) {
    const steep =
      Math.abs(pins[a][1] - pins[b][1]) > Math.abs(pins[a][0] - pins[b][0]);
    const point = (i) =>
      [pins[i][+steep], pins[i][1 - steep]].map(
        (v) => ((v + 1) * side) / 2 - 0.5,
      );
    let [x, y] = point(a),
      [u, v] = point(b);
    const slope = (v - y) / (u - x),
      half = (width * samples * Math.hypot(slope, 1)) / 2;
    count = 0;
    for (let i = Math.ceil(Math.min(x, u)); i <= Math.max(x, u); i++) {
      const c = y + (i - x) * slope;
      for (
        let j = Math.max(0, Math.ceil(c - half));
        j <= Math.min(side - 1, c + half);
        j++
      ) {
        const s = steep ? j + side * i : i + side * j;
        if (covered[s]) continue;
        covered[s] = 1;
        changed[count++] = s;
        canvas[
          Math.floor(s / side / samples) * N + Math.floor((s % side) / samples)
        ] -= ink;
      }
    }
  }
  function undo() {
    for (let i = 0; i < count; i++) {
      const s = changed[i];
      covered[s] = 0;
      canvas[
        Math.floor(s / side / samples) * N + Math.floor((s % side) / samples)
      ] += ink;
    }
  }
  return { canvas, paint, undo };
}

export function solveBlur(gray, limit = 800, onStep, withContrast = false) {
  if (
    gray.length !== area ||
    gray.some((x) => !Number.isFinite(x) || x < 0 || x > 1) ||
    !Number.isInteger(limit) ||
    limit < 1 ||
    limit > 800
  )
    throw new RangeError("Invalid blur fit input");
  const { pairs, starts, pixels, coverage } = chordBank();
  const { canvas, paint, undo } = threads();
  const evaluate = blurObjective(gray, withContrast);
  const grad = field(),
    cost = field(),
    values = new Float64Array(area / 4);
  const used = new Uint8Array(pairs.length),
    scores = new Float64Array(pairs.length);
  const edges = [];
  let score = evaluate(canvas, grad, cost),
    initial = score,
    trials = 0;
  while (edges.length < limit && score < 99.999999) {
    // Rank the whole dictionary on its 96² grid. Only proposals are
    // approximate. Each actual decision uses the full 192² score.
    values.fill(0);
    for (let p = 0; p < area; p++) {
      const transmission = Math.max(0, canvas[p] - black);
      values[((p % N) >> 1) + (Math.floor(p / N) >> 1) * 96] +=
        transmission * (grad[p] - width * transmission * cost[p]);
    }
    for (let i = 0; i < pairs.length; i++) {
      if (used[i]) {
        scores[i] = -Infinity;
        continue;
      }
      let s = 0;
      for (let j = starts[i]; j < starts[i + 1]; j++)
        s += coverage[j] * values[pixels[j]];
      scores[i] = s;
    }
    let accepted = false;
    for (let k = 0; k < 16; k++) {
      let best = -1,
        gain = 1e-10;
      for (let i = 0; i < scores.length; i++)
        if (scores[i] > gain) {
          gain = scores[i];
          best = i;
        }
      if (best < 0) break;
      paint(pairs[best]);
      trials++;
      const next = evaluate(canvas, grad, cost);
      if (next > score + 1e-8) {
        edges.push(pairs[best]);
        used[best] = 1;
        score = next;
        accepted = true;
        onStep?.(edges.length, score, canvas);
        break;
      }
      undo();
      scores[best] = -Infinity;
    }
    if (!accepted) break;
  }
  return {
    pins,
    edges,
    metrics: {
      algorithm: withContrast ? "local-contrast" : "blur",
      line_count: edges.length,
      working_size: N,
      pin_count: pins.length,
      strand_diameter_mm: 0.3,
      initial_score: initial,
      final_score: score,
      trials,
    },
  };
}
