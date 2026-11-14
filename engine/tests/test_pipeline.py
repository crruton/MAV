"""Тесты конвейера подготовки текста."""

from __future__ import annotations

from mav_engine.text.pipeline import prepare


class TestPipeline:
    def test_returns_segments(self):
        result = prepare("Привет. Как дела?")
        assert len(result.segments) == 2

    def test_normalized_differs_from_original(self):
        result = prepare("Встреча в 14:30")
        assert result.normalized != result.original
        assert "четырнадцать" in result.normalized

    def test_accent_flag_is_bool(self):
        result = prepare("Привет")
        assert isinstance(result.accent_applied, bool)

    def test_works_without_accent(self):
        result = prepare("Привет", use_accent=False)
        assert result.accent_applied is False
        assert result.segments

    def test_empty_text(self):
        result = prepare("")
        assert result.segments == []

    def test_numbers_normalized(self):
        result = prepare("Купи 2 книги и 5 ручек")
        assert "две книги" in result.normalized
        assert "пять ручек" in result.normalized
