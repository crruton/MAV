/**
 * Голоса: список, настройки с предпрослушкой, пресеты, свой голос из записи,
 * журнал. Сервер — /v1/voices (ADR-0012, ADR-0013).
 */

import {
  api,
  blobToWavBase64,
  el,
  field,
  formatDuration,
  hooks,
  openModal,
  playBlob,
  plural,
  speakBlob,
  state,
  toast,
} from './core.js';
import { createRecorder, micAvailable } from './recorder.js';

const PREVIEW_TEXT = 'Добрый день! Встреча в 15:30, возьмите 2 книги. На двери висел старый зам+ок.';

const KIND_LABEL = { builtin: 'встроенный', preset: 'пресет', clone: 'из записи' };

/**
 * Ползунки настроек. clone — только для голоса из записи.
 * format — подпись значения.
 */
const SLIDERS = [
  { key: 'speed', label: 'Темп', min: 0.5, max: 2, step: 0.05, format: (v) => `${v.toFixed(2)}×` },
  {
    key: 'pitch',
    label: 'Высота',
    min: -6,
    max: 6,
    step: 0.5,
    format: (v) => `${v > 0 ? '+' : ''}${v} пт`,
    hint: 'В полутонах. Сдвиг больше 3 полутонов меняет и окраску голоса.',
  },
  {
    key: 'expressiveness',
    label: 'Выразительность',
    min: 0,
    max: 1.2,
    step: 0.05,
    format: (v) => v.toFixed(2),
    hint: 'Ниже — ровнее и монотоннее, выше — живее интонация.',
  },
  {
    key: 'rhythm',
    label: 'Живость ритма',
    min: 0,
    max: 1.5,
    step: 0.05,
    format: (v) => v.toFixed(2),
    hint: 'Насколько меняется длина слогов.',
  },
  {
    key: 'brightness_db',
    label: 'Тембр',
    min: -6,
    max: 6,
    step: 0.5,
    format: (v) => (v === 0 ? 'как есть' : `${v > 0 ? 'ярче' : 'глуше'} ${Math.abs(v)} дБ`),
  },
  { key: 'volume_db', label: 'Громкость', min: -12, max: 12, step: 1, format: (v) => `${v > 0 ? '+' : ''}${v} дБ` },
  { key: 'sentence_pause_ms', label: 'Пауза между фразами', min: 0, max: 2000, step: 50, format: (v) => `${v} мс` },
  {
    key: 'timbre_match',
    label: 'Подстройка тембра',
    min: 0,
    max: 1,
    step: 0.05,
    clone: true,
    format: (v) => `${Math.round(v * 100)}%`,
    hint: 'Насколько окраска приближается к записи. 0 — как у основы.',
  },
];

const DEFAULTS = {
  speed: 1,
  pitch: 0,
  expressiveness: 0.667,
  rhythm: 0.8,
  volume_db: 0,
  sentence_pause_ms: 250,
  brightness_db: 0,
  normalize: true,
  base_voice: 'auto',
  timbre_match: 0.8,
  pitch_match: true,
};

function builtinVoices() {
  return state.voices.filter((voice) => voice.kind === 'builtin');
}

function licenseBadge(voice) {
  return voice.commercial ? null : el('span', { class: 'badge', text: `лицензия: ${voice.license}` });
}

// --- Список ----------------------------------------------------------------

export async function showVoices() {
  await hooks.voicesChanged();
  const list = el('div', { class: 'list' });

  const missingLabel = (voice) => {
    if (voice.installed) return '';
    if (voice.engine && voice.engine !== 'piper-ru') {
      return `движок не установлен, ${voice.size_mb} МБ`;
    }
    return `не скачан, ${voice.size_mb} МБ`;
  };

  const render = () => {
    list.replaceChildren();
    const groups = [
      ['Встроенные', builtinVoices()],
      ['Мои голоса', state.voices.filter((voice) => voice.kind !== 'builtin')],
    ];
    for (const [title, items] of groups) {
      list.append(el('h3', { text: title }));
      if (!items.length) {
        list.append(el('p', { class: 'hint-text', text: 'Пока нет. Создайте голос из записи или пресет.' }));
      }
      for (const voice of items) {
        const sub = [
          KIND_LABEL[voice.kind],
          voice.description,
          voice.consent ? `согласие: ${voice.consent.by}` : '',
          voice.installed ? '' : missingLabel(voice),
        ].filter(Boolean);
        list.append(
          el('div', { class: 'list-item' }, [
            el('div', { class: 'grow' }, [
              el('div', { class: 'title' }, [voice.name, ' ', licenseBadge(voice)]),
              el('div', { class: 'sub', text: sub.join(' · ') }),
            ]),
            el('button', {
              class: 'btn',
              text: 'Настроить',
              onclick: () => openEditor(voice.id, render),
            }),
          ]),
        );
      }
    }
  };
  render();

  openModal({
    title: 'Голоса',
    wide: true,
    body: [
      el('div', { class: 'toolbar' }, [
        el('button', { class: 'btn primary', text: '＋ Голос из записи', onclick: () => createOwnVoice(render) }),
        el('button', { class: 'btn', text: '＋ Пресет', onclick: () => createPreset(render) }),
        el('button', { class: 'btn ghost', text: 'Журнал', onclick: showJournal }),
      ]),
      list,
    ],
  });
}

// --- Редактор --------------------------------------------------------------

/** Ползунок с подписью и значением. */
function slider(spec, value, onInput) {
  const output = el('output', { class: 'slider-value', text: spec.format(value) });
  const input = el('input', {
    type: 'range',
    min: String(spec.min),
    max: String(spec.max),
    step: String(spec.step),
    value: String(value),
    'aria-label': spec.label,
  });
  input.addEventListener('input', () => {
    const number = Number(input.value);
    output.textContent = spec.format(number);
    onInput(number);
  });
  return {
    node: el('div', { class: 'slider' }, [
      el('div', { class: 'slider-head' }, [el('span', { text: spec.label }), output]),
      input,
      spec.hint ? el('small', { class: 'hint-text', text: spec.hint }) : null,
    ]),
    set(number) {
      input.value = String(number);
      output.textContent = spec.format(number);
    },
  };
}

export async function openEditor(voiceId, onChange = () => {}) {
  let voice;
  try {
    voice = await api(`/v1/voices/${encodeURIComponent(voiceId)}`);
  } catch (error) {
    toast(error.message, 'err');
    return;
  }
  const isClone = voice.kind === 'clone';
  const isCustom = voice.kind !== 'builtin';
  const values = { ...DEFAULTS, ...voice.settings };
  const controls = {};

  const name = el('input', { type: 'text', maxlength: '60', value: voice.name });
  const baseOptions = [
    isClone ? el('option', { value: 'auto', text: 'Автоматически по высоте записи' }) : null,
    ...builtinVoices().map((item) => el('option', { value: item.id, text: item.name })),
  ];
  const base = el('select', { class: 'select' }, baseOptions);
  base.value = values.base_voice;
  base.addEventListener('change', () => {
    values.base_voice = base.value;
  });

  const sliders = SLIDERS.filter((spec) => !spec.clone || isClone).map((spec) => {
    const control = slider(spec, Number(values[spec.key]), (number) => {
      values[spec.key] = number;
    });
    controls[spec.key] = control;
    return control.node;
  });

  const check = (key, label) => {
    const input = el('input', { type: 'checkbox', checked: values[key] });
    input.addEventListener('change', () => {
      values[key] = input.checked;
    });
    controls[key] = { set: (flag) => (input.checked = flag) };
    return el('label', { class: 'check' }, [input, el('span', { text: label })]);
  };

  const sample = el('textarea', { class: 'textarea small', rows: '2', 'aria-label': 'Текст для прослушивания' });
  sample.value = PREVIEW_TEXT;
  const player = el('audio', { controls: true, hidden: true, class: 'preview-player' });
  const unavailable = voice.installed === false && Boolean(voice.engine) && voice.engine !== 'piper-ru';
  const listen = el('button', {
    class: 'btn',
    type: 'button',
    text: '▶ Прослушать',
    disabled: unavailable,
    title: unavailable ? 'Движок не установлен' : '',
    onclick: async () => {
      listen.disabled = true;
      listen.textContent = 'Синтезирую…';
      try {
        playBlob(player, await speakBlob({ input: sample.value, voice: voice.id, settings: values }));
      } catch (error) {
        toast(error.message, 'err');
      } finally {
        listen.disabled = false;
        listen.textContent = '▶ Прослушать';
      }
    },
  });

  const info = [
    KIND_LABEL[voice.kind],
    voice.reference ? `запись ${formatDuration(voice.reference.duration_sec)}, тон ${Math.round(voice.reference.f0_hz)} Гц` : '',
    voice.consent ? `согласие: ${voice.consent.by}` : '',
  ].filter(Boolean);

  const body = [
    el('p', { class: 'hint-text' }, [info.join(' · '), ' ', licenseBadge(voice)]),
    isCustom ? field('Название', name) : null,
    isCustom
      ? field(
          'Основа',
          base,
          isClone ? 'Встроенный голос, который подстраивается под запись.' : 'Встроенный голос пресета.',
        )
      : null,
    el('div', { class: 'sliders' }, sliders),
    isClone ? check('pitch_match', 'Подстраивать высоту под запись') : null,
    check('normalize', 'Выравнивать громкость'),
    el('div', { class: 'preview' }, [
      unavailable
        ? el('p', {
            class: 'hint-text',
            text: 'Движок этого голоса не установлен — прослушивание недоступно. Откройте «Движки».',
          })
        : null,
      el('span', { class: 'label-text', text: 'Проверка: ударение ставится знаком + перед гласной' }),
      sample,
      el('div', { class: 'row' }, [listen]),
      player,
    ]),
  ];

  const actions = [];
  if (isCustom) {
    actions.push({
      label: 'Удалить',
      danger: true,
      left: true,
      run: async (close) => {
        if (!window.confirm(`Удалить голос «${voice.name}»?${isClone ? ' Запись голоса тоже удалится.' : ''}`)) return;
        try {
          await api(`/v1/voices/${encodeURIComponent(voice.id)}`, { method: 'DELETE' });
          await hooks.voicesChanged();
          onChange();
          close();
          toast(`Голос «${voice.name}» удалён.`);
        } catch (error) {
          toast(error.message, 'err');
        }
      },
    });
  }
  if (isClone) {
    actions.push({ label: 'Заменить запись', left: true, run: () => replaceReference(voice, onChange) });
  }
  actions.push({
    label: 'По умолчанию',
    run: () => {
      Object.assign(values, { ...DEFAULTS, base_voice: values.base_voice });
      for (const [key, control] of Object.entries(controls)) control.set(values[key]);
    },
  });
  actions.push({
    label: 'Сохранить',
    primary: true,
    run: async (close, button) => {
      button.disabled = true;
      try {
        await api(`/v1/voices/${encodeURIComponent(voice.id)}`, {
          method: 'PATCH',
          body: { settings: values, ...(isCustom ? { name: name.value } : {}) },
        });
        await hooks.voicesChanged();
        onChange();
        close();
        toast('Настройки сохранены.');
      } catch (error) {
        toast(error.message, 'err');
        button.disabled = false;
      }
    },
  });

  openModal({ title: `Голос «${voice.name}»`, body, actions, onClose: () => player.pause() });
}

// --- Пресет ----------------------------------------------------------------

function createPreset(onChange) {
  const name = el('input', { type: 'text', maxlength: '60', placeholder: 'Например: Денис для новостей' });
  const base = el(
    'select',
    { class: 'select' },
    builtinVoices().map((voice) => el('option', { value: voice.id, text: voice.name })),
  );
  openModal({
    title: 'Новый пресет',
    body: [
      el('p', { class: 'hint-text', text: 'Пресет — встроенный голос со своими настройками. Его можно выбрать в списке и в API.' }),
      field('Название', name),
      field('Основа', base),
    ],
    actions: [
      {
        label: 'Создать и настроить',
        primary: true,
        run: async (close, button) => {
          if (!name.value.trim()) return toast('Укажите название.');
          button.disabled = true;
          try {
            const voice = await api('/v1/voices', {
              method: 'POST',
              body: { name: name.value, base_voice: base.value },
            });
            await hooks.voicesChanged();
            onChange();
            close();
            openEditor(voice.id, onChange);
          } catch (error) {
            toast(error.message, 'err');
            button.disabled = false;
          }
        },
      },
    ],
  });
}

// --- Свой голос из записи --------------------------------------------------

const VERDICT = {
  ok: ['ok', 'Запись хорошая'],
  warn: ['warn', 'Есть замечания'],
  bad: ['bad', 'Запись не подходит'],
};

function qualityReport(report) {
  const [kind, label] = VERDICT[report.verdict] ?? VERDICT.warn;
  const facts = [
    ['Речь', `${report.speech_sec} с из ${report.duration_sec} с`],
    ['Запас над шумом', `${report.snr_db} дБ`],
    ['Перегруз', `${report.clipping_pct}%`],
    ['Высота голоса', report.f0_hz ? `${Math.round(report.f0_hz)} Гц` : 'не измерена'],
  ];
  return el('div', { class: `report ${kind}` }, [
    el('div', { class: 'report-head' }, [el('span', { class: `pill ${kind}`, text: label })]),
    el(
      'dl',
      { class: 'facts' },
      facts.flatMap(([key, value]) => [el('dt', { text: key }), el('dd', { text: value })]),
    ),
    report.issues.length
      ? el('ul', { class: 'issues' }, report.issues.map((issue) => el('li', { class: issue.level, text: issue.text })))
      : null,
  ]);
}

/** Блок «запись или файл» + проверка качества. getAudio() → base64 WAV. */
function sourcePicker(onAudio) {
  let audioBase64 = '';
  const reportBox = el('div', { class: 'report-box', 'aria-live': 'polite' });
  const clean = el('input', { type: 'checkbox', checked: true });

  async function accept(blob) {
    audioBase64 = '';
    reportBox.replaceChildren(el('p', { class: 'hint-text', text: 'Проверяю запись…' }));
    try {
      audioBase64 = await blobToWavBase64(blob);
      const report = await api('/v1/voices/analyze', {
        method: 'POST',
        body: { audio_base64: audioBase64, clean: clean.checked },
        timeoutMs: 60000,
      });
      reportBox.replaceChildren(qualityReport(clean.checked && report.cleaned ? report.cleaned : report));
      onAudio(audioBase64, report);
    } catch (error) {
      reportBox.replaceChildren(el('p', { class: 'hint-text', text: `Проверка не удалась. ${error.message}` }));
      onAudio(audioBase64, null);
    }
  }

  const mic = micAvailable();
  const recorder = mic ? createRecorder({ onReady: accept, onReset: () => reportBox.replaceChildren() }) : null;
  const file = el('input', { type: 'file', accept: 'audio/*' });
  file.addEventListener('change', () => file.files[0] && accept(file.files[0]));

  const micPane = el('div', { class: 'pane' }, [
    recorder
      ? recorder.node
      : el('div', {
          class: 'notice',
          text:
            'Микрофон доступен только на этом компьютере или по HTTPS. На телефоне запустите MAV командой «mav --lan --https» или загрузите файл.',
        }),
  ]);
  const filePane = el('div', { class: 'pane', hidden: true }, [
    field('Файл с голосом', file, 'WAV, MP3, M4A, OGG или FLAC. От 3 до 90 секунд чистой речи без музыки.'),
  ]);

  const tabMic = el('button', { class: 'tab active', type: 'button', role: 'tab', 'aria-selected': 'true', text: 'Записать' });
  const tabFile = el('button', { class: 'tab', type: 'button', role: 'tab', 'aria-selected': 'false', text: 'Загрузить файл' });
  const select = (micActive) => {
    tabMic.classList.toggle('active', micActive);
    tabFile.classList.toggle('active', !micActive);
    tabMic.setAttribute('aria-selected', String(micActive));
    tabFile.setAttribute('aria-selected', String(!micActive));
    micPane.hidden = !micActive;
    filePane.hidden = micActive;
    if (!micActive) recorder?.stop();
  };
  tabMic.addEventListener('click', () => select(true));
  tabFile.addEventListener('click', () => select(false));
  if (!mic) select(false);

  return {
    node: el('div', { class: 'source' }, [
      el('div', { class: 'tabs', role: 'tablist' }, [tabMic, tabFile]),
      micPane,
      filePane,
      el('label', { class: 'check' }, [clean, el('span', { text: 'Очистить запись: убрать тишину по краям и гул, выровнять громкость' })]),
      reportBox,
    ]),
    clean,
    stop: () => recorder?.stop(),
  };
}

function createOwnVoice(onChange) {
  let audioBase64 = '';
  let verdict = '';
  const source = sourcePicker((audio, report) => {
    audioBase64 = audio;
    verdict = report?.verdict ?? '';
  });

  const name = el('input', { type: 'text', maxlength: '60', placeholder: 'Например: Мой голос' });
  const consentBy = el('input', { type: 'text', maxlength: '120', placeholder: 'Фамилия и имя владельца голоса' });
  const consent = el('input', { type: 'checkbox' });

  const base = el('select', { class: 'select' }, [
    el('option', { value: 'auto', text: 'Автоматически по высоте записи' }),
    ...builtinVoices().map((voice) => el('option', { value: voice.id, text: `${voice.name}${voice.installed ? '' : ' (скачается)'}` })),
  ]);
  const settings = { timbre_match: 0.8, pitch: 0 };
  const advanced = el('details', { class: 'advanced' }, [
    el('summary', { text: 'Расширенные настройки' }),
    field('Основа', base, 'Встроенный голос, который подстраивается под запись.'),
    slider(SLIDERS.find((s) => s.key === 'timbre_match'), 0.8, (v) => (settings.timbre_match = v)).node,
    slider({ ...SLIDERS.find((s) => s.key === 'pitch'), label: 'Поправка высоты' }, 0, (v) => (settings.pitch = v)).node,
    el('p', { class: 'hint-text', text: 'Остальные настройки — после создания, в редакторе голоса.' }),
  ]);

  openModal({
    title: 'Голос из записи',
    wide: true,
    onClose: source.stop,
    body: [
      el('p', {
        class: 'hint-text',
        text: 'MAV подстраивает высоту и окраску встроенного голоса под запись. Получается похоже, но это не точная копия голоса.',
      }),
      source.node,
      field('Название', name),
      field('Кто дал согласие', consentBy),
      el('label', { class: 'check' }, [
        consent,
        el('span', { text: 'Владелец голоса разрешил использовать запись для озвучки. Согласие сохранится в журнале.' }),
      ]),
      advanced,
    ],
    actions: [
      {
        label: 'Создать голос',
        primary: true,
        run: async (close, button) => {
          if (!audioBase64) return toast('Запишите голос или выберите файл.');
          if (verdict === 'bad' && !window.confirm('Запись не прошла проверку. Всё равно создать голос?')) return;
          if (!name.value.trim()) return toast('Укажите название голоса.');
          if (!consentBy.value.trim() || !consent.checked) return toast('Без согласия владельца голос создать нельзя.');
          button.disabled = true;
          button.textContent = 'Создаю…';
          try {
            const voice = await api('/v1/voices/clone', {
              method: 'POST',
              timeoutMs: 90000,
              body: {
                name: name.value,
                consent_by: consentBy.value,
                consent_confirmed: consent.checked,
                audio_base64: audioBase64,
                clean: source.clean.checked,
                settings: { ...settings, base_voice: base.value },
              },
            });
            await hooks.voicesChanged(voice.id);
            onChange();
            close();
            toast(`Голос «${voice.name}» создан. Послушайте и настройте его.`);
            openEditor(voice.id, onChange);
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

function replaceReference(voice, onChange) {
  let audioBase64 = '';
  const source = sourcePicker((audio) => (audioBase64 = audio));
  openModal({
    title: `Новая запись для «${voice.name}»`,
    wide: true,
    onClose: source.stop,
    body: [source.node],
    actions: [
      {
        label: 'Заменить запись',
        primary: true,
        run: async (close, button) => {
          if (!audioBase64) return toast('Запишите голос или выберите файл.');
          button.disabled = true;
          try {
            await api(`/v1/voices/${encodeURIComponent(voice.id)}/reference`, {
              method: 'PUT',
              timeoutMs: 90000,
              body: { audio_base64: audioBase64, clean: source.clean.checked },
            });
            await hooks.voicesChanged();
            onChange();
            close();
            toast('Запись заменена.');
          } catch (error) {
            toast(error.message, 'err');
            button.disabled = false;
          }
        },
      },
    ],
  });
}

// --- Журнал ----------------------------------------------------------------

const JOURNAL_LABELS = {
  profile_created: 'Создан голос',
  profile_updated: 'Изменены настройки',
  reference_replaced: 'Заменена запись',
  profile_deleted: 'Удалён голос',
  clone_synthesis: 'Озвучка своим голосом',
};

export async function showJournal() {
  let items = [];
  try {
    items = (await api('/journal')).items ?? [];
  } catch (error) {
    toast(`Журнал недоступен. ${error.message}`, 'err');
    return;
  }
  const list = el(
    'div',
    { class: 'list' },
    items.map((item) => {
      const details = [
        new Date(item.at).toLocaleString('ru-RU'),
        item.consent_by ? `согласие: ${item.consent_by}` : '',
        item.text_chars ? `${item.text_chars} ${plural(item.text_chars, 'символ', 'символа', 'символов')}` : '',
      ].filter(Boolean);
      return el('div', { class: 'list-item' }, [
        el('div', {}, [
          el('div', { class: 'title', text: `${JOURNAL_LABELS[item.event] ?? item.event}: ${item.name ?? ''}` }),
          el('div', { class: 'sub', text: details.join(' · ') }),
        ]),
      ]);
    }),
  );
  openModal({
    title: 'Журнал своих голосов',
    body: [
      el('p', { class: 'hint-text', text: 'Каждое создание, изменение, удаление и использование своего голоса.' }),
      items.length ? list : el('p', { class: 'hint-text', text: 'Записей пока нет.' }),
    ],
  });
}
