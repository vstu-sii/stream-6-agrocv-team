param([Parameter(Mandatory)][string]$Distro,[string]$QwenPython = (Get-Command python).Source,
      [switch]$Lab4, [switch]$AutoUpdate, [switch]$LocalTemp)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
. "$PSScriptRoot/local-temp.ps1"
Invoke-AgroLocalTemp -Enabled:$LocalTemp -Action {
    if (Test-Path .env) {
        foreach ($line in Get-Content .env) {
            if ($line -match '^(AI_PROJECT_PATH|SAM_PYTHON|SAM_CHECKPOINT)=(.+)$') {
                [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim('"'), 'Process')
            }
        }
    }
    if (!$env:AI_PROJECT_PATH) { $env:AI_PROJECT_PATH = $PWD.Path }
    $root = (Resolve-Path $env:AI_PROJECT_PATH).Path
    $env:AI_PROJECT_PATH = $root
    $env:WSL_DISTRO = $Distro
    $env:QWEN_PYTHON = (Resolve-Path $QwenPython).Path
    $env:HF_HUB_OFFLINE = '1'
    if (!$env:AGROCV_4B_SNAPSHOT) {
        $env:AGROCV_4B_SNAPSHOT = Join-Path $root 'weights/qwen/ebb281ec70b05090aa6165b016eac8ec08e71b17'
    }
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE) { throw 'Start Docker Desktop' }
    Push-Location $root
    try {
        foreach ($module in @('api/server.py','experiments/lab3_pipeline.py','experiments/sam3_crops.py','ml/models/baseline.py')) {
            if (!(Test-Path -LiteralPath $module -PathType Leaf)) { throw "Missing AI module: $module" }
        }
        if (Test-Path .git) { git rev-parse --short HEAD }
        & $env:QWEN_PYTHON -c 'import torch; from ml.contract import PRIMARY,profiles; p=profiles()[PRIMARY]; print(torch.__version__,p.public()); assert str(torch.__version__)==''2.5.1+cu121'' and torch.cuda.is_available() and p.available()'
        if ($LASTEXITCODE) { throw 'Check Conda, CUDA and snapshot' }
        $linux = (wsl.exe -d $Distro -- wslpath -a ($root.Replace('\','/')))
        if ($LASTEXITCODE) { throw 'Check WSL distribution' }
        if (!$env:SAM_PYTHON) { $env:SAM_PYTHON = '.venv-sam3/bin/python' }
        if (!$env:SAM_CHECKPOINT) { $env:SAM_CHECKPOINT = 'weights/sam3.pt' }
        wsl.exe -d $Distro --cd $linux -- test -x $env:SAM_PYTHON
        if ($LASTEXITCODE) { throw 'Check SAM_PYTHON' }
        wsl.exe -d $Distro --cd $linux -- test -e $env:SAM_CHECKPOINT
        if ($LASTEXITCODE) { throw 'Check SAM_CHECKPOINT' }
    } finally { Pop-Location }
    $env:INFERENCE_TOKEN = & $python -c 'import secrets; print(secrets.token_hex(32))'
    $env:INFERENCE_MODE = 'host'
    $env:INFERENCE_URL = 'http://host.docker.internal:8766'
    New-Item -ItemType Directory -Force data | Out-Null
    $bridge = Start-Process -FilePath $python -ArgumentList '-m uvicorn host.server:app --host 127.0.0.1 --port 8766' -WindowStyle Hidden -PassThru -RedirectStandardError 'data/host.log'
    try {
        Start-Sleep 2
        if ($bridge.HasExited) { throw 'Bridge failed. Check data/host.log' }
        if ($Lab4) {
            & $python scripts/lab4.py
            if ($LASTEXITCODE) { throw 'Lab4 startup failed' }
            if ($AutoUpdate) {
                $env:AGROCV_HOST_PHOTO = (Resolve-Path 'test_apple.png').Path
                & $python scripts/release_agent.py
            } else {
                Read-Host 'Open localhost:8090, :8190, :8290. Press Enter to stop all three'
            }
        } else {
            docker compose up --build
        }
        if ($LASTEXITCODE) { throw 'Compose failed' }
    } finally {
        if ($Lab4) { & $python scripts/lab4.py --stop }
        if (!$bridge.HasExited) { Stop-Process -Id $bridge.Id }
        Remove-Item Env:INFERENCE_TOKEN,Env:INFERENCE_MODE,Env:INFERENCE_URL
        Remove-Item Env:AGROCV_HOST_PHOTO -ErrorAction SilentlyContinue
    }
}
