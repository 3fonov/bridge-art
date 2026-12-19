import { loadPyodide } from "./vendor/pyodide/pyodide.mjs";
let runtime;
async function initialize() {
  const python = await loadPyodide({
    indexURL: new URL("./vendor/pyodide/", import.meta.url).href,
  });
  python.FS.mkdirTree("/home/pyodide/bridge_art/data");
  const names = [
    "__init__.py",
    "geometry.py",
    "gcode.py",
    "image_gcode.py",
    "layers.py",
    "printing.py",
    "browser_export.py",
  ];
  await Promise.all(
    names.map(async (name) => {
      const response = await fetch("/runtime/" + name);
      if (!response.ok)
        throw new Error(
          "Не удалось загрузить генератор GCode. Повторите попытку.",
        );
      python.FS.writeFile(
        "/home/pyodide/bridge_art/" + name,
        await response.text(),
      );
    }),
  );
  const registry = await fetch("/data/profiles.json");
  if (!registry.ok) throw new Error("Не удалось загрузить профили принтеров.");
  python.FS.writeFile(
    "/home/pyodide/bridge_art/data/profiles.json",
    await registry.text(),
  );
  return python;
}
self.onmessage = async ({ data }) => {
  try {
    self.postMessage({ type: "progress", stage: "Готовим генератор GCode" });
    runtime ??= initialize().catch((error) => {
      runtime = null;
      throw error;
    });
    const python = await runtime;
    const profiles = JSON.parse(
      python.FS.readFile("/home/pyodide/bridge_art/data/profiles.json", {
        encoding: "utf8",
      }),
    );
    const filename = profiles[data.parameters.printer]?.filename;
    if (!filename) throw new Error("Выберите модель принтера.");
    const path = "/home/pyodide/bridge_art/data/" + filename;
    if (!python.FS.analyzePath(path).exists) {
      const response = await fetch("/data/" + filename);
      if (!response.ok)
        throw new Error(
          "Не удалось загрузить основу GCode. Повторите скачивание.",
        );
      python.FS.writeFile(path, await response.text());
    }
    self.postMessage({
      type: "progress",
      stage: "Собираем GCode для выбранного принтера",
    });
    python.globals.set("payload_json", JSON.stringify(data));
    const value = python.runPython(
      "import json\nfrom bridge_art.browser_export import export\nexport(json.loads(payload_json))",
    );
    python.globals.delete("payload_json");
    self.postMessage({ type: "done", ...JSON.parse(value) });
  } catch (error) {
    self.postMessage({
      type: "error",
      message:
        "Не удалось подготовить GCode. " +
        (error.message || "Повторите скачивание."),
    });
  }
};
