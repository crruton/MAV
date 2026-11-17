"""Проверки на настоящей модели piper-ru.

Запускаются, если голос «Денис» лежит в папке из MAV_TEST_MODEL_DIR
(архив vits-piper-ru_RU-denis-medium распакован внутрь). В CI пропускаются.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

MODEL_DIR = os.environ.get("MAV_TEST_MODEL_DIR", "")
pytestmark = pytest.mark.skipif(
    not (MODEL_DIR and (Path(MODEL_DIR) / "vits-piper-ru_RU-denis-medium").is_dir()),
    reason="нет модели: задайте MAV_TEST_MODEL_DIR",
)


@pytest.fixture(scope="module")
def piper(monkeypatch_module=None):
    os.environ["MAV_BUNDLED_MODEL_DIR"] = MODEL_DIR
    from mav_engine.backends.piper_ru import PiperRuBackend

    return PiperRuBackend()


def test_stress_moves_in_phonemes(piper):
    from mav_engine import stress

    first = piper.phonemize(stress.to_acute("з+амок"), "denis")[0]
    second = piper.phonemize(stress.to_acute("зам+ок"), "denis")[0]
    assert first.index("ˈ") < second.index("ˈ")


def test_word_boundary_after_phoneme_block(piper):
    from mav_engine import stress

    text = piper.phonemize(stress.to_acute("Старый з+амок. На двери"), "denis")[0]
    assert "ʌk. n" in text


def test_parameters_change_audio(piper):
    plain, rate = piper.speak("Проверка параметров.", "denis", expressiveness=0, rhythm=0)
    slow, _ = piper.speak("Проверка параметров.", "denis", speed=0.5, expressiveness=0, rhythm=0)
    assert rate == 22050
    assert len(slow) > len(plain) * 1.6
    assert np.abs(plain).max() > 0.05
