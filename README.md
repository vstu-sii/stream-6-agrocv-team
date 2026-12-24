# stream-6-agrocv-team
2026, 6 курс · AgroCV Team

## Этап 3. Локальный анализ листьев

Команда `python -m experiments.lab3_pipeline` из окружения Qwen прогоняет dev-примеры через API и сохраняет измерения и HTML-дашборд. Постоянный API запускается командой `python -m api.server`.

- [Запуск с существующими окружениями Qwen и SAM3 в Windows или с одним окружением в WSL](docs/experiments/lab3-run.md)
- [Цифры baseline, условия измерения и выводы для продукта](docs/experiments/lab3.md)
- [Контракт локального API](api/openapi.yaml)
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
предлагает переснять лист. В журнале можно самостоятельно выбрать препарат
из справочника и записать обработку даже без предварительной диагностики.
AgroCV не назначает лечение.

## Прод

[Публичный стенд AgroCV на Render](https://agrocv.onrender.com/) демонстрирует
базовый API (`GET /`, `GET /healthz`, `GET /docs`). Для знакомства с текущим
веб-прототипом и локальной базой данных [запустите проект через Docker Compose](#установка-и-запуск-dev).

## Структура репозитория

```text
.
├── .github/workflows/
│   └── ci.yml              # проверки и сборка в GitHub Actions
├── app/
│   ├── __init__.py
│   ├── config.py           # настройки из переменных окружения
│   ├── database.py         # подключение и инициализация SQLite
│   └── main.py             # HTTP API на FastAPI
├── database/
│   ├── schema.sql          # схема базы данных
│   ├── seed.sql            # начальное наполнение справочников
│   ├── erd.puml            # диаграмма связей таблиц
│   └── erd.svg             # визуализация схемы
├── docs/
│   ├── adr/                # архитектурные решения
│   ├── architecture/       # диаграммы C4 в PlantUML и SVG
│   ├── quality/            # критерии качества и план проверок
│   ├── deploy.md           # запуск и развёртывание
│   └── prd.md              # требования к продукту
├── frontend/
│   └── prototype/          # веб-прототип и скриншоты
├── tests/
│   └── test_database.py    # тесты SQLite
├── .dockerignore
├── .env.example            # пример настроек окружения
├── .gitignore
├── aact.config.ts          # правила проверки архитектуры
├── compose.dev.yml         # локальное окружение
├── compose.yml             # подключает compose.dev.yml
├── Dockerfile              # образ API
├── pyproject.toml          # настройки Python и Ruff
├── README.md
└── requirements.txt        # зависимости API
```

## Архитектура (текущее состояние)

В локальном окружении запускаются два контейнера.

| Сервис | Назначение |
|---|---|
| `web` | Nginx раздаёт статический прототип с экранами загрузки фото, результата и журнала |
| `api` | FastAPI открывает SQLite, выдаёт справочник препаратов и имитирует ответы модели |

При первом запуске API создаёт базу `/data/agrocv.db` и заполняет справочники
учебными данными. Файл хранится в томе `db-data` и сохраняется при пересоздании
контейнера. На [диаграмме C4 Container](docs/architecture/rendered/c4-container.svg)
SQLite показана как отдельное хранилище. API работает с файлом напрямую.

В целевой версии веб-клиент передаёт фото в API для локального анализа.
Пока экраны показывают демонстрационные данные, фотографии не отправляются,
форма журнала не сохраняет записи. Для запуска прототипа не нужны GPU и веса модели.

## Требования

- Для запуска всего проекта — Docker и Docker Compose v2.24+.
- Для разработки API без Docker — Python 3.13 и pip.
- Для локальных проверок — Ruff 0.17.1 и Node.js 22+ с npm для AACT.

## Установка и запуск (dev)

Из корня рабочей копии выполните

```bash
docker compose -f compose.dev.yml up -d --build --wait
docker compose -f compose.dev.yml ps
```

Оба сервиса должны перейти в состояние `healthy`. Для запуска с настройками
по умолчанию достаточно `docker compose up -d --build --wait`.
Чтобы изменить порты, скопируйте [.env.example](.env.example) в `.env`
и задайте `WEB_PORT` и `API_PORT`.

| Адрес по умолчанию | Описание |
|---|---|
| <http://127.0.0.1:8090/> | Веб-прототип |
| <http://127.0.0.1:8000/> | Версия API и конфигурация стенда |
| <http://127.0.0.1:8000/healthz> | Готовность API и доступность SQLite |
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
python -m uvicorn app.main:app --reload --port 8000
```

При таком запуске SQLite использует локальный файл `data/agrocv.db`.
Другой путь можно указать в переменной окружения `DATABASE_PATH`.

## CI/CD

[GitHub Actions](.github/workflows/ci.yml) запускает проверки при открытии
и обновлении PR в `main`, а также при пушах в `main` и ветки `lab2-*`.
Бейдж в начале страницы показывает состояние `main`.

| Проверка | Что выполняется |
|---|---|
| Lint | Ruff и тесты инициализации, связей и целостности SQLite |
| Format | Проверка форматирования Python-кода |
| Architecture | Проверка диаграммы C4 Container с помощью AACT |
| Build | Сборка Docker-образа, проверка Compose и запуск API с запросом к `/healthz` |

Основные проверки можно повторить локально в активированном окружении.

```bash
python -m pip install "ruff==0.17.1"
ruff check .
ruff format --check .
python -m unittest discover -s tests -v
npx --yes aact@beta check
docker compose -f compose.dev.yml config -q
docker build -t agrocv-api:local .
```

## Команда

| Роль | Основные задачи |
|---|---|
| Product / Vision Owner | Исследование аудитории, гипотезы и пользовательские сценарии |
| AI Engineer | Выбор модели, эксперименты и качество распознавания |
| Delivery Engineer | Приложение, хранение данных, CI/CD и развёртывание |
| AI Quality & Safety Engineer | Оценка качества, регрессионные проверки и безопасность модели |

## Документация

- [Требования к продукту](docs/prd.md) и [глоссарий](docs/glossary.md)
- [C4-архитектура — Context и Container в PlantUML и SVG](docs/architecture/README.md)
- [Архитектурные решения (ADR)](docs/adr/)
- [Схема базы данных](database/schema.sql) и [диаграмма связей (ERD)](database/erd.svg)
- [Скриншоты веб-прототипа](frontend/prototype/screenshots/)
- [Критерии качества](docs/quality/)
- [Руководство по запуску и развёртыванию](docs/deploy.md)
