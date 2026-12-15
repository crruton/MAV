/**
 * Движки синтеза: каталог, лицензии, установка по кнопке.
 *
 * В сборку входит только piper. Остальные движки ставятся отдельно в ~/.mav:
 * установщик не растёт, а некоммерческие веса требуют согласия (ADR-0016,
 * ADR-0017). Готовность и подсказки даёт /v1/engines.
 */

import { api, el, field, hooks, openModal, toast } from './core.js';

const KIND_LABEL = {
  bundled: 'в сборке',
  optional: 'ставится отдельно',
  external: 'внешний сервис',
  unverified: 'не проверено',
};

const STATE_LABEL = {
  installing: 'устанавливается',
  done: 'пакет установлен',
  error: 'ошибка установки',
};

function badge(text, tone = '') {
  return el('span', { class: `badge${tone ? ` ${tone}` : ''}`, text });
}

function details(engine) {
  return [
    KIND_LABEL[engine.kind] ?? engine.kind,
    engine.device,
    engine.size_mb ? `${engine.size_mb} МБ` : '',
    engine.weights_license,
    engine.commercial ? '' : 'только личное использование',
  ].filter(Boolean).join(' · ');
}

export async function showEngines() {
  const list = el('div', { class: 'list' });
  let engines = [];
  let timer = null;

  const render = () => {
    list.replaceChildren();
    for (const engine of engines) {
      const ready = engine.ready;
      const state = engine.install_state;
      const notes = [];
      if (engine.notes) notes.push(engine.notes);
      if (state && STATE_LABEL[state]) notes.push(STATE_LABEL[state]);
      if (!ready && engine.status_hint) notes.push(engine.status_hint);
      if (state === 'installing' || state === 'error') {
        const tail = String(engine.install_log || '').trim().split('\n').pop();
        if (tail) notes.push(state === 'error' ? `Ошибка: ${tail}` : tail);
      }

      const actions = [];
      if (engine.consent_required && !engine.consent_given) {
        actions.push(
          el('button', {
            class: 'btn',
            text: 'Принять условия',
            onclick: () => askConsent(engine, reload),
          }),
        );
      } else if (engine.kind === 'optional' && engine.installable && state !== 'done') {
        actions.push(
          el('button', {
            class: 'btn primary',
            text: state === 'installing' ? 'Устанавливается…' : 'Установить',
            disabled: state === 'installing',
            onclick: () => install(engine, reload, render),
          }),
        );
      }
      if (engine.install_log && (state === 'error' || state === 'done')) {
        actions.push(
          el('button', {
            class: 'btn ghost small',
            text: 'Журнал',
            onclick: () => showLog(engine),
          }),
        );
      }

      list.append(
        el('div', { class: 'list-item' }, [
          el('div', { class: 'grow' }, [
            el('div', { class: 'title' }, [
              engine.title,
              ' ',
              ready ? badge('готов', 'ok') : badge(engine.kind === 'external' ? 'нужен адрес' : 'не готов'),
            ]),
            el('div', { class: 'sub', text: details(engine) }),
            notes.length ? el('div', { class: 'sub', text: notes.join(' ') }) : null,
          ]),
          ...actions,
        ]),
      );
    }
  };

  async function reload() {
    try {
      const data = await api('/v1/engines');
      engines = data.data ?? [];
      render();
    } catch (error) {
      toast(error.message, 'err');
    }
  }

  render();
  const modal = openModal({
    title: 'Движки синтеза',
    wide: true,
    body: [
      el('p', {
        class: 'hint-text',
        text: 'Piper входит в сборку и работает сразу. Остальные движки ставятся по кнопке в отдельное окружение в папке данных: переносимый Python (~50 МБ) скачается один раз. Веса некоммерческих моделей скачивает сам пользователь: подтвердите условия перед установкой.',
      }),
      list,
    ],
    actions: [{ label: 'Обновить', run: reload }],
    onClose: () => clearInterval(timer),
  });
  await reload();
  timer = setInterval(() => {
    if (!modal.modal.isConnected) return clearInterval(timer);
    if (engines.some((engine) => engine.install_state === 'installing')) reload();
  }, 4000);
}

function showLog(engine) {
  openModal({
    title: `Журнал: ${engine.title}`,
    wide: true,
    body: [
      el('p', {
        class: 'hint-text',
        text: engine.install_mode === 'runtime'
          ? 'Установка идёт в отдельное окружение. Здесь вывод pip и проверки импорта.'
          : 'Вывод установки пакета.',
      }),
      el('pre', { class: 'log', text: engine.install_log || 'Журнал пуст.' }),
    ],
  });
}

function askConsent(engine, done) {
  const by = el('input', { type: 'text', maxlength: '120', placeholder: 'Ваше имя' });
  const accepted = el('input', { type: 'checkbox' });
  const body = [
    el('p', {
      text: `Веса «${engine.title}» распространяются по лицензии ${engine.weights_license}. Коммерческое использование ${engine.commercial ? 'разрешено' : 'запрещено'}.`,
    }),
    el('p', {
      class: 'hint-text',
      text: 'Отметьте подтверждение: вы принимаете условия лицензии и используете движок только в разрешённых целях.',
    }),
    field('Кто принимает условия', by),
    el('label', { class: 'field check' }, [
      accepted,
      el('span', { text: 'Принимаю условия лицензии' }),
    ]),
  ];
  openModal({
    title: 'Условия лицензии',
    body,
    actions: [
      {
        label: 'Подтвердить',
        primary: true,
        run: async (close, button) => {
          button.disabled = true;
          try {
            await api(`/v1/engines/${engine.id}/consent`, {
              method: 'POST',
              body: { by: by.value.trim(), accepted: accepted.checked },
            });
            close();
            await done();
          } catch (error) {
            toast(error.message, 'err');
            button.disabled = false;
          }
        },
      },
    ],
  });
}

async function install(engine, reload) {
  try {
    await api(`/v1/engines/${engine.id}/install`, { method: 'POST', timeoutMs: 30000 });
    toast(`Установка «${engine.title}» началась.`);
    await reload();
  } catch (error) {
    toast(error.message, 'err');
    return;
  }
  const deadline = Date.now() + 60 * 60 * 1000;
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, 3000));
    await reload();
    const current = (await api('/v1/engines').catch(() => null))?.data?.find((e) => e.id === engine.id);
    if (!current || current.install_state !== 'installing') {
      if (current?.install_state === 'done') {
        toast(`Движок «${engine.title}» установлен.`);
        await hooks.voicesChanged();
      } else {
        toast(`Установка «${engine.title}» не удалась. Подробности в списке движков.`, 'err');
      }
      return;
    }
    if (Date.now() > deadline) {
      toast('Установка идёт слишком долго. Проверьте журнал движка.', 'err');
      return;
    }
  }
}
