"""Расстановка ударений в русском тексте.

Использует RUAccent, если он установлен. Если нет — возвращает текст без
изменений и флаг accent_applied=False. Это осознанная деградация: синтез
работает, но омографы вроде за́мок/замо́к читаются неверно.

Формат выхода — тот, который понимает kokoro-ru: знак «+» перед ударной
гласной, например «зам+ок».
"""

from __future__ import annotations

import logging
import re
import threading

log = logging.getLogger("mav_engine.accent")

_lock = threading.Lock()
_accentizer = None
_load_failed = False

# Гласные русского языка.
_VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"


def _load():
    """Ленивая загрузка модели. Один раз на процесс."""
    global _accentizer, _load_failed
    if _accentizer is not None or _load_failed:
        return _accentizer
    with _lock:
        if _accentizer is not None or _load_failed:
            return _accentizer
        try:
            from ruaccent import RUAccent

            acc = RUAccent()
            # tiny — минимальная память, около 512 МБ по документации.
            acc.load(omograph_model_size="tiny", use_dictionary=True, tiny_mode=False)
            _accentizer = acc
            log.info("RUAccent загружен")
        except Exception as exc:  # noqa: BLE001
            _load_failed = True
            log.warning("RUAccent недоступен: %s", exc)
        return _accentizer


def available() -> bool:
    return _load() is not None


def _to_plus_format(text: str) -> str:
    """RUAccent ставит знак после ударной гласной: «замо'к».

    kokoro-ru ждёт «+» перед ударной гласной: «зам+ок».
    """
    # Убираем возможные варианты апострофов.
    text = text.replace("\u0301", "'").replace("`", "'")
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'" and out:
            # Переносим ударение на предыдущую гласную.
            for j in range(len(out) - 1, -1, -1):
                if out[j] in _VOWELS:
                    out.insert(j, "+")
                    break
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def accent(text: str) -> tuple[str, bool]:
    """Расставить ударения. Возвращает (текст, применено ли)."""
    if not text.strip():
        return text, False

    acc = _load()
    if acc is None:
        return text, False

    try:
        marked = acc.process_all(text)
    except Exception as exc:  # noqa: BLE001
        log.warning("Расстановка ударений не удалась: %s", exc)
        return text, False

    if not marked or marked == text:
        return text, False

    return _to_plus_format(marked), True


def strip_accents(text: str) -> str:
    """Убрать разметку ударений. Нужно для отображения пользователю."""
    return re.sub(r"[+']", "", text)
