#!/bin/sh
set -eu

mode=${1:---build}
if [ "$#" -gt 1 ] || { [ "$mode" != --build ] && [ "$mode" != --pull ]; }; then
    echo "Usage: $0 [--build|--pull]" >&2
    exit 2
fi
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
inputs="compose.yaml \
    deploy/systemd/bettor-proxy.service deploy/systemd/bettor-ingestion@.service \
    deploy/systemd/bettor-odds.timer deploy/systemd/bettor-scores.timer \
    deploy/systemd/bettor-observer.service deploy/systemd/bettor-observer.timer \
    deploy/systemd/bettor-failure@.service deploy/host-observer.py deploy/logrotate.conf"
if [ "$mode" = --build ]; then
    inputs="$inputs Dockerfile .dockerignore pyproject.toml uv.lock README.md"
fi
for file in $inputs; do
    if [ ! -f "$source_dir/$file" ]; then
        echo "Missing deployment input: $source_dir/$file" >&2
        echo "Keep setup-vm.sh inside the full checkout at odds-pipeline/deploy/setup-vm.sh." >&2
        echo "Run: cd /path/to/checkout/odds-pipeline && sudo sh deploy/setup-vm.sh" >&2
        exit 1
    fi
done
if [ "$mode" = --build ] && [ ! -d "$source_dir/src/odds_pipeline" ]; then
    echo "Missing application source: $source_dir/src/odds_pipeline" >&2
    echo "Copy or clone the full odds-pipeline directory, not just the deploy directory." >&2
    exit 1
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo on the target Linux VM." >&2
    exit 1
fi
if [ ! -d /run/systemd/system ]; then
    echo "A Linux VM running systemd is required." >&2
    exit 1
fi
if [ ! -x /usr/bin/docker ]; then
    echo "Install Docker Engine and the Docker Compose plugin first." >&2
    exit 1
fi
/usr/bin/docker compose version
if [ ! -x /usr/bin/python3 ]; then
    echo "Install the host python3 package for the observer first." >&2
    exit 1
fi

target_dir=/opt/bettor-ingestion
if [ "$source_dir" = "$target_dir" ]; then
    echo "Run setup from the source checkout, not /opt/bettor-ingestion." >&2
    exit 1
fi
for config in compose.env pipeline.env; do
    if [ ! -s "/etc/bettor-ingestion/$config" ]; then
        echo "Create /etc/bettor-ingestion/$config using deploy/$config.example first." >&2
        exit 1
    fi
    chown root:root "/etc/bettor-ingestion/$config"
    chmod 600 "/etc/bettor-ingestion/$config"
done

# Refuse to replace an installed deployment while its timers may launch jobs.
if [ -e "$target_dir/compose.yaml" ]; then
    echo "Existing deployment found. Follow deploy/README.md's update procedure." >&2
    exit 1
fi
install -d -m 755 "$target_dir"
install -m 644 "$source_dir/compose.yaml" "$target_dir/compose.yaml"
if [ "$mode" = --build ]; then
    for file in Dockerfile .dockerignore pyproject.toml uv.lock README.md; do
        install -m 644 "$source_dir/$file" "$target_dir/$file"
    done
    cp -R "$source_dir/src" "$target_dir/src"
fi
install -d -m 755 "$target_dir/deploy"
install -m 644 "$source_dir/deploy/host-observer.py" "$target_dir/deploy/host-observer.py"
install -d -m 700 /var/log/bettor-ingestion
install -m 644 "$source_dir/deploy/logrotate.conf" /etc/logrotate.d/bettor-ingestion

cd "$target_dir"
/usr/bin/docker compose --env-file /etc/bettor-ingestion/compose.env config --quiet
if [ "$mode" = --pull ]; then
    /usr/bin/docker compose --env-file /etc/bettor-ingestion/compose.env pull odds scores
else
    /usr/bin/docker compose --env-file /etc/bettor-ingestion/compose.env build odds
fi
/usr/bin/docker compose --env-file /etc/bettor-ingestion/compose.env pull cloud-sql-proxy

for unit in bettor-proxy.service bettor-ingestion@.service bettor-odds.timer \
    bettor-scores.timer bettor-observer.service bettor-observer.timer bettor-failure@.service; do
    install -m 644 "$source_dir/deploy/systemd/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now docker.service
systemctl enable --now bettor-proxy.service
echo "Proxy ready. Timers are not enabled: perform the checks in deploy/README.md first."
