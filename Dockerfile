FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY flowshield/ flowshield/
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=builder /app/.venv .venv/
COPY config/paper-v0.2.yaml config/v3-demo.jsonl config/v3-demo.jsonl.manifest.json config/
RUN mkdir -p /data

CMD ["python", "-m", "flowshield.railway_api"]
