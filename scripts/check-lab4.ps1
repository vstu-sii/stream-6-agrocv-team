param([string]$Photo = 'test_apple.png', [switch]$Rollback, [switch]$LocalTemp)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
. "$PSScriptRoot/local-temp.ps1"
Invoke-AgroLocalTemp -Enabled:$LocalTemp -Action {
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    & $python scripts/lab4.py --check $Photo
    if ($LASTEXITCODE) { throw 'Host check failed. See data/host.log and the console.' }
    & $python -m unittest tests.test_delivery
    if ($LASTEXITCODE) { throw 'Delivery tests failed' }
    if ($Rollback) {
        & $python scripts/rehearse_release.py --rollback
        if ($LASTEXITCODE) { throw 'Rollback check failed' }
    }
    Write-Host 'HOST OK - report: data/lab4.json'
}
