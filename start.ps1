# Starts ClipPilot AI: backend (port 8000) and frontend (port 5173) in two windows,
# then opens the app in your browser.
# Run from PowerShell:  & "D:\CLIP PLOTAI\ClipPilot AI\start.ps1"
$root = $PSScriptRoot
$py = Join-Path $root "backend\venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Python venv not found at $py" }

Start-Process powershell -ArgumentList "-NoExit", "-Command",
  "Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command",
  "Set-Location '$root\frontend'; npm run dev"

Start-Sleep -Seconds 6
Start-Process "http://localhost:5173"
