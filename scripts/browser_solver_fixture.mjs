// Interoperability helper for the Python reference/quality tests; no npm deps.
import { readFileSync } from "node:fs";
import {
  objective,
  fit,
  chordBank,
  presets,
} from "../bridge_art/static/solver.js";
const input = JSON.parse(readFileSync(0, "utf8"));
const output = [];
for (const algorithm of ["features", "tonal", "multiscale"]) {
  const params = {
    ...presets[0],
    algorithm,
    brightness: 1,
    contrast: 1,
    density: 0.85,
  };
  const target = objective(input.gray, params);
  output.push({
    algorithm,
    desired: [...target.desired],
    weights: [...target.weights],
    ...fit(target.desired, target.weights, input.line_limit),
  });
}
const bank = chordBank();
const areas = bank.pairs.map((edge, i) => {
  let area = 0;
  for (let j = bank.starts[i]; j < bank.starts[i + 1]; j++)
    area += bank.coverage[j];
  return area;
});
console.log(JSON.stringify({ output, pairs: bank.pairs, areas }));
