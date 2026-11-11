#!/usr/bin/env bash
# Stage a model release without rebuilding the application or shifting traffic.
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${APP_DIR}"
exec uv run python scripts/deploy_model.py "$@"
