"""Тесты разбиения текста на сегменты."""

from __future__ import annotations

from mav_engine.text.split import split


class TestSplit:
    def test_single_sentence(self):
        assert split("Привет, мир.") == ["Привет, мир."]

    def test_two_sentences(self):
        result = split("Привет. Как дела?")
        assert len(result) == 2
        assert result[0] == "Привет."
        assert result[1] == "Как дела?"

    def test_three_sentences(self):
        result = split("Раз. Два! Три?")
        assert len(result) == 3

    def test_empty(self):
        assert split("") == []

    def test_whitespace_only(self):
        assert split("   ") == []

    def test_abbreviation_not_split(self):
        # «т.д.» не должно разрывать предложение.
        result = split("Яблоки, груши и т.д. Всё вкусно.")
        assert len(result) == 2
        assert "т.д." in result[0]

    def test_initial_not_split(self):
        result = split("Это А. С. Пушкин написал. Потом был век.")
        assert len(result) == 2

    def test_long_sentence_split_by_comma(self):
        text = "Это очень длинное предложение, " * 20 + "конец."
        result = split(text, limit=100)
        assert len(result) > 1
        for segment in result:
            assert len(segment) <= 100

    def test_long_sentence_without_punctuation(self):
        text = " ".join(["слово"] * 100)
        result = split(text, limit=50)
        assert len(result) > 1
        for segment in result:
            assert len(segment) <= 50

    def test_no_empty_segments(self):
        result = split("Привет.  . Пока.")
        assert all(s.strip() for s in result)

    def test_ellipsis(self):
        result = split("Думаю... Наверное, да.")
        assert len(result) == 2
