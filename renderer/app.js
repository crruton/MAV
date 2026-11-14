/**
 * Логика студии.
 *
 * Renderer не имеет доступа к Node. Всё идёт через window.mav (preload).
 */

const $ = (id) => document.getElementById(id);

/** Состояние приложения. */
const state = {
  voices: [],
  lastResult: null,
  history: [],
  busy: false,
};

// --- Утилиты ---------------------------------------------------------------

function showError(message) {
  const box = $('error-box');
  box.textContent = message;
  box.classList.remove('hidden');
}

function clearError() {
  $('error-box').classList.add('hidden');
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const total = Math.round(seconds);
  const min = Math.floor(total / 60);
  const sec = total % 60;
  return min > 0 ? `${min}:${String(sec).padStart(2, '0')}` : `${sec} с`;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / 1024 / 1024).toFixed(2)} МБ`;
}

/** Подсветить ударения «+» в подготовленном тексте. */
function renderPrepared(text) {
  const escaped = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  // «+» перед гласной → подсветка гласной.
  return escaped.replace(/\+([аеёиоуыэюяАЕЁИОУЫЭЮЯ])/g, '<span class="stress">$1</span>');
}

// --- Движок ----------------------------------------------------------------

async function refreshHealth() {
  const dot = $('engine-dot');
  const text = $('engine-text');

  dot.className = 'dot loading';
  text.textContent = 'Проверка движка…';

  try {
    const health = await window.mav.health();
    if (!health.ok) {
      dot.className = 'dot error';
      text.textContent = 'Движок не отвечает';
      showError(
        `Движок не запустился.\n${health.error ?? ''}\n\n` +
          'Проверьте, что установлен Python и зависимости: pip install -e engine',
      );
      return null;
    }

    dot.className = 'dot ok';
    const accent = health.accent_available ? 'ударения есть' : 'без ударений';
    text.textContent = `${health.backend} · ${accent}`;
    clearError();
    return health;
  } catch (error) {
    dot.className = 'dot error';
    text.textContent = 'Ошибка связи';
    showError(`Не удалось связаться с движком: ${error.message}`);
    return null;
  }
}

async function loadVoices() {
  const select = $('voice');
  try {
    const data = await window.mav.voices();
    state.voices = data.voices ?? [];

    select.innerHTML = '';
    for (const voice of state.voices) {
      const option = document.createElement('option');
      option.value = voice.id;
      option.textContent = `${voice.name} — ${voice.description || voice.gender}`;
      select.appendChild(option);
    }

    if (state.voices.length === 0) {
      const option = document.createElement('option');
      option.textContent = 'Голосов нет';
      option.disabled = true;
      select.appendChild(option);
    }
  } catch (error) {
    select.innerHTML = '<option disabled>Не удалось загрузить голоса</option>';
    showError(`Голоса недоступны: ${error.message}`);
  }
}

// --- Синтез ----------------------------------------------------------------

async function synthesize() {
  if (state.busy) return;

  const text = $('text').value.trim();
  if (!text) {
    showError('Введите текст для синтеза.');
    return;
  }

  clearError();
  state.busy = true;

  const button = $('btn-synth');
  const originalLabel = button.textContent;
  button.disabled = true;
  button.textContent = 'Синтез…';

  try {
    const result = await window.mav.tts({
      text,
      voice: $('voice').value,
      speed: Number($('speed').value),
    });

    state.lastResult = result;
    playResult(result);
    addHistory(text, result);
    renderStats(result);
  } catch (error) {
    showError(`Синтез не удался.\n${error.message}`);
  } finally {
    state.busy = false;
    button.disabled = false;
    button.textContent = originalLabel;
  }
}

function playResult(result) {
  const player = $('player');
  const bytes = Uint8Array.from(atob(result.audioBase64), (c) => c.charCodeAt(0));
  const blob = new Blob([bytes], { type: 'audio/wav' });
  const url = URL.createObjectURL(blob);

  // Освобождаем предыдущий URL, чтобы не текла память.
  if (player.dataset.url) URL.revokeObjectURL(player.dataset.url);

  player.src = url;
  player.dataset.url = url;
  player.classList.remove('hidden');
  player.play().catch(() => {
    /* автовоспроизведение может быть заблокировано — это нормально */
  });

  $('btn-save').disabled = false;
  $('btn-folder').disabled = false;
  $('result-meta').textContent = `${formatDuration(result.duration_sec)} · ${result.voice}`;

  drawWaveform(bytes);
}

/** Нарисовать волну по PCM-данным WAV. */
function drawWaveform(bytes) {
  const container = $('waveform');
  container.innerHTML = '';

  const canvas = document.createElement('canvas');
  const ratio = window.devicePixelRatio || 1;
  const width = container.clientWidth || 340;
  const height = container.clientHeight || 120;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  container.appendChild(canvas);

  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);

  // Разбор WAV: ищем чанк data.
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let offset = 12;
  let dataOffset = -1;
  let dataLength = 0;

  while (offset + 8 <= bytes.length) {
    const id = String.fromCharCode(
      bytes[offset], bytes[offset + 1], bytes[offset + 2], bytes[offset + 3],
    );
    const size = view.getUint32(offset + 4, true);
    if (id === 'data') {
      dataOffset = offset + 8;
      dataLength = size;
      break;
    }
    offset += 8 + size + (size % 2);
  }

  if (dataOffset < 0) {
    container.innerHTML = '<div class="waveform-empty">Не удалось прочитать WAV</div>';
    return;
  }

  const samples = Math.floor(dataLength / 2);
  const step = Math.max(1, Math.floor(samples / width));
  const mid = height / 2;

  ctx.strokeStyle = '#7c6cf0';
  ctx.lineWidth = 1;
  ctx.beginPath();

  for (let x = 0; x < width; x += 1) {
    let peak = 0;
    const start = x * step;
    for (let i = 0; i < step; i += 1) {
      const index = start + i;
      if (index >= samples) break;
      const value = view.getInt16(dataOffset + index * 2, true) / 32768;
      peak = Math.max(peak, Math.abs(value));
    }
    const amplitude = peak * (height / 2) * 0.9;
    ctx.moveTo(x + 0.5, mid - amplitude);
    ctx.lineTo(x + 0.5, mid + amplitude);
  }

  ctx.stroke();
}

function renderStats(result) {
  const stats = $('stats');
  const rtf = result.duration_sec > 0 ? result.elapsed_sec / result.duration_sec : 0;

  const items = [
    ['Длительность', formatDuration(result.duration_sec)],
    ['Синтез', `${result.elapsed_sec.toFixed(2)} с`],
    ['RTF', rtf.toFixed(3)],
    ['Сегментов', String(result.segments)],
    ['Частота', `${result.sample_rate} Гц`],
    ['Ударения', result.accent_applied ? 'применены' : 'нет'],
  ];

  stats.innerHTML = items
    .map(
      ([label, value]) =>
        `<div class="stat"><div class="stat-label">${label}</div>` +
        `<div class="stat-value">${value}</div></div>`,
    )
    .join('');
}

// --- История ---------------------------------------------------------------

function addHistory(text, result) {
  state.history.unshift({
    text,
    voice: result.voice,
    duration: result.duration_sec,
    at: new Date(),
    path: result.path,
  });
  state.history = state.history.slice(0, 50);
  renderHistory();
}

function renderHistory() {
  const list = $('history-list');
  if (state.history.length === 0) {
    list.innerHTML = '<div class="muted">Пока пусто.</div>';
    return;
  }

  list.innerHTML = state.history
    .map((item) => {
      const time = item.at.toLocaleTimeString('ru-RU', {
        hour: '2-digit',
        minute: '2-digit',
      });
      const preview = item.text.length > 90 ? `${item.text.slice(0, 90)}…` : item.text;
      const safe = preview
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
      return (
        `<div class="history-item">` +
        `<div class="history-text">${safe}</div>` +
        `<div class="history-meta">${item.voice} · ${formatDuration(item.duration)} · ${time}</div>` +
        `</div>`
      );
    })
    .join('');
}

// --- Подготовка текста -----------------------------------------------------

async function showPrepared() {
  const text = $('text').value.trim();
  if (!text) {
    showError('Введите текст, чтобы увидеть подготовку.');
    return;
  }

  clearError();
  try {
    const data = await window.mav.prepare({ text });
    const box = $('prepared-box');
    $('prepared-text').innerHTML = renderPrepared(data.accented || data.normalized);
    $('prepared-meta').textContent =
      `Сегментов: ${data.segments.length} · ` +
      `Ударения: ${data.accent_applied ? 'применены' : 'не применены'}`;
    box.classList.remove('hidden');
  } catch (error) {
    showError(`Подготовка не удалась: ${error.message}`);
  }
}

// --- Настройки -------------------------------------------------------------

async function renderSettings() {
  const list = $('settings-list');
  try {
    const [info, health] = await Promise.all([window.mav.info(), window.mav.health()]);
    const rows = [
      ['Версия приложения', info.version],
      ['Платформа', info.platform],
      ['Порт движка', String(info.enginePort ?? '—')],
      ['Движок готов', info.engineReady ? 'да' : 'нет'],
      ['Бэкенд', health.ok ? health.backend : '—'],
      ['Бэкенд готов', health.ok ? (health.backend_ready ? 'да' : 'нет') : '—'],
      ['Доступные бэкенды', health.ok ? health.backends.join(', ') : '—'],
      ['Ударения', health.ok ? (health.accent_available ? 'есть' : 'нет') : '—'],
      ['Папка данных', info.userData],
      ['Папка вывода', health.ok ? health.output_dir : '—'],
    ];
    list.innerHTML = rows
      .map(([key, value]) => `<dt>${key}</dt><dd>${value}</dd>`)
      .join('');
  } catch (error) {
    list.innerHTML = `<dt>Ошибка</dt><dd>${error.message}</dd>`;
  }
}

// --- Сохранение ------------------------------------------------------------

async function saveAudio() {
  if (!state.lastResult) return;
  try {
    const result = await window.mav.saveAudio(
      state.lastResult.audioBase64,
      `mav-${state.lastResult.id}.wav`,
    );
    if (result.ok) {
      $('result-meta').textContent = `Сохранено: ${result.path}`;
    }
  } catch (error) {
    showError(`Не удалось сохранить: ${error.message}`);
  }
}

async function showInFolder() {
  if (!state.lastResult) return;
  await window.mav.openFolder(state.lastResult.path);
}

// --- Навигация -------------------------------------------------------------

function setupNav() {
  for (const button of document.querySelectorAll('.nav-item')) {
    button.addEventListener('click', () => {
      const view = button.dataset.view;
      for (const item of document.querySelectorAll('.nav-item')) {
        item.classList.toggle('active', item === button);
      }
      for (const section of document.querySelectorAll('.view')) {
        section.classList.toggle('active', section.id === `view-${view}`);
      }
      if (view === 'settings') renderSettings();
    });
  }
}

// --- Инициализация ---------------------------------------------------------

function setupEvents() {
  $('btn-synth').addEventListener('click', synthesize);
  $('btn-prepare').addEventListener('click', showPrepared);
  $('btn-save').addEventListener('click', saveAudio);
  $('btn-folder').addEventListener('click', showInFolder);

  $('btn-clear').addEventListener('click', () => {
    $('text').value = '';
    $('char-count').textContent = '0 символов';
    $('prepared-box').classList.add('hidden');
    clearError();
  });

  $('btn-restart').addEventListener('click', async () => {
    const button = $('btn-restart');
    button.disabled = true;
    button.textContent = 'Перезапуск…';
    try {
      const result = await window.mav.restart();
      if (!result.ok) showError(`Перезапуск не удался: ${result.error}`);
      await refreshHealth();
      await loadVoices();
      await renderSettings();
    } finally {
      button.disabled = false;
      button.textContent = 'Перезапустить движок';
    }
  });

  $('text').addEventListener('input', () => {
    const length = $('text').value.length;
    $('char-count').textContent = `${length} ${plural(length, 'символ', 'символа', 'символов')}`;
  });

  $('speed').addEventListener('input', () => {
    $('speed-value').textContent = `${Number($('speed').value).toFixed(2)}×`;
  });

  // Ctrl+Enter — синтез.
  $('text').addEventListener('keydown', (event) => {
    if (event.ctrlKey && event.key === 'Enter') {
      event.preventDefault();
      synthesize();
    }
  });

  window.mav.onEngineDown(() => {
    $('engine-dot').className = 'dot error';
    $('engine-text').textContent = 'Движок остановился';
    showError('Движок остановился. Откройте «Настройки» и перезапустите его.');
  });
}

/** Русское склонение: 1 символ, 2 символа, 5 символов. */
function plural(n, one, few, many) {
  const mod100 = Math.abs(n) % 100;
  if (mod100 >= 11 && mod100 <= 19) return many;
  const mod10 = mod100 % 10;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

async function init() {
  setupNav();
  setupEvents();

  const health = await refreshHealth();
  if (health) await loadVoices();
  await renderSettings();
}

init();
