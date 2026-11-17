# API MAV

Дата актуальности: 2026-11-17.

API нужен, чтобы подключать голоса MAV к другим приложениям: ботам,
автоответчикам, читалкам, сайтам. Озвучка совместима с OpenAI: приложение,
написанное под `audio.speech`, переключается сменой адреса и ключа.
Решение — [ADR-0013](adr/0013-public-api-and-production.md).

Живая схема всех маршрутов — `/docs` (Swagger) и `/openapi.json` на адресе
сервиса.

## Адрес

| Как запущен MAV | Адрес API |
|---|---|
| Окно приложения | `http://127.0.0.1:<порт>/v1`, порт — в «Настройках» |
| `mav` | `http://127.0.0.1:3900/v1` |
| `mav --lan --https` | `https://<адрес компьютера>:3900/v1` |
| Docker Compose | `http://<сервер>:3900/v1` или адрес за прокси, см. [DEPLOY.md](DEPLOY.md) |

Адрес и примеры кода показывает окно «API» в интерфейсе.

## Доступ

| Кто | Как входит | Что может |
|---|---|---|
| Программа на этом компьютере | без ключа, если `MAV_TOKEN` не задан | всё |
| Администратор | ключ `MAV_TOKEN` (печатается при запуске строкой `TOKEN=`) | всё |
| Приложение | ключ `mav_…` из окна «API» или `POST /v1/keys` | по правам ключа |

Ключ передаётся одним из способов:

```text
Authorization: Bearer mav_…
X-API-Key: mav_…
?key=mav_…            только если клиент не умеет заголовки
```

Права ключа:

| Право | Что разрешает |
|---|---|
| `tts` | озвучка, список голосов, словарь на чтение, фонемы |
| `voices` | создание и настройка голосов, словарь на запись, загрузка моделей |
| `admin` | всё, включая ключи, историю и журнал |

Ключ показывается один раз. На диске хранится только SHA-256.

## Озвучка

`POST /v1/audio/speech`

```json
{
  "model": "mav-tts",
  "input": "Привет! Встреча в 15:30.",
  "voice": "denis",
  "response_format": "mp3",
  "speed": 1.0
}
```

| Поле | Значение |
|---|---|
| `model` | `mav-tts`. Имена OpenAI `tts-1`, `tts-1-hd`, `gpt-4o-mini-tts` тоже приняты |
| `input` | текст или SSML; не длиннее `MAV_MAX_CHARS` и лимита ключа |
| `voice` | id из `GET /v1/voices`. Имена OpenAI (`alloy`, `nova` и другие) ведут на голос по умолчанию |
| `response_format` | `mp3` (по умолчанию), `wav`, `flac`, `opus`, `aac`, `pcm` |
| `speed` | множитель темпа 0.25–4.0; итоговый темп ограничен 0.5–2.0 |
| `stream` | `true` — отдавать по фразам; только `wav` и `pcm` |
| `settings` | разовые настройки голоса поверх сохранённых, см. «Настройки голоса» |
| `instructions` | принимается и не используется |

Ответ — аудио. Заголовки:

| Заголовок | Значение |
|---|---|
| `X-MAV-Duration` | длительность, секунды |
| `X-MAV-Voice` | голос, которым озвучено |
| `X-MAV-License` | `commercial` или `non-commercial` |
| `X-MAV-Cache` | `hit` — ответ из кэша |
| `X-MAV-Sample-Rate` | частота для `pcm` и `opus`: 24000 |
| `X-Request-ID` | идентификатор запроса для журнала |

Форматы:

| Формат | Что внутри |
|---|---|
| `mp3` | MPEG Layer III, 22 050 Гц |
| `wav` | PCM 16 бит, 22 050 Гц, метка синтетической речи в метаданных |
| `flac` | без потерь, 22 050 Гц |
| `opus` | Ogg Opus, 24 000 Гц |
| `aac` | ADTS; нужен ffmpeg, иначе ответ 400 |
| `pcm` | сырые 16 бит little-endian, моно, 24 000 Гц, как у OpenAI |

Поток (`"stream": true`): заголовок WAV с неизвестной длиной, затем звук по
фразам. Первая фраза приходит до конца синтеза всего текста. Громкость
выравнивается по каждой фразе отдельно.

### curl

```bash
curl http://127.0.0.1:3900/v1/audio/speech \
  -H "Authorization: Bearer mav_ВАШ_КЛЮЧ" \
  -H "Content-Type: application/json" \
  -d '{"model": "mav-tts", "voice": "denis", "input": "Привет! Это MAV."}' \
  -o speech.mp3
```

### Python, официальный клиент OpenAI

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:3900/v1", api_key="mav_ВАШ_КЛЮЧ")
with client.audio.speech.with_streaming_response.create(
    model="mav-tts", voice="denis", input="Привет! Это MAV.",
) as response:
    response.stream_to_file("speech.mp3")
```

Проверено 17.11.2026 с `openai` для Python: список моделей, все форматы,
ошибки 401 и 404 приходят как `AuthenticationError` и `NotFoundError`.

### JavaScript

```javascript
const response = await fetch("http://127.0.0.1:3900/v1/audio/speech", {
  method: "POST",
  headers: { Authorization: "Bearer mav_ВАШ_КЛЮЧ", "Content-Type": "application/json" },
  body: JSON.stringify({ model: "mav-tts", voice: "denis", input: "Привет! Это MAV." }),
});
new Audio(URL.createObjectURL(await response.blob())).play();
```

Из браузера с другого сайта нужен `MAV_CORS_ORIGINS`, см. [DEPLOY.md](DEPLOY.md).

## Произношение

### Ударение

Знак `+` перед ударной гласной или знак ударения после неё:

```text
На двери висел зам+ок. Старинный з+амок стоял на холме.
На двери висел замо́к.
```

`2+2` остаётся «два плюс два»: плюс после цифры — это плюс.

### Фонемы

Точное звучание — фонемы IPA в двойных скобках: `[[ˈajtʲi]]`. Фонемы
любого текста показывает `POST /v1/phonemize`.

### SSML

Текст, который начинается с `<speak>`, разбирается как SSML:

| Элемент | Действие |
|---|---|
| `<break time="500ms"/>`, `<break strength="strong"/>` | пауза, до 10 с |
| `<p>`, `<s>` | граница абзаца или предложения |
| `<sub alias="эм-а-вэ">MAV</sub>` | читать alias |
| `<phoneme ph="zˈamʌk">замок</phoneme>` | читать фонемы |
| `<prosody rate="80%">`, `slow`, `fast` | темп фрагмента |

Остальные элементы читаются как текст. DOCTYPE и сущности запрещены.

```xml
<speak>Добрый день.<break time="700ms"/>Ваш код: <prosody rate="slow">4 2 7</prosody>.</speak>
```

### Словарь

Общий для всех голосов. Применяется до нормализации чисел.

```bash
curl -X PUT http://127.0.0.1:3900/v1/dictionary \
  -H "Content-Type: application/json" \
  -d '{"entries": [{"word": "IT", "say": "ай-ти"}, {"word": "замок", "say": "зам+ок"}]}'
```

| Поле | Значение |
|---|---|
| `word` | слово или фраза из текста, целиком |
| `say` | как читать; можно `+` и `[[…]]` |
| `case_sensitive` | учитывать регистр, по умолчанию нет |

`PUT` заменяет словарь целиком. Длинные фразы применяются раньше коротких,
замены не применяются повторно.

## Голоса

`GET /v1/voices` — все голоса, голос по умолчанию и схема настроек.

| Вид (`kind`) | Что это | Можно |
|---|---|---|
| `builtin` | модель из каталога | менять настройки |
| `preset` | встроенный голос со своими настройками | имя, основа, настройки, удалить |
| `clone` | подстройка под запись голоса | имя, основа, настройки, заменить запись, удалить |

У каждого голоса есть `license` и `commercial`. «Ирина» и «Руслан» не для
коммерческого использования, см. [ADR-0011](adr/0011-all-piper-voices.md).

### Настройки голоса

| Поле | Диапазон | По умолчанию | Что делает |
|---|---|---|---|
| `speed` | 0.5–2.0 | 1.0 | темп |
| `pitch` | −6…6 | 0 | высота, полутона |
| `expressiveness` | 0–1.2 | 0.667 | выразительность интонации |
| `rhythm` | 0–1.5 | 0.8 | живость ритма |
| `volume_db` | −12…12 | 0 | громкость, дБ |
| `sentence_pause_ms` | 0–2000 | 250 | пауза между фразами |
| `brightness_db` | −6…6 | 0 | тембр: минус глуше, плюс ярче |
| `normalize` | да/нет | да | выравнивать громкость |
| `base_voice` | `auto` или id | `auto` | основа своего голоса |
| `timbre_match` | 0–1 | 0.8 | сила подстройки тембра под запись |
| `pitch_match` | да/нет | да | подстраивать высоту под запись |

Высота сдвигается пересчётом частоты: сдвиг больше 3 полутонов меняет и
окраску голоса.

```bash
# Сохранить настройки встроенного голоса
curl -X PATCH http://127.0.0.1:3900/v1/voices/denis \
  -H "Content-Type: application/json" -d '{"settings": {"speed": 1.1, "pitch": -1}}'

# Сбросить
curl -X PATCH http://127.0.0.1:3900/v1/voices/denis \
  -H "Content-Type: application/json" -d '{"reset": true}'

# Пресет
curl -X POST http://127.0.0.1:3900/v1/voices \
  -H "Content-Type: application/json" \
  -d '{"name": "Новости", "base_voice": "dmitri", "settings": {"speed": 1.15}}'
```

### Свой голос из записи

Сначала проверить запись:

```bash
curl -X POST http://127.0.0.1:3900/v1/voices/analyze -F "audio=@voice.wav"
```

Ответ: длительность речи, запас над шумом, перегруз, высота и `verdict`:
`ok`, `warn` или `bad` со списком замечаний.

Создать голос. Согласие обязательно, его проверяет сервер (ADR-0007):

```bash
curl -X POST http://127.0.0.1:3900/v1/voices/clone \
  -F "audio=@voice.wav" \
  -F "name=Мой голос" \
  -F "consent_by=Иван Иванов" \
  -F "consent_confirmed=true" \
  -F 'settings={"timbre_match": 0.9}'
```

Можно и JSON с полем `audio_base64`. Запись: от 3 секунд речи, до 90 секунд
и 30 МБ; WAV, FLAC, OGG, MP3. По умолчанию запись очищается: обрезка тишины,
фильтр гула, выравнивание пика (`clean=false` — без очистки).

Заменить запись — `PUT /v1/voices/{id}/reference`, удалить голос —
`DELETE /v1/voices/{id}`. Каждое действие пишется в журнал.

Свой голос — подстройка высоты и окраски встроенного голоса, а не
нейросетевой клон. Тембр и манера речи остаются от основы.

### Модели голосов

| Маршрут | Действие |
|---|---|
| `GET /v1/voice-models` | состояние: `installed`, `downloading`, `missing`, `error` |
| `POST /v1/voice-models/{voice}/download` | скачать в фоне, 64 МБ с GitHub |

Если голос не скачан, озвучка отвечает 409 с кодом `model_missing`.

## Ключи

| Маршрут | Действие |
|---|---|
| `GET /v1/keys` | список с использованием: запросы, символы, секунды аудио |
| `POST /v1/keys` | создать; ответ содержит `key` один раз |
| `PATCH /v1/keys/{id}` | имя, права, лимиты, `active` |
| `DELETE /v1/keys/{id}` | удалить |
| `GET /v1/me` | кто вошёл и с какими правами |

```bash
curl -X POST http://127.0.0.1:3900/v1/keys \
  -H "Authorization: Bearer $MAV_TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "Телеграм-бот", "scopes": ["tts"], "rate_per_min": 60, "max_chars": 5000}'
```

## Ошибки

Тело ошибки как у OpenAI, плюс `detail` для старых клиентов:

```json
{"error": {"message": "Голос «x» не найден.", "type": "invalid_request_error", "code": "voice_not_found", "request_id": "…"}}
```

| Код HTTP | `code` | Когда |
|---|---|---|
| 400 | `invalid`, `ssml_invalid`, `format_unavailable`, `stream_format` | неверный запрос |
| 401 | — | нет ключа или ключ неверный, отключён |
| 403 | — / `consent_required` | у ключа нет права; у голоса нет согласия |
| 404 | `voice_not_found`, `key_not_found` | нет такого |
| 409 | `model_missing` | модель голоса не скачана |
| 413 | — | текст длиннее лимита |
| 422 | `invalid_settings` | неверные настройки голоса |
| 429 | — | лимит ключа; заголовок `Retry-After` |
| 503 | `busy` | очередь синтеза полна; заголовок `Retry-After` |

## Служебные маршруты

| Маршрут | Ключ | Что отдаёт |
|---|---|---|
| `GET /health` | не нужен | живость, версия, нужен ли ключ |
| `GET /ready` | не нужен | 200, когда голос по умолчанию загружен; иначе 503 |
| `GET /metrics` | `admin` или `MAV_METRICS_PUBLIC=1` | метрики Prometheus |

Метрики:

| Метрика | Тип | Что считает |
|---|---|---|
| `mav_requests_total` | счётчик | запросы по маршруту, методу, коду |
| `mav_request_seconds` | гистограмма | время ответа |
| `mav_synth_seconds` | гистограмма | время синтеза |
| `mav_queue_wait_seconds` | гистограмма | ожидание слота синтеза |
| `mav_queue_waiting`, `mav_synth_active` | датчик | очередь и синтезы сейчас |
| `mav_queue_rejected_total` | счётчик | отказы из-за очереди |
| `mav_rate_limited_total` | счётчик | отказы по лимиту ключа |
| `mav_auth_failed_total` | счётчик | неверные ключи |
| `mav_chars_total`, `mav_audio_seconds_total` | счётчик | символы и секунды аудио |
| `mav_cache_total` | счётчик | кэш: `hit`, `miss` |

## Отличия от OpenAI

| Что | OpenAI | MAV |
|---|---|---|
| Голоса | `alloy` и другие | свои id; имена OpenAI ведут на голос по умолчанию |
| `instructions` | управляет манерой | принимается и не используется |
| Поток | все форматы | `wav` и `pcm` |
| `speed` | 0.25–4.0 | принимается, итог 0.5–2.0 |
| Язык | многие | только русский |
| Расширения | — | `settings`, SSML, словарь, свои голоса |
