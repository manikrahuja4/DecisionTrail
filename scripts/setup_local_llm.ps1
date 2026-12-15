param([string]$Model = "qwen2.5:1.5b")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    throw "Ollama is not installed or not on PATH. Install the local Ollama runtime, then rerun this script. No hosted model is used."
}
& $ollama.Source pull $Model
if ($LASTEXITCODE -ne 0) { throw "The local Ollama model download failed." }
Write-Host "Local model $Model is ready. Set DECISIONTRAIL_OLLAMA_MODEL=$Model before starting DecisionTrail." -ForegroundColor Green