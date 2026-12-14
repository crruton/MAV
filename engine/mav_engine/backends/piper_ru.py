"""Бэкенд piper-ru: голоса Piper (VITS) через piper-tts, без torch.

piper-tts даёт фонемизатор espeak-ng и принимает фонемы на вход. Поэтому
ударения и словарь работают на уровне фонем (ADR-0012).

Замер 17.11.2026, 4 ядра: RTF 0.03 на голосе «Денис».
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import unicodedata

import numpy as np

from .. import models, stress
from ..config import settings
from .base import BaseBackend, Voice

log = logging.getLogger("mav_engine.piper")

_BLOCK = re.compile(r"(\[\[.*?\]\])")
_PUNCT = ".,!?;:"
_LEAD = re.compile(r"^[\s.,!?;:…—–-]*")


class PiperRuBackend(BaseBackend):
    name = "piper-ru"
    engine = "piper-ru"

    def __init__(self) -> None:
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()
        self._import_error: str | None = None

    def ready(self) -> bool:
        try:
            import onnxruntime  # noqa: F401
            import piper  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            self._import_error = str(exc)
            return False
        return True

    def install_hint(self) -> str:
        hint = "Установите движок заново: не найден пакет piper-tts."
        return f"{hint} Ошибка: {self._import_error}" if self._import_error else hint

    def voices(self) -> list[Voice]:
        return [
            Voice(spec.voice, spec.name, spec.gender, spec.description, engine=self.engine)
            for spec in models.CATALOG.values()
        ]

    def installed(self, voice: str) -> bool:
        return voice in models.CATALOG and models.model_dir(voice) is not None

    def sample_rate(self, voice: str) -> int:
        if self.installed(voice):
            return int(self._voice(voice).config.sample_rate)
        return 22050

    def preload(self, voice: str) -> None:
        if self.installed(voice):
            self._voice(voice)

    # --- модель ------------------------------------------------------------

    def _voice(self, voice: str):
        if voice not in models.CATALOG:
            raise ValueError(
                f"Неизвестный голос «{voice}». Доступны: {', '.join(models.CATALOG)}"
            )
        loaded = self._voices.get(voice)
        if loaded is not None:
            return loaded
        with self._lock:
            if voice in self._voices:
                return self._voices[voice]
            folder = models.model_dir(voice)
            if folder is None:
                raise models.ModelMissing(voice)

            import onnxruntime
            from piper import PiperVoice
            from piper.config import PiperConfig

            spec = models.CATALOG[voice]
            config = json.loads((folder / f"{spec.onnx}.json").read_text(encoding="utf-8"))
            options = onnxruntime.SessionOptions()
            # Потоки делятся между параллельными синтезами: без этого
            # несколько сессий дерутся за одни ядра.
            options.intra_op_num_threads = max(1, (os.cpu_count() or 2) // settings.workers)
            session = onnxruntime.InferenceSession(
                str(folder / spec.onnx), sess_options=options, providers=["CPUExecutionProvider"]
            )
            log.info("Загружен голос %s", voice)
            self._voices[voice] = PiperVoice(session=session, config=PiperConfig.from_dict(config))
            return self._voices[voice]

    def _phonemes(self, piper_voice, text: str) -> list[str]:
        """Фонемы фрагмента одной строкой.

        Слова с пометкой ударения заменяются фонемами с переставленным
        ударением, блоки `[[…]]` вставляются как есть, остальное фонемизирует
        espeak-ng. Склейка своя: piper теряет границу слова после блока.
        """
        for word in stress.stressed_words(text):
            sentences = piper_voice.phonemize(stress.strip(word))
            phonemes = [p for p in (sentences[0] if sentences else []) if p.strip()]
            text = text.replace(word, f"[[{''.join(stress.shift_stress(phonemes, word))}]]", 1)
        text = stress.strip(text)

        known = piper_voice.config.phoneme_id_map
        out: list[str] = []

        def space() -> None:
            if out and out[-1] != " ":
                out.append(" ")

        for part in _BLOCK.split(text):
            if not part:
                continue
            if part.startswith("[["):
                space()
                out.extend(unicodedata.normalize("NFD", part[2:-2].strip()))
                continue
            lead = _LEAD.match(part).group(0)
            out.extend(ch for ch in lead if ch in _PUNCT and ch in known)
            body = part[len(lead):]
            if body.strip():
                for sentence in piper_voice.phonemize(body):
                    space()
                    out.extend(sentence)
            elif lead:
                space()
        while out and out[0] == " ":
            out.pop(0)
        while out and out[-1] == " ":
            out.pop()
        return out

    def phonemize(self, text, voice):
        return ["".join(self._phonemes(self._voice(voice), text))]

    # --- синтез ------------------------------------------------------------

    def speak(
        self, text, voice, speed=1.0, expressiveness=None, rhythm=None,
        reference=None, reference_text=None,
    ):
        from piper import SynthesisConfig

        piper_voice = self._voice(voice)
        rate = piper_voice.config.sample_rate
        config = SynthesisConfig(
            length_scale=1.0 / max(speed, 0.1),
            noise_scale=expressiveness,
            noise_w_scale=rhythm,
        )
        phonemes = self._phonemes(piper_voice, text)
        if not [p for p in phonemes if p.strip() and p not in _PUNCT]:
            return np.zeros(0, dtype=np.float32), rate
        ids = piper_voice.phonemes_to_ids(phonemes)
        audio = np.asarray(piper_voice.phoneme_ids_to_audio(ids, config), dtype=np.float32)
        return audio.reshape(-1), rate
