#!/bin/sh
set -eu

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
test_dir=$(mktemp -d)
trap 'rm -f "$test_dir/docker" "$test_dir/calls" "$test_dir/output"; rmdir "$test_dir"' EXIT HUP INT TERM
cat > "$test_dir/docker" <<'MOCK'
#!/bin/sh
printf '%s\n' "$*" >> "$DOCKER_TEST_CALLS"
if [ "${DOCKER_TEST_FAIL:-}" = "$1 $2" ]; then
    echo "simulated Docker failure" >&2
    exit 17
fi
MOCK
chmod +x "$test_dir/docker"
export PATH="$test_dir:$PATH"
export DOCKER_TEST_CALLS="$test_dir/calls"

cd "$test_dir"
sh "$source_dir/docker-build-push.sh" leewaylee365/bettor-ingestion test-release > output
grep -Fqx "buildx build --platform linux/amd64 --tag docker.io/leewaylee365/bettor-ingestion:test-release --file $source_dir/Dockerfile --push $source_dir" calls
grep -Fq "Published docker.io/leewaylee365/bettor-ingestion:test-release" output

sh "$source_dir/docker-build-push.sh" leewaylee365/bettor-ingestion test-release linux/amd64,linux/arm64 > output
grep -Fq "buildx build --platform linux/amd64,linux/arm64" calls

expect_invalid() {
    : > calls
    if sh "$source_dir/docker-build-push.sh" "$@" > output 2>&1; then
        echo "Expected invalid arguments to fail: $*" >&2
        exit 1
    fi
    test ! -s calls
}
expect_invalid
expect_invalid leewaylee365/bettor-ingestion latest
expect_invalid leewaylee365/bettor-ingestion bad:tag
expect_invalid registry.example.com/leewaylee365/bettor-ingestion release
expect_invalid leewaylee365/bettor-ingestion release linux/invalid
expect_invalid leewaylee365/bettor-ingestion release linux/amd64 extra

export DOCKER_TEST_FAIL="buildx build"
status=0
sh "$source_dir/docker-build-push.sh" leewaylee365/bettor-ingestion test-release > output 2>&1 || status=$?
test "$status" -eq 17
if grep -Fq "Published " output; then
    echo "Failed publishing must not report success." >&2
    exit 1
fi

export DOCKER_TEST_FAIL="info "
: > calls
status=0
sh "$source_dir/docker-build-push.sh" leewaylee365/bettor-ingestion test-release > output 2>&1 || status=$?
test "$status" -eq 17
test "$(wc -l < calls | tr -d ' ')" -eq 1
echo "Docker publish script tests passed (mocked Docker; no image published)."
