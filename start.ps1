# Start UPwing Job Search & Apply Board on http://127.0.0.1:8765
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location (Join-Path $root "backend")

Write-Host "Starting UPwing Job Search & Apply Board at http://127.0.0.1:8765 ..." -ForegroundColor Cyan
Write-Host "Secrets & SQLite DB live outside OneDrive in: $env:LOCALAPPDATA\UPwing" -ForegroundColor DarkGray
Start-Process "http://127.0.0.1:8765"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
