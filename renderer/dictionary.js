/**
 * Словарь произношения: слово → как читать. Для всех голосов или для
 * выбранных. Сервер — GET/PUT /v1/dictionary (ADR-0012).
 */

import { api, el, field, hooks, openModal, playBlob, speakBlob, state, toast } from './core.js';

export async function showDictionary() {
  let entries = [];
  try {
    entries = (await api('/v1/dictionary')).entries ?? [];
  } catch (error) {
    toast(`Словарь недоступен. ${error.message}`, 'err');
    return;
  }
  let editing = -1;
  const player = el('audio', { hidden: true });

  const word = el('input', { type: 'text', maxlength: '100', placeholder: 'Как написано: IT, замок, ООО' });
  const say = el('input', { type: 'text', maxlength: '300', placeholder: 'Как читать: ай-ти, зам+ок, о-о-о' });
  const caseSensitive = el('input', { type: 'checkbox' });
  // Голос записи: пусто — для всех. Запись встроенного голоса действует и на
  // голоса на его основе.
  const voiceName = (id) => state.voices.find((v) => v.id === id)?.name ?? id;
  const forVoice = el('select', { class: 'select', 'aria-label': 'Для какого голоса' }, [
    el('option', { value: '', text: 'Для всех голосов' }),
    ...state.voices.map((v) => el('option', { value: v.id, text: `Только «${v.name}»` })),
  ]);
  const addButton = el('button', { class: 'btn primary', type: 'button', text: 'Добавить' });
  const search = el('input', { type: 'search', placeholder: 'Поиск по словарю', 'aria-label': 'Поиск по словарю' });
  const list = el('div', { class: 'list' });
  const counter = el('span', { class: 'hint-text' });

  async function listen(text, button, voice) {
    if (!text.trim()) return;
    button.disabled = true;
    try {
      playBlob(player, await speakBlob({ input: text, voice: voice || hooks.currentVoice() || 'default' }));
    } catch (error) {
      toast(error.message, 'err');
    } finally {
      button.disabled = false;
    }
  }

  // Сохранения идут по одному: иначе быстрое второе нажатие затрёт первое.
  let saving = Promise.resolve();
  function save(makeNext) {
    const run = saving.then(async () => {
      const next = typeof makeNext === 'function' ? makeNext(entries) : makeNext;
      const saved = await api('/v1/dictionary', { method: 'PUT', body: { entries: next } });
      entries = saved.entries;
      render();
    });
    saving = run.catch(() => {});
    return run;
  }

  function resetForm() {
    editing = -1;
    word.value = '';
    say.value = '';
    caseSensitive.checked = false;
    forVoice.value = '';
    addButton.textContent = 'Добавить';
  }

  function render() {
    const query = search.value.trim().toLowerCase();
    list.replaceChildren();
    const shown = entries
      .map((entry, index) => [entry, index])
      .filter(([entry]) => !query || `${entry.word} ${entry.say}`.toLowerCase().includes(query));
    counter.textContent = `${entries.length} в словаре`;
    if (!shown.length) {
      list.append(el('p', { class: 'hint-text', text: entries.length ? 'Ничего не найдено.' : 'Словарь пуст.' }));
    }
    for (const [entry, index] of shown) {
      const play = el('button', { class: 'btn ghost small', type: 'button', text: '▶', 'aria-label': `Прослушать «${entry.word}»` });
      play.addEventListener('click', () => listen(entry.word, play, entry.voices?.[0]));
      list.append(
        el('div', { class: 'list-item' }, [
          el('div', { class: 'grow' }, [
            el('div', { class: 'title' }, [entry.word, el('span', { class: 'arrow', text: ' → ' }), entry.say]),
            entry.case_sensitive || entry.voices?.length
              ? el('div', {
                  class: 'sub',
                  text: [
                    entry.voices?.length ? `только ${entry.voices.map(voiceName).join(', ')}` : '',
                    entry.case_sensitive ? 'с учётом регистра' : '',
                  ]
                    .filter(Boolean)
                    .join(' · '),
                })
              : null,
          ]),
          el('div', { class: 'actions' }, [
            play,
            el('button', {
              class: 'btn ghost small',
              type: 'button',
              text: 'Изменить',
              onclick: () => {
                editing = index;
                word.value = entry.word;
                say.value = entry.say;
                caseSensitive.checked = entry.case_sensitive;
                forVoice.value = entry.voices?.[0] ?? '';
                addButton.textContent = 'Сохранить';
                word.focus();
              },
            }),
            el('button', {
              class: 'btn ghost small danger',
              type: 'button',
              text: 'Удалить',
              onclick: () => save((current) => current.filter((_, i) => i !== index)).catch((e) => toast(e.message, 'err')),
            }),
          ]),
        ]),
      );
    }
  }

  addButton.addEventListener('click', async () => {
    if (!word.value.trim() || !say.value.trim()) return toast('Заполните оба поля.');
    const entry = {
      word: word.value,
      say: say.value,
      case_sensitive: caseSensitive.checked,
      note: '',
      voices: forVoice.value ? [forVoice.value] : [],
    };
    const index = editing;
    resetForm();
    try {
      await save((current) => {
        const next = [...current];
        if (index >= 0) next[index] = entry;
        else next.push(entry);
        return next;
      });
      word.focus();
    } catch (error) {
      toast(error.message, 'err');
    }
  });
  search.addEventListener('input', render);

  const tryButton = el('button', { class: 'btn', type: 'button', text: '▶ Как прочитает' });
  tryButton.addEventListener('click', () => listen(say.value, tryButton, forVoice.value));

  const importInput = el('input', { type: 'file', accept: 'application/json,.json', hidden: true });
  importInput.addEventListener('change', async () => {
    const file = importInput.files[0];
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      const incoming = Array.isArray(data) ? data : data.entries;
      await save((current) => [...current, ...incoming]);
      toast(`Добавлено записей: ${incoming.length}.`);
    } catch (error) {
      toast(`Импорт не удался. ${error.message}`, 'err');
    }
    importInput.value = '';
  });

  const exportButton = el('button', {
    class: 'btn ghost',
    type: 'button',
    text: 'Экспорт',
    onclick: () => {
      const blob = new Blob([JSON.stringify({ entries }, null, 1)], { type: 'application/json' });
      const link = el('a', { href: URL.createObjectURL(blob), download: 'mav-dictionary.json' });
      link.click();
      URL.revokeObjectURL(link.href);
    },
  });

  render();
  openModal({
    title: 'Словарь произношения',
    wide: true,
    onClose: () => player.pause(),
    body: [
      el('p', { class: 'hint-text' }, [
        'Слово из текста заменяется тем, как его читать. Ударение — знак ',
        el('code', { text: '+' }),
        ' перед гласной: ',
        el('code', { text: 'зам+ок' }),
        '. Точное звучание — фонемы IPA в двойных скобках: ',
        el('code', { text: '[[ˈajtʲi]]' }),
        '. Запись действует для всех голосов или только для выбранного.',
      ]),
      el('div', { class: 'dict-form' }, [
        field('Слово', word),
        field('Как читать', say),
        field('Голос', forVoice),
        el('label', { class: 'check' }, [caseSensitive, el('span', { text: 'Учитывать регистр' })]),
        el('div', { class: 'row' }, [tryButton, addButton]),
      ]),
      el('div', { class: 'toolbar' }, [
        search,
        counter,
        el('button', { class: 'btn ghost', type: 'button', text: 'Импорт', onclick: () => importInput.click() }),
        exportButton,
        importInput,
      ]),
      list,
      player,
    ],
  });
  word.focus();
}
