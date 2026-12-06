FROM python:3.12-slim

WORKDIR /app/projects/mcp-servers

COPY projects/agent-platform-api/requirements.txt /tmp/api-requirements.txt
RUN pip install --no-cache-dir -r /tmp/api-requirements.txt mcp>=1.2.0 uvicorn[standard]>=0.32.0

COPY projects/agent-platform-api /app/projects/agent-platform-api
COPY projects/mcp-servers /app/projects/mcp-servers

ENV MCP_SERVER_HOST=0.0.0.0
ENV MCP_SERVER_PORT=8002
EXPOSE 8002

CMD ["python", "app/server.py"]
