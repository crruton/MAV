/**
 * Студия: лента озвучек, поле ввода, история, настройки.
 *
 * Общие помощники — core.js. Голоса — voices.js, словарь — dictionary.js,
 * подключение приложений — connect.js. Мост window.mav есть только в
 * Electron и даёт перезапуск движка.
 */

import {
  $,
  ApiError,
  api,
  audioUrl,
  el,
  formatDuration,
  formatWhen,
  hooks,
  openModal,
  plural,
  readKeyFromAddress,
  saveKey,
  state,
  storageGet,
  storageSet,
  toast,
} from './core.js';
import { showConnect } from './connect.js';
import { showDictionary } from './dictionary.js';
import { showEngines } from './engines.js';
import { openEditor, showVoices } from './voices.js';

const native = window.mav ?? null;

const PREFS_STORAGE = 'mav-prefs';
const TTS_TIMEOUT_MS = 1800000;
const MODEL_TIMEOUT_MS = 15 * 60 * 1000;
// На телефоне нет Ctrl+Enter: подсказку о клавишах не показываем.
const IDLE_HINT = window.matchMedia('(pointer: coarse)').matches ? '' : 'Ctrl+Enter — озвучить';

// --- Ключ доступа ----------------------------------------------------------

function askKey() {
  const input = el('input', { type: 'password', autocomplete: 'off', id: 'key-input' });
  openModal({
    title: 'Ключ доступа',
    body: [
      el('p', {
        class: 'hint-text',
        text: 'Этот MAV открыт в сеть и защищён ключом. Ключ показан в окне, где запущен сервис, строкой TOKEN=…',
      }),
      el('label', { class: 'field' }, [el('span', { text: 'Ключ' }), input]),
    ],
    actions: [
      {
        label: 'Войти',
        primary: true,
        run: async (close) => {
          saveKey(input.value.trim());
          close();
          await boot();
        },
      },
    ],
  });
  input.focus();
}

// --- Движок ----------------------------------------------------------------

async function refreshHealth() {
  const conn = $('conn');
  try {
    state.health = await api('/health', { timeoutMs: 8000 });
    const stub = state.health.backend === 'stub';
    conn.className = stub ? 'conn' : 'conn ok';
    $('conn-text').textContent = stub
      ? 'Движок синтеза не установлен: вместо речи тон'
      : `Готов · ${state.health.backend}`;
    return true;
  } catch (error) {
    state.health = null;
    conn.className = 'conn bad';
    $('conn-text').textContent = 'Движок не отвечает';
    return false;
  }
}

async function loadVoices(selectId = '') {
  const select = $('voice-select');
  const previous = selectId || select.value;
  const data = await api('/v1/voices');
  state.voices = data.data ?? [];
  state.defaultVoice = data.default ?? '';

  const groups = [
    ['Голоса', state.voices.filter((voice) => voice.kind === 'builtin')],
    ['Мои голоса', state.voices.filter((voice) => voice.kind !== 'builtin')],
  ];
  select.replaceChildren();
  for (const [label, voices] of groups) {
    if (voices.length === 0) continue;
    const group = el('optgroup', { label });
    for (const voice of voices) {
      const note = voice.installed ? '' : ` · скачать ${voice.size_mb} МБ`;
      const limit = voice.commercial ? '' : ' · не для коммерции';
      group.append(el('option', { value: voice.id, text: `${voice.name}${limit}${note}` }));
    }
    select.append(group);
  }

  const saved = previous || readPrefs().voice || state.defaultVoice;
  if (saved && state.voices.some((voice) => voice.id === saved)) select.value = saved;
  savePrefs();
}

function readPrefs() {
  try {
    return JSON.parse(storageGet(PREFS_STORAGE) || '{}');
  } catch {
    return {};
  }
}

function savePrefs() {
  storageSet(
    PREFS_STORAGE,
    JSON.stringify({ voice: $('voice-select').value, speed: $('speed-select').value }),
  );
}

// --- Список озвучек --------------------------------------------------------

async function loadHistory() {
  const data = await api('/history');
  state.history = data.items ?? [];
  renderSessions();
}

function renderSessions() {
  const list = $('sessions');
  list.replaceChildren();
  if (state.history.length === 0) {
    list.append(el('div', { class: 'sessions-empty', text: 'Здесь появятся ваши озвучки.' }));
    return;
  }
  for (const item of state.history) {
    const button = el(
      'button',
      {
        class: `session${item.id === state.activeId ? ' active' : ''}`,
        onclick: () => {
          showItem(item);
          closeNav();
        },
      },
      [
        el('span', { class: 'session-title', text: item.text }),
        el('span', {
          class: 'session-meta',
          text: `${item.voice_name} · ${formatDuration(item.duration_sec)} · ${formatWhen(item.created_at)}`,
        }),
      ],
    );
    const remove = el('button', {
      class: 'del',
      text: '×',
      'aria-label': 'Удалить озвучку',
      title: 'Удалить',
      onclick: () => deleteItem(item),
    });
    list.append(el('div', { class: 'session-row' }, [button, remove]));
  }
}

async function deleteItem(item) {
  try {
    await api(`/history/${item.id}`, { method: 'DELETE' });
  } catch (error) {
    toast(`Не удалось удалить: ${error.message}`, 'err');
    return;
  }
  state.history = state.history.filter((entry) => entry.id !== item.id);
  if (state.activeId === item.id) showEmpty();
  renderSessions();
}

// --- Лента -----------------------------------------------------------------

function showEmpty() {
  state.activeId = null;
  const messages = $('messages');
  messages.replaceChildren($('empty-template').content.cloneNode(true));
  for (const hint of messages.querySelectorAll('.hint')) {
    hint.addEventListener('click', () => {
      setInput(hint.dataset.hint);
      $('input').focus();
    });
  }
  renderSessions();
}

function userBubble(text) {
  return el('div', { class: 'msg msg-user' }, el('div', { class: 'bubble', text }));
}

function assistantMessage(name, content, cloned = false, notice = '') {
  const head = el('div', { class: 'msg-name' }, [el('span', { text: name })]);
  if (cloned) head.append(el('span', { class: 'badge', text: 'подстройка под голос' }));
  if (notice) head.append(el('span', { class: 'badge', text: notice }));
  return el('div', { class: 'msg msg-assistant' }, [
    el('div', { class: 'avatar', 'aria-hidden': 'true', text: 'M' }),
    el('div', { class: 'msg-body' }, [head, content]),
  ]);
}

/** Пометка для голосов, которые нельзя использовать в коммерческих целях. */
function licenseNotice(item) {
  if (item.commercial === false) return `лицензия: ${item.license}`;
  const voice = state.voices.find((entry) => entry.id === item.voice);
  return voice && !voice.commercial ? `лицензия: ${voice.license}` : '';
}

function showItem(item) {
  state.activeId = item.id;
  const wave = el('div', { class: 'waveform' });
  const player = el('audio', { controls: true, preload: 'metadata', src: audioUrl(item.id) });

  const download = (format, label) =>
    el('a', {
      class: 'btn',
      href: audioUrl(item.id, { format, download: '1' }),
      download: `mav-${item.id}.${format === 'opus' ? 'ogg' : format}`,
      text: label,
    });
  const actions = el('div', { class: 'result-actions' }, [
    download('mp3', 'Скачать MP3'),
    download('wav', 'WAV'),
    download('opus', 'OGG'),
    el('button', {
      class: 'btn ghost',
      text: 'Изменить текст',
      onclick: () => {
        setInput(item.text);
        $('input').focus();
      },
    }),
    el('button', {
      class: 'btn ghost',
      text: 'Настроить голос',
      onclick: () => openEditor(item.voice, () => loadVoices()),
    }),
  ]);

  const rtf = item.duration_sec > 0 ? item.elapsed_sec / item.duration_sec : 0;
  const stats = [
    `Длительность ${formatDuration(item.duration_sec)}`,
    `синтез ${item.elapsed_sec.toFixed(1)} с`,
    `RTF ${rtf.toFixed(2)}`,
    `${item.segments} ${plural(item.segments, 'фраза', 'фразы', 'фраз')}`,
    item.accent_applied ? 'ударения расставлены' : '',
  ]
    .filter(Boolean)
    .join(' · ');

  const result = el('div', { class: 'result' }, [
    wave,
    player,
    actions,
    el('div', { class: 'result-stats', text: stats }),
  ]);

  $('messages').replaceChildren(
    userBubble(item.text),
    assistantMessage(`MAV · ${item.voice_name}`, result, item.cloned, licenseNotice(item)),
  );
  renderSessions();
  drawWaveform(wave, item.id);
  return player;
}

/** Нарисовать волну по PCM-данным WAV. Сбой рисования не мешает плееру. */
async function drawWaveform(container, id) {
  let bytes;
  try {
    const response = await fetch(audioUrl(id), { signal: AbortSignal.timeout(30000) });
    if (!response.ok) return;
    bytes = new Uint8Array(await response.arrayBuffer());
  } catch {
    return;
  }
  if (!container.isConnected) return;

  const view = new DataView(bytes.buffer);
  let offset = 12;
  let dataOffset = -1;
  let dataLength = 0;
  while (offset + 8 <= bytes.length) {
    const chunk = String.fromCharCode(...bytes.subarray(offset, offset + 4));
    const size = view.getUint32(offset + 4, true);
    if (chunk === 'data') {
      dataOffset = offset + 8;
      dataLength = Math.min(size, bytes.length - dataOffset);
      break;
    }
    offset += 8 + size + (size % 2);
  }
  if (dataOffset < 0) return;

  const canvas = el('canvas');
  container.replaceChildren(canvas);
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 320;
  const height = canvas.clientHeight || 68;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);

  const samples = Math.floor(dataLength / 2);
  const bars = Math.max(1, Math.floor(width / 3));
  const step = Math.max(1, Math.floor(samples / bars));
  const stride = Math.max(1, Math.floor(step / 200));
  const mid = height / 2;
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--accent-text');

  for (let bar = 0; bar < bars; bar += 1) {
    let peak = 0;
    const start = bar * step;
    for (let i = 0; i < step; i += stride) {
      const index = start + i;
      if (index >= samples) break;
      peak = Math.max(peak, Math.abs(view.getInt16(dataOffset + index * 2, true) / 32768));
    }
    const amplitude = Math.max(1, peak * mid * 0.95);
    ctx.fillRect(bar * 3, mid - amplitude, 2, amplitude * 2);
  }
}

// --- Синтез ----------------------------------------------------------------

function setInput(text) {
  const input = $('input');
  input.value = text;
  input.dispatchEvent(new Event('input'));
}

function setBusy(busy) {
  state.busy = busy;
  $('send').disabled = busy;
}

async function synthesize() {
  if (state.busy) return;
  const text = $('input').value.trim();
  if (!text) {
    toast('Введите текст для озвучки.');
    $('input').focus();
    return;
  }

  const voiceId = $('voice-select').value;
  const voice = state.voices.find((entry) => entry.id === voiceId);
  const voiceName = voice?.name ?? '';
  // Счётчик секунд честнее анимации: видно, что работа идёт и сколько уже.
  const typing = el('div', { class: 'typing', text: 'Синтезирую…' });
  let ticker = null;
  const startTicker = () => {
    const startedAt = Date.now();
    typing.textContent = 'Синтезирую…';
    ticker = setInterval(() => {
      typing.textContent = `Синтезирую… ${Math.round((Date.now() - startedAt) / 1000)} с`;
    }, 1000);
  };
  state.activeId = null;
  $('messages').replaceChildren(userBubble(text), assistantMessage(`MAV · ${voiceName}`, typing));
  renderSessions();
  setBusy(true);

  const request = () =>
    api('/tts', {
      method: 'POST',
      body: { text, voice: voiceId, speed: Number($('speed-select').value) },
      timeoutMs: TTS_TIMEOUT_MS,
    });

  try {
    if (voice && !voice.installed) {
      if (voice.engine && voice.engine !== 'piper-ru') {
        throw new ApiError(
          `Движок «${voice.engine}» не установлен. Откройте «Движки» и установите его.`,
          409,
        );
      }
      await downloadVoice(voiceId, typing);
    }
    startTicker();
    let item;
    try {
      item = await request();
    } catch (error) {
      // Своему голосу нужен встроенный: движок называет, какой скачать.
      if (error.code !== 'model_missing') throw error;
      clearInterval(ticker);
      await downloadVoice(error.voice, typing);
      startTicker();
      item = await request();
    }
    const entry = { ...item, text };
    state.history.unshift(entry);
    setInput('');
    const player = showItem(entry);
    // Автозапуск может быть запрещён браузером — тогда остаётся кнопка плеера.
    player.play().catch(() => {});
  } catch (error) {
    const box = el('div', { class: 'result-error' }, [
      el('div', { text: `Озвучить не удалось. ${error.message}` }),
      el('button', { class: 'btn', text: 'Повторить', onclick: synthesize }),
    ]);
    $('messages').replaceChildren(userBubble(text), assistantMessage('MAV', box));
    if (error.status === 401) askKey();
    if (error.status === 0) refreshHealth();
  } finally {
    clearInterval(ticker);
    setBusy(false);
  }
}

/** Скачать модель голоса и показать ход загрузки в ленте. */
async function downloadVoice(voiceId, status) {
  const megabytes = (bytes) => Math.round(bytes / 1048576);
  let data = await api(`/v1/voice-models/${voiceId}/download`, { method: 'POST' });
  const deadline = Date.now() + MODEL_TIMEOUT_MS;
  for (;;) {
    const model = data.data.find((entry) => entry.voice === voiceId);
    if (!model) throw new ApiError('Голос не найден.', 404);
    if (model.state === 'installed') break;
    if (model.state === 'error') throw new ApiError(model.error, 0);
    status.textContent = model.total
      ? `Скачиваю голос «${model.name}»: ${megabytes(model.done)} из ${megabytes(model.total)} МБ. Это нужно один раз.`
      : `Скачиваю голос «${model.name}»…`;
    if (Date.now() > deadline) throw new ApiError('Голос скачивается слишком долго. Проверьте интернет.', 0);
    await new Promise((resolve) => setTimeout(resolve, 700));
    data = await api('/v1/voice-models');
  }
  await loadVoices();
}

// --- Как прочитает -------------------------------------------------------

async function showPrepared() {
  const text = $('input').value.trim();
  if (!text) {
    toast('Введите текст, чтобы увидеть, как его прочитает движок.');
    return;
  }
  try {
    const data = await api('/prepare', {
      method: 'POST',
      body: { text, voice: $('voice-select').value },
      timeoutMs: 30000,
    });
    const box = el('div', { class: 'prepared' });
    // «+» перед гласной — знак ударения. Показываем ударную гласную цветом.
    const parts = (data.accented || data.normalized).split(/\+([аеёиоуыэюяАЕЁИОУЫЭЮЯ])/);
    parts.forEach((part, index) => {
      box.append(index % 2 ? el('span', { class: 'stress', text: part }) : part);
    });
    const count = data.segments.length;
    openModal({
      title: 'Как прочитает движок',
      body: [
        box,
        el('p', {
          class: 'hint-text',
          text:
            `${count} ${plural(count, 'фраза', 'фразы', 'фраз')}. Ударения из текста и словаря выделены цветом. ` +
            'Поставить ударение: знак + перед гласной, например «зам+ок».',
        }),
        data.phonemes?.length
          ? el('details', { class: 'advanced' }, [
              el('summary', { text: 'Фонемы (IPA), знак ˈ — ударение' }),
              el('pre', { class: 'phonemes', text: data.phonemes.join('\n') }),
            ])
          : null,
      ],
      actions: [{ label: 'Словарь', run: (close) => { close(); showDictionary(); } }],
    });
  } catch (error) {
    toast(`Подготовка не удалась. ${error.message}`, 'err');
  }
}

// --- Настройки -------------------------------------------------------------

async function showSettings() {
  await refreshHealth();
  const health = state.health;
  const info = native ? await window.mav.info().catch(() => null) : null;
  const yes = (flag) => (flag ? 'да' : 'нет');
  const rows = health
    ? [
        ['Версия', info?.version ?? health.version],
        ['Движок синтеза', `${health.backend}${health.backend_ready ? '' : ' (не готов)'}`],
        ['Голос по умолчанию', health.default_voice],
        ['Ударения', 'из текста и словаря' + (health.accent_available ? ', автоматически в омографах' : '')],
        ['Свой голос', 'подстройка высоты и окраски под запись'],
        ['Форматы', health.formats.join(', ')],
        ['Параллельных синтезов', String(health.workers)],
        ['Голоса и лицензии', state.voices.filter((v) => v.kind === 'builtin').map((v) => `${v.name} — ${v.license || 'встроенный'}`).join('; ')],
        ['Защита ключом', yes(health.auth_required)],
        ['Адрес', window.location.origin],
      ]
    : [['Состояние', 'Движок не отвечает']];

  const kv = el('dl', { class: 'kv' });
  for (const [key, value] of rows) kv.append(el('dt', { text: key }), el('dd', { text: String(value) }));

  const body = [kv];
  if (health && !health.auth_required) {
    body.push(
      el('p', {
        class: 'hint-text',
        text: 'Чтобы открыть MAV на телефоне, запустите сервис командой «mav --lan --https» или через Docker Compose. Адрес и ключ появятся в окне запуска. HTTPS нужен для записи с микрофона.',
      }),
    );
  }

  const actions = [];
  if (native) {
    actions.push({
      label: 'Перезапустить движок',
      run: async (close, button) => {
        button.disabled = true;
        button.textContent = 'Перезапуск…';
        const result = await window.mav.restart();
        // После перезапуска порт другой: главное окно само откроет новый адрес.
        if (!result.ok) {
          toast(`Перезапуск не удался. ${result.error}`, 'err');
          button.disabled = false;
          button.textContent = 'Перезапустить движок';
        }
      },
    });
  }
  openModal({ title: 'Настройки', body, actions });
}

// --- Навигация на телефоне -------------------------------------------------

function openNav() {
  $('app').classList.add('nav-open');
  $('scrim').hidden = false;
  $('menu-btn').setAttribute('aria-expanded', 'true');
}

function closeNav() {
  $('app').classList.remove('nav-open');
  $('scrim').hidden = true;
  $('menu-btn').setAttribute('aria-expanded', 'false');
}

// --- Инициализация ---------------------------------------------------------

function setupEvents() {
  const input = $('input');

  $('send').addEventListener('click', synthesize);
  $('prepare-btn').addEventListener('click', showPrepared);
  $('new-btn').addEventListener('click', () => {
    showEmpty();
    closeNav();
    input.focus();
  });
  $('menu-btn').addEventListener('click', openNav);
  $('scrim').addEventListener('click', closeNav);

  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = `${input.scrollHeight}px`;
    const length = input.value.length;
    $('composer-hint').textContent =
      length > 0
        ? `${length} ${plural(length, 'символ', 'символа', 'символов')}`
        : IDLE_HINT;
  });
  input.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      synthesize();
    }
  });

  $('voice-select').addEventListener('change', savePrefs);
  $('speed-select').addEventListener('change', savePrefs);

  const panels = { voices: showVoices, engines: showEngines, dictionary: showDictionary, connect: showConnect, settings: showSettings };
  for (const button of document.querySelectorAll('[data-panel]')) {
    button.addEventListener('click', () => panels[button.dataset.panel]());
  }

  if (native) window.mav.onEngineDown(() => {
    $('conn').className = 'conn bad';
    $('conn-text').textContent = 'Движок остановился';
    toast('Движок остановился. Откройте настройки и перезапустите его.', 'err');
  });
}

async function boot() {
  const alive = await refreshHealth();
  if (!alive) {
    toast('Движок не отвечает. Проверьте, что сервис MAV запущен.', 'err');
    return;
  }
  try {
    await Promise.all([loadVoices(), loadHistory()]);
  } catch (error) {
    if (error.status === 401) askKey();
    else toast(error.message, 'err');
  }
}

function init() {
  hooks.voicesChanged = (selectId) => loadVoices(selectId);
  hooks.currentVoice = () => $('voice-select').value;
  readKeyFromAddress();
  setupEvents();
  $('composer-hint').textContent = IDLE_HINT;
  showEmpty();

  const speed = readPrefs().speed;
  if (speed) $('speed-select').value = speed;

  boot();
  setInterval(refreshHealth, 30000);
}

init();
