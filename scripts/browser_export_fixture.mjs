// Run the shipped WebAssembly runtime without network, compare in Python tests.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loadPyodide } from "../bridge_art/static/vendor/pyodide/pyodide.mjs";
const root = new URL("../bridge_art/", import.meta.url);
globalThis.fetch = () => {
  throw new Error("Export attempted a network request");
};
const python = await loadPyodide({
  indexURL: fileURLToPath(new URL("static/vendor/pyodide/", root)),
});
python.FS.mkdirTree("/home/pyodide/bridge_art/data");
for (const name of [
  "__init__.py",
  "geometry.py",
  "gcode.py",
  "image_gcode.py",
  "layers.py",
  "printing.py",
  "browser_export.py",
])
  python.FS.writeFile(
    "/home/pyodide/bridge_art/" + name,
    readFileSync(new URL(name, root)),
  );
const profiles = JSON.parse(readFileSync(new URL("data/profiles.json", root), "utf8"));
for (const name of ["profiles.json", ...Object.values(profiles).map(p => p.filename)])
  python.FS.writeFile(
    "/home/pyodide/bridge_art/data/" + name,
    readFileSync(new URL("data/" + name, root)),
  );
const payload = JSON.parse(readFileSync(0, "utf8"));
const output = {};
for (const printer of Object.keys(profiles)) {
  payload.parameters.printer = printer;
  python.globals.set("payload_json", JSON.stringify(payload));
  output[printer] = JSON.parse(
    python.runPython(
      "import json\nfrom bridge_art.browser_export import export\nexport(json.loads(payload_json))",
    ),
  );
}
console.log(JSON.stringify(output));
