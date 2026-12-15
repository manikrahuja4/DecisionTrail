param([string]$Python = "python", [switch]$CpuOnly, [switch]$NoSpeakers)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12, or pass -Python with its full path.' }
}
$env:PIP_CACHE_DIR = Join-Path $PSScriptRoot 'work\pip-cache'
$requirements = 'backend\requirements.txt'
if (Test-Path 'backend\requirements-lock.txt') { $requirements = 'backend\requirements-lock.txt' }
& .\.venv\Scripts\python.exe -m pip install -r $requirements
if ($LASTEXITCODE -ne 0) { throw 'Python dependencies could not be installed.' }
if (-not $CpuOnly) {
    # CUDA 12 runtime, cuBLAS and cuDNN 9 for the default GPU worker (large download).
    & .\.venv\Scripts\python.exe -m pip install --timeout 120 --retries 10 -r backend\requirements-gpu.txt
    if ($LASTEXITCODE -ne 0) { throw 'GPU libraries could not be installed. Retry, or run setup with -CpuOnly and set WHISPER_DEVICE=cpu.' }
}
Push-Location frontend
try {
    & npm.cmd ci --cache "$PSScriptRoot\work\npm-cache" --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Frontend installation failed. Check Node.js is installed.' }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
} finally { Pop-Location }
& .\.venv\Scripts\python.exe -m scripts.download_model
if ($LASTEXITCODE -ne 0) { throw 'Model download failed. Check internet access and retry.' }
if (-not $NoSpeakers) {
    # Local speaker identification: sherpa-onnx (CPU) and about 37 MB of checksum-verified models.
    & .\.venv\Scripts\python.exe -m pip install --timeout 120 --retries 10 -r backend\requirements-diarization.txt
    if ($LASTEXITCODE -ne 0) { throw 'Speaker identification could not be installed. Retry, or run setup with -NoSpeakers.' }
    if (-not (Test-Path 'data\models\diarization\embedding.onnx')) {
        & .\.venv\Scripts\python.exe scripts\download_diarization_model.py
        if ($LASTEXITCODE -ne 0) { throw 'Speaker model download failed. Check internet access and retry.' }
    }
}
Write-Host 'DecisionTrail is ready. Run .\start.ps1, then open http://127.0.0.1:8000' -ForegroundColor Green
