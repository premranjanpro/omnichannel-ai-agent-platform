"""Unified Multi-Tenant ARQ Worker for AgentOS.

Runs document RAG/pgvector ingestion, WhatsApp broadcast campaigns,
transactional emails, and background Eval Suite jobs via Redis.
"""

import os
import sys
from pathlib import Path

from arq import cron
from arq.connections import RedisSettings

API_ROOT = Path(__file__).resolve().parents[1] / "agent-platform-api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from tasks.campaigns import process_whatsapp_campaign  # noqa: E402
from tasks.emails import process_transactional_email  # noqa: E402
from tasks.evals import process_eval_suite_run  # noqa: E402
from tasks.heartbeats import run_scheduled_heartbeats  # noqa: E402
from tasks.ingestion import process_ingestion_job  # noqa: E402


async def on_startup(ctx: dict) -> None:
    ctx["worker_name"] = "agentos-arq-worker"


async def on_shutdown(ctx: dict) -> None:
    ctx.clear()


class WorkerSettings:
    functions = [
        process_ingestion_job,
        process_whatsapp_campaign,
        process_transactional_email,
        process_eval_suite_run,
        run_scheduled_heartbeats,
    ]
    cron_jobs = [
        cron(run_scheduled_heartbeats, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
    ]
    on_startup = on_startup
    on_shutdown = on_shutdown
    max_jobs = 10
    max_tries = 3
    retry_jobs = True
    job_timeout = 300
    keep_result = 3600
    redis_settings = RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
