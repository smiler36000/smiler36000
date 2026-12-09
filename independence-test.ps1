# ClipPilot AI independence test.
#
# Close Claude Desktop (and any ClipPilot window) first, then run:
#   & "D:\CLIP PLOTAI\ClipPilot AI\independence-test.ps1"
#
# It starts ClipPilot with its internet access blocked (a proxy that goes
# nowhere), checks every tool and model, then runs every AI feature on a NEW
# test project made from the public-domain NASA interview already on D:.
# Existing projects are not touched. Takes about 10-20 minutes.
# The report is saved in D:\CLIP PLOTAI\ClipPilotData\reports and opened at the end.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$backend = Join-Path $root "backend"
$py = Join-Path $backend "venv\Scripts\python.exe"
$reports = Join-Path (Split-Path $root -Parent) "ClipPilotData\reports"
New-Item -ItemType Directory -Force $reports | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

$claude = Get-Process | Where-Object { $_.ProcessName -match "claude" }
if ($claude) {
    Write-Warning ("Claude is still running (" + (($claude.ProcessName | Sort-Object -Unique) -join ", ") + "). " +
        "The test still runs, and the report will say so. For the real check, quit Claude from the system tray and run this again.")
}
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    throw "Port 8000 is in use. Close the running ClipPilot window first, so the test can start its own copy with internet blocked."
}

# Block internet for everything started from here; local addresses still work.
$env:HTTP_PROXY = "http://127.0.0.1:9"
$env:HTTPS_PROXY = "http://127.0.0.1:9"
$env:ALL_PROXY = "http://127.0.0.1:9"
$env:NO_PROXY = "127.0.0.1,localhost"
$env:PYTHONIOENCODING = "utf-8"

Push-Location $backend
$server = $null
try {
    Write-Host "`n== Self-check (tools and models) ==" -ForegroundColor Cyan
    & $py -m app.selfcheck --models | Tee-Object -FilePath (Join-Path $reports "selfcheck_$stamp.txt")
    if ($LASTEXITCODE -ne 0) { throw "Self-check failed; see above." }

    Write-Host "`n== Starting ClipPilot (internet blocked) ==" -ForegroundColor Cyan
    $server = Start-Process $py -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $backend -PassThru -WindowStyle Minimized `
        -RedirectStandardOutput (Join-Path $reports "server_$stamp.log") -RedirectStandardError (Join-Path $reports "server_$stamp.err.log")
    $up = $false
    for ($i = 0; $i -lt 60 -and -not $up; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod "http://127.0.0.1:8000/api/health" -NoProxy -TimeoutSec 2 | Out-Null; $up = $true } catch {}
    }
    if (-not $up) { throw "ClipPilot did not start; see $reports\server_$stamp.err.log" }

    Write-Host "`n== Running every AI feature on a new test project ==" -ForegroundColor Cyan
    & $py -u tests\e2e_independent.py
    $code = $LASTEXITCODE
}
finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
    Pop-Location
}
$latest = Get-ChildItem $reports -Filter "independence_*.txt" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($latest) { Start-Process notepad.exe $latest.FullName }
if ($code -eq 0 -and -not $claude) { Write-Host "`nALL PASSED - ClipPilot ran with Claude closed and internet blocked." -ForegroundColor Green }
elseif ($code -eq 0) { Write-Host "`nALL PASSED with internet blocked, but Claude was still running. Quit Claude and run this again for the final check." -ForegroundColor Yellow }
else { Write-Host "`nSome checks failed - see the report." -ForegroundColor Red }
exit $code
