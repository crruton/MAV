"""Бэкенд тяжёлого движка в отдельном процессе (ADR-0018).

В собранном приложении нет pip и torch. Бэкенд не импортирует тяжёлую
библиотеку у себя: синтез выполняет воркер в окружении из ~/.mav, а сюда
приходит готовый звук по loopback.
"""

from __future__ import annotations

import numpy as np

from .. import engines, runtime
from ._optional import CatalogBackend, plain


class WorkerBackend(CatalogBackend):
    """Движок из каталога, который работает через воркер."""

    def __init__(self, engine_id: str) -> None:
        super().__init__()
        item = engines.spec(engine_id)
        self.engine = engine_id
        self.name = engine_id
        self.needs_reference = item.reference
        self.sample_rate_hz = item.sample_rate
        self.supports_cloning = item.cloning
        self.cloning_method = "worker"

    def _probe(self) -> None:
        # Проверка идёт по состоянию установки, без запуска процесса.
        return None

    def ready(self) -> bool:
        if runtime.worker_running(self.engine):
            return True
        state = engines.install_state(self.engine)
        return state.get("state") == "done" and runtime.python_available()

    def install_hint(self) -> str:
        return engines.install_hint(self.engine)

    def _speak(
        self,
        text: str,
        voice: str,
        speed: float,
        expressiveness: float | None,
        rhythm: float | None,
        reference: str | None,
        reference_text: str | None,
    ) -> tuple[np.ndarray, int]:
        try:
            return runtime.speak(
                self.engine,
                plain(text),
                voice,
                speed=speed,
                expressiveness=expressiveness,
                rhythm=rhythm,
                reference=reference,
                reference_text=reference_text,
            )
        except runtime.ProvisionError as exc:
            raise engines.EngineNotReady(self.engine, str(exc)) from exc
