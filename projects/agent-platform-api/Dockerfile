FROM python:3.12-slim

WORKDIR /app/projects/agent-platform-api

COPY projects/agent-platform-api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt redis>=5.0.0

COPY projects/agent-platform-api /app/projects/agent-platform-api
COPY projects/mcp-servers /app/projects/mcp-servers

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
