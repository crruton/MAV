/**
 * Общее для всех частей интерфейса: состояние, HTTP, окна, мелочи.
 *
 * Интерфейс говорит с движком по HTTP с того же адреса, с которого загружен
 * (ADR-0006). Публичный API — /v1 (ADR-0013).
 */

export const $ = (id) => document.getElementById(id);

const KEY_STORAGE = 'mav-key';

export const state = {
  health: null,
  voices: [],
  defaultVoice: '',
  history: [],
  activeId: null,
  busy: false,
  key: '',
};

/** Связи между модулями без циклических импортов. */
export const hooks = {
  voicesChanged: async () => {},
  currentVoice: () => '',
};

// --- Элементы --------------------------------------------------------------

export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key === 'value') node.value = value;
    else if (key === 'checked') node.checked = Boolean(value);
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const child of [].concat(children)) {
    if (child != null && child !== false) node.append(child);
  }
  return node;
}

export function toast(message, kind = '') {
  const node = el('div', { class: `toast ${kind}`.trim(), text: message });
  $('toasts').append(node);
  setTimeout(() => node.remove(), kind === 'err' ? 7000 : 3500);
}

export function storageGet(name) {
  try {
    return localStorage.getItem(name) ?? '';
  } catch {
    return '';
  }
}

export function storageSet(name, value) {
  try {
    localStorage.setItem(name, value);
  } catch {
    /* приватный режим: настройка живёт до закрытия вкладки */
  }
}

export function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const total = Math.round(seconds);
  const min = Math.floor(total / 60);
  const sec = total % 60;
  return min > 0 ? `${min}:${String(sec).padStart(2, '0')}` : `${sec} с`;
}

export function formatWhen(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
}

/** Русское склонение: 1 символ, 2 символа, 5 символов. */
export function plural(n, one, few, many) {
  const mod100 = Math.abs(n) % 100;
  if (mod100 >= 11 && mod100 <= 19) return many;
  const mod10 = mod100 % 10;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

export async function copyText(text, label = 'Скопировано') {
  try {
    await navigator.clipboard.writeText(text);
    toast(label);
  } catch {
    // Без HTTPS буфер обмена недоступен: выделяем текст для ручного копирования.
    toast('Скопируйте вручную: буфер обмена недоступен.', 'err');
  }
}

// --- HTTP ------------------------------------------------------------------

export class ApiError extends Error {
  constructor(message, status, info = {}) {
    super(message);
    this.status = status;
    this.code = info.code ?? '';
    this.voice = info.voice ?? '';
  }
}

function authHeaders() {
  return state.key ? { Authorization: `Bearer ${encodeURIComponent(state.key)}` } : {};
}

async function request(path, { method = 'GET', body, timeoutMs = 15000 }) {
  const headers = authHeaders();
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  try {
    return await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    const timedOut = error.name === 'TimeoutError';
    throw new ApiError(
      timedOut ? `Движок не ответил за ${Math.round(timeoutMs / 1000)} с.` : 'Нет связи с движком.',
      0,
    );
  }
}

async function failure(response) {
  const text = await response.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text.slice(0, 300) };
  }
  // Подробность — строка или объект { code, message }.
  const info = data.detail && typeof data.detail === 'object' && !Array.isArray(data.detail) ? data.detail : {};
  let message = typeof data.detail === 'string' ? data.detail : info.message;
  if (Array.isArray(data.detail)) {
    message = data.detail.map((item) => item.msg).join('; ');
  }
  return new ApiError(message || `Ошибка ${response.status}`, response.status, info);
}

export async function api(path, options = {}) {
  const response = await request(path, options);
  if (!response.ok) throw await failure(response);
  const text = await response.text();
  return text ? JSON.parse(text) : {};
}

/** Озвучить и получить звук как Blob: для предпрослушки. */
export async function speakBlob(body, timeoutMs = 1800000) {
  const response = await request('/v1/audio/speech', {
    method: 'POST',
    body: { response_format: 'wav', ...body },
    timeoutMs,
  });
  if (!response.ok) throw await failure(response);
  return response.blob();
}

/** Адрес аудио из истории. Тег <audio> не шлёт заголовки: ключ идёт в запросе. */
export function audioUrl(id, params = {}) {
  const query = new URLSearchParams(params);
  if (state.key) query.set('key', state.key);
  const tail = query.toString();
  return `/audio/${id}${tail ? `?${tail}` : ''}`;
}

export function readKeyFromAddress() {
  const url = new URL(window.location.href);
  const fromUrl = url.searchParams.get('key');
  if (fromUrl) {
    storageSet(KEY_STORAGE, fromUrl);
    url.searchParams.delete('key');
    window.history.replaceState(null, '', url);
  }
  state.key = fromUrl || storageGet(KEY_STORAGE);
}

export function saveKey(value) {
  state.key = value;
  storageSet(KEY_STORAGE, value);
}

// --- Окна ------------------------------------------------------------------

/**
 * Окно поверх страницы. На телефоне — лист снизу.
 * actions: [{ label, primary, danger, run(close, button) }]
 */
export function openModal({ title, body, actions = [], wide = false, onClose }) {
  const opener = document.activeElement;
  const close = () => {
    backdrop.remove();
    document.removeEventListener('keydown', onKey);
    onClose?.();
    opener?.focus?.();
  };
  const onKey = (event) => {
    if (event.key === 'Escape' && backdrop === $('modal-root').lastElementChild) close();
  };
  const foot = actions.map((action) =>
    el('button', {
      class: `btn${action.primary ? ' primary' : ''}${action.danger ? ' danger' : ''}${action.left ? ' left' : ''}`,
      text: action.label,
      onclick: (event) => action.run(close, event.currentTarget),
    }),
  );
  const content = el('div', { class: 'modal-body' }, body);
  const modal = el(
    'div',
    { class: `modal${wide ? ' wide' : ''}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
    [
      el('div', { class: 'modal-head' }, [
        el('h2', { text: title }),
        el('button', { class: 'x', text: '×', 'aria-label': 'Закрыть', onclick: close }),
      ]),
      content,
      foot.length ? el('div', { class: 'modal-foot' }, foot) : null,
    ],
  );
  const backdrop = el('div', { class: 'modal-backdrop' }, modal);
  backdrop.addEventListener('mousedown', (event) => {
    if (event.target === backdrop) close();
  });
  document.addEventListener('keydown', onKey);
  $('modal-root').append(backdrop);
  modal.querySelector('.x').focus();
  return { close, body: content, modal };
}

/** Поле формы с подписью. */
export function field(label, input, hint = '') {
  return el('label', { class: 'field' }, [
    el('span', { text: label }),
    input,
    hint ? el('small', { class: 'hint-text', text: hint }) : null,
  ]);
}

// --- Звук ------------------------------------------------------------------

/** AudioBuffer → WAV 16 бит моно. */
export function encodeWav(buffer) {
  const length = buffer.length;
  const mono = new Float32Array(length);
  for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
    const data = buffer.getChannelData(channel);
    for (let i = 0; i < length; i += 1) mono[i] += data[i] / buffer.numberOfChannels;
  }
  return encodeWavSamples(mono, buffer.sampleRate);
}

export function encodeWavSamples(mono, sampleRate) {
  const length = mono.length;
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
  out.setUint32(24, sampleRate, true);
  out.setUint32(28, sampleRate * 2, true);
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

export function bytesToBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

/**
 * Любая запись → WAV в base64. Браузер сам декодирует m4a, mp3, webm:
 * движку не нужен ffmpeg.
 */
export async function blobToWavBase64(blob) {
  const raw = await blob.arrayBuffer();
  let bytes = new Uint8Array(raw);
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    const context = new Context();
    const decoded = await context.decodeAudioData(raw.slice(0));
    context.close();
    bytes = encodeWav(decoded);
  } catch {
    /* формат не разобран — отдаём как есть, движок проверит сам */
  }
  return bytesToBase64(bytes);
}

/** Проиграть Blob в переданном <audio>; старый адрес освобождается. */
export function playBlob(player, blob) {
  if (player.dataset.url) URL.revokeObjectURL(player.dataset.url);
  const url = URL.createObjectURL(blob);
  player.dataset.url = url;
  player.src = url;
  player.hidden = false;
  player.play().catch(() => {});
}
