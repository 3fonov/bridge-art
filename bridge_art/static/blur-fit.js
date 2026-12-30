// Direct optimization of the three-scale grayscale score in scripts/blur_comparison.py.
import { MIN_GAP, pins } from "./solver.js";

export const N = 192;
const area = N * N;
const field = () => new Float64Array(area);
export const disk = field();
const interior = [];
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
  // SSIM uses this 11-tap window 18 times per trial. Pad the intermediate
  // image top and bottom; only the edges of each row need bounds checks.
  if (radius === 5) {
    const t = new Float64Array(area + 10 * N);
    const [w0, w1, w2, w3, w4, w5] = weights.map((v) => v / sum);
    return (input, output) => {
      for (let y = 0; y < area; y += N) {
        for (let i = y + 5; i < y + N - 5; i++) {
          t[i + 5 * N] =
            w0 * input[i] +
            w1 * (input[i - 1] + input[i + 1]) +
            w2 * (input[i - 2] + input[i + 2]) +
            w3 * (input[i - 3] + input[i + 3]) +
            w4 * (input[i - 4] + input[i + 4]) +
            w5 * (input[i - 5] + input[i + 5]);
        }
        for (let j = 0; j < 10; j++) {
          const i = y + (j < 5 ? j : N - 10 + j);
          let value = 0;
          for (let k = Math.max(y, i - 5); k <= Math.min(y + N - 1, i + 5); k++)
            value += input[k] * weights[Math.abs(i - k)];
          t[i + 5 * N] = value / sum;
        }
      }
      for (let i = 5 * N; i < area + 5 * N; i++) {
        output[i - 5 * N] =
          w0 * t[i] +
          w1 * (t[i - N] + t[i + N]) +
          w2 * (t[i - 2 * N] + t[i + 2 * N]) +
          w3 * (t[i - 3 * N] + t[i + 3 * N]) +
          w4 * (t[i - 4 * N] + t[i + 4 * N]) +
          w5 * (t[i - 5 * N] + t[i + 5 * N]);
      }
    };
  }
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
export function apertureBlur(sigma) {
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
  return (canvas, gradient, cost, previous = -Infinity) => {
    if (gradient) {
      gradient.fill(0);
      cost.fill(0);
    }
    const evaluations = scales.map((level) => level.evaluate(canvas));
    const total = evaluations.reduce((sum, level) => sum + level.score, 0);
    const local = contrast?.(cost);
    const score = local
      ? (1 - contrastWeight) * total + 100 * contrastWeight * local.similarity
      : total;
    // A rejected trial needs the exact score but no new gradient.
    if (gradient && score > previous + 1e-8) {
      for (const [i, level] of scales.entries())
        level.accumulate(
          evaluations[i].rmse,
          gradient,
          cost,
          i === 1 ? null : local?.detail,
        );
    }
    return score;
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
  // One trial may add two reflected chords. Undo both in one pass.
  const changed = new Int32Array(side * 16);
  const ink = (1 - black) / (samples * samples);
  let count = 0;
  function paint([a, b], append = false) {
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
    if (!append) count = 0;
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

// Score a chord on the 96² gradient by stepping one pixel along its long
// axis and interpolating across the short axis. Only used for proposals.
const grid = N / 2;
const xPins = Float64Array.from(pins, ([x]) => ((x + 1) * (grid - 1)) / 2);
const yPins = Float64Array.from(pins, ([, y]) => ((y + 1) * (grid - 1)) / 2);
function estimate(values, a, b) {
  const dx = xPins[b] - xPins[a],
    dy = yPins[b] - yPins[a];
  const steps = Math.ceil(Math.max(Math.abs(dx), Math.abs(dy)));
  const sx = dx / steps,
    sy = dy / steps;
  let x = xPins[a] + sx / 2,
    y = yPins[a] + sy / 2,
    sum = 0;
  for (let i = 0; i < steps; i++, x += sx, y += sy) {
    const ix = x | 0,
      iy = y | 0,
      p = iy * grid + ix,
      fx = x - ix,
      fy = y - iy;
    sum +=
      (1 - fy) * ((1 - fx) * values[p] + fx * values[p + 1]) +
      fy * ((1 - fx) * values[p + grid] + fx * values[p + grid + 1]);
  }
  return (sum * Math.sqrt(dx * dx + dy * dy)) / steps;
}

// First scan every third pin, then move both ends near the leading
// directions. Used chords remain valid seeds for nearby unused chords.
function proposals() {
  const count = pins.length,
    stride = 3,
    seeds = 48,
    trials = 16;
  const used = new Uint8Array(count * count),
    seen = new Uint32Array(count * count);
  let generation = 0;
  const leaders = new Int32Array(seeds),
    scores = new Float64Array(seeds);
  function offer(a, b, value, limit) {
    if (value <= scores[limit - 1]) return;
    let i = limit - 1;
    while (i > 0 && scores[i - 1] < value) {
      scores[i] = scores[i - 1];
      leaders[i] = leaders[i - 1];
      i--;
    }
    scores[i] = value;
    leaders[i] = a * count + b;
  }
  function rank(values, full) {
    generation++;
    const step = full ? 1 : stride;
    scores.fill(full ? 0 : -Infinity);
    for (let a = 0; a < count; a += step) {
      for (let b = a + step; b < count; b += step) {
        if (
          b - a < MIN_GAP ||
          count - b + a < MIN_GAP ||
          (full && used[a * count + b])
        )
          continue;
        offer(a, b, estimate(values, a, b), full ? trials : seeds);
      }
    }
    if (!full) {
      const centers = leaders.slice();
      scores.fill(0);
      for (const id of centers) {
        const first = Math.floor(id / count),
          last = id % count;
        for (let i = first - 2; i <= first + 2; i++)
          for (let j = last - 2; j <= last + 2; j++) {
            const x = (i + count) % count,
              y = (j + count) % count;
            const a = Math.min(x, y),
              b = Math.max(x, y),
              k = a * count + b;
            if (
              b - a < MIN_GAP ||
              count - b + a < MIN_GAP ||
              used[k] ||
              seen[k] === generation
            )
              continue;
            seen[k] = generation;
            offer(a, b, estimate(values, a, b), trials);
          }
      }
    }
    const result = [];
    for (let i = 0; i < trials && scores[i] > 0; i++) {
      const id = leaders[i];
      result.push([Math.floor(id / count), id % count]);
    }
    return result;
  }
  return {
    rank,
    accept: ([a, b]) => {
      used[a * count + b] = 1;
    },
  };
}

export function solveBlur(gray, limit = 800, onStep, withContrast = false) {
  validateBlurInput(gray, limit);
  return fitChords(
    gray,
    limit,
    onStep,
    withContrast ? "local-contrast" : "blur",
    blurObjective(gray, withContrast),
  );
}

// Pin zero is at the top. Reflection preserves the gap and is an
// involution, so accepting both chords keeps the used set symmetric.
function reflected([a, b]) {
  const x = (pins.length - a) % pins.length,
    y = pins.length - b;
  const first = Math.min(x, y),
    last = Math.max(x, y);
  return a === first && b === last ? null : [first, last];
}

export function validateBlurInput(gray, limit) {
  if (
    gray.length !== area ||
    gray.some((x) => !Number.isFinite(x) || x < 0 || x > 1) ||
    !Number.isInteger(limit) ||
    limit < 1 ||
    limit > 800
  )
    throw new RangeError("Invalid blur fit input");
}

export function fitChords(
  gray,
  limit,
  onStep,
  algorithm,
  evaluate,
  mirror = false,
) {
  const candidates = proposals();
  const { canvas, paint, undo } = threads();
  const grad = field(),
    cost = field(),
    values = new Float64Array(area / 4);
  const edges = [];
  let targetInk = 0;
  if (onStep) for (const p of interior) targetInk += 1 - gray[p];
  let score = evaluate(canvas, grad, cost),
    initial = score,
    trials = 0;
  while (edges.length < limit && score < 99.999999) {
    // Rank directions on the 96² grid. Only proposals are
    // approximate. Each actual decision uses the full 192² score.
    values.fill(0);
    for (let p = 0; p < area; p++) {
      const transmission = Math.max(0, canvas[p] - black);
      values[((p % N) >> 1) + (Math.floor(p / N) >> 1) * 96] +=
        transmission * (grad[p] - width * transmission * cost[p]);
    }
    if (mirror) {
      // Rank both reflected directions by their combined gain, even if
      // lighting or perspective differs slightly between the two halves.
      for (let y = 0; y < values.length; y += grid)
        for (let x = 0; x < grid / 2; x++) {
          const left = y + x,
            right = y + grid - 1 - x;
          values[left] = values[right] = (values[left] + values[right]) / 2;
        }
    }
    let accepted = false;
    // Fall back to an exhaustive search before declaring convergence.
    const rejected = new Set();
    for (const full of [false, true]) {
      for (const pair of candidates.rank(values, full)) {
        const key = pair[0] * pins.length + pair[1];
        if (rejected.has(key)) continue;
        const other = mirror ? reflected(pair) : null;
        if (other && edges.length + 2 > limit) continue;
        paint(pair);
        if (other) paint(other, true);
        trials++;
        const next = evaluate(canvas, grad, cost, score);
        if (next > score + 1e-8) {
          edges.push(pair);
          candidates.accept(pair);
          if (other) {
            edges.push(other);
            candidates.accept(other);
          }
          score = next;
          accepted = true;
          if (onStep) {
            let ink = 0;
            for (const p of interior) ink += 1 - canvas[p];
            const progress = Math.min(
              0.98,
              Math.max(edges.length / limit, ink / Math.max(targetInk, 1)),
            );
            onStep(
              other ? edges.length - 1 : edges.length,
              score,
              canvas,
              pair,
              progress,
            );
            if (other) onStep(edges.length, score, canvas, other, progress);
          }
          break;
        }
        undo();
        rejected.add(key);
        if (other) rejected.add(other[0] * pins.length + other[1]);
      }
      if (accepted) break;
    }
    if (!accepted) break;
  }
  return {
    pins,
    edges,
    metrics: {
      algorithm,
      ...(mirror && { mirrored: true }),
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
