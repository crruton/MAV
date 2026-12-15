# Движки синтеза речи

Дата актуальности: 2026-12-14.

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
| **CosyVoice 3** | вручную | 2.2 ГБ | не проверено | да | да | Apache-2.0 | да |
| **OmniVoice** | `omnivoice` | 3.3 ГБ | не проверено | да | да | CC BY-NC 4.0 | **нет** |
| **MOSS-TTS-Nano** | вручную | 710 МБ | да | да | да | Apache-2.0 | да |
| **ESpeech-TTS** | `f5-tts` | 2.7 ГБ | очень медленно | да | да | Apache-2.0 | да |
| **OGG TTS** | вручную | 3.0 ГБ | не проверено | да | да | Fish Audio Community | **нет** |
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

Из исходников то же самое руками:

```powershell
cd engine
.\.venv\Scripts\python.exe -m pip install qwen-tts
.\.venv\Scripts\python.exe -m pip install chatterbox-tts
.\.venv\Scripts\python.exe -m pip install "f5-tts"
.\.venv\Scripts\python.exe -m pip install silero
.\.venv\Scripts\python.exe -m pip install omnivoice
```

CosyVoice, MOSS-TTS-Nano и OGG TTS ставятся из репозиториев:

```powershell
git clone https://github.com/FunAudioLLM/CosyVoice "$HOME\.mav\engines\CosyVoice"
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano "$HOME\.mav\engines\MOSS-TTS-Nano"
git clone https://github.com/FashionFlora/ogg-tts "$HOME\.mav\engines\ogg-tts"
```

Веса скачиваются в `~/.mav/hf` при первом синтезе. Собранное приложение
ставит движки в отдельное окружение по кнопке (ADR-0018); внешний сервис
остаётся для моделей, которым нужен GPU или Docker.

`MAV_ENGINE_RUNTIME=worker` включает отдельное окружение и при запуске из
исходников; `MAV_RUNTIME_PYTHON` указывает свой Python этого окружения.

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
