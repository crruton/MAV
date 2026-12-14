"""MOSS-TTS-Nano 0.1B (ADR-0016).

PyPI-пакета нет. Установка: клонировать OpenMOSS/MOSS-TTS-Nano и выполнить
`pip install -e .`. Синтез идёт через CLI `moss-tts-nano generate`. Точные
флаги CLI могут отличаться: если команда не сработала, используйте ONNX-режим
или внешний сервис.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ._optional import CatalogBackend, as_float32, plain

log = logging.getLogger("mav_engine.backends.moss")

REPO_URL = "https://github.com/OpenMOSS/MOSS-TTS-Nano"


def root() -> Path:
    explicit = os.environ.get("MAV_MOSS_DIR")
    return Path(explicit) if explicit else Path.home() / ".mav" / "engines" / "MOSS-TTS-Nano"


def executable() -> str:
    found = shutil.which("moss-tts-nano")
    if found:
        return found
    candidate = Path(sys.executable).parent / ("moss-tts-nano.exe" if os.name == "nt" else "moss-tts-nano")
    return str(candidate) if candidate.is_file() else ""


class MossBackend(CatalogBackend):
    engine = "moss-tts"
    name = "moss-tts"
    sample_rate_hz = 24000
    supports_cloning = True
    cloning_method = "reference-clone"
    needs_reference = True

    def _probe(self) -> None:
        if not root().is_dir():
            raise RuntimeError(
                f"Нет репозитория MOSS-TTS-Nano в {root()}. Установите вручную: {REPO_URL}"
            )
        if not executable():
            raise RuntimeError(
                "Команда moss-tts-nano не найдена. Выполните pip install -e . в репозитории."
            )

    def _speak(self, text, voice, speed, expressiveness, rhythm, reference, reference_text):
        exe = executable()
        if not exe:
            raise RuntimeError(self.install_hint())
        with tempfile.TemporaryDirectory(prefix="mav-moss-") as tmp:
            command = [
                exe,
                "generate",
                "--prompt-speech",
                reference,
                "--text",
                plain(text),
                "--output",
                str(Path(tmp) / "out.wav"),
            ]
            log.info("MOSS-TTS: %s", " ".join(command))
            done = subprocess.run(
                command, cwd=tmp, capture_output=True, text=True, timeout=900, check=False
            )
            out = Path(tmp) / "out.wav"
            if not out.is_file():
                # CLI мог сам выбрать имя файла — берём самый свежий wav.
                wavs = sorted(Path(tmp).glob("*.wav"), key=lambda p: p.stat().st_mtime)
                if wavs:
                    out = wavs[-1]
            if not out.is_file():
                detail = (done.stdout + "\n" + done.stderr).strip()[-800:]
                raise RuntimeError(f"MOSS-TTS не создал файл. Код {done.returncode}. {detail}")
            import soundfile as sf

            sound, rate = sf.read(str(out), dtype="float32", always_2d=False)
            return as_float32(sound, rate)
