# AgroCV — диагностика болезней растений по фото

[![CI](https://github.com/vstu-sii/stream-6-agrocv-team/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vstu-sii/stream-6-agrocv-team/actions/workflows/ci.yml)
[![Статус](https://img.shields.io/badge/status-in_development-yellow)](https://github.com/vstu-sii/stream-6-agrocv-team)
[![Курс](https://img.shields.io/badge/course-SII_2026-blue)](https://sii.sergeivolchkov.ru)

Проект курса «Системы искусственного интеллекта».

## О проекте

AgroCV — веб-приложение для садоводов. Его задача — помочь по фотографии
листа заметить признаки заболевания и вести историю обработок растений.

В первом сценарии садовод фотографирует лист яблони и получает предварительную
оценку состояния растения. Если по снимку нельзя сделать вывод, приложение
предлагает переснять лист. В справочнике доступны сведения о препаратах и ссылки
на производителя. В текущем прототипе можно оценить полезность результата.
В целевой версии садовод сможет самостоятельно выбрать препарат из справочника
и записать обработку в журнал даже без предварительной диагностики.
AgroCV не назначает лечение.

## Прод

[Публичный стенд AgroCV на Render](https://agrocv.onrender.com/) демонстрирует
базовый API ЛР 1 (`GET /`, `GET /healthz`, `GET /docs`). Для знакомства с текущим
веб-прототипом и локальной базой данных [запустите проект через Docker Compose](#установка-и-запуск-dev).

Публичное развёртывание прототипа ЛР 3 пока не выполнено.

Для ЛР 4 предусмотрены [локальная доставка релизов из main](docs/environments.md)
и [мониторинг диагностик](monitoring/README.md). Dev, staging и prod
по умолчанию используют mock и поддерживают общий мост host.

## Структура репозитория

```text
.
├── .github/workflows/
│   ├── ci.yml              # проверки и сборка в GitHub Actions
│   └── evals.yml           # проверки качества
├── api/                    # локальный API модели
├── backend/
│   ├── __init__.py
│   ├── config.py           # настройки из переменных окружения
│   ├── database.py         # подключение и инициализация SQLite
│   ├── inference.py        # режимы mock и host
│   ├── main.py             # HTTP API на FastAPI
│   └── models/             # выбор итоговой оценки
├── database/
│   ├── schema.sql          # схема базы данных
│   ├── seed.sql            # начальное наполнение справочников
│   ├── erd.puml            # диаграмма связей таблиц
│   └── erd.svg             # визуализация схемы
├── docs/
│   ├── adr/                # архитектурные решения
│   ├── architecture/       # диаграммы C4 в PlantUML и SVG
│   ├── experiments/        # результаты экспериментов с моделями
│   ├── agent-workflow.md   # отчёт о разработке прототипа
│   ├── quality/            # критерии качества и план проверок
│   ├── deploy.md           # запуск и развёртывание
│   └── prd.md              # требования к продукту
├── experiments/            # эксперименты AI-инженера
├── frontend/
│   ├── prototype/          # концепты интерфейса
│   ├── Dockerfile          # образ веб-приложения
│   ├── index.html          # пользовательский интерфейс
│   ├── main.js             # взаимодействие с API
│   ├── nginx.conf          # настройки Nginx
│   └── style.css           # оформление интерфейса
├── host/                   # запуск локальных моделей
├── migrations/             # миграции SQLite
├── ml/                     # модели и трассировка
├── scripts/                # запуск и интеграционные проверки
├── tests/
│   ├── ai/                 # интеграционные тесты модели
│   ├── evals/              # проверки качества
│   ├── test_api.py         # тесты API
│   ├── test_architecture.py # границы доступа к SQLite
│   ├── test_database.py    # тесты SQLite
│   ├── test_host.py        # локальный пайплайн
│   └── test_lab3.py        # тесты AI-инженера
├── .dockerignore
├── .env.example            # пример настроек окружения
├── .gitignore
├── aact.config.ts          # правила проверки архитектуры
├── compose.dev.yml         # локальное окружение
├── compose.yml             # подключает compose.dev.yml
├── Dockerfile              # образ API
├── pyproject.toml          # настройки Python и Ruff
├── README.md
├── requirements-test.txt   # зависимости тестирования AI
└── requirements.txt        # зависимости API
```

## Архитектура (текущее состояние)

В локальном окружении запускаются два контейнера.

| Сервис | Назначение |
|---|---|
| `web` | Nginx обслуживает интерфейс и передаёт запросы в API |
| `api` | FastAPI принимает фотографии, управляет диагностикой, выдаёт справочник и сохраняет результаты в SQLite |

При первом запуске API создаёт базу `/data/agrocv.db`, применяет миграции
и заполняет справочники. Файл хранится в томе `db-data` и сохраняется при пересоздании
контейнера. На [диаграмме C4 Container](docs/architecture/rendered/c4-container.svg)
SQLite показана как отдельное хранилище. API работает с файлом напрямую.

Проект `agrocv-lab3` использует собственный том. База ЛР 2 автоматически
не переносится. При подключении базы версии 1 API обновляет её до версии 2.

| Режим | Назначение |
|---|---|
| `mock` | Демонстрация на облачном сервере с Compose или локально. API проверяет файл и имитирует результат без анализа моделью. Включён по умолчанию |
| `host` | [Локальный сервис Windows](docs/deploy.md) запускает Qwen в Conda и SAM3 в WSL |

В режиме `host` Qwen анализирует исходный снимок, SAM3 выделяет лист,
а Qwen повторяет анализ на выделенном фрагменте. При техническом сбое SAM3
или второго вызова Qwen приложение показывает содержательную первую оценку
с предупреждением. Если её нет, предлагается ручной повтор. Автоматического
переключения на mock нет. [Путь запроса от интерфейса до SQLite](docs/agent-workflow.md#цепочка-диагностики).

## Требования

- Для запуска демонстрационного стенда — Docker и Docker Compose v2.24+.
- Для разработки API без Docker — Python 3.13 и pip.
- Для локальных проверок — Ruff 0.17.1 и Node.js 22+ с npm для AACT.
- Для диагностики в host — Windows, Docker Desktop, NVIDIA GPU, Conda с Qwen,
  WSL с SAM3, локальные веса и Python 3.11 или 3.13 для сервиса Windows.

## Установка и запуск (dev)

Из корня рабочей копии запустите демонстрационный стенд без `.env`.

```bash
docker compose up
```

Откройте [AgroCV](http://127.0.0.1:8090/) и выберите JPEG или PNG до 10 МБ.
Для запуска с весами следуйте [инструкции host](docs/deploy.md).

Для фонового запуска с пересборкой выберите один из двух вариантов.
Стандартный `compose.yml` подключает `compose.dev.yml`.

```bash
docker compose up -d --build --wait
docker compose ps
```

Явный запуск той же конфигурации

```bash
docker compose -f compose.dev.yml up -d --build --wait
docker compose -f compose.dev.yml ps
```

Оба сервиса должны перейти в состояние `healthy`.
Чтобы изменить порты, скопируйте [.env.example](.env.example) в `.env`
и задайте `WEB_PORT` и `API_PORT`.

| Адрес по умолчанию | Описание |
|---|---|
| <http://127.0.0.1:8090/> | Веб-приложение |
| <http://127.0.0.1:8000/> | Состояние API и текущий режим |
| <http://127.0.0.1:8000/healthz> | Работоспособность API |
| <http://127.0.0.1:8000/readyz> | Готовность SQLite и выбранного режима диагностики |
| <http://127.0.0.1:8000/docs> | Интерактивная документация Swagger UI |
| <http://127.0.0.1:8000/v1/drugs> | Справочник препаратов из SQLite |

Для проверки API, просмотра логов и остановки сервисов используйте

```bash
curl -fsS http://127.0.0.1:8000/healthz
docker compose -f compose.dev.yml logs --tail 30 api
docker compose -f compose.dev.yml down
```

В Windows PowerShell используйте `curl.exe`. Команда `down` сохраняет данные.
Флаг `-v` удаляет том вместе с базой.

### Контракт диагностики

| Метод | Маршрут | Назначение |
|---|---|---|
| POST | `/v1/session` | Создать или продолжить анонимную сессию |
| POST | `/v1/diagnoses?request_id=<UUID>` | Отправить JPEG или PNG в теле запроса и получить идентификатор |
| GET | `/v1/diagnoses/{id}` | Получить этап обработки или результат |
| POST | `/v1/diagnoses/{id}/feedback` | Сохранить отзыв `{"helpful":true}` или `{"helpful":false}` |
| GET | `/v1/drugs` | Получить справочник независимо от диагностики |

Клиент сохраняет cookie сессии. Повтор с тем же UUID возвращает прежний
идентификатор. При `409 BUSY` повторите запрос вручную после завершения анализа.
Фотографии удаляются после обработки. Итог, технические данные и отзыв
хранятся до 30 дней.

## Локальная разработка без Docker

Создайте виртуальное окружение и активируйте его в своей оболочке.

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux / macOS
source .venv/bin/activate
```

Установите зависимости и запустите API.

```bash
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload --port 8000
```

При таком запуске SQLite использует локальный файл `data/agrocv.db`.
Другой путь можно указать в переменной окружения `DATABASE_PATH`.

## CI/CD

[GitHub Actions](.github/workflows/ci.yml) запускает проверки при открытии
и обновлении PR в `main`, а также при пушах в `main`, `lab3-*` и `lab4-delivery-infrastructure`.
Бейдж в начале страницы показывает состояние `main`.

| Проверка | Что выполняется |
|---|---|
| Lint | Статическая проверка Python-кода с Ruff |
| Delivery tests | API, SQLite, host и архитектурные ограничения |
| AI API and trace integration (CPU) | Контракты модели, интеграция и трассировка без GPU |
| Format | Проверка форматирования Python-кода |
| Architecture | Проверка диаграммы C4 Container с помощью AACT |
| Build | Сборка образов, запуск Compose, диагностика и проверка SQLite после перезапуска |
| Staging parity and isolation | [Сверка образов и проверка изоляции staging и prod](docs/environments.md) в режиме mock |

[Проверки качества](.github/workflows/evals.yml) выполняются отдельным процессом.

Основные проверки можно повторить локально в активированном окружении.

```bash
python -m pip install "ruff==0.17.1"
ruff check .
ruff format --check .
python -m unittest tests.test_api tests.test_architecture tests.test_database tests.test_host -v
npx --yes aact@beta check
docker compose -f compose.dev.yml config -q
docker compose up -d --build --wait
python scripts/smoke.py
# Сохраните выведенный UUID для проверки после перезапуска
docker compose restart
docker compose up -d --wait
docker compose exec -T api python scripts/check_storage.py ВАШ_UUID
```

### Контракт AI без GPU

Для тестов локального API модели используется отдельное окружение. OpenTelemetry SDK из `ml/requirements.txt` и FastAPI требуют разные версии OpenTelemetry API. Эти тесты используют настоящий локальный HTTP-сервер и трассировку с имитацией генерации.

```powershell
python -m venv .venv-ai
.venv-ai/Scripts/python -m pip install -r requirements-test.txt
.venv-ai/Scripts/python -m unittest tests.test_lab3 tests.ai.test_ai_integration -v
```

В Linux вместо `.venv-ai/Scripts/python` используйте `.venv-ai/bin/python`.

## Команда

2026, 6 курс · AgroCV Team · `stream-6-agrocv-team`

| Роль | Основные задачи |
|---|---|
| Product / Vision Owner | Исследование аудитории, гипотезы и пользовательские сценарии |
| AI Engineer | Выбор модели, эксперименты и качество распознавания |
| Delivery Engineer | Приложение, хранение данных, CI/CD и развёртывание |
| AI Quality & Safety Engineer | Оценка качества, регрессионные проверки и безопасность модели |

## Этап 3. Локальный анализ листьев

Команда `python -m experiments.lab3_pipeline` из окружения Qwen прогоняет dev-примеры через API и сохраняет измерения и HTML-дашборд. Постоянный API запускается командой `python -m api.server`.

- [Запуск с существующими окружениями Qwen и SAM3 в Windows или с одним окружением в WSL](docs/experiments/lab3-run.md)
- [Цифры baseline, условия измерения и выводы для продукта](docs/experiments/lab3.md)
- [Контракт локального API](api/openapi.yaml)

## Документация

- [Требования к продукту](docs/prd.md) и [глоссарий](docs/glossary.md)
- [C4-архитектура — Context и Container в PlantUML и SVG](docs/architecture/README.md)
- [Архитектурные решения (ADR)](docs/adr/)
- [Схема базы данных](database/schema.sql) и [диаграмма связей (ERD)](database/erd.svg)
- [Концепты пользовательского интерфейса](frontend/prototype/screenshots/)
- [Критерии качества](docs/quality/)
- [Руководство по запуску и развёртыванию](docs/deploy.md)
- [Отчёт о разработке прототипа](docs/agent-workflow.md)
- [Миграции базы данных](migrations/)
