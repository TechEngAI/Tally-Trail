# Stages: base (shared) -> dev (with dev dependencies, used by `make test`) and
# runtime (no dev dependencies; the default, last stage, used by the api and worker services).

FROM python:3.12-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_CACHE_DIR=/tmp/uv-cache \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system app && useradd --system --gid app --home-dir /app app

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./


FROM base AS dev

# Dev dependencies installed at build time so test runs do not reinstall them.
# --no-cache keeps root-owned files out of UV_CACHE_DIR, which the app user needs later.
RUN uv sync --frozen --no-cache
# Code is copied already owned by app; the virtualenv stays root-owned (read-only), so no
# recursive chown layer duplicates it on every code change.
COPY --chown=app:app . .
RUN mkdir -p /app/storage && chown app:app /app /app/storage
USER app
CMD ["pytest"]


FROM base AS runtime

RUN uv sync --frozen --no-dev --no-cache
# Code is copied already owned by app; the virtualenv stays root-owned (read-only), so no
# recursive chown layer duplicates it on every code change.
COPY --chown=app:app . .
RUN mkdir -p /app/storage && chown app:app /app /app/storage
USER app
EXPOSE 8000

# The app writes its own JSON access log line per request, so uvicorn's access log is off.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
