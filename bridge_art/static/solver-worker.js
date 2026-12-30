import { presets, pins } from "./solver.js";
import {
  blurPreset,
  contrastPreset,
  comparisons,
  geometryTones,
  portraitTones,
  tones,
  solveVariant,
} from "./comparison.js";
import { render } from "./render.js";

function prepare(bitmap) {
  const canvas = new OffscreenCanvas(192, 192),
    ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, 192, 192);
  ctx.drawImage(bitmap, 0, 0, 192, 192);
  bitmap.close();
  const rgba = ctx.getImageData(0, 0, 192, 192).data,
    gray = new Float32Array(192 * 192);
  for (let i = 0; i < gray.length; i++)
    gray[i] =
      Math.round(
        0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2],
      ) / 255;
  const original = gray.slice();
  const sorted = gray.slice().sort(),
    low = sorted[Math.floor((sorted.length - 1) * 0.02)],
    high = sorted[Math.floor((sorted.length - 1) * 0.98)];
  if (high - low >= 0.01)
    for (let i = 0; i < gray.length; i++)
      gray[i] = Math.min(1, Math.max(0, (gray[i] - low) / (high - low)));
  return { gray, original };
}

// A fit can converge before the limit. Estimate progress by the darkness
// already drawn in the aperture, reserving completion for the decoded PNG.
function fitTone(gray, preset) {
  self.postMessage({ type: "start", id: preset.id, title: preset.title, pins });
  let last = 0;
  let batch = [];
  function flush() {
    if (batch.length) self.postMessage({ type: "lines", id: preset.id, batch });
    batch = [];
  }
  const solved = solveVariant(
    gray,
    preset,
    (n, score, canvas, pair, progress) => {
      batch.push({ pair, progress });
      const now = performance.now();
      if (n === 1 || now - last >= 45) {
        flush();
        last = now;
      }
    },
  );
  flush();
  return solved;
}

self.onmessage = async ({ data }) => {
  const started = performance.now();
  try {
    const { gray, original } = prepare(data.bitmap);
    const response = await fetch("/data/hanger-outline.json");
    if (!response.ok)
      throw new Error("Не удалось загрузить форму кольца. Повторите попытку.");
    const outline = await response.json();
    const gallery =
      data.mode === "geometry"
        ? geometryTones
        : data.mode === "portrait"
          ? portraitTones
          : tones;
    const variants = data.compare
      ? [...comparisons, blurPreset, contrastPreset]
      : data.legacy
        ? presets
        : data.slot == null
          ? gallery
          : [gallery[data.slot]];
    for (const preset of variants) {
      const solved = preset.style
        ? fitTone(original, preset)
        : solveVariant(
            preset.algorithm === "blur" || preset.algorithm === "local-contrast"
              ? original
              : gray,
            preset,
          );
      const preview = await render(solved.pins, solved.edges, outline);
      self.postMessage({
        type: "variant",
        variant: { ...preset, ...solved, draft_strands: solved.edges.length },
        preview,
      });
    }
    self.postMessage({ type: "done", elapsed_ms: performance.now() - started });
  } catch (error) {
    self.postMessage({
      type: "error",
      message:
        error.message || "Не удалось рассчитать эскизы. Повторите попытку.",
    });
  }
};
