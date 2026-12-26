import { loadPyodide } from "./vendor/pyodide/pyodide.mjs";

let runtime;
let progress = { stage: "Загружаем генератор GCode", percent: 0 };
const bases = new Map();
function report(stage, percent) {
  if (stage === progress.stage && percent === progress.percent) return;
  progress = { stage, percent };
  self.postMessage({ type: "progress", ...progress });
}

// Preserve WebAssembly streaming. The response stream counts decoded bytes,
// even behind gzip, where Content-Length would be missing or compressed.
function track(response, onBytes) {
  if (!response.ok) throw new Error("Не удалось загрузить файлы для печати.");
  if (!response.body || typeof TransformStream === "undefined") return response;
  const stream = response.body.pipeThrough(
    new TransformStream({
      transform(chunk, controller) {
        onBytes(chunk.byteLength);
        controller.enqueue(chunk);
      },
    }),
  );
  return new Response(stream, {
    headers: response.headers,
    status: response.status,
  });
}

async function loadRuntime(totalBytes) {
  const indexURL = new URL("./vendor/pyodide/", import.meta.url).href;
  // Pyodide fetches these assets internally. Scope the observer to this
  // dedicated worker and only to the initial load of the bundled runtime.
  const fetchOriginal = self.fetch;
  let loaded = 0;
  let rejectLoad;
  const failed = new Promise((_, reject) => {
    rejectLoad = reject;
  });
  self.fetch = async (input, options) => {
    const url = String(input);
    if (
      url !== indexURL + "pyodide.asm.wasm" &&
      url !== indexURL + "python_stdlib.zip"
    )
      return fetchOriginal.call(self, input, options);
    try {
      const response = await fetchOriginal.call(self, input, options);
      return track(response, (bytes) => {
        loaded += bytes;
        if (totalBytes)
          report(
            "Загружаем генератор GCode",
            Math.min(80, Math.floor((80 * loaded) / totalBytes)),
          );
      });
    } catch (error) {
      // The WebAssembly loader can swallow an instantiation failure.
      rejectLoad(error);
      throw error;
    }
  };
  try {
    return await Promise.race([loadPyodide({ indexURL }), failed]);
  } finally {
    self.fetch = fetchOriginal;
  }
}

async function initialize(totalBytes) {
  const names = [
    "__init__.py",
    "geometry.py",
    "gcode.py",
    "image_gcode.py",
    "layers.py",
    "printing.py",
    "browser_export.py",
  ];
  const sources = Promise.all(
    [...names.map((name) => "/runtime/" + name), "/data/profiles.json"].map(
      async (url) => {
        const response = await fetch(url);
        if (!response.ok)
          throw new Error("Не удалось загрузить генератор GCode.");
        return response.text();
      },
    ),
  );
  const [python, files] = await Promise.all([loadRuntime(totalBytes), sources]);
  const root = "/home/pyodide/bridge_art/";
  python.FS.mkdirTree(root + "data");
  names.forEach((name, i) => python.FS.writeFile(root + name, files[i]));
  python.FS.writeFile(root + "data/profiles.json", files.at(-1));
  report("Генератор загружен", 85);
  return { python, profiles: JSON.parse(files.at(-1)) };
}

async function prepare(printer, sizes) {
  runtime ??= initialize(sizes.runtime);
  const { python, profiles } = await runtime;
  const filename = profiles[printer]?.filename;
  if (!filename) throw new Error("Выберите модель принтера.");
  if (!bases.has(filename)) {
    const loading = (async () => {
      report("Загружаем основу для принтера", 85);
      const response = await fetch("/data/" + filename);
      const total =
        sizes[filename] || Number(response.headers.get("Content-Length"));
      let loaded = 0;
      const text = await track(response, (bytes) => {
        loaded += bytes;
        if (total)
          report(
            "Загружаем основу для принтера",
            85 + Math.min(10, Math.floor((10 * loaded) / total)),
          );
      }).text();
      python.FS.writeFile("/home/pyodide/bridge_art/data/" + filename, text);
    })();
    bases.set(filename, loading);
    loading.catch(() => bases.delete(filename));
  }
  await bases.get(filename);
  return python;
}

self.onmessage = async ({ data }) => {
  const warmup = data.type === "prepare";
  try {
    if (!warmup) self.postMessage({ type: "progress", ...progress });
    const python = await prepare(data.parameters.printer, data.sizes || {});
    if (warmup) return;
    report("Собираем GCode для выбранного принтера", 96);
    python.globals.set("payload_json", JSON.stringify(data));
    const value = python.runPython(
      "import json\nfrom bridge_art.browser_export import export\nexport(json.loads(payload_json))",
    );
    python.globals.delete("payload_json");
    self.postMessage({ type: "done", ...JSON.parse(value) });
  } catch (error) {
    self.postMessage({
      type: warmup ? "warmup-error" : "error",
      message:
        "Не удалось подготовить GCode. " +
        (error.message || "Повторите скачивание."),
    });
  }
};
