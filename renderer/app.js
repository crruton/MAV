/**
 * Логика студии.
 *
 * Интерфейс один для окна Electron, браузера и телефона: он говорит с движком
 * по HTTP с того же адреса, с которого загружен (ADR-0006). Мост window.mav
 * есть только в Electron и даёт то, чего нет у страницы: перезапуск движка.
 */

const $ = (id) => document.getElementById(id);
const native = window.mav ?? null;

const KEY_STORAGE = 'mav-key';
const PREFS_STORAGE = 'mav-prefs';
const TTS_TIMEOUT_MS = 300000;
const MODEL_TIMEOUT_MS = 15 * 60 * 1000;
// На телефоне нет Ctrl+Enter: подсказку о клавишах не показываем.
const IDLE_HINT = window.matchMedia('(pointer: coarse)').matches ? '' : 'Ctrl+Enter — озвучить';

const state = {
  health: null,
  voices: [],
  history: [],
  activeId: null,
  busy: false,
  key: '',
};

// --- Мелочи ----------------------------------------------------------------

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const child of [].concat(children)) {
    if (child != null) node.append(child);
  }
  return node;
}

function toast(message, kind = '') {
  const node = el('div', { class: `toast ${kind}`.trim(), text: message });
  $('toasts').append(node);
  setTimeout(() => node.remove(), kind === 'err' ? 7000 : 3500);
}

function storageGet(name) {
  try {
    return localStorage.getItem(name) ?? '';
  } catch {
    return '';
  }
}

function storageSet(name, value) {
  try {
    localStorage.setItem(name, value);
  } catch {
    /* приватный режим: настройка живёт до закрытия вкладки */
  }
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const total = Math.round(seconds);
  const min = Math.floor(total / 60);
  const sec = total % 60;
  return min > 0 ? `${min}:${String(sec).padStart(2, '0')}` : `${sec} с`;
}

function formatWhen(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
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

// --- HTTP ------------------------------------------------------------------

class ApiError extends Error {
  constructor(message, status, info = {}) {
    super(message);
    this.status = status;
    this.code = info.code ?? '';
    this.voice = info.voice ?? '';
  }
}

async function api(path, { method = 'GET', body, timeoutMs = 15000 } = {}) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (state.key) headers.Authorization = `Bearer ${encodeURIComponent(state.key)}`;

  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    const timedOut = error.name === 'TimeoutError';
    throw new ApiError(
      timedOut
        ? `Движок не ответил за ${Math.round(timeoutMs / 1000)} с.`
        : 'Нет связи с движком.',
      0,
    );
  }

  const text = await response.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text.slice(0, 300) };
  }
  if (!response.ok) {
    // Подробность — строка или объект { code, message, … }.
    const info = data.detail && typeof data.detail === 'object' ? data.detail : {};
    const detail = typeof data.detail === 'string' ? data.detail : info.message;
    throw new ApiError(detail || `Ошибка ${response.status}`, response.status, info);
  }
  return data;
}

/** Адрес аудио. Тег <audio> не шлёт заголовки, поэтому ключ идёт в запросе. */
function audioUrl(id, params = {}) {
  const query = new URLSearchParams(params);
  if (state.key) query.set('key', state.key);
  const tail = query.toString();
  return `/audio/${id}${tail ? `?${tail}` : ''}`;
}

// --- Ключ доступа ----------------------------------------------------------

function readKeyFromAddress() {
  const url = new URL(window.location.href);
  const fromUrl = url.searchParams.get('key');
  if (fromUrl) {
    storageSet(KEY_STORAGE, fromUrl);
    url.searchParams.delete('key');
    window.history.replaceState(null, '', url);
  }
  state.key = fromUrl || storageGet(KEY_STORAGE);
}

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
          state.key = input.value.trim();
          storageSet(KEY_STORAGE, state.key);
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

async function loadVoices() {
  const select = $('voice-select');
  const previous = select.value;
  const data = await api('/voices');
  state.voices = data.voices ?? [];

  const groups = [
    ['Голоса', state.voices.filter((voice) => !voice.custom)],
    ['Мои голоса', state.voices.filter((voice) => voice.custom)],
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

  const saved = previous || readPrefs().voice;
  if (saved && state.voices.some((voice) => voice.id === saved)) select.value = saved;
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
function licenseNotice(voiceId) {
  const voice = state.voices.find((entry) => entry.id === voiceId);
  return voice && !voice.commercial ? `лицензия: ${voice.license}` : '';
}

function showItem(item) {
  state.activeId = item.id;
  const wave = el('div', { class: 'waveform' });
  const player = el('audio', { controls: true, preload: 'metadata', src: audioUrl(item.id) });

  const actions = el('div', { class: 'result-actions' }, [
    el('a', {
      class: 'btn',
      href: audioUrl(item.id, { download: '1' }),
      download: `mav-${item.id}.wav`,
      text: 'Скачать WAV',
    }),
    state.health?.mp3_available
      ? el('a', {
          class: 'btn',
          href: audioUrl(item.id, { format: 'mp3', download: '1' }),
          download: `mav-${item.id}.mp3`,
          text: 'Скачать MP3',
        })
      : null,
    el('button', {
      class: 'btn ghost',
      text: 'Изменить текст',
      onclick: () => {
        setInput(item.text);
        $('input').focus();
      },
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
    assistantMessage(`MAV · ${item.voice_name}`, result, item.cloned, licenseNotice(item.voice)),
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
    if (voice && !voice.installed) await downloadVoice(voiceId, typing);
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
  let data = await api(`/models/${voiceId}/download`, { method: 'POST' });
  const deadline = Date.now() + MODEL_TIMEOUT_MS;
  for (;;) {
    const model = data.models.find((entry) => entry.voice === voiceId);
    if (!model) throw new ApiError('Голос не найден.', 404);
    if (model.state === 'installed') break;
    if (model.state === 'error') throw new ApiError(model.error, 0);
    status.textContent = model.total
      ? `Скачиваю голос «${model.name}»: ${megabytes(model.done)} из ${megabytes(model.total)} МБ. Это нужно один раз.`
      : `Скачиваю голос «${model.name}»…`;
    if (Date.now() > deadline) throw new ApiError('Голос скачивается слишком долго. Проверьте интернет.', 0);
    await new Promise((resolve) => setTimeout(resolve, 700));
    data = await api('/models');
  }
  await loadVoices();
}

// --- Окна ------------------------------------------------------------------

function openModal({ title, body, actions = [] }) {
  const opener = document.activeElement;
  const close = () => {
    backdrop.remove();
    document.removeEventListener('keydown', onKey);
    opener?.focus?.();
  };
  const onKey = (event) => {
    if (event.key === 'Escape') close();
  };
  const foot = actions.map((action) =>
    el('button', {
      class: `btn${action.primary ? ' primary' : ''}`,
      text: action.label,
      onclick: (event) => action.run(close, event.currentTarget),
    }),
  );
  const modal = el('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': title }, [
    el('div', { class: 'modal-head' }, [
      el('h2', { text: title }),
      el('button', { class: 'x', text: '×', 'aria-label': 'Закрыть', onclick: close }),
    ]),
    el('div', { class: 'modal-body' }, body),
    foot.length ? el('div', { class: 'modal-foot' }, foot) : null,
  ]);
  const backdrop = el('div', { class: 'modal-backdrop' }, modal);
  backdrop.addEventListener('mousedown', (event) => {
    if (event.target === backdrop) close();
  });
  document.addEventListener('keydown', onKey);
  $('modal-root').append(backdrop);
  modal.querySelector('.x').focus();
  return close;
}

async function showPrepared() {
  const text = $('input').value.trim();
  if (!text) {
    toast('Введите текст, чтобы увидеть, как его прочитает движок.');
    return;
  }
  try {
    const data = await api('/prepare', { method: 'POST', body: { text }, timeoutMs: 30000 });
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
            `${count} ${plural(count, 'фраза', 'фразы', 'фраз')}. ` +
            (data.accent_applied
              ? 'Ударные гласные выделены цветом.'
              : 'Модуль ударений не установлен: омографы могут прозвучать неверно.'),
        }),
      ],
    });
  } catch (error) {
    toast(`Подготовка не удалась. ${error.message}`, 'err');
  }
}

// --- Мои голоса ------------------------------------------------------------

/** Привести запись к WAV 16 бит моно: движку не нужен ffmpeg для m4a и mp3. */
async function fileToWavBase64(file) {
  const raw = await file.arrayBuffer();
  let bytes = new Uint8Array(raw);
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    const context = new Context();
    const decoded = await context.decodeAudioData(raw.slice(0));
    context.close();
    bytes = encodeWav(decoded);
  } catch {
    /* браузер не разобрал формат — отдаём как есть, движок проверит сам */
  }
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

function encodeWav(buffer) {
  const length = buffer.length;
  const mono = new Float32Array(length);
  for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
    const data = buffer.getChannelData(channel);
    for (let i = 0; i < length; i += 1) mono[i] += data[i] / buffer.numberOfChannels;
  }
  const out = new DataView(new ArrayBuffer(44 + length * 2));
  const write = (offset, text) => {
    for (let i = 0; i < text.length; i += 1) out.setUint8(offset + i, text.charCodeAt(i));
  };
  write(0, 'RIFF');
  out.setUint32(4, 36 + length * 2, true);
  write(8, 'WAVEfmt ');
  out.setUint32(16, 16, true);
  out.setUint16(20, 1, true);
  out.setUint16(22, 1, true);
  out.setUint32(24, buffer.sampleRate, true);
  out.setUint32(28, buffer.sampleRate * 2, true);
  out.setUint16(32, 2, true);
  out.setUint16(34, 16, true);
  write(36, 'data');
  out.setUint32(40, length * 2, true);
  for (let i = 0; i < length; i += 1) {
    const sample = Math.max(-1, Math.min(1, mono[i]));
    out.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return new Uint8Array(out.buffer);
}

async function showVoices() {
  let profiles = [];
  try {
    profiles = (await api('/voices/custom')).voices ?? [];
  } catch (error) {
    toast(`Голоса недоступны. ${error.message}`, 'err');
    return;
  }

  const list = el('div', { class: 'list' });
  const renderList = () => {
    list.replaceChildren();
    if (profiles.length === 0) {
      list.append(el('p', { class: 'hint-text', text: 'Своих голосов пока нет.' }));
    }
    for (const profile of profiles) {
      list.append(
        el('div', { class: 'list-item' }, [
          el('div', {}, [
            el('div', { class: 'title', text: profile.name }),
            el('div', {
              class: 'sub',
              text: `Согласие: ${profile.consent.by} · запись ${formatDuration(profile.duration_sec)}`,
            }),
          ]),
          el('button', {
            class: 'btn danger',
            text: 'Удалить',
            onclick: async () => {
              try {
                await api(`/voices/custom/${profile.id}`, { method: 'DELETE' });
                profiles = profiles.filter((entry) => entry.id !== profile.id);
                renderList();
                await loadVoices();
              } catch (error) {
                toast(`Не удалось удалить. ${error.message}`, 'err');
              }
            },
          }),
        ]),
      );
    }
  };
  renderList();

  const name = el('input', { type: 'text', maxlength: '60', placeholder: 'Например: Мой голос' });
  const file = el('input', { type: 'file', accept: 'audio/*' });
  const consentBy = el('input', { type: 'text', maxlength: '120', placeholder: 'Фамилия и имя владельца голоса' });
  const consent = el('input', { type: 'checkbox' });

  const body = [
    el('p', {
      class: 'hint-text',
      text:
        state.health?.cloning_method === 'voice-match'
          ? 'MAV подстраивает высоту и окраску встроенного голоса под вашу запись. Получается похоже, но это не точная копия голоса.'
          : 'Озвучка голосом из вашей записи.',
    }),
    state.health?.cloning_available
      ? null
      : el('div', {
          class: 'notice',
          text: 'На этом компьютере озвучка своим голосом недоступна. Голос сохранится, но использовать его пока нельзя.',
        }),
    list,
    el('h3', { text: 'Новый голос' }),
    el('label', { class: 'field' }, [el('span', { text: 'Название' }), name]),
    el('label', { class: 'field' }, [
      el('span', { text: 'Запись голоса: от 3 до 90 секунд чистой речи без музыки' }),
      file,
    ]),
    el('label', { class: 'field' }, [el('span', { text: 'Кто дал согласие' }), consentBy]),
    el('label', { class: 'check' }, [
      consent,
      el('span', {
        text: 'Владелец голоса разрешил использовать запись для озвучки. Согласие сохранится в журнале.',
      }),
    ]),
  ];

  openModal({
    title: 'Мои голоса',
    body,
    actions: [
      {
        label: 'Создать голос',
        primary: true,
        run: async (close, button) => {
          if (!name.value.trim()) return toast('Укажите название голоса.');
          if (!file.files[0]) return toast('Выберите запись голоса.');
          if (!consentBy.value.trim() || !consent.checked) {
            return toast('Без согласия владельца голос создать нельзя.');
          }
          button.disabled = true;
          button.textContent = 'Создаю…';
          try {
            const profile = await api('/voices/custom', {
              method: 'POST',
              timeoutMs: 60000,
              body: {
                name: name.value,
                consent_by: consentBy.value,
                consent_confirmed: consent.checked,
                audio_base64: await fileToWavBase64(file.files[0]),
              },
            });
            await loadVoices();
            $('voice-select').value = `custom:${profile.id}`;
            savePrefs();
            close();
            toast(`Голос «${profile.name}» создан.`);
          } catch (error) {
            toast(error.message, 'err');
            button.disabled = false;
            button.textContent = 'Создать голос';
          }
        },
      },
    ],
  });
}

// --- Журнал и настройки ----------------------------------------------------

const JOURNAL_LABELS = {
  profile_created: 'Создан голос',
  profile_deleted: 'Удалён голос',
  clone_synthesis: 'Озвучка своим голосом',
};

async function showJournal() {
  let items = [];
  try {
    items = (await api('/journal')).items ?? [];
  } catch (error) {
    toast(`Журнал недоступен. ${error.message}`, 'err');
    return;
  }
  const list = el('div', { class: 'list' });
  for (const item of items) {
    const details = [
      new Date(item.at).toLocaleString('ru-RU'),
      item.consent_by ? `согласие: ${item.consent_by}` : '',
      item.text_chars ? `${item.text_chars} ${plural(item.text_chars, 'символ', 'символа', 'символов')}` : '',
    ].filter(Boolean);
    list.append(
      el('div', { class: 'list-item' }, [
        el('div', {}, [
          el('div', { class: 'title', text: `${JOURNAL_LABELS[item.event] ?? item.event}: ${item.name ?? ''}` }),
          el('div', { class: 'sub', text: details.join(' · ') }),
        ]),
      ]),
    );
  }
  openModal({
    title: 'Журнал своих голосов',
    body: [
      el('p', {
        class: 'hint-text',
        text: 'Здесь записано каждое создание, удаление и использование своего голоса.',
      }),
      items.length ? list : el('p', { class: 'hint-text', text: 'Записей пока нет.' }),
    ],
  });
}

async function showSettings() {
  await refreshHealth();
  const health = state.health;
  const info = native ? await window.mav.info().catch(() => null) : null;
  const yes = (flag) => (flag ? 'да' : 'нет');
  const rows = health
    ? [
        ['Версия', info?.version ?? health.version],
        ['Движок синтеза', `${health.backend}${health.backend_ready ? '' : ' (не готов)'}`],
        ['Ударения', health.accent_available ? 'расставляются' : 'модуль не установлен'],
        ['Свой голос', health.cloning_available ? (health.cloning_method === 'voice-match' ? 'подстройка высоты и окраски' : 'доступно') : 'недоступно'],
        ['Экспорт MP3', yes(health.mp3_available)],
        ['Голоса и лицензии', state.voices.filter((v) => !v.custom).map((v) => `${v.name} — ${v.license || 'встроенный'}`).join('; ')],
        ['Защита ключом', yes(health.auth_required)],
        ['Адрес', window.location.origin],
        ['Папка с аудио', health.output_dir],
      ]
    : [['Состояние', 'Движок не отвечает']];

  const kv = el('dl', { class: 'kv' });
  for (const [key, value] of rows) kv.append(el('dt', { text: key }), el('dd', { text: String(value) }));

  const body = [kv];
  if (health && !health.auth_required) {
    body.push(
      el('p', {
        class: 'hint-text',
        text: 'Чтобы открыть MAV на телефоне, запустите сервис командой «mav --lan» или через Docker Compose. Адрес и ключ появятся в окне запуска.',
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

  const panels = { voices: showVoices, journal: showJournal, settings: showSettings };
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
