"use strict";
const $ = (id) => document.getElementById(id);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let source = null,
  sourceFile = null,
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
  upload: [
    "ВАШ КАДР. НОВАЯ ФОРМА.",
    "Фото становится нитью",
    "Начните с фотографии. Всё остальное — вокруг неё.",
  ],
  crop: [
    "01 / ФОТОГРАФИЯ",
    "Найдите свой кадр",
    "Расположите фотографию внутри кольца.",
  ],
  variants: [
    "02 / ВЫБОР РИСУНКА",
    "Какой вам ближе?",
    "Выберите рисунок — подготовим точное превью для печати.",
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
    return "Приложение не ответило вовремя. Проверьте, что локальный сервер запущен, и повторите попытку.";
  return error instanceof TypeError
    ? "Не удалось связаться с приложением. Проверьте, что локальный сервер запущен, и повторите попытку."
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
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    showError(
      "Выберите фотографию в формате JPEG, PNG или WebP.",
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
    sourceFile = file;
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
async function jobUntilDone(job, onProgress) {
  const deadline = Date.now() + 10 * 60 * 1000;
  while (!["done", "error"].includes(job.status)) {
    if (Date.now() > deadline)
      throw new Error(
        "Расчёт не завершился за 10 минут. Проверьте приложение и повторите попытку.",
      );
    onProgress(job.stage || "Ожидаем расчёта");
    await pause(500);
    job = await request(`/api/jobs/${encodeURIComponent(job.id)}`);
  }
  if (job.status === "error")
    throw new Error(
      job.error || "Не удалось рассчитать нити. Выберите другой вариант.",
    );
  return job;
}
function imageForm(preset = {}) {
  const frame = crop(),
    body = new FormData();
  body.append("image", sourceFile);
  Object.entries({
    crop_x: frame.x,
    crop_y: frame.y,
    crop_size: frame.size,
    ...preset,
  }).forEach(([key, value]) => body.append(key, value));
  return body;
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
function variantCard(preset, index) {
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
      ? `${preset.title}. ${preset.tone}. Вариант ${index + 1}. Рассчитать нити`
      : `Эскиз ${index + 1} готовится`,
  );
  const wrap = document.createElement("span");
  wrap.className = "variant-image";
  const image = new Image(384, 384);
  image.src = preset ? preset.preview : $("frame-image").src;
  image.alt = "";
  wrap.append(image);
  if (!preset) wrap.append(loadingThread());
  const title = document.createElement("strong");
  title.textContent = preset ? preset.title : "Готовим эскиз";
  const tone = document.createElement("small");
  tone.textContent = preset ? preset.tone : "Нить за нитью";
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
    ...Array.from({ length: 25 }, (_, i) => variantCard(variants[i], i)),
  );
}
async function revealVariants(job) {
  for (const preset of job.result?.variants || []) {
    if (variants[preset.id]) continue;
    const response = await fetch(preset.preview, {
      signal: AbortSignal.timeout(60000),
    });
    if (!response.ok)
      throw new Error("Не удалось загрузить эскиз. Повторите генерацию.");
    const url = URL.createObjectURL(await response.blob());
    thumbnailURLs.push(url);
    const ready = { ...preset, preview: url };
    const card = variantCard(ready, preset.id);
    await card.querySelector("img").decode();
    variants[preset.id] = ready;
    const old = $("variants-grid").querySelector(
      `[data-variant-id="${preset.id}"]`,
    );
    card.classList.add("is-revealing");
    old.replaceWith(card);
    requestAnimationFrame(() =>
      requestAnimationFrame(() => card.classList.remove("is-revealing")),
    );
    if (document.body.dataset.step === "variants")
      status(
        `Готово ${variants.filter(Boolean).length} из 25. Можно выбрать рисунок.`,
      );
  }
}
async function makeVariants() {
  if (busy || generatingVariants || !source) return;
  generatingVariants = true;
  $("generate").disabled = true;
  $("zoom").disabled = true;
  $("edit-crop").disabled = true;
  thumbnailURLs.forEach((url) => URL.revokeObjectURL(url));
  thumbnailURLs = [];
  variants = [];
  selected = null;
  const oldRect = ring.getBoundingClientRect();
  $("frame-image").src = canvas.toDataURL("image/jpeg", 0.85);
  renderVariants();
  setStep("variants");
  $("variants-grid").setAttribute("aria-busy", "true");
  animateLoadingThreads();
  status("Рисуем 25 эскизов. Они будут появляться по мере готовности.");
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
    let job = await request("/api/variants", {
      method: "POST",
      body: imageForm(),
    });
    const deadline = Date.now() + 10 * 60 * 1000;
    while (true) {
      await revealVariants(job);
      if (job.status === "error")
        throw new Error(
          job.error || "Не удалось завершить эскизы. Повторите генерацию.",
        );
      if (job.status === "done") break;
      if (Date.now() > deadline)
        throw new Error(
          "Расчёт не завершился за 10 минут. Повторите генерацию.",
        );
      await pause(200);
      job = await request(`/api/jobs/${encodeURIComponent(job.id)}`);
    }
    if (document.body.dataset.step === "variants")
      status("Все 25 эскизов готовы. Выберите рисунок.");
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
    setStep("solving");
    animateRingFrom(rect);
    status("");
    $("busy-title").textContent = "Уточняем рисунок";
    $("busy-detail").textContent = "Рассчитываем нити для печати";
    const fields = Object.fromEntries(
      ["algorithm", "brightness", "contrast", "density", "line_limit"].map(
        (key) => [key, preset[key]],
      ),
    );
    result = await jobUntilDone(
      await request("/api/jobs", { method: "POST", body: imageForm(fields) }),
      (stage) => ($("busy-detail").textContent = stage),
    );
    $("result-image").src = result.files.preview;
    await $("result-image").decode();
    $("stat-strands").textContent = result.result.strands;
    $("stat-layers").textContent = result.result.layers;
    $("stat-height").textContent =
      result.result.total_height_mm.toLocaleString("ru-RU", {
        maximumFractionDigits: 2,
      }) + " мм";
    setStep("result");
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
});
$("retry").addEventListener("click", () => retryAction?.());
const dialog = $("download-dialog");
$("open-download").addEventListener("click", () => {
  if (!result) return;
  $("dialog-preview").src = result.files.preview;
  $("export-stats").textContent =
    `${result.result.strands} нитей · ${result.result.layers} уровней`;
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
  $("download-state").textContent =
    "Собираем GCode. Скачивание начнётся автоматически — это окно можно оставить открытым.";
  const started = Date.now();
  try {
    const job = await jobUntilDone(
      await request(`/api/jobs/${result.id}/exports`, {
        method: "POST",
        body: new FormData($("print-settings")),
      }),
      (stage) => {
        $("download-state").textContent =
          stage + ". Скачивание начнётся автоматически.";
      },
    );
    const response = await fetch(job.files.gcode, {
      cache: "no-store",
      signal: AbortSignal.timeout(60000),
    });
    if (!response.ok)
      throw new Error("Не удалось получить файл. Повторите скачивание.");
    const blob = await response.blob();
    // Leave the follow-up visible briefly before triggering the requested delayed download.
    await pause(Math.max(0, 2400 - (Date.now() - started)));
    releaseDownload();
    downloadURL = URL.createObjectURL(blob);
    const link = $("save-again");
    link.href = downloadURL;
    link.download = `bridge-art-${$("printer").value}-${result.id.slice(0, 8)}.gcode`;
    link.hidden = false;
    link.click();
    $("followup-title").textContent = "Рисунок готов к печати";
    $("download-state").textContent =
      "Файл передан браузеру для скачивания. А за новыми идеями можно заглянуть сюда.";
    const estimate = formatTime(job.result.estimated_seconds);
    $("export-stats").textContent =
      `${job.result.strands} нитей · ${job.result.layers} уровней` +
      (estimate ? ` · ≈ ${estimate}` : "");
    $("edit-print").hidden = false;
  } catch (error) {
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
    for (const option of $("printer").options)
      option.disabled = !config.printers?.[option.value];
    if (!config.base_ready)
      status("Не найдена основа GCode. Проверьте установку приложения.");
  })
  .catch(() =>
    status(
      "Не удалось связаться с приложением. Проверьте, что локальный сервер запущен.",
    ),
  );
