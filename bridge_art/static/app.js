'use strict';
const $ = id => document.getElementById(id);
const form = $('settings');
const controls = ['algorithm', 'contrast', 'density', 'line-limit', 'zoom', 'crop-x', 'crop-y', 'printer', 'bridge-speed', 'bridge-temperature', 'retract'];
let source = null, sourceFile = null, sourceURL = null, result = null, busy = false, revision = 0, drag = null;
const ctx = $('crop-canvas').getContext('2d');
const states = ['empty', 'busy', 'error', 'result'];
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
function showState(name) {
  states.forEach(state => $(state + '-state').hidden = state !== name);
}
function status(message) { $('status-line').textContent = message || ''; }
function crop() {
  const size = Math.max(16, Math.floor(Math.min(source.naturalWidth, source.naturalHeight) / Number($('zoom').value)));
  return { size, x: Math.round((source.naturalWidth - size) * (Number($('crop-x').value) + 100) / 200), y: Math.round((source.naturalHeight - size) * (Number($('crop-y').value) + 100) / 200) };
}
function drawCrop() {
  if (!source) return;
  const {x, y, size} = crop(), n = 560;
  ctx.clearRect(0, 0, n, n);
  ctx.filter = `contrast(${$('contrast').value})`;
  ctx.drawImage(source, x, y, size, size, 0, 0, n, n);
  ctx.filter = 'none';
  ctx.save();
  ctx.beginPath();ctx.rect(0,0,n,n);ctx.arc(n/2,n/2,n/2-6,0,Math.PI*2,true);
  ctx.fillStyle = 'rgba(15,32,40,.55)';ctx.fill('evenodd');
  ctx.beginPath();ctx.arc(n/2,n/2,n/2-6,0,Math.PI*2);ctx.strokeStyle = 'rgba(255,255,255,.9)';ctx.lineWidth = 2;ctx.stroke();ctx.restore();
}
function updateLabels() {
  const model = $('printer').selectedOptions[0].textContent.split(' · ')[0];
  $('profile-title').textContent = 'Профиль ' + model.replace('Bambu Lab ', '');
  $('profile-description').textContent = `Сопло 0,4 мм · PLA · нити ${$('bridge-temperature').value} °C`;
  $('printer-help').textContent = $('printer').value === 'x1c' ? 'Старт v4 проверен на X1 Carbon. Основа PLA из OrcaSlicer.' : 'Профиль OrcaSlicer для выбранной модели. Физическая печать ещё не подтверждена.';
  $('zoom-value').textContent = Number($('zoom').value).toFixed(1) + '×';
  $('contrast-value').textContent = Number($('contrast').value).toFixed(2) + '×';
  $('density-value').textContent = Math.round(Number($('density').value) * 100) + '%';
  $('line-limit-value').textContent = $('line-limit').value;
  $('algorithm-help').textContent = $('algorithm').value === 'features' ? 'Подчёркивает черты лица. Светлая плотность по умолчанию.' : 'Передаёт свет и тень по всей площади портрета.';
}
function changed() {
  revision++;
  updateLabels();drawCrop();
  if (result) {
    $('stale-notice').hidden = false;
    $('download').hidden = true;
    $('plan-link').hidden = true;
    $('report-link').hidden = true;
  }
  $('calculate').disabled = busy || !source;
  if (!busy) $('setup-hint').textContent = source ? 'Настройте кадр и нажмите «Рассчитать»' : 'Начните с фотографии';
}
function setBusy(value) {
  busy = value;
  $('calculate').disabled = value || !source;
  $('calculate').firstElementChild.textContent = value ? 'Идёт расчёт…' : 'Рассчитать рисунок';
  $('setup-hint').textContent = value ? 'Можно изменить настройки для следующего расчёта' : (source ? 'Расчёт выполняется локально' : 'Начните с фотографии');
}
function showError(message) {
  $('error-message').textContent = message;
  showState('error');status('Ошибка расчёта. Настройки сохранены.');
}
async function loadFile(file) {
  if (busy) { status('Дождитесь завершения текущего расчёта перед загрузкой другого фото.'); return; }
  if (!file) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { showError('Выберите фотографию в формате JPEG, PNG или WebP.');return; }
  if (file.size > 10 * 1024 * 1024) { showError('Файл больше 10 МБ. Уменьшите размер фотографии и попробуйте снова.');return; }
  const candidateURL = URL.createObjectURL(file), candidate = new Image();
  try {
    candidate.src = candidateURL;await candidate.decode();
    if (candidate.naturalWidth * candidate.naturalHeight > 20000000 || Math.min(candidate.naturalWidth, candidate.naturalHeight) < 16) throw new Error('Используйте фото от 16 пикселей по меньшей стороне и не больше 20 мегапикселей.');
    if (sourceURL) URL.revokeObjectURL(sourceURL);
    sourceURL = candidateURL;source = candidate;sourceFile = file;result = null;
    $('crop-editor').hidden = false;
    $('upload-title').textContent = file.name;
    $('upload-title').style.overflowWrap = 'anywhere';
    $('zoom').max = Math.min(4, Math.min(candidate.naturalWidth, candidate.naturalHeight) / 16);
    $('zoom').value = 1;$('crop-x').value = 0;$('crop-y').value = 0;
    showState('empty');status('Фото загружено. Выберите круговой кадр.');changed();
  } catch (error) {
    URL.revokeObjectURL(candidateURL);
    showError(error.message.includes('пиксел') ? error.message : 'Не удалось прочитать фото. Проверьте файл и попробуйте другой.');
  }
}
$('photo').addEventListener('change', event => loadFile(event.target.files[0]));
const upload = $('upload-zone');
['dragenter', 'dragover'].forEach(type => upload.addEventListener(type, event => {event.preventDefault();upload.classList.add('dragging');}));
['dragleave', 'drop'].forEach(type => upload.addEventListener(type, event => {event.preventDefault();upload.classList.remove('dragging');}));
upload.addEventListener('drop', event => loadFile(event.dataTransfer.files[0]));
controls.forEach(id => $(id).addEventListener('input', changed));
$('reset-crop').addEventListener('click', () => {$('zoom').value = 1;$('crop-x').value = 0;$('crop-y').value = 0;changed();});
$('crop-canvas').addEventListener('pointerdown', event => {
  if (!source) return;
  drag = {x:event.clientX,y:event.clientY,crop:crop()};
  event.target.setPointerCapture(event.pointerId);
});
$('crop-canvas').addEventListener('pointermove', event => {
  if (!drag || !source) return;
  const screenSize = event.target.getBoundingClientRect().width;
  const left = drag.crop.x - (event.clientX - drag.x) * drag.crop.size / screenSize;
  const top = drag.crop.y - (event.clientY - drag.y) * drag.crop.size / screenSize;
  const normalized = (value, span) => span ? Math.max(-100, Math.min(100, value / span * 200 - 100)) : 0;
  $('crop-x').value = normalized(left, source.naturalWidth - drag.crop.size);
  $('crop-y').value = normalized(top, source.naturalHeight - drag.crop.size);
  changed();
});
['pointerup','pointercancel','lostpointercapture'].forEach(type => $('crop-canvas').addEventListener(type, () => {drag = null;}));
async function request(url, options = {}) {
  const response = await fetch(url, {...options, cache:'no-store'});
  let data;
  try { data = await response.json(); } catch (_) { throw new Error('Сервер вернул неожиданный ответ. Проверьте, что приложение запущено.'); }
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : 'Проверьте параметры и попробуйте снова.';
    throw new Error(response.status === 429 || response.status === 503 ? 'Очередь расчётов занята. Повторите попытку чуть позже. ' + detail : detail);
  }
  return data;
}
function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const min = Math.max(1, Math.ceil(seconds / 60));
  return min >= 60 ? `${Math.floor(min / 60)} ч ${min % 60} мин` : `${min} мин`;
}
function displayResult(job, startedRevision) {
  result = job;
  const data = job.result || {}, files = job.files || data.files || {};
  result.files = files;
  $('stat-strands').textContent = data.strands ?? '—';
  $('stat-layers').textContent = Array.isArray(data.layers) ? data.layers.length : data.layers ?? '—';
  const height = data.total_height_mm ?? data.height_mm;
  $('stat-height').textContent = Number.isFinite(height) ? height.toLocaleString('ru-RU', {maximumFractionDigits:2}) + ' мм' : '—';
  $('stat-time').textContent = formatTime(data.estimated_seconds);
  $('result-image').src = files.preview || `/api/jobs/${job.id}/preview.png`;
  $('download').href = files.gcode || `/api/jobs/${job.id}/print.gcode`;
  $('plan-link').href = files.plan || `/api/jobs/${job.id}/plan.json`;
  $('report-link').href = files.report || `/api/jobs/${job.id}/report.json`;
  const stale = revision !== startedRevision;
  $('stale-notice').hidden = !stale;
  ['download','plan-link','report-link'].forEach(id => $(id).hidden = stale);
  selectView(false);
  showState('result');
  status(stale ? 'Расчёт завершён для предыдущих настроек. Запустите новый расчёт.' : `Готово: ${data.strands ?? ''} нитей. Файл печати можно скачать.`);
}
function selectView(target) {
  if (!result) return;
  $('show-threads').classList.toggle('active', !target);$('show-target').classList.toggle('active', target);
  $('show-threads').setAttribute('aria-pressed', String(!target));$('show-target').setAttribute('aria-pressed', String(target));
  $('result-image').src = target ? (result.files.target || `/api/jobs/${result.id}/target.png`) : (result.files.preview || `/api/jobs/${result.id}/preview.png`);
  $('result-image').alt = target ? 'Подготовленная цель: круговой кадр после обработки контраста' : 'Рассчитанный портрет из непрозрачных нитей физической толщины';
}
$('show-threads').addEventListener('click', () => selectView(false));
$('show-target').addEventListener('click', () => selectView(true));
form.addEventListener('submit', async event => {
  event.preventDefault();if (busy || !source) return;
  const startedRevision = revision, frame = crop(), body = new FormData();
  body.append('image', sourceFile);
  body.append('printer', $('printer').value);body.append('bridge_speed', $('bridge-speed').value);body.append('bridge_temperature', $('bridge-temperature').value);body.append('retract', $('retract').value);
  const modelLabel = $('printer').selectedOptions[0].textContent.split(' · ')[0];
  body.append('algorithm', $('algorithm').value);body.append('contrast', $('contrast').value);body.append('density', $('density').value);body.append('line_limit', $('line-limit').value);
  body.append('crop_x', frame.x);body.append('crop_y', frame.y);body.append('crop_size', frame.size);
  setBusy(true);showState('busy');status('Загружаем фото в локальный расчёт…');
  $('busy-title').textContent = 'Рассчитываем рисунок';
  try {
    let job = await request('/api/jobs', {method:'POST', body});
    const deadline = Date.now() + 10 * 60 * 1000;
    while (!['done','complete','error'].includes(job.status)) {
      if (Date.now() > deadline) throw new Error('Сервер не завершил расчёт за 10 минут. Проверьте приложение и повторите попытку.');
      const queued = job.status === 'queued';
      $('busy-title').textContent = queued ? 'Ожидаем своей очереди' : 'Рассчитываем рисунок';
      status(job.stage || (queued ? 'Задание в очереди.' : 'Подбираем хорды, распределяем по уровням и собираем G-code.'));
      await wait(800);
      job = await request(`/api/jobs/${encodeURIComponent(job.id)}`);
    }
    if (job.status === 'error') throw new Error(job.error || 'Не удалось построить рисунок для этого фото. Попробуйте изменить кадр или плотность.');
    displayResult(job, startedRevision);
    $('download-description').textContent = 'Готовый файл для microSD · ' + modelLabel;
  } catch (error) {
    showError(error instanceof TypeError ? 'Не удалось связаться с локальным сервером. Проверьте, что приложение запущено, и повторите попытку.' : error.message);
  } finally {setBusy(false);}
});
$('retry').addEventListener('click', () => {if (source) form.requestSubmit();else $('photo').click();});
updateLabels();

// Read supported models from the local server; unavailable slicer bases cannot be selected.
request('/api/config').then(config => {
  if (!config.printers) return;
  for (const option of $('printer').options) {
    const available = Boolean(config.printers[option.value]);
    option.disabled = !available;
    if (!available) option.textContent += ' · основа не установлена';
  }
  if (config.base_ready === false) {
    status('Не найдена доверенная основа OrcaSlicer. Проверьте установку приложения.');
  }
}).catch(() => status('Не удалось проверить конфигурацию сервера. Убедитесь, что приложение запущено.'));
