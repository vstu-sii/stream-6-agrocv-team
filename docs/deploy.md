# Развёртывание AgroCV

## ЛР 3. Локальный стенд

[Обычный запуск mock](../README.md#установка-и-запуск-dev) не требует внешних моделей. `compose.dev.yml` подключает тот же `compose.yml`. Вариант host предназначен для ПК AI-инженера с Docker Desktop, Windows Conda, NVIDIA GPU и WSL. Это отдельная проверка, требующая реальных весов.

## Подготовка host

1. Модули AI включены в эту ветку из [ревизии 4076513](https://github.com/vstu-sii/stream-6-agrocv-team/tree/4076513). Дополнительная копия не требуется. Оставить файлы весов на компьютере AI-инженера. Сверить установленные окружения с [оригинальной инструкцией](https://github.com/vstu-sii/stream-6-agrocv-team/blob/4076513/docs/experiments/lab3-run.md). Ожидается Qwen3-VL-4B-Instruct NF4, PyTorch 2.5.1+cu121 в Conda и совместимая SAM3 в WSL.
2. Создать в Delivery локальную `.venv` Python 3.13, установить в неё `requirements.txt`. Это отдельная среда сервиса Windows. Не устанавливать эти зависимости поверх Conda AI-инженера.
3. В корне Delivery скопировать `.env.example` в `.env`, если своего файла ещё нет. Оставить `AI_PROJECT_PATH=.` для встроенного кода. Для отдельной копии указать её абсолютный Windows-путь. Задать `SAM_PYTHON` и `SAM_CHECKPOINT` в формате Linux относительно AI-проекта или абсолютные. Проект и TEMP должны находиться на локальных дисках, доступных в WSL через /mnt. Файл sam3-env.sh в корне доверенной AI-копии подключается при наличии.
4. Из Anaconda PowerShell с активным Qwen перейти в Delivery. Не активировать здесь .venv. Проверить, что `(Get-Command python).Source` указывает на Conda. Если snapshot лежит вне `weights/qwen/<revision>`, задать переменную окружения AGROCV_4B_SNAPSHOT в этом терминале.

```powershell
wsl.exe --list --verbose
# Подставить фактическое имя дистрибутива
.\scripts\start-host.ps1 -Distro Ubuntu
```

Скрипт показывает ревизию и проверяет наличие модулей, доступность Docker, CUDA, snapshot и путей SAM3. Сервис привязан к 127.0.0.1:8766. На каждый запуск создаётся временный токен. Контейнер API обращается к нему через host.docker.internal. Не публикуйте содержимое окружения, вывод compose config с подставленными переменными или Docker inspect. Для проверки только сетевого пути из работающего mock запустить `.venv/Scripts/python scripts/check_bridge.py`. Тест использует свободный порт, временный обработчик и синтетические данные.

## Проверка с весами

Открыть [веб-интерфейс](http://127.0.0.1:8090/), убедиться в отметке «Локальные модели». Проверить контрольное фото DEV-003 и размытое DEV-006 по инструкции AI. Проверить 409 при параллельной попытке. Не прерывать процесс при занятой GPU. После завершения остановить через Ctrl+C. При необходимости остановить контейнеры командой `docker compose down`.

Сервис запускает `experiments.lab3_pipeline` с одним снимком и одним повтором, затем `experiments.sam3_crops` в WSL и при наличии фрагмента повторяет Qwen. В `data/host.log` смотреть идентификаторы и длительность вызовов. Временный каталог %TEMP%/agrocv-host очищается после прогона и при следующем запуске после аварии. Исходные трассы эксперимента временные. Фиксировать для отчёта только обезличенные метаданные. После проверки удалить локальный журнал. Пределы времени на один Qwen 360 с и SAM3 300 с предварительные.

При недоступности host `/readyz` отдаёт 503. Проверить пути, лог Windows, Docker Desktop и WSL. Запасной вариант прямого запуска API на Windows с интеграцией кода пайплайна пока остаётся проектным решением.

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
4. Для ЛР 1 использовалась переменная `APP_STAGE=prod`. В ЛР 3 она больше не управляет режимом.
5. **Create Web Service** — Render соберёт образ и выдаст публичный URL вида
   `https://<имя-сервиса>.onrender.com`.
6. Проверить: `GET /healthz` должен содержать `"status":"ok"`.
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

## Проверка с контрольным снимком в режиме host

После запуска start-host.ps1 из другого терминала в корне проекта выполните

```powershell
$id = .venv/Scripts/python scripts/smoke.py --host-photo test_apple.png
if ($LASTEXITCODE) { throw 'Проверка host не завершена' }
docker compose exec -T api python scripts/check_storage.py $id
Select-String -Path data/host.log -SimpleMatch $id
```

Команда загружает контрольный PNG через Nginx и создаёт тестовый положительный отзыв. Для отчёта сохраните идентификатор, режим, итог, длительность и технические строки вызовов Qwen. Для чёткого снимка ожидаются original и crop. Сверьте результат с [экспериментом AI](experiments/lab3.md). Проверка подтверждает путь запроса, точность модели оценивается отдельно. Данные этого прогона ещё не получены.
