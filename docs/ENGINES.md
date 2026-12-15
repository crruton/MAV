# Движки синтеза речи

Дата актуальности: 2026-12-15.

## Как устроено

В сборку входит только `piper-ru`: он работает сразу, без torch и без сети.
Остальные движки ставятся по кнопке в `~/.mav`, лениво и по одному.

Установка идёт в отдельное окружение `<данные>/engines/runtime`: туда один
раз скачивается переносимый Python 3.12.16, затем ставится пакет движка.
Синтез выполняет процесс `mav_worker.py`; сервис общается с ним по loopback
и не импортирует torch. Решение — [ADR-0018](adr/0018-runtime-engines.md).

| Понятие | Значение |
|---|---|
| `bundled` | входит в установщик |
| `optional` | ставится из интерфейса, веса скачиваются при первом синтезе |
| `external` | внешний сервис с OpenAI-совместимым API |
| `unverified` | каталог знает о движке, но локальный запуск не подтверждён |

Голос задаёт движок префиксом: `qwen3:Vivian`, `silero:baya`,
`chatterbox:default`. Голоса Piper остаются без префикса. Решения —
[ADR-0016](adr/0016-on-demand-engines.md) и
[ADR-0017](adr/0017-noncommercial-weights-and-external.md).

## Каталог

| Движок | Пакет | Вес | CPU | Русский | Клон | Лицензия весов | Коммерция |
|---|---|---|---|---|---|---|---|
| **piper-ru** | piper-tts | 64 МБ | да | да | подстройка | CC0 / по голосу | да |
| **Qwen3-TTS 0.6B** | `qwen-tts` | 2.5 ГБ | да, ~6 мин на фразу | да | нет (CustomVoice) | Apache-2.0 | да |
| **Silero v5.6** | `silero` | 145 МБ | да | да | нет | CC BY-NC 4.0 | **нет** |
| **F5-TTS RU** | `f5-tts` | 1.4 ГБ | очень медленно | да | да | CC BY-NC 4.0 | **нет** |
| **Chatterbox V3** | `chatterbox-tts` | 3.2 ГБ | да, медленно | да | да | MIT | да |
| **CosyVoice 3** | репозиторий | 2.2 ГБ | не проверено | да | да | Apache-2.0 | да |
| **OmniVoice** | `omnivoice` | 3.3 ГБ | не проверено | да | да | CC BY-NC 4.0 | **нет** |
| **MOSS-TTS-Nano** | репозиторий | 710 МБ | да | да | да | Apache-2.0 | да |
| **ESpeech-TTS** | `f5-tts` | 2.7 ГБ | очень медленно | да | да | Apache-2.0 | да |
| **OGG TTS** | репозиторий | 3.0 ГБ | не проверено | да | да | Fish Audio Community | **нет** |
| **Voxtral TTS** | vllm-omni | 4B | нет | **нет** | адаптация | CC BY-NC 4.0 | **нет** |

Внешний сервис (`external`) подключает любую из моделей через
`MAV_EXTERNAL_URL`, если она уже поднята отдельно.

## Установка

Из интерфейса: «Движки» → «Установить». Для некоммерческих весов сначала
нужно принять условия и указать имя. Первая установка скачивает Python
(~50 МБ); пакет движка и веса — по размеру из таблицы. Повторная установка
другого движка переиспользует Python.

Состояние и журнал — `<данные>/engines/state.json`. Окружение —
`<данные>/engines/runtime`, веса — `<данные>/hf`. Папку данных задаёт
`MAV_DATA_DIR`; в окне Electron это `%APPDATA%\MAV`.

Из исходников то же самое руками (из корня репозитория MAV):

```powershell
.\.venv\Scripts\python.exe -m pip install qwen-tts
.\.venv\Scripts\python.exe -m pip install chatterbox-tts
.\.venv\Scripts\python.exe -m pip install "f5-tts"
.\.venv\Scripts\python.exe -m pip install silero
.\.venv\Scripts\python.exe -m pip install omnivoice
```

Веса скачиваются в `<данные>/hf` при первом синтезе. Собранное приложение
ставит движки в отдельное окружение по кнопке (ADR-0018); внешний сервис
остаётся для моделей, которым нужен GPU или Docker.

`MAV_ENGINE_RUNTIME=worker` включает отдельное окружение и при запуске из
исходников; `MAV_RUNTIME_PYTHON` указывает свой Python этого окружения.

### Ручная установка: CosyVoice 3, MOSS-TTS-Nano, OGG TTS

У этих трёх движков нет пакета в PyPI. В собранном приложении их запуск не
поддерживается: внутри нет torch. Ставьте их в окружение из исходников
(`.venv`) или подключайте внешним сервисом (`MAV_EXTERNAL_URL`).

Общее для трёх движков:

- Python 3.12, git и `torch` в `.venv` (CPU или CUDA — по движку).
- Нужен свой голос: запись-образец и её текст. Создайте голос в окне
  «Голоса» → «Свой голос» и выберите его.
- Репозитории лежат в `~/.mav/engines/<имя>`; путь переопределяется своей
  переменной (список ниже). Веса — в `HF_HOME`, по умолчанию `<данные>/hf`.
- Все команды выполняются из корня репозитория MAV. После установки
  перезапустите MAV из исходников и откройте «Движки»: готовность и текст
  ошибки видны в карточке движка.

#### CosyVoice 3 0.5B

Репозиторий [FunAudioLLM/CosyVoice](https://github.com/FunAudioLLM/CosyVoice).
Нужны субмодуль `Matcha-TTS` и веса `Fun-CosyVoice3-0.5B-2512`.

```powershell
git clone --recursive https://github.com/FunAudioLLM/CosyVoice "$HOME\.mav\engines\CosyVoice"
.\.venv\Scripts\python.exe -m pip install -r "$HOME\.mav\engines\CosyVoice\requirements.txt"
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('FunAudioLLM/Fun-CosyVoice3-0.5B-2512', local_dir=r'$HOME\.mav\engines\CosyVoice\pretrained_models\Fun-CosyVoice3-0.5B-2512')"
```

- `MAV_COSYVOICE_DIR` — путь к репозиторию (по умолчанию
  `~/.mav/engines/CosyVoice`).
- `MAV_COSYVOICE_MODEL` — путь к весам (по умолчанию
  `pretrained_models/Fun-CosyVoice3-0.5B-2512`).
- Голос: `cosyvoice3:default`. Лицензия Apache-2.0, согласие не нужно.
- Официальная установка CosyVoice рассчитана на Linux/conda; на Windows часть
  зависимостей может не собраться. Тогда — Docker или внешний сервис.

#### MOSS-TTS-Nano 0.1B

Репозиторий [OpenMOSS/MOSS-TTS-Nano](https://github.com/OpenMOSS/MOSS-TTS-Nano).
Команда `moss-tts-nano` ставится из репозитория и ищется рядом с Python MAV.

```powershell
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano "$HOME\.mav\engines\MOSS-TTS-Nano"
.\.venv\Scripts\python.exe -m pip install -e "$HOME\.mav\engines\MOSS-TTS-Nano"
```

- `MAV_MOSS_DIR` — путь к репозиторию (по умолчанию
  `~/.mav/engines/MOSS-TTS-Nano`).
- Бэкенд вызывает `moss-tts-nano generate --prompt-speech <запись> --text
  <текст> --output out.wav`. Точные флаги текущей версии CLI проверьте:
  `.\.venv\Scripts\moss-tts-nano.exe generate --help`. Если они отличаются,
  используйте внешний сервис.
- Веса `OpenMOSS-Team/MOSS-TTS-Nano-100M` скачиваются при первом синтезе.
- Голос: `moss:default`. Лицензия Apache-2.0, согласие не нужно.

#### OGG TTS 0.75B

Репозиторий [FashionFlora/ogg-tts](https://github.com/FashionFlora/ogg-tts).
Пример рассчитан на CUDA: без GPU движок не запустится.

```powershell
git clone https://github.com/FashionFlora/ogg-tts "$HOME\.mav\engines\ogg-tts"
# затем поставьте зависимости и torch с CUDA по README ogg-tts в .venv
.\.venv\Scripts\python.exe -m pip install huggingface_hub
```

- `MAV_OGG_DIR` — путь к репозиторию (по умолчанию
  `~/.mav/engines/ogg-tts`).
- Веса `FashionFlora/ogg-tts` (`model.safetensors`) скачиваются при первом
  синтезе в `HF_HOME`.
- Голос: `ogg:default`. Веса под Fish Audio Community License (research):
  сначала примите условия в окне «Движки», только личное использование.
- На CPU не проверялся.

## Внешний сервис

```powershell
$env:MAV_EXTERNAL_URL = "http://127.0.0.1:8000"
$env:MAV_EXTERNAL_MODEL = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
$env:MAV_EXTERNAL_VOICES = "Vivian,Serena"
$env:MAV_EXTERNAL_KEY = ""
```

MAV шлёт `POST {MAV_EXTERNAL_URL}/v1/audio/speech` с полями `model`, `input`,
`voice`, `response_format=wav`, `speed`. Ответ — WAV или MP3.

## Проверено и не проверено

Проверено по официальной документации и коду (декабрь 2026): имена пакетов,
классы, сигнатуры вызова, языковые коды, лицензии.

Проверено на машине проекта (Windows 10, CPU, без GPU):

- Qwen3-TTS 0.6B: `pip install qwen-tts`, веса 2.5 ГБ скачались с Hugging
  Face, синтез голосом `qwen3:Vivian` вернул WAV 24 кГц, 3.29 с. Первый
  запрос вместе со скачиванием — 7 мин 53 с; сама генерация — около 6 минут.
  Качество русского на слух не оценивалось.
- Установка по кнопке в собранном приложении 0.4.0 (Windows 10, CPU):
  скачивание Python 3.12.16 — 45 МБ, установка `qwen-tts` и зависимостей —
  около 1,5 ГБ и 10 минут, импорт `qwen_tts` проверен. Воркер поднялся за
  10 секунд, веса 2,4 ГБ скачались в `<данные>/hf`, первый синтез в воркере —
  8,5 минуты, повторный — 12 секунд. Первый ответ после загрузки весов иногда
  приходил пустым; `runtime.speak` теперь повторяет запрос, пустой звук
  считается ошибкой.

Не проверено на машине проекта:

- скорость и качество остальных тяжёлых движков;
- работа на CPU у CosyVoice, OmniVoice и OGG TTS;
- точные флаги CLI у MOSS-TTS-Nano;
- качество русского у Qwen3-TTS на слух (язык заявлен, спикеры китайские и английские).

## Русская специфика

| Проблема | Пример | Решение |
|---|---|---|
| Омографы | за́мок / замо́к | «+» в тексте, словарь, RUAccent (необязательно) |
| Числа и род | 1 книга / 2 книги / 5 книг | нормализатор с согласованием |
| Сокращения | т.д., руб., г. | словарь раскрытия |
| Буква ё | все / всё | восстановление по словарю и контексту |
| Латиница | OpenAI, XIX век | кириллицей по правилам, ADR-0015 |

Знак ударения U+0301 перед синтезом убирается: тяжёлые модели ставят
ударения сами. Silero получает «+» перед ударной гласной.

## Ссылки

- https://github.com/OHF-Voice/piper1-gpl
- https://github.com/QwenLM/Qwen3-TTS
- https://github.com/snakers4/silero-models
- https://github.com/SWivid/F5-TTS
- https://huggingface.co/Misha24-10/F5-TTS_RUSSIAN
- https://github.com/resemble-ai/chatterbox
- https://github.com/FunAudioLLM/CosyVoice
- https://github.com/k2-fsa/OmniVoice
- https://github.com/OpenMOSS/MOSS-TTS-Nano
- https://huggingface.co/ESpeech/ESpeech-TTS-1_RL-V2
- https://github.com/FashionFlora/ogg-tts
- https://huggingface.co/mistralai/Voxtral-4B-TTS-2603
