/**
 * Подключение приложений: адрес API, ключи, примеры кода.
 * Сервер — /v1/keys (ADR-0013). Описание API — docs/API.md и /docs.
 */

import { api, copyText, el, field, formatWhen, hooks, openModal, state, toast } from './core.js';

const SCOPE_LABELS = {
  tts: 'Озвучка',
  voices: 'Голоса и словарь',
  admin: 'Администрирование',
};

function examples(base, voice) {
  const key = 'mav_ВАШ_КЛЮЧ';
  return {
    curl: [
      `curl ${base}/audio/speech \\`,
      `  -H "Authorization: Bearer ${key}" \\`,
      '  -H "Content-Type: application/json" \\',
      `  -d '{"model": "mav-tts", "voice": "${voice}", "input": "Привет! Это MAV.", "response_format": "mp3"}' \\`,
      '  -o speech.mp3',
    ].join('\n'),
    python: [
      '# pip install openai',
      'from openai import OpenAI',
      '',
      `client = OpenAI(base_url="${base}", api_key="${key}")`,
      'with client.audio.speech.with_streaming_response.create(',
      `    model="mav-tts", voice="${voice}", input="Привет! Это MAV.",`,
      ') as response:',
      '    response.stream_to_file("speech.mp3")',
    ].join('\n'),
    javascript: [
      `const response = await fetch("${base}/audio/speech", {`,
      '  method: "POST",',
      '  headers: {',
      `    Authorization: "Bearer ${key}",`,
      '    "Content-Type": "application/json",',
      '  },',
      `  body: JSON.stringify({ model: "mav-tts", voice: "${voice}", input: "Привет! Это MAV." }),`,
      '});',
      'const audio = new Audio(URL.createObjectURL(await response.blob()));',
      'audio.play();',
    ].join('\n'),
  };
}

function codeBlock(text) {
  return el('div', { class: 'code' }, [
    el('pre', {}, el('code', { text })),
    el('button', { class: 'btn ghost small copy', type: 'button', text: 'Копировать', onclick: () => copyText(text) }),
  ]);
}

export async function showConnect() {
  const base = `${window.location.origin}/v1`;
  const voice = hooks.currentVoice() || state.defaultVoice || 'default';
  let me = { kind: 'local', scopes: [] };
  try {
    me = await api('/v1/me');
  } catch {
    /* без ключа окно всё равно показывает адрес и примеры */
  }
  const isAdmin = me.scopes.includes('admin');

  const access =
    state.health?.auth_required
      ? 'Сервис защищён ключом. Приложению нужен свой ключ: создайте его ниже.'
      : 'Сервис открыт только для программ на этом компьютере: им ключ не нужен. Для других устройств запустите MAV с параметром --lan или в Docker и создайте ключ.';

  const keysList = el('div', { class: 'list' });
  const created = el('div', { class: 'created', 'aria-live': 'polite' });

  async function loadKeys() {
    if (!isAdmin) {
      keysList.replaceChildren(el('p', { class: 'hint-text', text: 'Ключами управляет администратор.' }));
      return;
    }
    const keys = (await api('/v1/keys')).data ?? [];
    keysList.replaceChildren();
    if (!keys.length) keysList.append(el('p', { class: 'hint-text', text: 'Ключей пока нет.' }));
    for (const item of keys) {
      const usage = item.usage ?? {};
      const limits = [
        item.rate_per_min ? `${item.rate_per_min} запр./мин` : 'без лимита запросов',
        item.max_chars ? `до ${item.max_chars} симв.` : '',
      ].filter(Boolean);
      const stats = [
        `${usage.requests ?? 0} запр.`,
        `${usage.chars ?? 0} симв.`,
        `${Math.round((usage.audio_sec ?? 0) / 6) / 10} мин аудио`,
        item.last_used_at ? `последний ${formatWhen(item.last_used_at)}` : 'не использовался',
      ];
      keysList.append(
        el('div', { class: `list-item${item.active ? '' : ' off'}` }, [
          el('div', { class: 'grow' }, [
            el('div', { class: 'title' }, [
              item.name,
              ' ',
              el('code', { text: `${item.prefix}…` }),
              item.active ? null : el('span', { class: 'badge', text: 'отключён' }),
            ]),
            el('div', { class: 'sub', text: `${item.scopes.map((s) => SCOPE_LABELS[s]).join(', ')} · ${limits.join(', ')}` }),
            el('div', { class: 'sub', text: stats.join(' · ') }),
          ]),
          el('div', { class: 'actions' }, [
            el('button', {
              class: 'btn ghost small',
              type: 'button',
              text: item.active ? 'Отключить' : 'Включить',
              onclick: async () => {
                await api(`/v1/keys/${item.id}`, { method: 'PATCH', body: { active: !item.active } });
                loadKeys();
              },
            }),
            el('button', {
              class: 'btn ghost small danger',
              type: 'button',
              text: 'Удалить',
              onclick: async () => {
                if (!window.confirm(`Удалить ключ «${item.name}»? Приложения с ним перестанут работать.`)) return;
                await api(`/v1/keys/${item.id}`, { method: 'DELETE' });
                loadKeys();
              },
            }),
          ]),
        ]),
      );
    }
  }

  const name = el('input', { type: 'text', maxlength: '60', placeholder: 'Например: Телеграм-бот' });
  const scopeBoxes = Object.entries(SCOPE_LABELS).map(([scope, label]) => {
    const box = el('input', { type: 'checkbox', checked: scope === 'tts', value: scope });
    return { box, node: el('label', { class: 'check' }, [box, el('span', { text: label })]) };
  });
  const rate = el('input', { type: 'number', min: '0', max: '100000', value: '60', inputmode: 'numeric' });
  const chars = el('input', { type: 'number', min: '0', max: '200000', value: '5000', inputmode: 'numeric' });

  const createForm = el('div', { class: 'key-form' }, [
    field('Название', name),
    el('fieldset', { class: 'scopes' }, [el('legend', { text: 'Права' }), ...scopeBoxes.map((s) => s.node)]),
    el('div', { class: 'row two' }, [
      field('Запросов в минуту', rate, '0 — без лимита'),
      field('Символов в запросе', chars, '0 — общий предел сервиса'),
    ]),
    el('button', {
      class: 'btn primary',
      type: 'button',
      text: 'Создать ключ',
      onclick: async () => {
        if (!name.value.trim()) return toast('Укажите название ключа.');
        try {
          const made = await api('/v1/keys', {
            method: 'POST',
            body: {
              name: name.value,
              scopes: scopeBoxes.filter((s) => s.box.checked).map((s) => s.box.value),
              rate_per_min: Number(rate.value) || 0,
              max_chars: Number(chars.value) || 0,
            },
          });
          created.replaceChildren(
            el('div', { class: 'notice' }, [
              el('strong', { text: 'Ключ создан. Скопируйте его сейчас: второй раз он не покажется.' }),
              codeBlock(made.key),
            ]),
          );
          name.value = '';
          loadKeys();
        } catch (error) {
          toast(error.message, 'err');
        }
      },
    }),
  ]);

  const samples = examples(base, voice);
  const sampleBox = el('div', {}, codeBlock(samples.curl));
  const tabs = Object.keys(samples).map((lang, index) => {
    const tab = el('button', {
      class: `tab${index ? '' : ' active'}`,
      type: 'button',
      role: 'tab',
      text: { curl: 'curl', python: 'Python', javascript: 'JavaScript' }[lang],
      onclick: () => {
        for (const other of tabs) other.classList.toggle('active', other === tab);
        sampleBox.replaceChildren(codeBlock(samples[lang]));
      },
    });
    return tab;
  });

  openModal({
    title: 'Подключение приложений',
    wide: true,
    body: [
      el('p', { class: 'hint-text', text: access }),
      el('div', { class: 'url-row' }, [
        el('span', { class: 'label-text', text: 'Адрес API' }),
        el('code', { class: 'url', text: base }),
        el('button', { class: 'btn ghost small', type: 'button', text: 'Копировать', onclick: () => copyText(base) }),
      ]),
      el('p', { class: 'hint-text' }, [
        'API совместим с OpenAI: подставьте этот адрес как base_url. Голос — id из окна «Голоса», сейчас выбран ',
        el('code', { text: voice }),
        '. Полное описание — ',
        el('a', { href: '/docs', target: '_blank', rel: 'noopener', text: 'схема API' }),
        '.',
      ]),
      el('div', { class: 'tabs', role: 'tablist' }, tabs),
      sampleBox,
      el('h3', { text: 'Ключи приложений' }),
      isAdmin ? createForm : null,
      created,
      keysList,
    ],
  });
  loadKeys().catch((error) => toast(error.message, 'err'));
}
