"""Метрики в формате Prometheus без внешних зависимостей.

Счётчики, гистограммы и датчики живут в памяти процесса. `GET /metrics`
отдаёт их текстом. Описание метрик — `docs/API.md`.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable

_lock = threading.Lock()
_counters: dict[tuple[str, tuple], float] = defaultdict(float)
_histograms: dict[tuple[str, tuple], list[float]] = {}
_gauges: dict[str, Callable[[], float]] = {}

BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120)

HELP = {
    "mav_requests_total": "HTTP-запросы по маршруту и коду ответа",
    "mav_request_seconds": "Время ответа HTTP",
    "mav_synth_seconds": "Время синтеза одного запроса",
    "mav_queue_wait_seconds": "Ожидание слота синтеза",
    "mav_queue_rejected_total": "Запросы, отклонённые из-за очереди",
    "mav_queue_waiting": "Запросы в очереди сейчас",
    "mav_synth_active": "Синтезы, идущие сейчас",
    "mav_chars_total": "Символов озвучено",
    "mav_audio_seconds_total": "Секунд аудио синтезировано",
    "mav_cache_total": "Обращения к кэшу: hit или miss",
    "mav_rate_limited_total": "Запросы, отклонённые лимитом ключа",
    "mav_auth_failed_total": "Запросы с неверным ключом",
}


def _key(name: str, labels: dict) -> tuple[str, tuple]:
    return name, tuple(sorted(labels.items()))


def inc(name: str, value: float = 1.0, **labels) -> None:
    with _lock:
        _counters[_key(name, labels)] += value


def observe(name: str, value: float, **labels) -> None:
    key = _key(name, labels)
    with _lock:
        if key not in _histograms:
            _histograms[key] = [0.0] * (len(BUCKETS) + 2)  # корзины, сумма, число
        row = _histograms[key]
        for index, bound in enumerate(BUCKETS):
            if value <= bound:
                row[index] += 1
        row[-2] += value
        row[-1] += 1


def gauge(name: str, read: Callable[[], float]) -> None:
    _gauges[name] = read


def _labels(pairs: tuple, extra: str = "") -> str:
    items = [f'{k}="{v}"' for k, v in pairs]
    if extra:
        items.append(extra)
    return "{" + ",".join(items) + "}" if items else ""


def render() -> str:
    lines: list[str] = []
    seen: set[str] = set()

    def head(name: str, kind: str) -> None:
        if name not in seen:
            seen.add(name)
            lines.append(f"# HELP {name} {HELP.get(name, name)}")
            lines.append(f"# TYPE {name} {kind}")

    with _lock:
        for (name, pairs), value in sorted(_counters.items()):
            head(name, "counter")
            lines.append(f"{name}{_labels(pairs)} {value:g}")
        for (name, pairs), row in sorted(_histograms.items()):
            head(name, "histogram")
            for index, bound in enumerate(BUCKETS):
                le = 'le="%g"' % bound
                lines.append(f"{name}_bucket{_labels(pairs, le)} {row[index]:g}")
            inf = 'le="+Inf"'
            lines.append(f"{name}_bucket{_labels(pairs, inf)} {row[-1]:g}")
            lines.append(f"{name}_sum{_labels(pairs)} {row[-2]:g}")
            lines.append(f"{name}_count{_labels(pairs)} {row[-1]:g}")
    for name, read in sorted(_gauges.items()):
        head(name, "gauge")
        try:
            lines.append(f"{name} {float(read()):g}")
        except Exception:  # noqa: BLE001 — датчик не должен ронять /metrics
            continue
    return "\n".join(lines) + "\n"
