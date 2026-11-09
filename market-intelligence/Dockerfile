FROM python:3.11-slim-bookworm AS builder

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy

WORKDIR /build

RUN python -m pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

RUN uv sync --locked --no-dev --no-editable

FROM python:3.11-slim-bookworm

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin app

COPY --from=builder /opt/venv /opt/venv

USER app

EXPOSE 8080

CMD ["uvicorn", "market_intelligence.main:app", "--host", "0.0.0.0", "--port", "8080"]
