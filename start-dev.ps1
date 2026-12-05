<#
.SYNOPSIS
Launch local development services for Universal AI Agent Platform.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"

Write-Host "1. Starting Docker infrastructure (Postgres+pgvector, Redis, Mailpit)..." -ForegroundColor Cyan
docker compose -f (Join-Path $Root "docker-compose.yml") up -d

Write-Host "2. Running Alembic migrations..." -ForegroundColor Cyan
Push-Location (Join-Path $Root "projects\agent-platform-api")
& $Python -m alembic upgrade head
Pop-Location

Write-Host "3. Starting APIs & Frontends in separate windows..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\projects\agent-platform-api'; & '$Python' -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\projects\business-api'; & '$Python' -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8001"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\projects\admin-ui'; npm.cmd run dev"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\projects\public-chat-web'; npm.cmd run dev"

Write-Host "All services launched!" -ForegroundColor Green
Write-Host "  agent-platform-api : http://localhost:8000/docs"
Write-Host "  business-api       : http://localhost:8001/docs"
Write-Host "  admin-ui           : http://localhost:5173"
Write-Host "  public-chat-web    : http://localhost:5174/chat/{public_slug}"
Write-Host "  mailpit SMTP UI    : http://localhost:8025"
