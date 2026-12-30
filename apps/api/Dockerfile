FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.25 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY growthos growthos
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim
# libfribidi puts Tamil letters in the right order on pictures
RUN apt-get update && apt-get install -y --no-install-recommends libfribidi0 && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --home-dir /app growthos
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY alembic.ini ./
COPY alembic alembic
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER growthos
EXPOSE 8000
# The same image runs the API, the worker, the scheduler and migrations. Compose sets the command.
CMD ["uvicorn", "growthos.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "5"]
