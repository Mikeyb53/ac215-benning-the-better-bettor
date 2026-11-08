FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/srv/.venv/bin:$PATH"

# Every pipeline step runs one of these; ENTRYPOINT is train.py for scripts/train_vertex.sh,
# and the pipeline overrides it per step
COPY train.py prepare.py backtest.py evaluate.py ./
# The commit this image was built from, recorded in every W&B run
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA
ENTRYPOINT ["python", "train.py"]
