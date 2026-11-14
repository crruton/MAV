# MAV — русская голосовая студия

Локальное приложение для синтеза русской речи. Работает на CPU без GPU.
Код — MIT. Веса моделей — по своим лицензиям, см. [docs/ENGINES.md](docs/ENGINES.md).

## Что уже есть

| Возможность | Статус |
|---|---|
| Синтез русской речи на CPU | в работе |
| Нормализация русского текста (числа, даты, сокращения) | в работе |
| Расстановка ударений (RUAccent) | в работе |
| Три голоса (Света, Маша, Дима) | в работе |
| Клонирование голоса | отложено, см. ADR-0004 |
| Экспорт WAV / MP3 | WAV в работе, MP3 отложен |

## Требования

- Windows 10/11, Linux или macOS
- Node.js 20+
- Python 3.10–3.12
- 4 ГБ ОЗУ минимум, 6 ГБ рекомендуется
- GPU не нужен

## Быстрый старт

```powershell
# 1. Зависимости Node
npm.cmd install

# 2. Зависимости движка (dev — для тестов)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "engine[dev]"

# 3. Запуск движка отдельно (проверка)
.\.venv\Scripts\python.exe -m mav_engine

# 4. Запуск приложения
npm.cmd start
```

## Проверка

```powershell
npm.cmd run check        # документация, интерфейс, синтаксис JS, тесты движка
npm.cmd run test:node    # сквозной путь: движок, /health, синтез, WAV
npm.cmd run docs:check   # только документация
npm.cmd run check:ui     # только согласованность интерфейса
```

`test:node` использует бэкенд `stub` и не требует моделей. Реальный синтез
проверяется отдельно после установки `engine[kokoro]`.

## Структура

```
MAV/
├─ electron/     главный процесс, окно, IPC
├─ renderer/     интерфейс студии
├─ engine/       Python-движок: FastAPI, бэкенды синтеза, нормализация текста
├─ docs/         архитектура, движки, ADR
├─ openspec/     предложения изменений
└─ scripts/      проверки и сборка
```

## Документация

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — как устроено приложение
- [docs/ENGINES.md](docs/ENGINES.md) — движки синтеза и их лицензии
- [docs/ROADMAP.md](docs/ROADMAP.md) — этапы
- [docs/adr/](docs/adr/) — принятые решения
- [THIRD-PARTY.md](THIRD-PARTY.md) — лицензии кода, весов и политика запретов
- [openspec/changes/russian-voice-studio/](openspec/changes/russian-voice-studio/) — предложение, проект, задачи

## Лицензия

Код — MIT, см. [LICENSE](LICENSE). Веса моделей не покрыты MIT.
