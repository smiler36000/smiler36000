# Starts ClipPilot AI.
#
#   & "D:\CLIP PLOTAI\ClipPilot AI\start.ps1"        # normal: one process, http://127.0.0.1:8000
#   & "D:\CLIP PLOTAI\ClipPilot AI\start.ps1" -Dev   # development: backend + Vite dev server (5173)
#
# Normal mode serves the built frontend from the backend, so no Node/Vite
# process runs (less RAM on an 8 GB laptop). The frontend is rebuilt
# automatically when its source files are newer than the last build.
param([switch]$Dev)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root "backend\venv\Scripts\python.exe"
$frontend = Join-Path $root "frontend"
if (-not (Test-Path $py)) { throw "Python venv not found at $py" }

if ($Dev) {
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
      "Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
      "Set-Location '$frontend'; npm run dev"
    Start-Sleep -Seconds 6
    Start-Process "http://localhost:5173"
    return
}

# Rebuild the frontend if it was never built or the source changed since
$index = Join-Path $frontend "dist\index.html"
$needBuild = -not (Test-Path $index)
if (-not $needBuild) {
    $built = (Get-Item $index).LastWriteTime
    $newest = Get-ChildItem (Join-Path $frontend "src"), (Join-Path $frontend "index.html") -Recurse -File |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    $needBuild = $newest.LastWriteTime -gt $built
}
if ($needBuild) {
    Write-Host "Building the frontend (one-off, about 15 s)..."
    Push-Location $frontend
    try { npm run build; if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" } } finally { Pop-Location }
}

Start-Process powershell -ArgumentList "-NoExit", "-Command",
  "Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Sleep -Seconds 5
Start-Process "http://127.0.0.1:8000"
