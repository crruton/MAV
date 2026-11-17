"""Ударения: пометки в тексте и перенос ударения на уровне фонем.

Внутренний знак ударения — U+0301 после ударной гласной: «за́мок». Так
текст остаётся читаемым, а знак не путается с «плюсом» в выражениях.

Пользователь может писать ударение двумя способами:

- «+» перед гласной: «зам+ок» (как RUAccent);
- знак ударения после гласной: «замо́к».

Модель понимает только фонемы. Для слова с пометкой движок получает фонемы
слова у espeak-ng и переставляет ударение: ударная гласная получает полное
качество, прежняя ударная — редуцированное. ADR-0012.
"""

from __future__ import annotations

import re

ACUTE = "́"
VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"

# «+» перед гласной внутри или в начале слова. После цифры «+» — это плюс.
_PLUS = re.compile(rf"(?<![0-9])\+(?=[{VOWELS}])")
# Слово с пометкой ударения.
_STRESSED_WORD = re.compile(rf"[А-Яа-яЁё{ACUTE}-]*{ACUTE}[А-Яа-яЁё{ACUTE}-]*")

# Гласные в фонемах espeak-ng для русского.
IPA_VOWELS = set("aeiouyæɐɔəɛɨɪɵʉʊʌɑ")
STRESS_MARKS = ("ˈ", "ˌ")

# Полное качество ударной гласной по букве.
_FULL = {"а": "a", "о": "o", "у": "u", "ы": "y", "э": "ɛ", "е": "e",
         "и": "i", "ю": "u", "я": "a", "ё": "o"}
# Редукция бывшей ударной гласной.
_REDUCED = {"а": "ʌ", "о": "ʌ", "е": "ɪ", "я": "ɪ", "э": "ɪ"}


def to_acute(text: str) -> str:
    """Перевести «+» перед гласной в знак после гласной."""
    if "+" not in text:
        return text
    marked = _PLUS.sub("", text)
    return re.sub(rf"([{VOWELS}])", rf"\1{ACUTE}", marked)


def to_plus(text: str) -> str:
    """Обратно, для показа: «замо́к» → «зам+ок»."""
    return re.sub(rf"([{VOWELS}]){ACUTE}", r"+\1", text)


def strip(text: str) -> str:
    return text.replace(ACUTE, "")


def stressed_words(text: str) -> list[str]:
    return [w for w in _STRESSED_WORD.findall(text) if any(c in VOWELS for c in w)]


def stressed_index(word: str) -> int | None:
    """Номер ударной гласной в слове (с нуля) или None."""
    count = -1
    for index, char in enumerate(word):
        if char in VOWELS:
            count += 1
        if char == ACUTE and index > 0 and word[index - 1] in VOWELS:
            return count
    return None


def shift_stress(phonemes: list[str], word: str) -> list[str]:
    """Переставить ударение в фонемах слова по пометке в написании.

    phonemes — фонемы слова без пометки, как их дал espeak-ng.
    word — слово с пометкой ударения.
    """
    target = stressed_index(word)
    if target is None:
        return phonemes
    letters = [c.lower() for c in strip(word) if c in VOWELS]
    plain = [p for p in phonemes if p not in STRESS_MARKS]
    slots = [i for i, p in enumerate(plain) if p in IPA_VOWELS]
    if target >= len(slots):
        return phonemes

    old = None
    marks = [i for i, p in enumerate(phonemes) if p in STRESS_MARKS]
    if marks:
        # Ударная гласная — первая гласная после знака ударения.
        after = len([p for p in phonemes[: marks[0]] if p not in STRESS_MARKS])
        old = next((n for n, s in enumerate(slots) if s >= after), None)

    # Качество гласных меняем, только если гласные букв и фонем совпали.
    aligned = len(letters) == len(slots)
    if aligned:
        plain[slots[target]] = _FULL.get(letters[target], plain[slots[target]])
        if old is not None and old != target:
            plain[slots[old]] = _REDUCED.get(letters[old], plain[slots[old]])
    position = slots[target]
    # Знак ударения ставится перед гласной; «j» перед ней остаётся в слоге.
    return plain[:position] + ["ˈ"] + plain[position:]
