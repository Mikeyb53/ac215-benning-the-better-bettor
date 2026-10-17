FROM python:3.11-slim-bookworm

ENV LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/home/app/.venv

RUN python -m pip install --no-cache-dir uv \
    && useradd --create-home --uid 1000 --shell /bin/bash app \
    && mkdir -p /app \
    && chown app:app /app

WORKDIR /app

COPY --chown=app:app pyproject.toml uv.lock README.md ./
COPY --chown=app:app src ./src

USER app

RUN uv sync --locked --no-dev

ENTRYPOINT ["uv", "run", "--no-sync"]
CMD ["python", "-m", "odds_pipeline.ingest_daily", "--dry-run"]
