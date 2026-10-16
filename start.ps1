$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$pythonExe = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $pythonExe)) { throw 'Run .\setup.ps1 first.' }
if (-not (Test-Path 'frontend\dist\index.html')) { throw 'Build the frontend first using npm run build in frontend/.' }
New-Item -ItemType Directory -Path 'work' -Force | Out-Null
$probe = [System.Net.Sockets.TcpClient]::new()
try { $probe.Connect('127.0.0.1', 8000); $portBusy = $true } catch { $portBusy = $false } finally { $probe.Dispose() }
if ($portBusy) { throw 'Port 8000 is already in use. Stop the existing server before starting another.' }
$workerProcess = Start-Process -FilePath $pythonExe -ArgumentList '-m','backend.app.worker' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput "$PSScriptRoot\work\worker.log" -RedirectStandardError "$PSScriptRoot\work\worker-error.log"
try {
    Write-Host 'DecisionTrail: http://127.0.0.1:8000' -ForegroundColor Green
    Write-Host 'First account: use owner-setup-code.txt in the data directory (created when the API starts).'
    Write-Host 'Keep this terminal open. Press Ctrl+C to stop. Worker logs are in work/.'
    & $pythonExe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
} finally {
    if (-not $workerProcess.HasExited) { Stop-Process -Id $workerProcess.Id }
}
