FROM python:3.12-slim

WORKDIR /app/projects/agent-workers

COPY projects/agent-platform-api/requirements.txt /tmp/api-requirements.txt
RUN pip install --no-cache-dir -r /tmp/api-requirements.txt arq>=0.26.1 redis>=5.0.0

COPY projects/agent-platform-api /app/projects/agent-platform-api
COPY projects/agent-workers /app/projects/agent-workers

CMD ["arq", "worker.WorkerSettings"]
