"use strict";
const $ = (id) => document.getElementById(id);
const query = new URLSearchParams(location.search);
const compare = query.get("compare") === "1";
const legacy = query.get("legacy") === "1";
const toneGallery = !compare && !legacy;
const variantCount = compare ? 10 : legacy ? 25 : 3;
const sketchCount = toneGallery ? "3 эскиза" : `${variantCount} эскизов`;
if (compare) $("variants-grid").classList.add("comparison");
if (toneGallery) $("variants-grid").classList.add("tones");
const modeHints = {
  photo: "Перетащите фото, чтобы выбрать кадр",
  portrait: "Расположите лицо в центре кольца",
  geometry: "Оставьте вокруг фигуры немного однотонного фона",
};
const currentMode = () => $("modes").querySelector("input:checked").value;
if (toneGallery) {
  $("modes").hidden = false;
  for (const input of $("modes").querySelectorAll("input"))
    if (input.value === query.get("mode")) input.checked = true;
  const updateHint = () => ($("crop-help").textContent = modeHints[currentMode()]);
  $("modes").addEventListener("change", updateHint);
  updateHint();
}
$("distance").addEventListener("click", () => {
  const active = $("variants-grid").classList.toggle("distant");
  $("distance").setAttribute("aria-pressed", String(active));
});
const plurals = new Intl.PluralRules("ru");
function strandCount(n) {
  const word = { one: "нить", few: "нити" }[plurals.select(n)] || "нитей";
  return `${n} ${word}`;
}
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let source = null,
  sourceURL = null,
  variants = [],
  selected = null,
  result = null;
let busy = false,
  generatingVariants = false,
  threadAnimationFrame = null,
  exporting = false,
  drag = null,
  offset = { x: 0, y: 0 },
  loadRevision = 0,
  retryAction = null,
  downloadURL = null,
  thumbnailURLs = [];
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const headings = {
  upload: ["", "", ""],
  crop: [
    "01 / ФОТОГРАФИЯ",
    "Найдите свой кадр",
    "Расположите фотографию внутри кольца.",
  ],
  variants: [
    "02 / ВЫБОР РИСУНКА",
    "Какой вам ближе?",
    "Выберите рисунок для печати.",
  ],
  solving: [
    "03 / РАСЧЁТ НИТЕЙ",
    "Теперь — линия за линией",
    "Превращаем выбранный вариант в рисунок из нитей.",
  ],
  result: [
    "03 / ВАШ РИСУНОК",
    "Можно печатать",
    "Рисунок рассчитан. Осталось выбрать принтер и скачать файл.",
  ],
};
function status(text = "") {
  $("status").textContent = text;
}
function setStep(step) {
  document.body.dataset.step = step;
  $("page-heading").hidden = step === "upload";
  ["eyebrow", "heading", "lede"].forEach(
    (id, i) => ($(id).textContent = headings[step][i]),
  );
  $("editor").hidden = step === "variants";
  $("variants-section").hidden = step !== "variants";
  $("upload-zone").hidden = step !== "upload";
  $("crop-canvas").hidden = !["crop", "solving"].includes(step);
  $("result-image").hidden = step !== "result";
  $("crop-controls").hidden = step !== "crop";
  $("result-controls").hidden = step !== "result";
  $("ring-loading").hidden = step !== "solving";
  $("error-box").hidden = true;
  document.querySelectorAll(".steps li").forEach((item, i) => {
    if (
      i ===
      (["upload", "crop"].includes(step) ? 0 : step === "variants" ? 1 : 2)
    )
      item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  window.scrollTo({ top: 0, behavior: "instant" });
}
function showError(message, retry, title = "Не удалось завершить расчёт") {
  $("error-title").textContent = title;
  $("error-message").textContent = message;
  $("error-box").hidden = false;
  $("error-box").scrollIntoView({ block: "center", behavior: "instant" });
  $("retry").hidden = !retry;
  retryAction = retry;
  status("");
}
function friendlyError(error) {
  if (["TimeoutError", "AbortError"].includes(error.name))
    return "Приложение не ответило вовремя. Проверьте подключение к интернету и повторите попытку.";
  return error instanceof TypeError
    ? "Не удалось связаться с приложением. Проверьте подключение к интернету и повторите попытку."
    : error.message;
}
function crop() {
  const size = Math.max(
    16,
    Math.floor(
      Math.min(source.naturalWidth, source.naturalHeight) /
        Number($("zoom").value),
    ),
  );
  return {
    size,
    x: Math.round((source.naturalWidth - size) * offset.x),
    y: Math.round((source.naturalHeight - size) * offset.y),
  };
}
function drawCrop() {
  if (!source) return;
  const { x, y, size } = crop(),
    canvas = $("crop-canvas"),
    ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(source, x, y, size, size, 0, 0, canvas.width, canvas.height);
  $("zoom-value").textContent =
    Number($("zoom").value).toLocaleString("ru-RU", {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }) + "×";
}
async function loadFile(file) {
  if (!file || busy || exporting || generatingVariants) return;
  if (
    !["image/jpeg", "image/png", "image/webp", "image/avif"].includes(file.type)
  ) {
    showError(
      "Выберите фотографию в формате JPEG, PNG, WebP или AVIF.",
      () => $("photo").click(),
      "Не удалось открыть фотографию",
    );
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    showError(
      "Файл больше 10 МБ. Уменьшите фотографию и загрузите её снова.",
      () => $("photo").click(),
      "Фотография слишком большая",
    );
    return;
  }
  const revision = ++loadRevision,
    url = URL.createObjectURL(file),
    image = new Image();
  try {
    image.src = url;
    await image.decode();
    if (revision !== loadRevision || busy || exporting || generatingVariants) {
      URL.revokeObjectURL(url);
      return;
    }
    if (
      image.naturalWidth * image.naturalHeight > 20000000 ||
      Math.min(image.naturalWidth, image.naturalHeight) < 16
    )
      throw new Error(
        "Нужно фото до 20 мегапикселей и не меньше 16 × 16 пикселей. Выберите другой файл.",
      );
    if (sourceURL) URL.revokeObjectURL(sourceURL);
    thumbnailURLs.forEach((url) => URL.revokeObjectURL(url));
    thumbnailURLs = [];
    source = image;
    sourceURL = url;
    result = null;
    variants = [];
    selected = null;
    offset = { x: 0.5, y: 0.5 };
    $("zoom").max = Math.min(
      4,
      Math.min(image.naturalWidth, image.naturalHeight) / 16,
    );
    $("zoom").value = 1;
    setStep("crop");
    drawCrop();
    status("");
    window.bridgeArtGoal?.("ba-upload");
  } catch (error) {
    URL.revokeObjectURL(url);
    if (revision === loadRevision)
      showError(
        error.message.includes("пиксел")
          ? error.message
          : "Файл не читается. Попробуйте другую фотографию.",
        () => $("photo").click(),
        "Не удалось открыть фотографию",
      );
  } finally {
    $("photo").value = "";
  }
}
$("photo").addEventListener("change", (event) =>
  loadFile(event.target.files[0]),
);
document.querySelectorAll("label[for=photo]").forEach((label) => {
  label.tabIndex = 0;
  label.setAttribute("role", "button");
  label.addEventListener("keydown", (event) => {
    if (["Enter", " "].includes(event.key)) {
      event.preventDefault();
      $("photo").click();
    }
  });
});
$("photo").tabIndex = -1;
const ring = $("ring");
["dragenter", "dragover"].forEach((type) =>
  ring.addEventListener(type, (event) => {
    event.preventDefault();
    if (!busy) ring.classList.add("dragging");
  }),
);
ring.addEventListener("dragleave", (event) => {
  if (!ring.contains(event.relatedTarget)) ring.classList.remove("dragging");
});
ring.addEventListener("drop", (event) => {
  event.preventDefault();
  ring.classList.remove("dragging");
  if (["upload", "crop"].includes(document.body.dataset.step))
    loadFile(event.dataTransfer.files[0]);
});
$("zoom").addEventListener("input", drawCrop);
$("reset-crop").addEventListener("click", () => {
  if (busy) return;
  offset = { x: 0.5, y: 0.5 };
  $("zoom").value = 1;
  drawCrop();
});
const canvas = $("crop-canvas");
canvas.addEventListener("pointerdown", (event) => {
  if (!source || busy) return;
  drag = { x: event.clientX, y: event.clientY, crop: crop() };
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!drag) return;
  const scale = drag.crop.size / canvas.getBoundingClientRect().width;
  const normalize = (value, span) =>
    span ? Math.min(1, Math.max(0, value / span)) : 0.5;
  offset.x = normalize(
    drag.crop.x - (event.clientX - drag.x) * scale,
    source.naturalWidth - drag.crop.size,
  );
  offset.y = normalize(
    drag.crop.y - (event.clientY - drag.y) * scale,
    source.naturalHeight - drag.crop.size,
  );
  drawCrop();
});
["pointerup", "pointercancel", "lostpointercapture"].forEach((type) =>
  canvas.addEventListener(type, () => (drag = null)),
);
canvas.addEventListener("keydown", (event) => {
  const directions = {
    ArrowLeft: [0.025, 0],
    ArrowRight: [-0.025, 0],
    ArrowUp: [0, 0.025],
    ArrowDown: [0, -0.025],
  };
  if (!directions[event.key] || busy) return;
  event.preventDefault();
  const [x, y] = directions[event.key];
  offset.x = Math.max(0, Math.min(1, offset.x + x));
  offset.y = Math.max(0, Math.min(1, offset.y + y));
  drawCrop();
});
async function request(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    cache: "no-store",
    signal: AbortSignal.timeout(60000),
  });
  let data;
  try {
    data = await response.json();
  } catch (_) {
    throw new Error("Приложение вернуло неожиданный ответ. Повторите попытку.");
  }
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Проверьте настройки и повторите попытку.",
    );
  return data;
}
let exportWorker = null;
let exportSizes = {};
function discardExporter() {
  exportWorker?.terminate();
  exportWorker = null;
}
function prepareExport() {
  if (exporting || !$("printer").value) return;
  try {
    exportWorker ??= new Worker("/export-worker.js", { type: "module" });
    exportWorker.onmessage = ({ data }) => {
      if (data.type === "warmup-error") discardExporter();
    };
    exportWorker.onerror = discardExporter;
    exportWorker.postMessage({
      type: "prepare",
      parameters: { printer: $("printer").value },
      sizes: exportSizes,
    });
  } catch {
    // Prefetch is optional. A download can retry on demand.
    discardExporter();
  }
}
$("printer").addEventListener("change", prepareExport);
function exportLocal(parameters, onProgress) {
  return new Promise((resolve, reject) => {
    exportWorker ??= new Worker("/export-worker.js", { type: "module" });
    const timeout = setTimeout(
      () =>
        fail(
          new Error(
            "Генератор GCode не ответил вовремя. Повторите скачивание.",
          ),
        ),
      120000,
    );
    function fail(error) {
      clearTimeout(timeout);
      discardExporter();
      reject(error);
    }
    exportWorker.onmessage = ({ data }) => {
      if (data.type === "progress") onProgress(data.stage, data.percent);
      else if (data.type === "done") {
        clearTimeout(timeout);
        resolve(data);
      } else if (data.type === "error") fail(new Error(data.message));
    };
    exportWorker.onerror = () =>
      fail(
        new Error(
          "Не удалось запустить генератор GCode. Повторите скачивание.",
        ),
      );
    const preset = Object.fromEntries(
      [
        "algorithm",
        "brightness",
        "contrast",
        "density",
        "line_limit",
        "style",
        "gamma",
        "detail",
      ]
        .filter((key) => key in selected)
        .map((key) => [key, selected[key]]),
    );
    exportWorker.postMessage({
      sizes: exportSizes,
      pins: selected.pins,
      edges: selected.edges,
      metrics: selected.metrics,
      parameters: { ...preset, ...parameters },
    });
  });
}
function animateRingFrom(rect) {
  if (!rect || reducedMotion.matches) return;
  const dest = ring.getBoundingClientRect();
  ring.animate(
    [
      {
        transform: `translate(${rect.left + rect.width / 2 - dest.left - dest.width / 2}px,${rect.top + rect.height / 2 - dest.top - dest.height / 2}px) scale(${rect.width / dest.width})`,
        opacity: 0.65,
      },
      { transform: "none", opacity: 1 },
    ],
    { duration: 500, easing: "cubic-bezier(.2,.7,.2,1)" },
  );
}
function loadingThread() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("loading-thread");
  const line = document.createElementNS(svg.namespaceURI, "line");
  line.setAttribute("x1", "0");
  line.setAttribute("y1", "50");
  line.setAttribute("x2", "100");
  line.setAttribute("y2", "50");
  svg.append(line);
  return svg;
}
function animateLoadingThreads() {
  cancelAnimationFrame(threadAnimationFrame);
  const motions = new WeakMap();
  const randomAngles = () => {
    const first = Math.random() * Math.PI * 2;
    return [first, first + Math.PI / 3 + (Math.random() * Math.PI * 4) / 3];
  };
  const delta = (from, to) =>
    ((to - from + Math.PI * 3) % (Math.PI * 2)) - Math.PI;
  let previousFrame = 0;
  function draw(now) {
    if (!generatingVariants || reducedMotion.matches) {
      threadAnimationFrame = null;
      return;
    }
    if (now - previousFrame >= 40) {
      previousFrame = now;
      for (const line of document.querySelectorAll(
        ".is-loading .loading-thread line",
      )) {
        let motion = motions.get(line);
        if (!motion) {
          motion = {
            from: randomAngles(),
            to: randomAngles(),
            started: now,
            duration: 650 + Math.random() * 600,
          };
          motions.set(line, motion);
        }
        let t = Math.min(1, (now - motion.started) / motion.duration);
        const ease = t * t * (3 - 2 * t);
        const angles = motion.from.map(
          (angle, i) => angle + delta(angle, motion.to[i]) * ease,
        );
        angles.forEach((angle, i) => {
          line.setAttribute("x" + (i + 1), 50 + 50 * Math.cos(angle));
          line.setAttribute("y" + (i + 1), 50 + 50 * Math.sin(angle));
        });
        if (t === 1) {
          motion.from = angles;
          motion.to = randomAngles();
          motion.started = now;
          motion.duration = 650 + Math.random() * 600;
        }
      }
    }
    threadAnimationFrame = requestAnimationFrame(draw);
  }
  threadAnimationFrame = requestAnimationFrame(draw);
}
// Retain the partially drawn canvases if the user opens a finished variant
// and returns while the remaining workers are still fitting.
const liveSketches = new Map();
function liveSketch(index) {
  if (liveSketches.has(index)) return liveSketches.get(index);
  const surface = document.createElement("canvas");
  surface.className = "thread-canvas";
  surface.setAttribute("aria-hidden", "true");
  const ctx = surface.getContext("2d");
  const ring = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  ring.setAttribute("viewBox", "0 0 1040 1040");
  ring.classList.add("thread-progress");
  ring.setAttribute("aria-hidden", "true");
  const arc = document.createElementNS(ring.namespaceURI, "circle");
  for (const [name, value] of Object.entries({
    cx: 520,
    cy: 520,
    r: 435,
    pathLength: 100,
    transform: "rotate(-90 520 520)",
  }))
    arc.setAttribute(name, value);
  ring.append(arc);
  const sketch = { surface, ctx, ring, arc, title: "Готовим эскиз", count: 0 };
  liveSketches.set(index, sketch);
  return sketch;
}
function showThreads(data) {
  const sketch = liveSketch(data.id);
  const card = $("variants-grid").children[data.id];
  if (data.type === "start") {
    // A large fixed canvas aliases thin strokes when scaled down to a phone.
    // Render at twice the actual display resolution during the fit.
    const { surface, ctx } = sketch;
    const px = Math.ceil(
      (surface.getBoundingClientRect().width || 260) * window.devicePixelRatio,
    );
    const radius = Math.min(780, px);
    surface.width = surface.height = 2 * radius;
    ctx.translate(radius, radius);
    ctx.scale(radius, radius);
    ctx.lineWidth = 0.3 / 70;
    ctx.strokeStyle = "#111";
    sketch.title = data.title;
    sketch.pins = data.pins;
    card.querySelector("strong").textContent = sketch.title;
  } else {
    const { ctx, pins } = sketch;
    for (const {
      pair: [a, b],
    } of data.batch) {
      ctx.beginPath();
      ctx.moveTo(...pins[a]);
      ctx.lineTo(...pins[b]);
      ctx.stroke();
      sketch.count++;
    }
    const progress = data.batch.at(-1).progress;
    sketch.arc.style.strokeDashoffset = String(100 * (1 - progress));
  }
  const caption = strandCount(sketch.count);
  card.querySelector("small").textContent = caption;
  card.setAttribute(
    "aria-label",
    sketch.title + ". " + caption + ". Идёт подбор",
  );
}
function variantCard(preset, index) {
  const live = toneGallery && !preset ? liveSketch(index) : null;
  const caption = preset
    ? toneGallery
      ? strandCount(preset.edges.length)
      : preset.tone
    : live
      ? strandCount(live.count)
      : "Нить за нитью";
  const button = document.createElement("button");
  button.type = "button";
  button.className = preset ? "variant" : "variant is-loading";
  button.dataset.variantId = index;
  button.disabled = !preset;
  button.setAttribute(
    "aria-pressed",
    String(Boolean(preset && selected?.id === preset.id)),
  );
  button.setAttribute(
    "aria-label",
    preset
      ? `${preset.title}. ${caption}. Вариант ${index + 1}. Выбрать рисунок`
      : `Эскиз ${index + 1} готовится`,
  );
  const wrap = document.createElement("span");
  wrap.className = "variant-image";
  if (live) {
    wrap.append(live.surface, live.ring);
  } else {
    const image = new Image(384, 384);
    image.src = preset ? preset.preview : $("frame-image").src;
    image.alt = "";
    wrap.append(image);
    if (preset) {
      const distant = image.cloneNode();
      distant.className = "distance-preview";
      wrap.append(distant);
    }
    if (!preset) wrap.append(loadingThread());
  }
  const title = document.createElement("strong");
  title.textContent = preset?.title ?? live?.title ?? "Готовим эскиз";
  const tone = document.createElement("small");
  tone.textContent = caption;
  const number = document.createElement("span");
  number.className = "variant-number";
  number.textContent = String(index + 1).padStart(2, "0");
  button.append(wrap, title, tone, number);
  if (preset)
    button.addEventListener("click", () =>
      chooseVariant(preset, wrap.getBoundingClientRect()),
    );
  return button;
}
function renderVariants() {
  $("variants-grid").replaceChildren(
    ...Array.from({ length: variantCount }, (_, i) =>
      variantCard(variants[i], i),
    ),
  );
}
async function revealVariant(preset, preview) {
  const url = URL.createObjectURL(preview);
  thumbnailURLs.push(url);
  const ready = { ...preset, preview: url };
  const card = variantCard(ready, preset.id);
  await card.querySelector("img").decode();
  const firstUsable = ready.edges.length && !variants.some((v) => v?.edges.length);
  variants[preset.id] = ready;
  const old = $("variants-grid").querySelector(
    `[data-variant-id="${preset.id}"]`,
  );
  const live = liveSketches.get(preset.id);
  if (live) {
    // Keep the arc visible through the last fraction, then fade it away.
    card.querySelector(".variant-image").append(live.ring);
    live.arc.style.strokeDashoffset = "0";
    live.ring.classList.add("finished");
    liveSketches.delete(preset.id);
  } else card.classList.add("is-revealing");
  old.replaceWith(card);
  if (firstUsable) window.bridgeArtGoal?.("ba-generate");
  requestAnimationFrame(() =>
    requestAnimationFrame(() => card.classList.remove("is-revealing")),
  );
  if (document.body.dataset.step === "variants")
    status(
      `Готово ${variants.filter(Boolean).length} из ${variantCount}. Можно выбрать рисунок.`,
    );
}
async function makeVariants() {
  if (busy || generatingVariants || !source) return;
  generatingVariants = true;
  delete document.body.dataset.galleryMs;
  $("generate").disabled = true;
  $("zoom").disabled = true;
  $("edit-crop").disabled = true;
  thumbnailURLs.forEach((url) => URL.revokeObjectURL(url));
  thumbnailURLs = [];
  variants = [];
  liveSketches.clear();
  selected = null;
  const oldRect = ring.getBoundingClientRect();
  $("frame-image").src = canvas.toDataURL("image/jpeg", 0.85);
  renderVariants();
  setStep("variants");
  $("variants-grid").setAttribute("aria-busy", "true");
  if (!toneGallery) animateLoadingThreads();
  prepareExport();
  status(
    toneGallery
      ? "Зелёная дуга показывает примерный прогресс подбора нитей."
      : `Рисуем ${sketchCount}. Они будут появляться по мере готовности.`,
  );
  if (!reducedMotion.matches) {
    const frame = $("frame-image"),
      dest = frame.getBoundingClientRect();
    frame.animate(
      [
        {
          transform: `translate(${oldRect.left + oldRect.width / 2 - dest.left - dest.width / 2}px,${oldRect.top + oldRect.height / 2 - dest.top - dest.height / 2}px) scale(${oldRect.width / dest.width})`,
        },
        { transform: "none" },
      ],
      { duration: 300, easing: "cubic-bezier(.2,.7,.2,1)" },
    );
  }
  try {
    const started = performance.now();
    const frame = crop();
    const bitmap = await createImageBitmap(
      source,
      frame.x,
      frame.y,
      frame.size,
      frame.size,
      { resizeWidth: 192, resizeHeight: 192, resizeQuality: "high" },
    );
    const slots = toneGallery ? [0, 1, 2] : [null];
    const workers = [];
    let timeout;
    try {
      await new Promise((resolve, reject) => {
        let remaining = slots.length;
        let pending = Promise.resolve();
        timeout = setTimeout(
          () =>
            reject(
              new Error(
                "Расчёт занял слишком много времени. Повторите попытку.",
              ),
            ),
          10 * 60 * 1000,
        );
        for (const slot of slots) {
          const worker = new Worker("/solver-worker.js", { type: "module" });
          workers.push(worker);
          worker.onerror = () =>
            reject(
              new Error(
                "Не удалось запустить расчёт. Обновите страницу и повторите попытку.",
              ),
            );
          worker.onmessage = ({ data }) => {
            if (data.type === "start" || data.type === "lines") {
              showThreads(data);
            } else if (data.type === "variant") {
              pending = pending.then(() =>
                revealVariant(data.variant, data.preview),
              );
              pending.catch(reject);
            } else if (data.type === "error") reject(new Error(data.message));
            else if (data.type === "done") {
              worker.terminate();
              if (--remaining === 0) resolve(pending);
            }
          };
          // Each worker gets its own copy of the same small crop.
          worker.postMessage({
            bitmap, compare, legacy, slot, mode: currentMode(),
          });
        }
      });
      document.body.dataset.galleryMs = String(
        Math.round(performance.now() - started),
      );
    } finally {
      clearTimeout(timeout);
      for (const worker of workers) worker.terminate();
      bitmap.close();
    }
    if (document.body.dataset.step === "variants")
      status(`Все ${sketchCount} готовы. Выберите рисунок.`);
  } catch (error) {
    if (document.body.dataset.step === "variants")
      showError(friendlyError(error), makeVariants);
  } finally {
    generatingVariants = false;
    cancelAnimationFrame(threadAnimationFrame);
    threadAnimationFrame = null;
    $("variants-grid").setAttribute("aria-busy", "false");
    $("generate").disabled = false;
    $("zoom").disabled = false;
    $("edit-crop").disabled = false;
  }
}
async function chooseVariant(preset, rect) {
  if (busy || exporting) return;
  selected = preset;
  busy = true;
  result = null;
  try {
    const sketch = new Image();
    sketch.src = preset.preview;
    await sketch.decode();
    canvas
      .getContext("2d")
      .drawImage(sketch, 0, 0, canvas.width, canvas.height);
    if (!preset.edges.length)
      throw new Error(
        "Изображение слишком светлое: полезных нитей нет. Измените кадр или выберите другой вариант.",
      );
    result = {
      id: String(preset.id).padStart(2, "0"),
      files: { preview: preset.preview },
      result: { strands: preset.edges.length },
    };
    $("result-image").src = preset.preview;
    await $("result-image").decode();
    setStep("result");
    animateRingFrom(rect);
    status("");
    $("open-download").focus({ preventScroll: true });
  } catch (error) {
    setStep("variants");
    renderVariants();
    showError(friendlyError(error), () => chooseVariant(preset));
  } finally {
    busy = false;
  }
}
$("generate").addEventListener("click", makeVariants);
$("edit-crop").addEventListener("click", () => {
  if (!busy && !generatingVariants) {
    setStep("crop");
    drawCrop();
    status("");
  }
});
$("back-variants").addEventListener("click", () => {
  if (exporting) return;
  setStep("variants");
  renderVariants();
  status("");
  const current = $("variants-grid").querySelector('[aria-pressed="true"]');
  current?.focus({ preventScroll: true });
  current?.scrollIntoView({ block: "nearest", behavior: "instant" });
});
$("retry").addEventListener("click", () => retryAction?.());
const dialog = $("download-dialog");
$("open-download").addEventListener("click", () => {
  if (!result) return;
  $("dialog-preview").src = result.files.preview;
  $("export-stats").textContent = strandCount(result.result.strands);
  if (!exporting) {
    $("print-settings").hidden = false;
    $("download-followup").hidden = true;
    dialog.setAttribute("aria-labelledby", "download-title");
  }
  dialog.showModal();
});
$("close-dialog").addEventListener("click", () => dialog.close());
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) {
    const r = dialog.getBoundingClientRect();
    if (
      event.clientX < r.left ||
      event.clientX > r.right ||
      event.clientY < r.top ||
      event.clientY > r.bottom
    )
      dialog.close();
  }
});
$("edit-print").addEventListener("click", () => {
  $("print-settings").hidden = false;
  $("download-followup").hidden = true;
  dialog.setAttribute("aria-labelledby", "download-title");
  $("printer").focus();
});
function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return "";
  const min = Math.max(1, Math.ceil(seconds / 60));
  return min >= 60 ? `${Math.floor(min / 60)} ч ${min % 60} мин` : `${min} мин`;
}
function releaseDownload() {
  if (downloadURL) {
    URL.revokeObjectURL(downloadURL);
    downloadURL = null;
  }
}
async function download() {
  if (exporting || !result || !$("print-settings").reportValidity()) return;
  exporting = true;
  $("download").disabled = true;
  $("back-variants").disabled = true;
  $("print-settings").hidden = true;
  $("download-followup").hidden = false;
  $("save-again").hidden = true;
  $("retry-download").hidden = true;
  $("edit-print").hidden = true;
  dialog.setAttribute("aria-labelledby", "followup-title");
  $("followup-title").textContent = "Пока готовится файл";
  $("followup-title").tabIndex = -1;
  $("followup-title").focus({ preventScroll: true });
  $("export-progress").hidden = false;
  function showProgress(stage, percent) {
    $("export-bar").value = percent;
    $("export-percent").textContent = percent + "%";
    const text = stage + ". Скачивание начнётся автоматически.";
    if ($("download-state").textContent !== text)
      $("download-state").textContent = text;
  }
  showProgress("Готовим генератор GCode", 0);
  const started = Date.now();
  try {
    const parameters = Object.fromEntries(new FormData($("print-settings")));
    for (const key of ["bridge_speed", "bridge_temperature", "retract"])
      parameters[key] = Number(parameters[key]);
    const job = await exportLocal(parameters, showProgress);
    showProgress("Файл готов", 100);
    const blob = new Blob([job.code], { type: "text/plain;charset=utf-8" });
    // Leave the follow-up visible briefly before triggering the requested delayed download.
    await pause(Math.max(0, 2400 - (Date.now() - started)));
    releaseDownload();
    downloadURL = URL.createObjectURL(blob);
    const link = $("save-again");
    link.href = downloadURL;
    link.download = `bridge-art-${$("printer").value}-${result.id.slice(0, 8)}.gcode`;
    link.hidden = false;
    link.click();
    window.bridgeArtGoal?.(`ba-download-${parameters.printer}`);
    $("followup-title").textContent = "Рисунок готов к печати";
    $("download-state").textContent =
      "Файл передан браузеру для скачивания. А за новыми идеями можно заглянуть сюда.";
    const estimate = formatTime(job.result.estimated_seconds);
    $("export-stats").textContent =
      `${strandCount(job.result.strands)} · ${job.result.layers} уровней` +
      (estimate ? ` · ≈ ${estimate}` : "");
    $("edit-print").hidden = false;
  } catch (error) {
    $("export-progress").hidden = true;
    $("followup-title").textContent = "Файл пока не скачан";
    $("download-state").textContent = friendlyError(error);
    $("retry-download").hidden = false;
    $("edit-print").hidden = false;
  } finally {
    exporting = false;
    $("download").disabled = false;
    $("back-variants").disabled = false;
  }
}
$("print-settings").addEventListener("submit", (event) => {
  event.preventDefault();
  download();
});
$("retry-download").addEventListener("click", download);
window.addEventListener("pagehide", releaseDownload);
request("/api/config")
  .then((config) => {
    exportSizes = config.export_sizes || {};
    $("printer").replaceChildren(
      ...Object.entries(config.printers || {}).map(([id, profile]) => {
        const option = document.createElement("option");
        option.value = id;
        option.textContent = profile.label;
        return option;
      }),
    );
    if (generatingVariants) prepareExport();
    if (!config.base_ready)
      status("Не найдена основа GCode. Проверьте установку приложения.");
  })
  .catch(() =>
    status(
      "Не удалось связаться с приложением. Проверьте подключение к интернету.",
    ),
  );
