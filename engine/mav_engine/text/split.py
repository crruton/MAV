"""Разбиение текста на сегменты для синтеза.

Модель синтеза плохо держит длинные входы: теряет интонацию, обрывает конец.
Поэтому текст режется по границам предложений с лимитом символов.

Две русские ловушки, которые здесь учтены:
1. Сокращения с точкой: «т.д.», «руб.», «г.» не завершают предложение.
2. Инициалы: «А. С. Пушкин» — точка после одиночной заглавной буквы не конец.
"""

from __future__ import annotations

import re

# Границы предложений: знак конца + пробел + начало нового предложения.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[А-ЯЁA-Z«\"(])")

# Сокращения, после которых точка не завершает предложение.
_NOT_SENTENCE_END = (
    "т.д.", "т.п.", "т.е.", "т.к.", "др.", "проч.", "напр.", "см.",
    "г.", "гг.", "в.", "вв.", "ул.", "д.", "кв.", "стр.", "рис.",
    "табл.", "им.", "проф.", "доц.", "акад.", "тыс.", "млн", "млрд",
    "руб.", "коп.", "ед.", "шт.", "мин.", "сек.", "ч.",
)

# Инициалы: одиночная заглавная буква с точкой.
_INITIAL = re.compile(r"(?<![А-ЯЁA-Z])([А-ЯЁA-Z])\.(?=\s|$)")

# Маркер приватной области Unicode: не буква, не цифра, не пробел.
_MARK = "\ue000"


def _protect(text: str) -> tuple[str, list[str]]:
    """Заменить опасные фрагменты маркерами. Вернуть текст и список.

    Точка сокращения остаётся снаружи маркера. Иначе «и т.д. Всё вкусно»
    склеивается в одно предложение: маркер не является знаком конца.
    """
    saved: list[str] = []

    def keep(value: str) -> str:
        saved.append(value)
        return f"{_MARK}{len(saved) - 1}{_MARK}"

    # Сначала инициалы: «А. С. Пушкин». Точку оставляем снаружи.
    text = _INITIAL.sub(lambda m: keep(m.group(1)), text)

    # Затем сокращения. Длинные первыми, чтобы «т.д.» не съелось «д.».
    # Точка сокращения остаётся снаружи маркера. Точка обязательна в шаблоне:
    # без неё «г» совпадёт с началом слова «груши».
    for abbr in sorted(_NOT_SENTENCE_END, key=len, reverse=True):
        stem = abbr[:-1] if abbr.endswith(".") else abbr
        pattern = re.compile(
            r"(?<![\wа-яё])" + re.escape(stem) + r"(?=\.)",
            re.IGNORECASE,
        )
        text = pattern.sub(lambda m, s=stem: keep(s), text)

    return text, saved


def _restore(text: str, saved: list[str]) -> str:
    """Вернуть защищённые фрагменты.

    Точка после маркера — это точка сокращения или инициала, она осталась
    снаружи. Возвращаем её на место, чтобы «А. С. Пушкин» читался верно.
    """
    for index, value in enumerate(saved):
        marker = f"{_MARK}{index}{_MARK}"
        text = text.replace(f"{marker}.", f"{value}.")
        text = text.replace(marker, value)
    return text


def _split_long(sentence: str, limit: int) -> list[str]:
    """Резать слишком длинное предложение по запятым, затем по словам."""
    if len(sentence) <= limit:
        return [sentence]

    parts: list[str] = []
    current = ""
    for chunk in re.split(r"(?<=[,;:])\s+", sentence):
        if not current:
            current = chunk
        elif len(current) + 1 + len(chunk) <= limit:
            current = f"{current} {chunk}"
        else:
            parts.append(current)
            current = chunk
    if current:
        parts.append(current)

    # Если кусок всё ещё длинный — режем по словам.
    result: list[str] = []
    for part in parts:
        if len(part) <= limit:
            result.append(part)
            continue
        words = part.split()
        buf = ""
        for word in words:
            if not buf:
                buf = word
            elif len(buf) + 1 + len(word) <= limit:
                buf = f"{buf} {word}"
            else:
                result.append(buf)
                buf = word
        if buf:
            result.append(buf)
    return result


def split(text: str, limit: int = 220) -> list[str]:
    """Разбить текст на сегменты не длиннее limit символов."""
    text = text.strip()
    if not text:
        return []

    protected, saved = _protect(text)
    sentences = _SENTENCE_END.split(protected)

    result: list[str] = []
    for sentence in sentences:
        restored = _restore(sentence, saved).strip()
        if restored:
            result.extend(_split_long(restored, limit))

    return [s for s in result if s.strip()]
