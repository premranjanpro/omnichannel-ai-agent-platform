# 09. Local Development, Docker & Testing Guide

## Docker Compose Services (`docker-compose.yml`)
- `postgres` (`5432`): Primary database
- `redis` (`6379`): Pub/Sub, ARQ worker queue, WhatsApp `wamid` dedup
- `agent-platform-api` (`8000`): FastAPI backend (`http://localhost:8000/docs`)
- `agent-workers`: ARQ background worker (`cron:run_scheduled_heartbeats` every 5m + RAG/campaign/email jobs)
- `admin-ui` (`5173`): React Admin Dashboard (`http://localhost:5173`)
- `public-chat-web` (`5174`): Public Web Chat widget (`http://localhost:5174`)
- `business-api` (`8001`): Sample business API for testing Swagger imports (`http://localhost:8001/docs`)
- `mailpit` (`1025` SMTP / `8025` Web UI): Local email capture (`http://localhost:8025`)

## Useful Commands
```powershell
# Start / rebuild specific services
docker compose up -d --build agent-platform-api agent-workers admin-ui

# Run full backend test suite (SQLite in-memory + async mocks)
cd projects/agent-platform-api
..\..\.venv\Scripts\python.exe -m pytest -q

# Type-check and build Admin UI
cd projects/admin-ui
npm.cmd run build
```

## Sample Data (`sample-data/`)
- `sample-data/cab/cab_rates.md`
- `sample-data/hospital/clinic_policy.md`
- `sample-data/school/school_admissions.md`
