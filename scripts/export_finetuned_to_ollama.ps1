# Package the QLoRA-fine-tuned extraction model for the local Ollama runtime.
# Steps: merge adapter -> GGUF F16 (llama.cpp converter) -> Q4_K_M (same format
# as the stock qwen2.5:1.5b) -> `ollama create`. Everything stays on this machine.
#
# One-time tools (official ggml-org llama.cpp; not committed, under work/tools):
#   git clone --depth 1 https://github.com/ggml-org/llama.cpp work/tools/llama.cpp
#   .venv-train\Scripts\python -m pip install ./work/tools/llama.cpp/gguf-py sentencepiece
#   download llama-<build>-bin-win-cpu-x64.zip from the llama.cpp releases into work/tools/llama-bin
#
# Usage: .\scripts\export_finetuned_to_ollama.ps1 -Name decisiontrail-extract-iter3-ep2 -Data work\finetune\iter3 -Run iter3-ep2 -Adapter work\finetune\iter3\adapter_iter3\epoch2
# Name models decisiontrail-extract-iter<N>-ep<E> after the training iteration and epoch (work\finetune\NAMES.md).
param([string]$Name = "decisiontrail-extract", [string]$Data = "work\finetune\iter1", [string]$Run = "", [string]$Adapter = "")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = ".venv-train\Scripts\python.exe"
$work = $Data
$merged = if ($Run) { "$work\merged_$Run" } else { "$work\merged" }
$mergeArgs = @("--merge", "--data", $Data)
if ($Run) { $mergeArgs += @("--run", $Run) }
if ($Adapter) { $mergeArgs += @("--adapter", $Adapter) }

& $python scripts\train_qlora.py @mergeArgs
if ($LASTEXITCODE -ne 0) { throw "Merging the adapter failed." }
& $python work\tools\llama.cpp\convert_hf_to_gguf.py "$merged" --outtype f16 --outfile "$work\$Name-f16.gguf"
if ($LASTEXITCODE -ne 0) { throw "GGUF conversion failed." }
& work\tools\llama-bin\llama-quantize.exe "$work\$Name-f16.gguf" "$work\$Name-q4_k_m.gguf" Q4_K_M
if ($LASTEXITCODE -ne 0) { throw "Quantization failed." }

# Same chat template and stop tokens as the stock qwen2.5 model in Ollama.
$template = (& ollama show qwen2.5:1.5b --modelfile) | Where-Object { $_ -notmatch '^(FROM|#)' }
Set-Content -Encoding utf8 "$work\Modelfile.$Name" (@("FROM ./$Name-q4_k_m.gguf") + $template)
Push-Location $work
try { & ollama create $Name -f "Modelfile.$Name" } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw "ollama create failed." }
Write-Host "Model $Name is ready. Set DECISIONTRAIL_OLLAMA_MODEL=$Name before starting DecisionTrail." -ForegroundColor Green
