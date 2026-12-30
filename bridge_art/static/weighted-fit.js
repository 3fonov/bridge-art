import {
  apertureBlur,
  disk,
  fitChords,
  N,
  toneTarget,
  validateBlurInput,
} from "./blur-fit.js";

const area = N * N;
const field = () => new Float64Array(area);

// Minimize weighted tone and signed local contrast errors on the same
// opaque coverage used by the photo solver.
function weightedObjective(
  target,
  { detail, shapeWeights, backgroundPenalty },
) {
  const s = shapeWeights ? 1 : 1.15,
    t = shapeWeights ? 6 : 8;
  const fine = apertureBlur(s),
    broad = apertureBlur(t);
  const tone = field(),
    band = field(),
    weights = shapeWeights ?? field();
  const f = field(),
    b = field(),
    df = field(),
    db = field();
  fine.apply(target, f);
  broad.apply(target, b);
  if (!shapeWeights) {
    for (let p = 0; p < area; p++) df[p] = f[p] ** 2;
    broad.apply(df, df);
    broad.apply(f, db);
  }
  let total = 0;
  for (let p = 0; p < area; p++) {
    if (!disk[p]) continue;
    if (shapeWeights) {
      total += weights[p];
      // Shifting the white target adds a linear cost for ink on empty
      // background. It does not change the rendered width or opacity.
      tone[p] = f[p] + (target[p] === 1 ? backgroundPenalty : 0);
      band[p] = f[p] - b[p];
      continue;
    }
    // The user frames the face. Keep some weight on the periphery.
    const radius2 = ((p % N) - 95.5) ** 2 + (Math.floor(p / N) - 95.5) ** 2;
    weights[p] = 1 + 22 * Math.exp(-radius2 / (2 * 33 ** 2));
    total += weights[p];
    // Boost low-contrast marks more than already strong edges. The signed
    // band preserves highlights, and only part of the boost changes tone.
    const deviation = Math.sqrt(Math.max(0, df[p] - db[p] ** 2));
    const difference = f[p] - b[p];
    const boost = detail * Math.min(1, 0.1 / (deviation + 0.02)) * difference;
    tone[p] = f[p] + 0.4 * boost;
    band[p] = difference + boost;
  }
  // Approximate self-energy of a thin line in both squared errors. Used
  // only to rank candidates. Acceptance always measures actual coverage.
  const energy =
    (2 / s + 1 / t - 2 * Math.sqrt(2 / (s ** 2 + t ** 2))) /
    (2 * Math.sqrt(Math.PI));
  return (canvas, gradient, cost, previous = -Infinity) => {
    fine.apply(canvas, f);
    broad.apply(canvas, b);
    let loss = 0;
    for (let p = 0; p < area; p++) {
      if (!disk[p]) continue;
      const light = f[p] - tone[p],
        contrast = f[p] - b[p] - band[p];
      loss += weights[p] * (light ** 2 + contrast ** 2);
    }
    const score = 100 * (1 - Math.sqrt(loss / total));
    if (gradient && score > previous + 1e-8) {
      // Adjoint of each mask-normalized blur. The two bands have
      // opposite signs in the contrast residual.
      df.fill(0);
      db.fill(0);
      for (let p = 0; p < area; p++) {
        if (!disk[p]) continue;
        const contrast = f[p] - b[p] - band[p];
        df[p] = (weights[p] * (f[p] - tone[p] + contrast)) / fine.norm[p];
        db[p] = (-weights[p] * contrast) / broad.norm[p];
      }
      fine.filter(df, df);
      broad.filter(db, db);
      for (let p = 0; p < area; p++) {
        gradient[p] = disk[p] * (df[p] + db[p]);
        cost[p] = disk[p] ? (0.5 * weights[p] * energy) / fine.norm[p] : 0;
      }
    }
    return score;
  };
}

export function solveFocused(gray, { gamma, detail, line_limit }, onStep) {
  validateBlurInput(gray, line_limit);
  const target = toneTarget(gray, { gamma });
  return fitChords(
    target,
    line_limit,
    onStep,
    "portrait",
    weightedObjective(target, { detail }),
  );
}

// A single object against a fairly uniform background, light or dark.
// The annulus excludes the square corners, which are outside the print.
function silhouette(gray) {
  const ring = [],
    pixels = [];
  for (let p = 0; p < area; p++) {
    if (!disk[p]) continue;
    const r2 = ((p % N) - 95.5) ** 2 + (Math.floor(p / N) - 95.5) ** 2;
    if (r2 >= 85 ** 2) ring.push(gray[p]);
    pixels.push(p);
  }
  ring.sort((a, b) => a - b);
  const background = ring[ring.length >> 1];
  const distance = gray.map((v) => Math.abs(v - background));
  const sorted = pixels.map((p) => distance[p]).sort((a, b) => b - a);
  const level = Math.max(0.06, sorted[Math.floor(sorted.length * 0.05)]);
  const mask = field(),
    shade = field();
  for (const p of pixels) {
    shade[p] = Math.min(1, distance[p] / level);
    mask[p] = Math.min(1, Math.max(0, (shade[p] - 0.18) * 4));
  }
  let mass = 0,
    mismatch = 0;
  for (const p of pixels) {
    mass += mask[p];
    mismatch += Math.abs(mask[p] - mask[p + N - 1 - 2 * (p % N)]);
  }
  return { mask, shade, mass, mirror: mismatch < 0.12 * mass };
}

export function solveGeometry(gray, { style, line_limit }, onStep) {
  validateBlurInput(gray, line_limit);
  const { mask, shade, mass, mirror } = silhouette(gray);
  // A small object has proportionally longer runs through the background.
  const backgroundPenalty =
    (style === "outline" ? 0.46 : 0.25) * Math.min(1, mass / (0.2 * area));
  const neighborhood = field(),
    shapeWeights = field(),
    target = field().fill(1);
  apertureBlur(3).apply(mask, neighborhood);
  for (let p = 0; p < area; p++) {
    if (!disk[p]) continue;
    const m = mask[p],
      g = neighborhood[p];
    // Emphasize the inside edge. Keep some weight on the background so
    // extra lines through empty space still have a cost.
    const edge = 1 - g;
    // Pixels on narrow tips have less foreground around them than pixels
    // along a long straight edge. Keep these tips from disappearing.
    const tip = m * edge ** 3;
    let ink;
    if (style === "outline") {
      ink = 0.07 + 2 * edge;
      shapeWeights[p] =
        1 + 0.15 * m + 8 * g * edge + 4 * (1 - m) * g + 65 * tip;
    } else if (style === "facets") {
      ink = 0.12 + 1.75 * edge + 0.8 * (1 - shade[p]);
      shapeWeights[p] = 0.4 + m;
    } else {
      ink = 0.58 + edge;
      shapeWeights[p] = 1.2 + m + 6 * g * edge + 10 * (1 - m) * g + 60 * tip;
    }
    target[p] = 1 - m * Math.min(1, ink);
  }
  return fitChords(
    target,
    line_limit,
    onStep,
    "geometry",
    weightedObjective(target, { shapeWeights, backgroundPenalty }),
    mirror,
  );
}
