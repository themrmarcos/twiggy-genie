
$ErrorActionPreference = "Stop"

$backend = Join-Path $PSScriptRoot "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"

function Test-Port($port) {
    Test-NetConnection 127.0.0.1 -Port $port `
        -InformationLevel Quiet `
        -WarningAction SilentlyContinue
}

if (!(Test-Path $python)) {
    throw "Backend virtual environment not found."
}

Write-Host "Starting Twiggy Genie..." -ForegroundColor Cyan

# Start FastAPI
if (!(Test-Port 8000)) {
    Start-Process powershell.exe `
        -WorkingDirectory $backend `
        -ArgumentList "-NoExit", "-Command",
        "& '.\.venv\Scripts\python.exe' -m uvicorn main:app --reload --port 8000"
} else {
    Write-Host "Port 8000 already active."
}

# Start MCP server
if (!(Test-Port 8001)) {
    Start-Process powershell.exe `
        -WorkingDirectory $backend `
        -ArgumentList "-NoExit", "-Command",
        "& '.\.venv\Scripts\python.exe' mcp_server.py"
} else {
    Write-Host "Port 8001 already active."
}

# Start LM Studio server
if (!(Test-Port 1234)) {
    if (Get-Command lms -ErrorAction SilentlyContinue) {
        lms server start --port 1234
    } else {
        Write-Host "Open LM Studio and start its API server."
    }
}

Start-Sleep -Seconds 5

Write-Host "`nChecking servers..." -ForegroundColor Cyan

foreach ($port in @(8000, 8001, 1234)) {
    if (Test-Port $port) {
        Write-Host "Port $port : ONLINE" -ForegroundColor Green
    } else {
        Write-Host "Port $port : OFFLINE" -ForegroundColor Red
    }
}
