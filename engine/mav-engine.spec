# -*- mode: python ; coding: utf-8 -*-
"""Сборка движка MAV через PyInstaller.

Результат — папка ``build/engine/mav-engine`` с ``mav-engine.exe`` и
``_internal``. Режим one-folder: one-file распаковывает модели при каждом
старте, а движок запускается вместе с окном (ADR-0008).

В сборку входит только piper-ru и голос «Денис». Тяжёлые движки ставятся
по требованию и в установщик не попадают (ADR-0016).

Запуск из корня репозитория:
    python -m PyInstaller --noconfirm --clean \
        --distpath build/engine --workpath build/pyinstaller \
        engine/mav-engine.spec
"""

import importlib.util
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))
VOICE = "vits-piper-ru_RU-denis-medium"
MODELS = os.environ.get("MAV_BUILD_MODELS", os.path.join(ROOT, "build", "models"))

datas = [
    (os.path.join(ROOT, "renderer"), "mav_engine/web"),
    (os.path.join(MODELS, VOICE), f"mav_engine/models/{VOICE}"),
]
binaries = []
hiddenimports = []

# Библиотеки Visual C++ приходят из разных мест: msvcp140.dll — из колеса
# onnxruntime, vcruntime140*.dll — из Python. В одной папке они несовместимы:
# onnxruntime падает с 0xC0000005. Берём согласованный набор из System32 и
# исключаем собранные копии (тот же приём, что в MAS).
_CRT_DLLS = (
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "concrt140.dll",
)
_crt_lower = {name.lower() for name in _CRT_DLLS}
_system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
_crt_binaries = [
    (os.path.join(_system32, name), ".")
    for name in _CRT_DLLS
    if os.path.exists(os.path.join(_system32, name))
]

# piper-tts несёт espeak-ng и свои данные, onnxruntime — библиотеки.
# `piper` — только алиас: данные и бинарник espeak лежат в `piper_tts`.
for package in ("piper", "piper_tts", "onnxruntime", "_soundfile_data"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception:  # noqa: BLE001 — пакет может отсутствовать
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Бэкенды подключаются через importlib: без явного списка PyInstaller их не
# находит. Тяжёлые библиотеки внутри бэкендов импортируются лениво и в
# сборку не попадают.
hiddenimports += collect_submodules("mav_engine")
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("cryptography")
hiddenimports += collect_submodules("multipart")
hiddenimports += collect_submodules("python_multipart")
hiddenimports += ["mav_engine.backends"]

# Необязательный пакет ударений добавляется, если установлен.
for package in ("ruaccent",):
    if importlib.util.find_spec(package):
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden

# Убираем CRT-библиотеки из Python и колёс, кладём системные.
binaries = [item for item in binaries if os.path.basename(item[0]).lower() not in _crt_lower]
binaries += _crt_binaries

a = Analysis(
    [os.path.join(ROOT, "engine", "run_engine.py")],
    pathex=[os.path.join(ROOT, "engine")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "pytest",
        # Сборка не несёт torch: необязательные движки ставятся отдельно.
        "torch",
        "torchaudio",
        "transformers",
        # Импорты необязательных движков видны PyInstaller статически. Если
        # пакет стоит в окружении разработчика, он утащит в сборку scipy,
        # librosa, gradio и прочее. В установщик это не входит (ADR-0016).
        "qwen_tts",
        "f5_tts",
        "chatterbox",
        "silero",
        "omnivoice",
        "gradio",
        "gradio_client",
        "hf_gradio",
        "librosa",
        "numba",
        "llvmlite",
        "scipy",
        "sklearn",
        "pandas",
        "PIL",
        "accelerate",
        "safetensors",
        "tokenizers",
        "soxr",
        "pydub",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="mav-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="mav-engine",
)
