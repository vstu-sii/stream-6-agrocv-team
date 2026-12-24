# AgroCV — диагностика болезней растений по фото

[![CI](https://github.com/vstu-sii/stream-6-agrocv-team/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vstu-sii/stream-6-agrocv-team/actions/workflows/ci.yml)
[![Статус](https://img.shields.io/badge/status-in_development-yellow)](https://github.com/vstu-sii/stream-6-agrocv-team)
[![Курс](https://img.shields.io/badge/course-SII_2026-blue)](https://sii.sergeivolchkov.ru)

Проект курса «Системы искусственного интеллекта». 2026, 6 курс · AgroCV Team · stream-6-agrocv-team.

## О проекте

AgroCV — веб-приложение для садоводов. Его задача — помочь по фотографии
листа заметить признаки заболевания и вести историю обработок растений.

В первом сценарии садовод фотографирует лист яблони и получает предварительную
оценку состояния растения. Если по снимку нельзя сделать вывод, приложение
предлагает переснять лист. В справочнике доступны сведения о препаратах и ссылки на производителя. Журнал обработок запланирован для дальнейшей разработки. AgroCV не назначает лечение.

## Прод

[Стенд ЛР 1 на Render](https://agrocv.onrender.com/) относится к базовому API. Прототип ЛР 3 запускается локально. Публичный деплой ЛР 3 пока не выполнен.

## Структура репозитория

| Путь | Назначение |
|---|---|
| `frontend/` | HTML, CSS, JavaScript и Nginx. Вложенный `prototype/` — материалы ЛР 2 |
| `backend/` | FastAPI, модели данных, проверка изображений и адаптеры распознавания |
| `database/`, `migrations/` | Схема SQLite версии 1, ERD и последовательное обновление |
| `api/`, `ml/`, `experiments/` | Локальный API модели, инференс, трассировка и эксперименты AI-инженера |
| `host/` | Управление Qwen в Conda и SAM3 в WSL |
| `scripts/`, `tests/` | Запуск host и проверки |
| `docs/` | Требования, архитектура, эксперименты и инструкции |

## Архитектура

Nginx обслуживает интерфейс и передаёт запросы в FastAPI. API владеет файлом SQLite в томе `db-data`. При первом старте он применяет схему и миграции. Существующий файл версии 1 обновляется до версии 2. У ЛР 3 отдельный проект Compose и собственный том. База ЛР 2 не переносится автоматически.

- **mock** — режим по умолчанию. Браузер отправляет снимок без выбора сценария. API проверяет файл и возвращает демонстрационный результат без анализа моделью. Другие сценарии доступны для тестов через параметр `scenario` API. Веса и GPU не нужны.
- **host** — [локальный сервис Windows](docs/deploy.md) запускает [Qwen и SAM3](host/pipeline.py) из этого репозитория. [Путь запроса от UI до SQLite](docs/agent-workflow.md#цепочка-диагностики). Скрытого переключения на mock при ошибках нет.

## Требования

Для mock достаточно Docker с Compose v2. Для локальных тестов нужны Python 3.13 и зависимости из `requirements.txt`. Для AACT нужен Node.js 22+.

## Установка и запуск (dev)

Из корня репозитория без файла `.env` выполните

```sh
docker compose up
```

Откройте [AgroCV](http://127.0.0.1:8090/) и выберите JPEG или PNG до 10 МБ. [Описание API](http://127.0.0.1:8000/docs) доступно на порту 8000. Порты можно изменить в локальной копии [.env.example](.env.example). Для обновления после изменения исходников выполните `docker compose up -d --build --wait`. Остановка с сохранением тома — `docker compose down`.

### Контракт диагностики

1. `POST /v1/session` создаёт или продолжает анонимную сессию. Клиент сохраняет HttpOnly cookie.
2. `POST /v1/diagnoses?request_id=<UUID>` принимает бинарное тело с Content-Type image/jpeg или image/png. Возвращает 202 и id. Повтор с тем же ключом в сессии возвращает тот же id. Другая попытка во время обработки получает 409 BUSY. Повторить вручную.
3. `GET /v1/diagnoses/{id}` возвращает этап или итог. При успехе выбирается оценка после SAM3. При отсутствии листа можно показать первую гипотезу с оговоркой. Отказ второго Qwen требует пересъёмки. Технический сбой требует ручного повтора.
4. `POST /v1/diagnoses/{id}/feedback` с JSON `{"helpful":true}` сохраняет актуальный отзыв. После завершения доступ действует пять минут.
5. `GET /v1/drugs` читает пять информационных карточек из SQLite независимо от диагностики.

Оригинал и фрагмент нужны только для анализа. API хранит итог, источник, идентификаторы, состояние, длительность, версию, код ошибки и отзыв до 30 дней. Очистка выполняется при запуске и затем раз в минуту. Промежуточных гипотез в SQLite нет.

## Локальная разработка и CI

```sh
python -m venv .venv
# Windows PowerShell
.venv/Scripts/Activate.ps1
# Linux / macOS вместо предыдущей команды
# source .venv/bin/activate
python -m pip install -r requirements.txt ruff==0.17.1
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

Для отдельного API без Docker используйте `python -m uvicorn backend.main:app --port 8000` в одном процессе. Образ web нужен для проксирования запросов браузера. GitHub Actions выполняет проверки без весов. [Отчёт агентной разработки и ручной чек-лист](docs/agent-workflow.md).

### Контракт AI без GPU

Для тестов локального API модели используется отдельное окружение. OpenTelemetry SDK из `ml/requirements.txt` и FastAPI требуют разные версии OpenTelemetry API. Эти тесты используют настоящий локальный HTTP-сервер и трассировку с имитацией генерации.

```powershell
python -m venv .venv-ai
.venv-ai/Scripts/python -m pip install -r requirements-test.txt
.venv-ai/Scripts/python -m unittest tests.test_lab3 tests.ai.test_ai_integration -v
```

В Linux вместо `.venv-ai/Scripts/python` используйте `.venv-ai/bin/python`.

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
- [Концепты интерфейса ЛР 2](frontend/prototype/screenshots/)
- [Критерии качества](docs/quality/)
- [Руководство по запуску и развёртыванию](docs/deploy.md)

## Этап 3. Локальный анализ листьев

Команда `python -m experiments.lab3_pipeline` из окружения Qwen прогоняет dev-примеры через API и сохраняет измерения и HTML-дашборд. Постоянный API запускается командой `python -m api.server`.

- [Запуск с существующими окружениями Qwen и SAM3 в Windows или с одним окружением в WSL](docs/experiments/lab3-run.md)
- [Цифры baseline, условия измерения и выводы для продукта](docs/experiments/lab3.md)
- [Контракт локального API](api/openapi.yaml)
