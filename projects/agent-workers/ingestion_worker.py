"""Backward-compatible entrypoint re-exporting unified ARQ WorkerSettings."""

from worker import WorkerSettings, process_ingestion_job  # noqa: F401
