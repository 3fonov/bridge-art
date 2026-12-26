import { solveBlur, toneTarget } from "./blur-fit.js";
import { methods, solvePortrait } from "./portrait-methods.js";
import { objective, fit } from "./solver.js";

const reference = [
  ["tonal", "Свет и тень"],
  ["features", "Детали"],
  ["multiscale", "Крупное и мелкое"],
];

export const comparisons = [...reference, ...methods].map(
  ([algorithm, title], id) => ({
    algorithm,
    title,
    id,
    density: 1,
    brightness: 1,
    contrast: 1,
    line_limit: 800,
    tone: id < reference.length ? "Исходный" : "Новый",
  }),
);

// Keep the original eight presets for reproducing the first benchmark.
export const blurPreset = {
  ...comparisons[0],
  algorithm: "blur",
  id: comparisons.length,
  title: "Подбор по сходству",
  tone: "SSIM и яркость",
};

export const contrastPreset = {
  ...blurPreset,
  id: blurPreset.id + 1,
  algorithm: "local-contrast",
  title: "Локальный контраст",
  tone: "Сходство и детали",
};

export const tones = [
  { style: "light", title: "Светлее", gamma: 0.72, detail: 0.55 },
  { style: "natural", title: "Как на фото", gamma: 1, detail: 0 },
  { style: "dark", title: "Темнее", gamma: 1.27, detail: 0.4 },
].map((settings, id) => ({ ...contrastPreset, ...settings, id }));

export function solveVariant(gray, preset) {
  if (preset.algorithm === "local-contrast")
    return solveBlur(
      toneTarget(gray, preset),
      preset.line_limit,
      undefined,
      true,
    );
  if (preset.algorithm === "blur") return solveBlur(gray, preset.line_limit);
  if (methods.some(([name]) => name === preset.algorithm))
    return solvePortrait(gray, preset.algorithm, preset.line_limit);
  const { desired, weights } = objective(gray, preset);
  return fit(desired, weights, preset.line_limit);
}
