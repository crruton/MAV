/**
 * Запись голоса с микрофона.
 *
 * MediaRecorder пишет то, что умеет браузер (webm, mp4), затем запись
 * переводится в WAV в core.blobToWavBase64. Микрофон доступен только в
 * защищённом контексте: localhost, 127.0.0.1 или HTTPS (ADR-0014).
 */

import { el, formatDuration } from './core.js';

export const MAX_SEC = 90;
const MIN_SEC = 8;

// Тексты с разнообразными звуками русского языка: шипящие, мягкие, ударения.
const READING = [
  'Съешь же ещё этих мягких французских булок да выпей чаю. Широкая электрификация южных губерний даст мощный толчок подъёму сельского хозяйства. В чащах юга жил бы цитрус? Да, но фальшивый экземпляр!',
  'Сегодня я расскажу о погоде на неделю. В понедельник ожидается солнечная и тёплая погода, до двадцати градусов. Во вторник пройдут кратковременные дожди, а к выходным заметно похолодает. Не забудьте взять зонт.',
  'Здравствуйте! Меня зовут так, как написано в моём профиле. Я записываю этот текст спокойным голосом, без спешки, в тихой комнате. Каждое слово я произношу чётко, а между предложениями делаю короткие паузы.',
];

export function micAvailable() {
  return Boolean(window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
}

/**
 * Компонент записи. onReady(blob) вызывается после остановки.
 * Возвращает { node, stop() } — stop освобождает микрофон.
 */
export function createRecorder({ onReady, onReset }) {
  let textIndex = 0;
  let stream = null;
  let recorder = null;
  let context = null;
  let frame = 0;
  let timer = 0;
  let startedAt = 0;
  let chunks = [];

  const reading = el('p', { class: 'reading', text: READING[0] });
  const nextText = el('button', {
    class: 'btn ghost small',
    type: 'button',
    text: 'Другой текст',
    onclick: () => {
      textIndex = (textIndex + 1) % READING.length;
      reading.textContent = READING[textIndex];
    },
  });
  const meterFill = el('div', { class: 'meter-fill' });
  const meter = el('div', { class: 'meter', role: 'meter', 'aria-label': 'Уровень микрофона', 'aria-valuemin': '0', 'aria-valuemax': '100' }, meterFill);
  const time = el('span', { class: 'rec-time', text: '0:00' });
  const status = el('span', { class: 'rec-status', text: `Прочитайте текст вслух. Нужно от ${MIN_SEC} до ${MAX_SEC} секунд.` });
  const button = el('button', { class: 'rec-button', type: 'button', 'aria-label': 'Начать запись' }, el('span', { class: 'rec-dot' }));
  const player = el('audio', { controls: true, hidden: true, class: 'rec-player' });
  const again = el('button', { class: 'btn ghost small', type: 'button', text: 'Перезаписать', hidden: true });

  function setLevel(value) {
    const percent = Math.round(Math.min(1, value) * 100);
    meterFill.style.transform = `scaleX(${percent / 100})`;
    meter.setAttribute('aria-valuenow', String(percent));
    meter.classList.toggle('hot', value > 0.95);
  }

  function release() {
    cancelAnimationFrame(frame);
    clearInterval(timer);
    stream?.getTracks().forEach((track) => track.stop());
    context?.close().catch(() => {});
    stream = null;
    context = null;
    setLevel(0);
  }

  async function start() {
    chunks = [];
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: false, autoGainControl: false },
      });
    } catch (error) {
      status.textContent =
        error.name === 'NotAllowedError'
          ? 'Доступ к микрофону запрещён. Разрешите его в настройках браузера и повторите.'
          : `Микрофон недоступен: ${error.message}`;
      return;
    }

    const Context = window.AudioContext || window.webkitAudioContext;
    context = new Context();
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const draw = () => {
      analyser.getFloatTimeDomainData(samples);
      let peak = 0;
      for (const value of samples) peak = Math.max(peak, Math.abs(value));
      setLevel(peak);
      frame = requestAnimationFrame(draw);
    };
    draw();

    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
      const seconds = (Date.now() - startedAt) / 1000;
      release();
      button.classList.remove('recording');
      button.setAttribute('aria-label', 'Начать запись заново');
      player.src = URL.createObjectURL(blob);
      player.hidden = false;
      again.hidden = false;
      status.textContent =
        seconds < MIN_SEC
          ? `Записано ${formatDuration(seconds)}. Это мало: лучше от ${MIN_SEC} секунд.`
          : `Записано ${formatDuration(seconds)}. Прослушайте и проверьте качество ниже.`;
      onReady(blob);
    };
    recorder.start(250);
    startedAt = Date.now();
    button.classList.add('recording');
    button.setAttribute('aria-label', 'Остановить запись');
    status.textContent = 'Идёт запись. Читайте текст спокойно, обычным голосом.';
    player.hidden = true;
    again.hidden = true;
    timer = setInterval(() => {
      const seconds = (Date.now() - startedAt) / 1000;
      time.textContent = `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
      if (seconds >= MAX_SEC) stop();
    }, 200);
  }

  function stop() {
    if (recorder && recorder.state !== 'inactive') recorder.stop();
    else release();
  }

  button.addEventListener('click', () => {
    if (recorder && recorder.state === 'recording') stop();
    else start();
  });
  again.addEventListener('click', () => {
    player.hidden = true;
    again.hidden = true;
    time.textContent = '0:00';
    onReset?.();
    start();
  });

  const node = el('div', { class: 'recorder' }, [
    el('div', { class: 'reading-head' }, [el('span', { class: 'label-text', text: 'Текст для чтения' }), nextText]),
    reading,
    el('div', { class: 'rec-row' }, [button, el('div', { class: 'rec-info' }, [el('div', { class: 'rec-line' }, [time, meter]), status])]),
    player,
    again,
  ]);
  return { node, stop };
}
