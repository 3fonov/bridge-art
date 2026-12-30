// Feed exactly the same 192² array to the browser methods, without a DOM.
import { readFileSync } from "node:fs";
import {
  blurPreset,
  contrastPreset,
  comparisons,
  portraitTones,
  tones,
  solveVariant,
} from "../bridge_art/static/comparison.js";

const variants = process.argv.includes("--tones")
  ? (process.argv.includes("--portrait") ? portraitTones : tones)
  : process.argv.includes("--local-contrast")
    ? [contrastPreset]
    : process.argv.includes("--blur")
      ? [blurPreset]
      : comparisons;
for (const image of JSON.parse(readFileSync(0, "utf8"))) {
  const gray = Float32Array.from(image.gray);
  for (const preset of variants) {
    const result = solveVariant(gray, preset);
    console.log(JSON.stringify({ key: image.key, ...preset, ...result }));
  }
}
