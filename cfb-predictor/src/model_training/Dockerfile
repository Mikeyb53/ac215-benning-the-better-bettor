FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PATH="/srv/.venv/bin:$PATH"

COPY train.py ./
# The commit this image was built from, recorded in every W&B run
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA
ENTRYPOINT ["python", "train.py"]
