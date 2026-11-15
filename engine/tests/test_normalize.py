"""Тесты нормализации русского текста."""

from __future__ import annotations

import pytest

from mav_engine.text.normalize import num_to_words, normalize, restore_yo


class TestNumbers:
    def test_zero(self):
        assert num_to_words(0) == "ноль"

    def test_units(self):
        assert num_to_words(1) == "один"
        assert num_to_words(2) == "два"
        assert num_to_words(7) == "семь"

    def test_feminine(self):
        assert num_to_words(1, "f") == "одна"
        assert num_to_words(2, "f") == "две"

    def test_teens(self):
        assert num_to_words(11) == "одиннадцать"
        assert num_to_words(19) == "девятнадцать"

    def test_tens(self):
        assert num_to_words(20) == "двадцать"
        assert num_to_words(99) == "девяносто девять"

    def test_hundreds(self):
        assert num_to_words(100) == "сто"
        assert num_to_words(999) == "девятьсот девяносто девять"

    def test_thousands(self):
        assert num_to_words(1000) == "одна тысяча"
        assert num_to_words(2000) == "две тысячи"
        assert num_to_words(5000) == "пять тысяч"

    def test_millions(self):
        assert num_to_words(1_000_000) == "один миллион"
        assert num_to_words(2_000_000) == "два миллиона"
        assert num_to_words(5_000_000) == "пять миллионов"

    def test_negative(self):
        assert num_to_words(-5) == "минус пять"


class TestPluralAgreement:
    """Главная русская ловушка: 1 книга, 2 книги, 5 книг."""

    def test_one_book(self):
        assert "одна книга" in normalize("1 книга")

    def test_two_books(self):
        assert "две книги" in normalize("2 книги")

    def test_five_books(self):
        assert "пять книг" in normalize("5 книг")

    def test_eleven_books(self):
        # 11 — исключение: «одиннадцать книг», не «книга».
        assert "одиннадцать книг" in normalize("11 книг")

    def test_twenty_one_books(self):
        assert "двадцать одна книга" in normalize("21 книга")

    def test_masculine_file(self):
        assert "один файл" in normalize("1 файл")
        assert "два файла" in normalize("2 файла")


class TestDates:
    def test_dot_date(self):
        result = normalize("12.05.2024")
        assert "двенадцатого мая" in result
        assert "мая" in result
        assert "две тысячи двадцать четвёртого года" in result

    def test_iso_date(self):
        result = normalize("2024-03-08")
        assert "восьмого марта" in result
        assert "марта" in result

    def test_invalid_date_untouched(self):
        # 45-го месяца не бывает, оставляем как есть.
        assert "45" in normalize("01.45.2024")


class TestTime:
    def test_full_hour(self):
        assert normalize("14:00") == "четырнадцать часов"

    def test_hour_minute(self):
        result = normalize("14:30")
        assert "четырнадцать часов" in result
        assert "тридцать минут" in result

    def test_one_hour(self):
        assert "один час" in normalize("1:00")

    def test_one_minute(self):
        assert "одна минута" in normalize("14:01")


class TestMoney:
    def test_rubles(self):
        assert "пятьсот рублей" in normalize("500 руб.")

    def test_one_ruble(self):
        assert "один рубль" in normalize("1 ₽")

    def test_two_rubles(self):
        assert "два рубля" in normalize("2 ₽")

    def test_dollars(self):
        assert "сто долларов" in normalize("100 $")


class TestPercent:
    def test_integer(self):
        assert "пять процентов" in normalize("5%")

    def test_one_percent(self):
        assert "один процент" in normalize("1%")

    def test_decimal(self):
        result = normalize("12,5%")
        assert "двенадцать" in result
        assert "процент" in result


class TestUnits:
    def test_kilometers(self):
        assert "пять километров" in normalize("5 км")

    def test_one_kilometer(self):
        assert "один километр" in normalize("1 км")

    def test_kilograms(self):
        assert "два килограмма" in normalize("2 кг")


class TestAbbreviations:
    def test_td(self):
        assert "так далее" in normalize("и т.д.")

    def test_tp(self):
        assert "тому подобное" in normalize("и т.п.")

    def test_te(self):
        assert "то есть" in normalize("т.е. верно")

    def test_tk(self):
        assert "так как" in normalize("т.к. поздно")


class TestSymbols:
    def test_number_sign(self):
        assert "номер" in normalize("№ 5")

    def test_ampersand(self):
        assert " и " in normalize("Иванов & Петров")

    def test_quotes_removed(self):
        assert "«" not in normalize("«Привет»")


class TestYo:
    def test_vse(self):
        assert restore_yo("все пришли") == "всё пришли"

    def test_esche(self):
        assert restore_yo("еще раз") == "ещё раз"

    def test_capitalized(self):
        assert restore_yo("Еще раз") == "Ещё раз"

    def test_unknown_word_untouched(self):
        assert restore_yo("крокодил") == "крокодил"


class TestWhitespace:
    def test_collapse_spaces(self):
        assert "  " not in normalize("привет    мир")

    def test_strip(self):
        assert normalize("  привет  ") == "привет"

    def test_empty(self):
        assert normalize("") == ""

    def test_punctuation_spacing(self):
        assert normalize("привет ,мир") == "привет, мир"


class TestOrdinalDates:
    """Даты читаются порядковыми числительными, а не количественными."""

    @pytest.mark.parametrize(
        "source, expected",
        [
            ("14.11.2026", "четырнадцатого ноября две тысячи двадцать шестого года"),
            ("01.05.1990 г.", "первого мая тысяча девятьсот девяностого года"),
            ("2000-01-03", "третьего января двухтысячного года"),
            ("3 января 2025 года", "третьего января две тысячи двадцать пятого года"),
            ("Приеду 23 февраля.", "Приеду двадцать третьего февраля."),
            ("с 1 по 23 марта", "с первого по двадцать третье марта"),
            ("в 2025 году", "в две тысячи двадцать пятом году"),
            ("2010 год", "две тысячи десятый год"),
            ("до 1900 года", "до тысяча девятисотого года"),
            ("в 1812 г.", "в тысяча восемьсот двенадцатого года"),
        ],
    )
    def test_dates(self, source, expected):
        assert normalize(source) == expected

    def test_plural_years_untouched(self):
        assert "1990" in normalize("в 1990 годах")
