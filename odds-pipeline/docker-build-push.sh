#!/bin/sh
set -eu

usage() {
    echo "Usage: $0 DOCKERHUB_NAMESPACE/REPOSITORY RELEASE_TAG [PLATFORMS]"
    echo "Example: $0 leewaylee365/bettor-ingestion 2026-10-16.1"
    echo "PLATFORMS defaults to linux/amd64; also supports linux/arm64 or both, comma-separated."
    echo "Authenticate with docker login first. This script builds and pushes; it does not deploy."
}

if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
    usage
    exit 0
fi
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    usage >&2
    exit 2
fi

repository=$1
tag=$2
platforms=${3:-linux/amd64}
if ! printf '%s\n' "$repository" | grep -Eq '^[a-z0-9]+([_-][a-z0-9]+)*/[a-z0-9]+([._-][a-z0-9]+)*$'; then
    echo "Use a lowercase Docker Hub namespace/repository, without a registry, tag or digest." >&2
    exit 2
fi
if [ "$tag" = latest ] || ! printf '%s\n' "$tag" | grep -Eq '^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$'; then
    echo "Use an explicit release tag (up to 128 characters), not latest." >&2
    exit 2
fi
case "$platforms" in
    linux/amd64|linux/arm64|linux/amd64,linux/arm64|linux/arm64,linux/amd64) ;;
    *) echo "Supported platforms: linux/amd64, linux/arm64, or both comma-separated." >&2; exit 2 ;;
esac

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
for file in Dockerfile .dockerignore pyproject.toml uv.lock README.md; do
    if [ ! -f "$source_dir/$file" ]; then
        echo "Missing build input: $source_dir/$file" >&2
        exit 1
    fi
done
if [ ! -d "$source_dir/src/odds_pipeline" ]; then
    echo "Missing application source: $source_dir/src/odds_pipeline" >&2
    exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
    echo "Install Docker Engine or Docker Desktop with Buildx first." >&2
    exit 1
fi
docker info >/dev/null
docker buildx version
docker buildx inspect --bootstrap >/dev/null

image="docker.io/$repository:$tag"
echo "Building and pushing $image for $platforms"
docker buildx build \
    --platform "$platforms" \
    --tag "$image" \
    --file "$source_dir/Dockerfile" \
    --push \
    "$source_dir"
echo "Published $image"
echo "Set PIPELINE_IMAGE=$image in the VM's /etc/bettor-ingestion/compose.env."
echo "Pull and validate it before re-enabling ingestion timers. Do not reuse release tags."
