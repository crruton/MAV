"""Ударения, словарь, SSML, подготовка текста."""

from __future__ import annotations

import pytest

from mav_engine import dictionary, ssml, stress
from mav_engine.text.pipeline import prepare


class TestStressMarks:
    def test_plus_becomes_acute(self):
        assert stress.to_acute("зам+ок") == "замо́к"
        assert stress.to_acute("З+амок") == "За́мок"

    def test_math_plus_untouched(self):
        assert stress.to_acute("2+2") == "2+2"

    def test_roundtrip_for_display(self):
        assert stress.to_plus(stress.to_acute("зам+ок")) == "зам+ок"

    def test_stressed_index(self):
        assert stress.stressed_index(stress.to_acute("молок+о")) == 2
        assert stress.stressed_index("молоко") is None

    @pytest.mark.parametrize(
        "phonemes, word, expected",
        [
            ("zamˈok", "з+амок", "zˈamʌk"),
            ("zˈamʌk", "зам+ок", "zʌmˈok"),
            ("mʌɭʌkˈo", "м+олоко", "mˈoɭʌkʌ"),
        ],
    )
    def test_shift_stress(self, phonemes, word, expected):
        assert "".join(stress.shift_stress(list(phonemes), stress.to_acute(word))) == expected

    def test_shift_without_mark_keeps_phonemes(self):
        assert stress.shift_stress(list("zamˈok"), "замок") == list("zamˈok")


class TestPipelineStress:
    def test_plus_survives_normalization(self):
        segments = prepare("На двери висел зам+ок. Итого 2+2 = 4.").segments
        assert "замо́к" in segments[0]
        assert "плюс" in segments[1]

    def test_phoneme_blocks_survive(self):
        segments = prepare("Это [[ˈajtʲi]] в 2026 году.").segments
        assert "[[ˈajtʲi]]" in segments[0]
        assert "двадцать шестом" in segments[0]


class TestDictionary:
    @pytest.fixture(autouse=True)
    def clean(self):
        dictionary.save([])
        yield
        dictionary.save([])

    def test_replacement_whole_word_case_insensitive(self):
        dictionary.save([dictionary.Entry(word="IT", say="ай-ти")])
        assert dictionary.apply("Отдел it и IT-шники, а не ITEM") == "Отдел ай-ти и ай-ти-шники, а не ITEM"

    def test_case_sensitive(self):
        dictionary.save([dictionary.Entry(word="Мир", say="МИР-станция", case_sensitive=True)])
        assert dictionary.apply("Мир и мир") == "МИР-станция и мир"

    def test_longest_first_and_no_chaining(self):
        dictionary.save([
            dictionary.Entry(word="Санкт", say="свят"),
            dictionary.Entry(word="Санкт-Петербург", say="Питер"),
            dictionary.Entry(word="Питер", say="НЕТ"),
        ])
        assert dictionary.apply("Санкт-Петербург") == "Питер"

    def test_stress_from_dictionary_reaches_segments(self):
        dictionary.save([dictionary.Entry(word="замок", say="зам+ок")])
        assert "замо́к" in prepare("Старый замок.").segments[0]

    def test_duplicate_words_last_wins(self):
        saved = dictionary.save([
            dictionary.Entry(word="кот", say="кошак"),
            dictionary.Entry(word="Кот", say="котэ"),
        ])
        assert [e.say for e in saved] == ["котэ"]

    def test_voice_specific_entries(self):
        dictionary.save([
            dictionary.Entry(word="замок", say="з+амок"),
            dictionary.Entry(word="замок", say="зам+ок", voices=["dima"]),
        ])
        assert dictionary.apply("замок") == "з+амок"
        assert dictionary.apply("замок", ("sveta",)) == "з+амок"
        # Запись для голоса важнее общей.
        assert dictionary.apply("замок", ("dima",)) == "зам+ок"
        # Голос на основе dima получает его запись.
        assert dictionary.apply("замок", ("custom:0123456789ab", "dima")) == "зам+ок"

    def test_same_word_for_different_voices_kept(self):
        saved = dictionary.save([
            dictionary.Entry(word="кот", say="кошак", voices=["dima"]),
            dictionary.Entry(word="кот", say="котэ"),
        ])
        assert len(saved) == 2

    def test_empty_values_rejected(self):
        with pytest.raises(ValueError):
            dictionary.Entry(word=" ", say="x")


class TestSsml:
    def test_breaks_sub_prosody_phoneme(self):
        parts = ssml.parse(
            '<speak>Раз.<break time="500ms"/>Это <sub alias="эм-а-вэ">MAV</sub>, '
            '<prosody rate="slow">медленно</prosody> и <phoneme ph="zˈamʌk">замок</phoneme>.</speak>'
        )
        kinds = [type(p).__name__ for p in parts]
        assert kinds == ["Speech", "Pause", "Speech", "Speech", "Speech"]
        assert parts[1].ms == 500
        assert "эм-а-вэ" in parts[2].text
        assert parts[3].rate == pytest.approx(0.8)
        assert "[[zˈamʌk]]" in parts[4].text

    def test_strength_and_seconds(self):
        parts = ssml.parse('<speak>А<break strength="strong"/>Б<break time="1.5s"/>В</speak>')
        assert [p.ms for p in parts if isinstance(p, ssml.Pause)] == [700, 1500]

    @pytest.mark.parametrize(
        "bad",
        [
            "<speak>не закрыт",
            '<!DOCTYPE x [<!ENTITY a "b">]><speak>&a;</speak>',
            '<speak><break time="soon"/></speak>',
        ],
    )
    def test_invalid_rejected(self, bad):
        with pytest.raises(ssml.SsmlError):
            ssml.parse(bad)


class TestLatin:
    @pytest.mark.parametrize(
        "source, expected",
        [
            ("API", "эй пи ай"),
            ("OpenAI", "опен эй ай"),
            ("iPhone", "айфон"),
            ("Docker", "докер"),
            ("script", "скрипт"),
            ("Mix", "микс"),
        ],
    )
    def test_words(self, source, expected):
        from mav_engine.text.latin import read_latin

        assert read_latin(source) == expected

    @pytest.mark.parametrize(
        "source, expected",
        [
            ("В XIX веке", "В девятнадцатом веке"),
            ("XX век", "двадцатый век"),
            ("Пётр I и Николай II", "Пётр первый и Николай второй"),
            ("Канал DC", "Канал ди си"),
        ],
    )
    def test_roman_numerals_only_in_context(self, source, expected):
        from mav_engine.text.latin import read_latin

        assert read_latin(source) == expected

    def test_digits_after_letters_left_for_numbers(self):
        assert "эм пи три" in prepare("Плеер MP3.").segments[0]

    def test_dictionary_wins_over_latin(self):
        dictionary.save([dictionary.Entry(word="MAV", say="мав")])
        try:
            assert prepare("MAV").segments == ["мав"]
        finally:
            dictionary.save([])

    def test_phoneme_blocks_untouched(self):
        assert "[[ˈajtʲi]]" in prepare("Это [[ˈajtʲi]].").segments[0]
