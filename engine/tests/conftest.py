"""Общие фикстуры тестов.

Данные тестов идут во временную папку, а не в ~/.mav пользователя.
Переменные задаются до импорта движка: настройки читаются один раз.
"""

import os
import tempfile

os.environ["MAV_DATA_DIR"] = tempfile.mkdtemp(prefix="mav-test-")
os.environ["MAV_BACKEND"] = "stub"
os.environ.pop("MAV_TOKEN", None)
