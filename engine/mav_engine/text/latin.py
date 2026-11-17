"""Латиница в русском тексте: как её читать.

Русский голос не умеет английские фонемы. Поэтому латиница переводится в
кириллицу до синтеза:

| Что | Пример | Как читается |
|---|---|---|
| Римские цифры рядом с «век», «том» или после имени | XIX век, Пётр I | девятнадцатый век, Пётр первый |
| Известное слово | iPhone, Google | айфон, гугл |
| Аббревиатура: 2–6 заглавных | API, USB | эй-пи-ай, ю-эс-би |
| Слово с заглавными внутри | OpenAI | опен эй-ай |
| Остальное | Docker | транслитерация по правилам: докер |

Словарь пользователя применяется раньше и побеждает (ADR-0015).
"""

from __future__ import annotations

import re

from .normalize import ordinal

LETTERS = {
    "a": "эй", "b": "би", "c": "си", "d": "ди", "e": "и", "f": "эф", "g": "джи",
    "h": "эйч", "i": "ай", "j": "джей", "k": "кей", "l": "эл", "m": "эм", "n": "эн",
    "o": "оу", "p": "пи", "q": "кью", "r": "ар", "s": "эс", "t": "ти", "u": "ю",
    "v": "ви", "w": "дабл-ю", "x": "экс", "y": "уай", "z": "зед",
}

# Частые слова, которые правила транслитерации читают неверно.
KNOWN = {
    "iphone": "айфон", "ipad": "айпад", "imac": "аймак", "macbook": "макбук",
    "macos": "мак оу эс", "ios": "ай оу эс", "android": "андроид", "windows": "виндоус",
    "linux": "линукс", "google": "гугл", "youtube": "ютуб", "telegram": "телеграм",
    "whatsapp": "вотсап", "skype": "скайп", "zoom": "зум", "apple": "эпл",
    "microsoft": "майкрософт", "amazon": "амазон", "facebook": "фейсбук",
    "instagram": "инстаграм", "twitter": "твиттер", "github": "гитхаб",
    "docker": "докер", "python": "пайтон", "javascript": "джаваскрипт",
    "java": "джава", "email": "имейл", "e-mail": "имейл", "online": "онлайн",
    "offline": "офлайн", "wi-fi": "вай-фай", "wifi": "вай-фай", "bluetooth": "блютус",
    "ok": "окей", "okay": "окей", "hello": "хэллоу", "web": "веб", "chat": "чат",
    "open": "опен", "office": "офис", "word": "ворд", "excel": "эксель",
    "smart": "смарт", "start": "старт", "stop": "стоп", "online-": "онлайн-",
    "the": "зе", "and": "энд", "of": "оф", "to": "ту", "is": "из",
}

_ROMAN = re.compile(r"^(?=[MDCLXVI]+$)M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_ROMAN_VALUES = {"M": 1000, "D": 500, "C": 100, "L": 50, "X": 10, "V": 5, "I": 1}
# Слова после римской цифры и падеж порядкового числительного.
_ROMAN_AFTER = {
    "век": "nom", "века": "gen", "веков": "gen", "веке": "prep",
    "том": "nom", "тома": "gen", "томе": "prep",
    "глава": "nom", "главы": "gen", "главе": "prep",
    "часть": "nom", "части": "gen", "съезд": "nom", "съезда": "gen", "съезде": "prep",
    "тысячелетие": "neut", "тысячелетия": "gen",
}

_WORD = re.compile(r"(?<![\w\[])([A-Za-z][A-Za-z'’-]*[A-Za-z]|[A-Za-z])(\d*)(?![\w\]])")

# Правила транслитерации: сначала длинные сочетания.
_RULES = [
    ("tion", "шн"), ("sion", "жн"), ("ture", "чер"), ("ough", "оу"), ("ight", "айт"),
    ("sch", "ск"), ("tch", "ч"), ("igh", "ай"), ("ph", "ф"), ("sh", "ш"), ("ch", "ч"),
    ("th", "т"), ("wh", "у"), ("kn", "н"), ("ck", "к"), ("qu", "кв"), ("oo", "у"),
    ("ee", "и"), ("ea", "и"), ("ai", "эй"), ("ay", "эй"), ("ey", "ей"), ("ou", "ау"),
    ("ow", "оу"), ("oa", "оу"), ("au", "о"), ("aw", "о"), ("er", "ер"), ("ir", "ир"),
    ("ur", "ер"), ("ng", "нг"), ("ll", "лл"), ("ss", "сс"), ("x", "кс"), ("j", "дж"),
    ("w", "в"), ("q", "к"), ("y", "и"),
]
_SINGLE = {
    "a": "а", "b": "б", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "х", "i": "и",
    "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "r": "р", "s": "с",
    "t": "т", "u": "у", "v": "в", "z": "з",
}
_VOWELS = "aeiouy"


def roman_value(token: str) -> int | None:
    if not token or not _ROMAN.match(token):
        return None
    total = 0
    for index, char in enumerate(token):
        value = _ROMAN_VALUES[char]
        following = _ROMAN_VALUES[token[index + 1]] if index + 1 < len(token) else 0
        total += -value if value < following else value
    return total


def spell(token: str) -> str:
    # Через пробел: с дефисом голос сливает буквы в одно слово.
    return " ".join(LETTERS[c] for c in token.lower() if c in LETTERS)


def transliterate(word: str) -> str:
    """Английское слово кириллицей по простым правилам."""
    low = word.lower()
    if low in KNOWN:
        return KNOWN[low]
    # Немая «e» на конце: «make» → «мейк» не выйдет, но «code» → «код».
    if len(low) > 3 and low.endswith("e") and low[-2] not in _VOWELS:
        low = low[:-1]
    out = []
    index = 0
    while index < len(low):
        rest = low[index:]
        if rest[0] in "'’-":
            out.append("-" if rest[0] == "-" else "")
            index += 1
            continue
        if rest[0] == "c":
            out.append("с" if rest[1:2] in ("e", "i", "y") else "к")
            index += 1
            continue
        if rest[0] == "y" and index == 0:
            out.append("й")
            index += 1
            continue
        if rest[0] == "e" and index == 0:
            out.append("э")
            index += 1
            continue
        for pattern, value in _RULES:
            if rest.startswith(pattern):
                out.append(value)
                index += len(pattern)
                break
        else:
            out.append(_SINGLE.get(rest[0], ""))
            index += 1
    return "".join(out)


def _camel_parts(word: str) -> list[str]:
    """OpenAI → Open, AI; iPhone → iPhone (известное слово целиком)."""
    if word.lower() in KNOWN:
        return [word]
    return re.findall(r"[A-Z]{2,}(?=[A-Z][a-z]|$|[^A-Za-z])|[A-Z]?[a-z]+|[A-Z]+", word) or [word]


def read_word(word: str) -> str:
    parts = []
    for part in _camel_parts(word):
        if part.lower() in KNOWN:
            parts.append(KNOWN[part.lower()])
        elif part.isupper() and len(part) <= 6:
            parts.append(spell(part))
        else:
            parts.append(transliterate(part))
    return " ".join(p for p in parts if p)


def read_latin(text: str) -> str:
    """Заменить латиницу кириллицей. Цифры после букв остаются: «MP3» → «эм-пи 3»."""
    if not re.search(r"[A-Za-z]", text):
        return text

    def replace(match: re.Match[str]) -> str:
        word, digits = match.group(1), match.group(2)
        value = roman_value(word) if not digits else None
        if value:
            after = re.match(r"\s+([а-яё]+)", text[match.end():])
            before = re.search(r"([А-ЯЁ][а-яё]+)\s+$", text[: match.start()])
            case = _ROMAN_AFTER.get(after.group(1).lower()) if after else None
            # «Пётр I», «Николай II»: после имени — только номера из I, V, X до 30.
            if case is None and before and set(word) <= set("IVX") and value <= 30:
                case = "nom"
            if case:
                return ordinal(value, case) or word
        spoken = read_word(word)
        return f"{spoken} {digits}" if digits else spoken

    return _WORD.sub(replace, text)
