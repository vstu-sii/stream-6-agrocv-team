function Invoke-AgroLocalTemp {
    param([scriptblock]$Action, [switch]$Enabled)
    if (!$Enabled) {
        & $Action
        return
    }
    $base = (New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot '..\data\runtime')).FullName
    $paths = @{
        TEMP = 'tmp'
        TMP = 'tmp'
        TMPDIR = 'tmp'
        CUDA_CACHE_PATH = 'cuda'
        TORCHINDUCTOR_CACHE_DIR = 'inductor'
        TRITON_CACHE_DIR = 'triton'
        TORCH_EXTENSIONS_DIR = 'extensions'
        PIP_CACHE_DIR = 'pip'
    }
    $old = @{}
    try {
        foreach ($key in $paths.Keys) {
            $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
            $dir = New-Item -ItemType Directory -Force -Path (Join-Path $base $paths[$key])
            [Environment]::SetEnvironmentVariable($key, $dir.FullName, 'Process')
        }
        & $Action
    } finally {
        foreach ($key in $old.Keys) {
            [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process')
        }
    }
}
