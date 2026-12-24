# Архитектура AgroCV · ЛР 3

## Контекст

Садовод загружает фотографию одного листа яблони, видит предварительную оценку или просьбу переснять лист и может оценить полезность. Справочник работает независимо. [Исходник](c4-context.puml)

![Контекст](rendered/c4-context.svg)

## Контейнеры демонстрационного стенда (mock)

Диаграмма описывает развёртывание на облачной виртуальной машине или локально по одной конфигурации (`compose.yml` подключает `compose.dev.yml`). В обоих случаях web и api работают в отдельных контейнерах, а файл SQLite находится в томе API. Публичный стенд ЛР 3 пока не развёрнут.

[Исходник mock](c4-container.puml). В Compose два процесса приложения в отдельных контейнерах. Nginx раздаёт интерфейс и проксирует запросы. FastAPI выполняет проверки, имитирует этапы, выбирает результат и управляет SQLite. У SQLite собственная граница хранения на C4 и постоянный том API. Отдельный сервер БД ей не нужен.

![Контейнеры mock](rendered/c4-container.svg)

## Локальный запуск с моделями (host)

На [стенде AI-инженера](../deploy.md) интерфейс и хранилище остаются теми же. Вместо имитации API обращается к отдельному процессу на Windows по HTTP. Он последовательно запускает Qwen в Conda, SAM3 в WSL и при наличии фрагмента снова Qwen в Conda. Этот процесс находится за пределами Compose и на диаграмме mock не показан.

## Проверка

`npx --yes aact@beta check` проверяет основной режим mock из [конфигурации](../../aact.config.ts). Тег repo отмечает единственного владельца SQLite в этом режиме. [Тест границ](../../tests/test_architecture.py) проверяет, что только API обращается к SQLite.

[ERD](../../database/erd.svg) · [Исходник ERD](../../database/erd.puml) · [Схема версии 1](../../database/schema.sql) · [Миграция версии 2](../../migrations/002_prototype.sql).

Для пересборки в PowerShell из корня проекта

```powershell
docker run --rm -v "$($PWD.Path):/data" plantuml/plantuml -charset UTF-8 -tsvg -o rendered /data/docs/architecture/c4-context.puml /data/docs/architecture/c4-container.puml
docker run --rm -v "$($PWD.Path):/data" plantuml/plantuml -charset UTF-8 -tsvg /data/database/erd.puml
```
