# Запуск этапа 3

Парный прогон `paired-20261214-204807` состоит из трёх последовательных этапов: Qwen в Windows обрабатывает исходные кадры, SAM3 в WSL готовит кропы, затем Qwen в Windows читает manifest кропов. Оба процесса видят один каталог проекта как `D:\sam3_project` и `/mnt/d/sam3_project`. [Результаты и метрики](lab3.md)

## Подготовка к повторению на рабочем устройстве

Откройте **Anaconda PowerShell Prompt** с активным окружением Qwen. Нужны полный проект (включая `api/server.py`), локальный snapshot Qwen и установленная в WSL SAM3 с весами `weights/sam3.pt`. Команды рассчитаны на уже настроенные окружения.

```powershell
$Root = 'D:\sam3_project'
Set-Location $Root
$QwenPython = (python -c "import sys; print(sys.executable)").Trim()
$env:TEMP = "$Root\.tmp\windows"
$env:TMP = $env:TEMP
$env:XDG_CACHE_HOME = "$Root\.cache\windows"
$env:PIP_CACHE_DIR = "$env:XDG_CACHE_HOME\pip"
$env:HF_HOME = "$env:XDG_CACHE_HOME\huggingface"
$env:HF_HUB_CACHE = "$env:HF_HOME\hub"
$env:CUDA_CACHE_PATH = "$env:XDG_CACHE_HOME\cuda"
$env:TORCH_HOME = "$env:XDG_CACHE_HOME\torch"
$env:TORCHINDUCTOR_CACHE_DIR = "$env:XDG_CACHE_HOME\inductor"
$env:TRITON_CACHE_DIR = "$env:XDG_CACHE_HOME\triton"
New-Item -ItemType Directory -Force $env:TEMP, $env:XDG_CACHE_HOME | Out-Null
$env:HF_HUB_OFFLINE = '1'
$revision = 'ebb281ec70b05090aa6165b016eac8ec08e71b17'
if (-not $env:AGROCV_4B_SNAPSHOT) {
    $env:AGROCV_4B_SNAPSHOT = "$Root\weights\qwen\$revision"
}
& $QwenPython -c "from ml.contract import PRIMARY, profiles; p=profiles()[PRIMARY]; print(p.path, p.public())"
wsl.exe --list --verbose
```

Проверьте `local_available: True`. Если веса лежат в существующем кэше Anaconda, укажите в `AGROCV_4B_SNAPSHOT` каталог `huggingface_cache/hub/models--Qwen--Qwen3-VL-4B-Instruct/snapshots/<commit>`. Установка недостающих зависимостей API выполняется один раз командой `& $QwenPython -m pip install -r ml/requirements.txt` в предназначенном для проекта окружении.

Укажите в следующем блоке точное имя дистрибутива из вывода WSL, где установлен SAM3. Имя дистрибутива журналы прогона не сохраняют. В WSL ожидаются рабочий интерпретатор `.venv-sam3/bin/python` и локальный файл весов. Если проект должен размещаться на D:, проверьте также размещение виртуального диска и swap WSL на целевом ПК.

```powershell
$Distro = Read-Host 'Имя дистрибутива WSL с SAM3'
wsl.exe -d $Distro -- /mnt/d/sam3_project/.venv-sam3/bin/python -c "import torch; from sam3.model_builder import build_sam3_image_model; print(torch.cuda.is_available())"
Test-Path .\weights\sam3.pt
```

## Парный прогон

В том же PowerShell выполните блок целиком. Новый каталог для каждой серии сохраняет результаты предыдущих запусков. Если на рабочем ПК есть `sam3-env.sh`, команда загрузит его настройки перед запуском SAM3.

```powershell
& {
    $Run = "runs/paired-$(Get-Date -Format yyyyMMdd-HHmmss)"
    & $QwenPython -m experiments.lab3_pipeline --out "$Run/original"
    if ($LASTEXITCODE -ne 0) { throw "Проверьте результаты Qwen в $Run/original" }

    $SamCommand = "set -e; cd /mnt/d/sam3_project; if test -f ./sam3-env.sh; then source ./sam3-env.sh; fi; HF_HUB_OFFLINE=1 .venv-sam3/bin/python -m experiments.sam3_crops --checkpoint weights/sam3.pt --manifest experiments/lab3_cases.json --out '$Run/crops'"
    wsl.exe -d $Distro -- bash -c $SamCommand
    if (-not (Test-Path "$Run/crops/cases.json")) { throw "Отсутствует $Run/crops/cases.json" }

    & $QwenPython -m experiments.lab3_pipeline --manifest "$Run/crops/cases.json" --out "$Run/segmented"
    Write-Host "Код последнего этапа: $LASTEXITCODE. Каталог: $Root/$Run"
}
```

Если SAM3 не обнаружила лист, соответствующая запись с `sam3_error` остаётся в `crops/cases.json`. Продолжайте с созданным manifest: runner обработает доступные кропы и перенесёт пропуски в итоговую сводку. Поэтому возможен код выхода 1 даже после записи всех запланированных строк. Именно такой исход по размытому снимку виден в [сводке последнего прогона](lab3-gpu-run/segmented/summary.json).

Для просмотра сравните `original/full-frame/metrics/requests.jsonl` и `segmented/full-frame/metrics/requests.jsonl` по `id`; дашборды лежат рядом с каталогами `metrics`. В `crops/cases.json` указаны рамка, хеш весов и время сегментации. Для передачи вместе с репозиторием отобраны [метрики полного кадра](lab3-gpu-run/original/requests.jsonl), [метрики по кропам](lab3-gpu-run/segmented/requests.jsonl) и [записи SAM3](lab3-gpu-run/crops/cases.json).

## Постоянный API для клиента

В отдельном окне запустите сервис из корня проекта и оставьте его работающим.

```powershell
& $QwenPython -m api.server
```

Во втором PowerShell из корня проекта выполните запрос. Токен создаётся заново при каждом старте. В `runs/lab3/traces.jsonl` OpenTelemetry пишет события локальной сессии. Сервер слушает `127.0.0.1:8765`.

```powershell
$token = (Get-Content -Raw .\runs\lab3\session.token).Trim()
$headers = @{ Authorization = "Bearer $token" }
Invoke-RestMethod 'http://127.0.0.1:8765/v1/health' -Headers $headers
Invoke-RestMethod 'http://127.0.0.1:8765/v1/models' -Headers $headers
$id = [guid]::NewGuid().ToString()
curl.exe --max-time 310 -H "Authorization: Bearer $token" -F "request_id=$id" -F "crop=apple" -F "image=@test_apple.png;type=image/png" http://127.0.0.1:8765/v1/analyses
```

Успешный ответ содержит `result`, `execution` и UUID попытки. Профиль по умолчанию — 4B. Первый запрос может потратить до 180 с на загрузку, после готовности действует отдельный watchdog на 120 с. Пока идёт анализ, health доступен, второй анализ получит `409 BUSY`. При невалидном ответе Q3 возвращается `OUTPUT_REJECTED`. Сырой текст доступен в локальном трейсе.

Для явного резерва после OOM/timeout клиент проверяет `error.fallback_available`. Если значение истинно и пользователь выбрал повтор, во втором POST указываются новый UUID, `profile=qwen3-vl-2b-nf4`, `parent_request_id` исходного запроса и та же пара культура/байты снимка. Разрешена одна дочерняя попытка. Чтобы зарегистрировать действительно допущенный резерв, задайте перед стартом `AGROCV_2B_SNAPSHOT`, `AGROCV_2B_REVISION` и `AGROCV_2B_QUALIFIED_REVISION` с commit, для которого выполнена проверка качества. Пока 2B не проверена, используйте настройки по умолчанию. [Описание допуска](../model-candidates.md)

Прогон на работающем API и обновление HTML-дашборда выполняются из того же окружения Qwen.

```powershell
python -m experiments.lab3 --manifest experiments/lab3_cases.json
python -m ml.tracing
Start-Process .\runs\lab3\dashboard.html
```

Остановите сервер сочетанием Ctrl+C. Актуальный токен хранится в пользовательском каталоге запуска, поэтому для общего рабочего каталога укажите личный путь через `--run-dir` у сервера и клиента. У дашборда пути задаются `--source` и `--output`.

## Альтернатива для одного окружения в WSL 2

Этот запасной вариант использует Ubuntu 24.04, Python 3.12 и реализации обеих моделей из Transformers. В этой работе совместный GPU-запуск в WSL ещё предстоит проверить. Для WSL нужен совместимый с CUDA 12.8 драйвер NVIDIA на стороне Windows. Используйте дистрибутив с диском на D:. В последнем парном прогоне использовались раздельные окружения.

Команды ниже выполняются в Ubuntu. PyTorch и torchvision берутся из одного CUDA-индекса. [Совместимая пара версий PyTorch](https://pytorch.org/get-started/previous-versions/) · [SAM3 в Transformers 5.5](https://huggingface.co/docs/transformers/v5.5.0/model_doc/sam3)

```bash
nvidia-smi
sudo apt update
sudo apt install -y python3.12-venv
cd /mnt/d/sam3_project
python3.12 -m venv --copies .venv-combined
source .venv-combined/bin/activate
python -m pip install --upgrade pip
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install transformers==5.5.0 accelerate==1.12.0 bitsandbytes==0.49.2 scipy -r ml/requirements.txt
python -m pip check
python -c "import torch, bitsandbytes; from transformers import Qwen3VLForConditionalGeneration, Sam3Model, Sam3Processor; print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0))"
```

Существующие HF-snapshot из Windows можно указать путями `/mnt/d/...`. Для native-файла `sam3.pt` в едином WSL-окружении используйте реализацию Meta, установленную по инструкции проекта SAM3, либо подготовьте HF-snapshot для указанного выше Transformers. Если локальных весов нет, скачайте их **один раз при установке**. Для `facebook/sam3` сначала примите условия доступа на странице модели, затем войдите через `hf auth login`. Commit, выбранный для SAM3, сохраняется в имени каталога snapshot, контрольная сумма весов — в manifest кропов. [Веса SAM3](https://huggingface.co/facebook/sam3) · [Веса Qwen](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct)

```bash
hf auth login
export AGROCV_4B_SNAPSHOT="$(python -c "from huggingface_hub import snapshot_download; print(snapshot_download('Qwen/Qwen3-VL-4B-Instruct', revision='ebb281ec70b05090aa6165b016eac8ec08e71b17'))")"
export SAM3_SNAPSHOT="$(python -c "from huggingface_hub import snapshot_download; print(snapshot_download('facebook/sam3', allow_patterns=['*.safetensors','*.json','*.txt','*.model','*.jinja']))")"
export HF_HUB_OFFLINE=1
python -m experiments.lab3_pipeline --sam-python "$(command -v python)" --sam-checkpoint "$SAM3_SNAPSHOT"
```

В WSL для обоих процессов используется один Python. Порядок загрузки в VRAM сохраняется. Для повторного запуска активируйте venv, укажите уже сохранённые пути и выполните последнюю команду. Для отдельного сервера используйте `python -m api.server`.