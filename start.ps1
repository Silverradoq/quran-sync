<#
.SYNOPSIS
    One-command launcher for the Quran Sync local ASR backend.

.DESCRIPTION
    Automatically uses the converted CTranslate2 int8 model with faster-whisper
    when present (backend\models\whisper-base-ar-quran-ct2), falling back to
    PyTorch Transformers (tarteel-ai/whisper-base-ar-quran) otherwise.

.EXAMPLE
    .\start.ps1
    .\start.ps1 -Port 8765 -LazyLoad
    .\start.ps1 -Engine transformers
#>
[CmdletBinding()]
param(
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8765,
    [ValidateSet("auto", "faster-whisper", "transformers", "mock")]
    [string]$Engine = "auto",
    [switch]$LazyLoad,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$Ct2ModelDir = Join-Path $BackendDir "models\whisper-base-ar-quran-ct2"
$Ct2ModelBin = Join-Path $Ct2ModelDir "model.bin"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found at '$PythonExe'. Create it first with: uv venv backend\.venv --python 3.12"
    exit 1
}

if ($Engine -eq "auto") {
    if (Test-Path $Ct2ModelBin) {
        $SelectedEngine = "faster-whisper"
        $SelectedModel = $Ct2ModelDir
    } else {
        Write-Warning "CTranslate2 model not found at '$Ct2ModelDir'. Falling back to PyTorch Transformers."
        $SelectedEngine = "transformers"
        $SelectedModel = "tarteel-ai/whisper-base-ar-quran"
    }
} elseif ($Engine -eq "faster-whisper") {
    if (-not (Test-Path $Ct2ModelBin)) {
        Write-Error "CTranslate2 model not found at '$Ct2ModelDir'. Run: backend\.venv\Scripts\python.exe backend\scripts\convert_to_ct2.py"
        exit 1
    }
    $SelectedEngine = "faster-whisper"
    $SelectedModel = $Ct2ModelDir
} elseif ($Engine -eq "mock") {
    $SelectedEngine = "mock"
    $SelectedModel = "mock"
} else {
    $SelectedEngine = "transformers"
    $SelectedModel = "tarteel-ai/whisper-base-ar-quran"
}

$env:QURAN_SYNC_ASR_ENGINE = $SelectedEngine
$env:QURAN_SYNC_ASR_MODEL = $SelectedModel
$env:QURAN_SYNC_ASR_LAZY_LOAD = if ($LazyLoad) { "true" } else { "false" }

Write-Host "Starting Quran Sync Backend" -ForegroundColor Green
Write-Host "  Engine : $SelectedEngine"
Write-Host "  Model  : $SelectedModel"
Write-Host "  Preload: $(if ($LazyLoad) { 'no (lazy)' } else { 'yes' })"
Write-Host "  Health : http://${HostAddress}:${Port}/health"
Write-Host "  WS     : ws://${HostAddress}:${Port}/ws/sync"
Write-Host ""

$UvicornArgs = @(
    "-m", "uvicorn",
    "app.main:app",
    "--app-dir", $BackendDir,
    "--host", $HostAddress,
    "--port", "$Port"
)
if ($Reload) {
    $UvicornArgs += "--reload"
}

& $PythonExe @UvicornArgs
