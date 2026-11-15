"""Нормализация русского текста перед синтезом.

Задача: превратить письменный текст в то, что человек прочитал бы вслух.
Числа, даты, время, деньги, сокращения, единицы измерения, буква ё.

Модуль намеренно без внешних зависимостей: работает всегда, даже если
модели не установлены.
"""

from __future__ import annotations

import re

# --- Числительные -----------------------------------------------------------

_UNITS_M = [
    "", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
]
_UNITS_F = [
    "", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
]
_TENS = [
    "", "", "двадцать", "тридцать", "сорок", "пятьдесят",
    "шестьдесят", "семьдесят", "восемьдесят", "девяносто",
]
_HUNDREDS = [
    "", "сто", "двести", "триста", "четыреста", "пятьсот",
    "шестьсот", "семьсот", "восемьсот", "девятьсот",
]

# Порядок важен: от большего к меньшему.
_SCALES = [
    (10**9, ("миллиард", "миллиарда", "миллиардов"), "m"),
    (10**6, ("миллион", "миллиона", "миллионов"), "m"),
    (10**3, ("тысяча", "тысячи", "тысяч"), "f"),
]


def _plural_index(n: int) -> int:
    """0 — один, 1 — два, 2 — пять. Для согласования существительных."""
    n = abs(n) % 100
    if 11 <= n <= 19:
        return 2
    n %= 10
    if n == 1:
        return 0
    if 2 <= n <= 4:
        return 1
    return 2


def _triple_to_words(n: int, gender: str) -> list[str]:
    """Число от 1 до 999 в словах. gender: 'm' или 'f'."""
    words: list[str] = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        words.append(_HUNDREDS[hundreds])
    if rest < 20:
        if rest:
            words.append((_UNITS_F if gender == "f" else _UNITS_M)[rest])
    else:
        tens, unit = divmod(rest, 10)
        words.append(_TENS[tens])
        if unit:
            words.append((_UNITS_F if gender == "f" else _UNITS_M)[unit])
    return words


def num_to_words(n: int, gender: str = "m") -> str:
    """Целое число в русских словах. Поддерживает 0 и отрицательные."""
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + num_to_words(-n, gender)

    words: list[str] = []
    remainder = n
    for value, forms, scale_gender in _SCALES:
        if remainder >= value:
            count, remainder = divmod(remainder, value)
            words.extend(_triple_to_words(count, scale_gender))
            words.append(forms[_plural_index(count)])
    if remainder:
        words.extend(_triple_to_words(remainder, gender))
    return " ".join(words)


def _num_phrase(n: int, forms: tuple[str, str, str], gender: str = "m") -> str:
    """Число + существительное в правильной форме: 1 книга, 2 книги, 5 книг."""
    return f"{num_to_words(n, gender)} {forms[_plural_index(n)]}"


# --- Склонение единиц -------------------------------------------------------

_UNIT_FORMS: dict[str, tuple[str, str, str]] = {
    "руб": ("рубль", "рубля", "рублей"),
    "коп": ("копейка", "копейки", "копеек"),
    "доллар": ("доллар", "доллара", "долларов"),
    "евро": ("евро", "евро", "евро"),
    "процент": ("процент", "процента", "процентов"),
    "градус": ("градус", "градуса", "градусов"),
    "метр": ("метр", "метра", "метров"),
    "километр": ("километр", "километра", "километров"),
    "сантиметр": ("сантиметр", "сантиметра", "сантиметров"),
    "миллиметр": ("миллиметр", "миллиметра", "миллиметров"),
    "килограмм": ("килограмм", "килограмма", "килограммов"),
    "грамм": ("грамм", "грамма", "граммов"),
    "тонна": ("тонна", "тонны", "тонн"),
    "литр": ("литр", "литра", "литров"),
    "минута": ("минута", "минуты", "минут"),
    "секунда": ("секунда", "секунды", "секунд"),
    "час": ("час", "часа", "часов"),
    "день": ("день", "дня", "дней"),
    "год": ("год", "года", "лет"),
    "месяц": ("месяц", "месяца", "месяцев"),
    "неделя": ("неделя", "недели", "недель"),
    "книга": ("книга", "книги", "книг"),
    "файл": ("файл", "файла", "файлов"),
    "страница": ("страница", "страницы", "страниц"),
    "слово": ("слово", "слова", "слов"),
    "символ": ("символ", "символа", "символов"),
    "раз": ("раз", "раза", "раз"),
    "человек": ("человек", "человека", "человек"),
}

# Род существительного для числительных: одна книга, но один файл.
_FEMININE = {
    "тонна", "минута", "секунда", "неделя", "книга", "страница", "тысяча",
}


def _gender_of(unit_key: str) -> str:
    return "f" if unit_key in _FEMININE else "m"


# --- Сокращения -------------------------------------------------------------

_ABBREV: dict[str, str] = {
    "т.д.": "так далее",
    "т.п.": "тому подобное",
    "т.е.": "то есть",
    "т.к.": "так как",
    "др.": "другие",
    "проч.": "прочее",
    "напр.": "например",
    "см.": "смотри",
    "г.": "год",
    "гг.": "годы",
    "в.": "век",
    "вв.": "века",
    "ул.": "улица",
    "д.": "дом",
    "кв.": "квартира",
    "стр.": "страница",
    "рис.": "рисунок",
    "табл.": "таблица",
    "им.": "имени",
    "проф.": "профессор",
    "доц.": "доцент",
    "акад.": "академик",
    "тыс.": "тысяч",
    "млн": "миллионов",
    "млрд": "миллиардов",
    "руб.": "рублей",
    "коп.": "копеек",
    "ед.": "единиц",
    "шт.": "штук",
    "мин.": "минут",
    "сек.": "секунд",
    "ч.": "часов",
}

# Символы, которые надо произносить словами.
_SYMBOLS: dict[str, str] = {
    "№": "номер",
    "§": "параграф",
    "&": "и",
    "+": "плюс",
    "=": "равно",
    "%": "процентов",
    "°": "градусов",
    "€": "евро",
    "$": "долларов",
    "₽": "рублей",
    "—": ", ",
    "–": ", ",
    "«": "",
    "»": "",
    "“": "",
    "”": "",
    '"': "",
}

_MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

# --- Основные замены --------------------------------------------------------

_RE_DATE_NUM = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](\d{2,4})\b")
_RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_RE_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")

# Группа тысяч: «1 000 000». Пробел внутри числа допустим только перед
# тройкой цифр, иначе регулярка съест пробел между числом и словом.
_THOUSANDS = r"\d+(?:[ \u00a0]\d{3})*"

# \b после символа валюты не работает: ₽ и $ не словесные символы.
_RE_MONEY = re.compile(
    rf"\b({_THOUSANDS})\s*(₽|руб\.?|р\.|рублей|долларов|евро|\$|€)",
    re.I,
)
_RE_PERCENT = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*%")
_RE_NUMBER_UNIT = re.compile(
    rf"\b({_THOUSANDS})\s*(км|м|см|мм|кг|гр|т|л|мл|ч|мин|сек|шт|ед)\b\.?",
    re.I,
)
_RE_NUMBER = re.compile(rf"\b{_THOUSANDS}\b")
_RE_DECIMAL = re.compile(r"\b(\d+)[.,](\d+)\b")

# Маркеры для фрагментов, которые нельзя трогать. Приватная область Unicode:
# такие символы не попадают ни в \d, ни в кириллические классы.
_PROTECT_BASE = 0xE000


# --- Порядковые числительные ------------------------------------------------

# Именительный падеж, мужской род. Остальные формы строятся по окончанию.
_ORD_UNITS = [
    "", "первый", "второй", "третий", "четвёртый", "пятый", "шестой", "седьмой",
    "восьмой", "девятый", "десятый", "одиннадцатый", "двенадцатый",
    "тринадцатый", "четырнадцатый", "пятнадцатый", "шестнадцатый",
    "семнадцатый", "восемнадцатый", "девятнадцатый",
]
_ORD_TENS = [
    "", "", "двадцатый", "тридцатый", "сороковой", "пятидесятый",
    "шестидесятый", "семидесятый", "восьмидесятый", "девяностый",
]
_ORD_HUNDREDS = [
    "", "сотый", "двухсотый", "трёхсотый", "четырёхсотый", "пятисотый",
    "шестисотый", "семисотый", "восьмисотый", "девятисотый",
]
_ORD_THOUSANDS = {1: "тысячный", 2: "двухтысячный", 3: "трёхтысячный"}

# Окончания по падежам: gen — «первого», prep — «первом», neut — «первое».
_ORD_ENDINGS = {"nom": None, "gen": "ого", "prep": "ом", "neut": "ое"}
_ORD_THIRD = {"gen": "третьего", "prep": "третьем", "neut": "третье"}


def _ord_case(word: str, case: str) -> str:
    if case == "nom":
        return word
    if word == "третий":
        return _ORD_THIRD[case]
    return word[:-2] + _ORD_ENDINGS[case]


def ordinal(n: int, case: str = "nom") -> str | None:
    """Порядковое числительное: 2026, gen → «две тысячи двадцать шестого».

    Склоняется только последнее слово. None — число не поддержано.
    """
    if not 0 < n < 10000:
        return None
    thousands, rest = divmod(n, 1000)
    if rest == 0:
        word = _ORD_THOUSANDS.get(thousands)
        return _ord_case(word, case) if word else None

    hundreds, tail = divmod(rest, 100)
    if tail == 0:
        last, head = _ORD_HUNDREDS[hundreds], thousands * 1000
    elif tail < 20:
        last, head = _ORD_UNITS[tail], n - tail
    elif tail % 10 == 0:
        last, head = _ORD_TENS[tail // 10], n - tail
    else:
        last, head = _ORD_UNITS[tail % 10], n - tail % 10

    prefix = num_to_words(head, "m") if head else ""
    # В годах говорят «тысяча девятьсот», а не «одна тысяча девятьсот».
    if prefix.startswith("одна тысяча"):
        prefix = prefix[len("одна "):]
    return f"{prefix} {_ord_case(last, case)}".strip()


def _year_words(year: int, case: str = "gen") -> str:
    return ordinal(year, case) or num_to_words(year, "m")


def _fix_year(year: str) -> int:
    if len(year) == 2:
        year = "20" + year if int(year) < 50 else "19" + year
    return int(year)


def _date_words(d: int, m: int, y: int | None) -> str | None:
    """Дата в родительном падеже: «четырнадцатого ноября … шестого года»."""
    if not (1 <= d <= 31 and 1 <= m <= 12):
        return None
    text = f"{ordinal(d, 'gen')} {_MONTHS_GEN[m - 1]}"
    return f"{text} {_year_words(y)} года" if y else text


def _expand_date_num(match: re.Match[str]) -> str | None:
    return _date_words(
        int(match.group(1)), int(match.group(2)), _fix_year(match.group(3))
    )


def _expand_date_iso(match: re.Match[str]) -> str | None:
    return _date_words(int(match.group(3)), int(match.group(2)), int(match.group(1)))


_MONTH_ALT = "|".join(_MONTHS_GEN)
# «с 1 по 23 марта»: первое число в родительном, второе в среднем роде.
_RE_DATE_RANGE = re.compile(
    rf"\b([Сс])\s+(\d{{1,2}})\s+по\s+(\d{{1,2}})\s+({_MONTH_ALT})\b"
)
# «3 января», «3 января 2025», «3 января 2025 года», «3 января 2025 г.»
_RE_DATE_TEXT = re.compile(
    rf"\b(\d{{1,2}})\s+({_MONTH_ALT})(?:\s+(\d{{4}})(?:\s*(?:года|г\.))?)?(?![\wа-яё])"
)
# «2025 год», «2025 года», «2025 году», «в 2025 г.»
_RE_YEAR = re.compile(r"\b(\d{4})\s*(годах|годы|годов|году|года|годом|год|гг\.|г\.)")
_YEAR_CASE = {"год": "nom", "года": "gen", "году": "prep", "г.": "gen"}


def _expand_date_range(match: re.Match[str]) -> str | None:
    first, second = int(match.group(2)), int(match.group(3))
    if not (1 <= first <= 31 and 1 <= second <= 31):
        return None
    return (
        f"{match.group(1)} {ordinal(first, 'gen')} по "
        f"{ordinal(second, 'neut')} {match.group(4)}"
    )


def _expand_date_text(match: re.Match[str]) -> str | None:
    month = _MONTHS_GEN.index(match.group(2)) + 1
    year = int(match.group(3)) if match.group(3) else None
    return _date_words(int(match.group(1)), month, year)


def _expand_year(match: re.Match[str]) -> str | None:
    year, word = int(match.group(1)), match.group(2)
    case = _YEAR_CASE.get(word)
    # Множественное число («1990 годах») оставляем как есть: форм слишком много.
    if case is None or not 1000 <= year <= 2999:
        return None
    words = ordinal(year, case)
    if words is None:
        return None
    return f"{words} {'года' if word == 'г.' else word}"


def _expand_time(match: re.Match[str]) -> str | None:
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        return None
    parts = [_num_phrase(hours, _UNIT_FORMS["час"])]
    if minutes:
        parts.append(_num_phrase(minutes, _UNIT_FORMS["минута"], "f"))
    if match.group(3):
        seconds = int(match.group(3))
        if seconds:
            parts.append(_num_phrase(seconds, _UNIT_FORMS["секунда"], "f"))
    return " ".join(parts)


def _expand_money(match: re.Match[str]) -> str | None:
    raw = match.group(1).replace(" ", "").replace("\u00a0", "")
    unit = match.group(2).lower()
    try:
        value = int(raw)
    except ValueError:
        return None
    if unit in ("₽", "руб", "руб.", "р.", "рублей"):
        return _num_phrase(value, _UNIT_FORMS["руб"])
    if unit in ("$", "долларов"):
        return _num_phrase(value, _UNIT_FORMS["доллар"])
    return _num_phrase(value, _UNIT_FORMS["евро"])


def _expand_percent(match: re.Match[str]) -> str | None:
    raw = match.group(1).replace(",", ".")
    if "." in raw:
        whole, frac = raw.split(".", 1)
        return (
            f"{num_to_words(int(whole))} целых "
            f"{num_to_words(int(frac), 'f')} {_UNIT_FORMS['процент'][_plural_index(int(frac))]}"
        )
    return _num_phrase(int(raw), _UNIT_FORMS["процент"])


# «г» намеренно отсутствует: «2024 г.» — это год, а не граммы.
_UNIT_MAP = {
    "км": "километр", "м": "метр", "см": "сантиметр", "мм": "миллиметр",
    "кг": "килограмм", "гр": "грамм", "т": "тонна", "л": "литр", "мл": "литр",
    "ч": "час", "мин": "минута", "сек": "секунда", "шт": "раз", "ед": "раз",
}

# Все падежные формы существительных → ключ. Нужно, чтобы «2 книги»
# превращалось в «две книги», а не в «два книги».
_NOUN_FORMS: dict[str, str] = {}
for _key, _forms in _UNIT_FORMS.items():
    for _form in _forms:
        _NOUN_FORMS.setdefault(_form, _key)

_NOUN_ALTERNATION = "|".join(
    re.escape(form) for form in sorted(_NOUN_FORMS, key=len, reverse=True)
)

# Число + существительное в любом падеже.
_RE_NUMBER_NOUN = re.compile(
    rf"\b({_THOUSANDS})\s+({_NOUN_ALTERNATION})\b",
    re.IGNORECASE,
)


def _expand_number_unit(match: re.Match[str]) -> str | None:
    raw = match.group(1).replace(" ", "").replace("\u00a0", "")
    unit = match.group(2).lower()
    key = _UNIT_MAP.get(unit)
    if not key:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return _num_phrase(value, _UNIT_FORMS[key], _gender_of(key))


def _expand_number_noun(match: re.Match[str]) -> str | None:
    """Число + существительное: «2 книги» → «две книги»."""
    raw = match.group(1).replace(" ", "").replace("\u00a0", "")
    noun = match.group(2).lower()
    key = _NOUN_FORMS.get(noun)
    if not key:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return _num_phrase(value, _UNIT_FORMS[key], _gender_of(key))


def _expand_decimal(match: re.Match[str]) -> str | None:
    whole, frac = match.group(1), match.group(2)
    return f"{num_to_words(int(whole))} целых {num_to_words(int(frac), 'f')}"


def _expand_plain_number(match: re.Match[str]) -> str | None:
    raw = match.group(0).replace(" ", "").replace("\u00a0", "")
    try:
        return num_to_words(int(raw))
    except ValueError:
        return None


def normalize(text: str) -> str:
    """Привести текст к произносимой форме."""
    if not text:
        return ""

    result = text.replace("\u00a0", " ").replace("\t", " ")

    # Фрагменты, которые нельзя трогать, заменяются маркерами приватной
    # области Unicode. Маркер не является ни цифрой, ни словесным символом,
    # поэтому регулярки ниже его не задевают.
    protected: list[str] = []

    def protect(value: str) -> str:
        protected.append(value)
        return chr(_PROTECT_BASE + len(protected) - 1)

    def sub_or_protect(pattern: re.Pattern[str], func, source: str) -> str:
        """Заменить по шаблону. Если func вернул None — защитить как есть."""

        def wrapper(match: re.Match[str]) -> str:
            value = func(match)
            return protect(match.group(0)) if value is None else value

        return pattern.sub(wrapper, source)

    # Порядок важен: сначала составные шаблоны, потом одиночные числа.
    result = sub_or_protect(_RE_DATE_ISO, _expand_date_iso, result)
    # «01.05.1990 г.»: слово «года» уже есть в раскрытой дате.
    result = re.sub(r"(\d[./]\d{2,4})\s*(?:года|г\.)", r"\1", result)
    result = sub_or_protect(_RE_DATE_NUM, _expand_date_num, result)
    result = sub_or_protect(_RE_DATE_RANGE, _expand_date_range, result)
    result = sub_or_protect(_RE_DATE_TEXT, _expand_date_text, result)
    result = sub_or_protect(_RE_YEAR, _expand_year, result)
    result = sub_or_protect(_RE_TIME, _expand_time, result)
    result = sub_or_protect(_RE_MONEY, _expand_money, result)
    result = sub_or_protect(_RE_PERCENT, _expand_percent, result)
    result = sub_or_protect(_RE_NUMBER_UNIT, _expand_number_unit, result)
    result = sub_or_protect(_RE_NUMBER_NOUN, _expand_number_noun, result)
    result = sub_or_protect(_RE_DECIMAL, _expand_decimal, result)

    # Сокращения: регистр сохраняем, поэтому идём по словарю вручную.
    for short, full in _ABBREV.items():
        pattern = re.compile(r"(?<![\wа-яё])" + re.escape(short), re.IGNORECASE)
        result = pattern.sub(full, result)

    for symbol, word in _SYMBOLS.items():
        result = result.replace(symbol, f" {word} " if word else "")

    result = sub_or_protect(_RE_NUMBER, _expand_plain_number, result)

    # Возвращаем защищённые фрагменты.
    for index, value in enumerate(protected):
        result = result.replace(chr(_PROTECT_BASE + index), value)

    # Пробелы и пунктуация. Пробел ставится только перед словом: иначе
    # «01.45.2024» превращается в «01. 45. 2024».
    result = re.sub(r"[ \t]+", " ", result)
    result = re.sub(r"\s+([,.;:!?])", r"\1", result)
    result = re.sub(r"([,.;:!?])(?=[А-Яа-яЁёA-Za-z«\"(])", r"\1 ", result)
    result = re.sub(r"\s{2,}", " ", result)
    return result.strip()


def restore_yo(text: str) -> str:
    """Восстановить ё в частых словах.

    Полноценное восстановление требует словаря. Здесь — частотный список,
    который закрывает большинство случаев в обычном тексте.
    """
    pairs = {
        "все": "всё", "еще": "ещё", "ее": "её", "них": "них",
        "чем": "чём", "нем": "нём", "нем": "нём", "трех": "трёх",
        "четырех": "четырёх", "пяти": "пяти", "идет": "идёт",
        "живет": "живёт", "поет": "поёт", "дает": "даёт",
        "берет": "берёт", "зовет": "зовёт", "несет": "несёт",
        "ведет": "ведёт", "найдет": "найдёт", "придет": "придёт",
        "пойдет": "пойдёт", "начнет": "начнёт", "поймет": "поймёт",
        "зеленый": "зелёный", "черный": "чёрный", "желтый": "жёлтый",
        "тяжелый": "тяжёлый", "теплый": "тёплый", "светлый": "светлый",
        "темный": "тёмный", "добрый": "добрый", "новый": "новый",
    }
    # Заменяем только целые слова, сохраняя регистр первой буквы.
    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        lower = word.lower()
        target = pairs.get(lower)
        if not target:
            return word
        if word[0].isupper():
            return target[0].upper() + target[1:]
        return target

    return re.sub(r"[А-Яа-яЁё]+", repl, text)
