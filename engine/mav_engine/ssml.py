"""Разметка SSML: подмножество, которое нужно для озвучки.

Поддержано:

| Элемент | Что делает |
|---|---|
| `<speak>` | корень |
| `<break time="500ms"/>`, `strength="strong"` | пауза |
| `<p>`, `<s>` | граница абзаца или предложения: пауза |
| `<sub alias="…">` | читать alias вместо текста |
| `<phoneme ph="…">` | читать фонемы IPA |
| `<prosody rate="80%">`, `slow`, `fast` | темп фрагмента |

Остальные элементы читаются как их текст. Внешние сущности XML запрещены.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

MAX_BREAK_MS = 10000
_STRENGTH = {"none": 0, "x-weak": 100, "weak": 250, "medium": 400, "strong": 700, "x-strong": 1000}
_RATE = {"x-slow": 0.6, "slow": 0.8, "medium": 1.0, "default": 1.0, "fast": 1.25, "x-fast": 1.5}


class SsmlError(ValueError):
    pass


@dataclass
class Speech:
    text: str
    rate: float = 1.0


@dataclass
class Pause:
    ms: int


def is_ssml(text: str) -> bool:
    return text.lstrip().startswith("<speak")


def _time_ms(value: str) -> int:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(ms|s)\s*", value or "")
    if not match:
        raise SsmlError(f"Неверное время паузы: «{value}». Пример: 500ms или 1.5s.")
    number = float(match.group(1)) * (1000 if match.group(2) == "s" else 1)
    return int(min(number, MAX_BREAK_MS))


def _rate(value: str) -> float:
    value = (value or "").strip()
    if value in _RATE:
        return _RATE[value]
    match = re.fullmatch(r"(\d+(?:\.\d+)?)%", value)
    if match:
        return max(0.5, min(2.0, float(match.group(1)) / 100))
    try:
        return max(0.5, min(2.0, float(value)))
    except ValueError as exc:
        raise SsmlError(f"Неверный темп: «{value}». Пример: 80% или slow.") from exc


def parse(text: str) -> list[Speech | Pause]:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise SsmlError("DOCTYPE и сущности в SSML запрещены.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SsmlError(f"SSML не разобран: {exc}") from exc

    out: list[Speech | Pause] = []

    def emit(chunk: str, rate: float) -> None:
        if not chunk or not chunk.strip():
            if chunk and out and isinstance(out[-1], Speech):
                out[-1].text += " "
            return
        if out and isinstance(out[-1], Speech) and out[-1].rate == rate:
            out[-1].text += chunk
        else:
            out.append(Speech(chunk, rate))

    def walk(node: ET.Element, rate: float) -> None:
        tag = node.tag.split("}")[-1]
        if tag == "break":
            ms = _time_ms(node.get("time")) if node.get("time") else _STRENGTH.get(
                node.get("strength", "medium"), 400
            )
            out.append(Pause(ms))
        elif tag == "sub":
            emit(node.get("alias", ""), rate)
        elif tag == "phoneme":
            ph = (node.get("ph") or "").replace("[", "").replace("]", "")
            emit(f" [[{ph}]] " if ph else (node.text or ""), rate)
        else:
            if tag == "prosody" and node.get("rate"):
                rate = rate * _rate(node.get("rate"))
            if tag in ("p", "s"):
                out.append(Pause(400 if tag == "p" else 0))
            emit(node.text or "", rate)
            for child in node:
                walk(child, rate)
                emit(child.tail or "", rate)
            if tag in ("p", "s"):
                out.append(Pause(400 if tag == "p" else 0))
            return
        # Хвост элементов break/sub/phoneme обрабатывает родитель.

    walk(root, 1.0)
    cleaned: list[Speech | Pause] = []
    for item in out:
        if isinstance(item, Pause) and item.ms == 0:
            continue
        if isinstance(item, Speech):
            item.text = re.sub(r"\s+", " ", item.text)
            if not item.text.strip():
                continue
        cleaned.append(item)
    return cleaned
