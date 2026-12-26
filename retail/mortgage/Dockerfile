# One image, two jobs in Azure Container Apps:
#   the MCP tool server (default command) and the bench job (scripts/bench.py).
# Holds code and config only: no data, no secrets. It reads gold from Azure storage.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MQC_MCP_HOST=0.0.0.0 MQC_MCP_PORT=8000
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e ".[azure,live]"
COPY config ./config
COPY scripts ./scripts
COPY tests/bench ./tests/bench
RUN useradd --uid 10001 --no-create-home app && mkdir -p logs && chown app logs
USER app
EXPOSE 8000
CMD ["python", "-m", "mqc.mcp_server.server", "--http"]
