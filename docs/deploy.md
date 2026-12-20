# Развёртывание AgroCV

## ЛР 2. Локальный стенд

Из корня проекта выполните `docker compose -f compose.dev.yml up -d --build --wait`.
Сеть Compose создаётся автоматически. Оба порта опубликованы только на
127.0.0.1. Статические страницы работают независимо от готовности API,
поэтому зависимости запуска между web и api нет.

| Команда или параметр | Назначение |
|---|---|
| `-f compose.dev.yml` | Выбрать конфигурацию стенда |
| `up -d` | Создать сеть, том и контейнеры, запустить их в фоне |
| `--build` | Пересобрать образ API с кодом и SQL из рабочей копии |
| `--wait` | Дождаться успешных проверок готовности обоих сервисов |
| `8090:80`, `8000:8000` | Перенаправить порты компьютера на порты Nginx и Uvicorn |
| `:ro` | Подключить каталог прототипа к Nginx только для чтения |
| `db-data:/data` | Дать приложению постоянный каталог для SQLite |
| `wget -qO- http://127.0.0.1/` | Проверить выдачу главной страницы внутри web. Команда выводит ответ в стандартный поток |
| `exec uvicorn app.main:app` | Запустить объект FastAPI из модуля app.main. Замена оболочки позволяет Uvicorn принимать сигналы остановки |
| `--host 0.0.0.0` | Принимать соединения на интерфейсах контейнера. Доступ с хоста ограничивают привязки портов Compose |
| `urllib.request.urlopen` в Dockerfile | Опросить /healthz внутри API с тайм-аутом. Ошибка HTTP завершает команду с ненулевым кодом |
| `ps`, `logs --tail 30 api` | Посмотреть состояние и последние сообщения API |
| `down` | Остановить и удалить контейнеры и сеть, оставив именованный том |

Проверка данных на запущенном стенде

```bash
docker compose -f compose.dev.yml exec -T api python -c "from app.config import DATABASE_PATH; import sqlite3; db=sqlite3.connect(DATABASE_PATH); print(db.execute('SELECT name FROM drugs ORDER BY id').fetchall())"
docker compose -f compose.dev.yml up -d --force-recreate --wait api
curl -fsS http://127.0.0.1:8000/v1/drugs
```

Первая команда выполняет Python внутри API без интерактивного терминала.
Вторая заменяет контейнер, сохраняя том. В справочнике должны остаться те же
две учебные записи без дубликатов. Эта проверка не запускает AI-модель.

## ЛР 1. История публичного стенда

В ЛР 1 на Render развернули базовый API (`GET /`, `GET /healthz` и `GET /docs`).
На [бесплатном тарифе](https://render.com/docs/free) локальный файл SQLite
теряется при перезапуске, засыпании или деплое. Для ЛР 3 потребуется
постоянное хранилище и машина с подходящей GPU.

## Хостинг: Render

Выбран за бесплатный тариф, деплой прямо из GitHub-репозитория и нативную
поддержку Docker: не нужно ничего настраивать под конкретную платформу.

## Как задеплоить (один раз, вручную)

1. Зайти на [render.com](https://render.com) через GitHub-аккаунт.
2. **New** → **Web Service** → подключить публичный репозиторий `vstu-sii/stream-6-agrocv-team`.
3. Настройки сервиса:
   - Runtime: **Docker** — Render возьмёт `Dockerfile` из корня;
   - Branch: `lab1-delivery-initiation` (после merge — `main`);
   - Instance type: **Free**;
   - Health Check Path: `/healthz`;
   - Root Directory: пусто.
4. В переменных окружения указать `APP_STAGE=prod`.
5. **Create Web Service** — Render соберёт образ и выдаст публичный URL вида
   `https://<имя-сервиса>.onrender.com`.
6. Проверить: `GET /healthz` должен вернуть `{"status":"ok"}`.
7. Вписать URL в [README.md](../README.md), раздел «Прод», и сюда:

   **Прод-URL:** https://agrocv.onrender.com

## Дальнейшие деплои

Render передеплоивает сервис автоматически при пуше в отслеживаемую ветку
(Auto-Deploy включён по умолчанию). Шаги выше нужны только один раз — при
первом подключении репозитория.

> Сервис создан из ветки `lab1-delivery-initiation` — так нужно, чтобы
> задеплоить до merge PR. После merge: Render Dashboard → сервис → Settings →
> Build & Deploy → переключить Branch на `main`.

## Ограничение бесплатного тарифа

Free тариф Render усыпляет инстанс после простоя, и первый
запрос к «спящему» сервису отвечает долго (десятки секунд). Для заглушки это допустимо; если в
дальнейшем понадобится стабильная латентность — переходить на платный
план или другие варианты.

## Откат

Render Dashboard → Service → Events → выбрать предыдущий успешный деплой →
**Rollback**.

## Прописать адрес на платформе

У платформы Disputa есть метод «адрес стенда своего репозитория: где
развёрнута работа». Адрес сообщается один раз:

```sh
curl -s -X POST -H "Authorization: Bearer $DISPUTA_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"url": "https://<имя-сервиса>.onrender.com"}' \
  "$DISPUTA_URL/api/v1/collaborators/<collaboratorId>/deploy"
```

`<collaboratorId>` — значение `items[].id` из
`GET /api/v1/runs/stream-6/me/repos`. После этого адрес виден в карточке
работы как место, где развёрнута сдача.

## Проверка перед деплоем

```bash
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
docker compose -f compose.dev.yml up -d --build
curl -fsS http://127.0.0.1:8000/healthz
docker compose -f compose.dev.yml down
```
