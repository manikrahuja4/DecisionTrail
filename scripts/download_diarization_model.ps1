param([switch]$Pyannote, [switch]$Replace)
# Default: sherpa-onnx models, no account needed. -Pyannote: gated pyannote weights (asks for a token).
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Run .\setup.ps1 before downloading diarization weights." }
$arguments = @('scripts\download_diarization_model.py')
if ($Replace) { $arguments += '--replace' }
if (-not $Pyannote) {
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw "The diarization model download failed." }
    return
}
$secureToken = Read-Host "Hugging Face token (accepted pyannote model terms required)" -AsSecureString
$tokenPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try {
    $env:HF_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($tokenPointer)
    & $python @arguments --backend pyannote
    if ($LASTEXITCODE -ne 0) { throw "The diarization model download failed." }
} finally {
    Remove-Item Env:HF_TOKEN -ErrorAction SilentlyContinue
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($tokenPointer)
}
