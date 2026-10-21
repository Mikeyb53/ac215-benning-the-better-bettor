# Compute Engine ingestion deployment

This setup runs three separate containers on one Linux VM:

| Service | Lifetime | Purpose |
|---|---|---|
| `cloud-sql-proxy` | Long-running | Authenticated connection to Cloud SQL |
| `odds` | One-shot | All returned NCAAF odds at the latest elapsed noon UTC |
| `scores` | One-shot | Hourly score fetch, or quarter-hourly during the six-hour live-game window |

Both ingestion services use the same application image but different commands.
Compose does not schedule jobs: host systemd timers launch and remove each
job container. The default Compose profile starts only the proxy.

## 1. Prepare the VM

Create a dedicated Compute Engine VM in project `ac215-l3d-labs`:

- Debian 12, initially `e2-small` (2 GB RAM), standard persistent boot disk.
- Same region as `l3d-labs-database`; check the instance's actual connection
  name in Cloud SQL rather than guessing the region.
- Attach a dedicated service account with `roles/cloudsql.client` on the
  database project. Enable the Cloud SQL Admin API. Use the VM's `cloud-platform`
  OAuth access scope and constrain access through IAM.
- Prefer private-IP Cloud SQL connectivity and a VM without an external IP.
  The VM must have a network route to the database's private address.
  Provide Cloud NAT or another approved outbound path for The Odds API,
  package repositories, and container registries. Private Google Access alone
  does not provide access to external sports APIs.
- No application or PostgreSQL inbound firewall ports are required. Use IAP
  and OS Login for administration. Allow necessary outbound API/registry
  HTTPS, Cloud SQL proxy traffic (TCP 3307), DNS, and VM metadata access.
- Enable time synchronization. Install host Python 3 for the observer and the
  Google Cloud Ops Agent for independent centralized monitoring (section 5).

Install Docker Engine, Buildx, and the **Compose plugin** using the
[official Debian instructions](https://docs.docker.com/engine/install/debian/).
Use Compose v2.20+ (or a newer major version). Do not install the legacy
`docker-compose` Python tool. Start Docker:

```sh
sudo systemctl enable --now docker
sudo docker compose version
```

Check out this repository on the VM. Run the commands below from its
`odds-pipeline` directory. No service-account key JSON needs to be copied:
the proxy uses the attached VM service account through Application Default
Credentials. Alternatively, use Docker Hub and the small deployment bundle
in section 3a; that path does not require Git or application source on the VM.

## 2. Configure runtime secrets outside the checkout

```sh
sudo install -d -m 700 /etc/bettor-ingestion
sudo install -m 600 deploy/compose.env.example /etc/bettor-ingestion/compose.env
sudo install -m 600 deploy/pipeline.env.example /etc/bettor-ingestion/pipeline.env
sudoedit /etc/bettor-ingestion/compose.env
sudoedit /etc/bettor-ingestion/pipeline.env
```

Replace **all** placeholders before proceeding:

- `CLOUD_SQL_INSTANCE`: the full `project:region:instance` connection name.
- `CLOUD_SQL_IP_FLAG=--private-ip`: recommended when private networking is
  configured. `--auto-ip` supports an instance using public IP instead;
  connecting through the proxy still requires IAM authentication.
- `DATABASE_URL`: database `bettor_db`, host **`cloud-sql-proxy`**, port **5432**.
  URL-encode username/password components. The plain-text container-to-proxy
  leg is confined to this dedicated VM's Docker bridge; the proxy encrypts
  and authenticates its connection to Cloud SQL.
- `ODDS_API_KEY`: a key entitled to historical odds. Scores use the same key.
  The daily jobs do not need `CFBD_API_KEY`.

Use a least-privilege PostgreSQL user with SELECT/INSERT/UPDATE access to the
required `game_tracker` tables and USAGE/SELECT on the snapshot sequence.
The schema must already exist; this setup does not create or migrate it.

Provision real values from Secret Manager through an approved administrative
workflow; grant Secret Accessor only on the secrets involved if the VM fetches
them. This setup consumes root-only files, not a secret-fetching agent.
Refresh them before rotating credentials and restart affected services.
Environment variables are visible to root/Docker administrators, so restrict
both root access and membership in the root-equivalent `docker` group.
Never commit runtime files or print `docker compose config` without `--quiet`.

## 3. Install, validate, then enable scheduling

```sh
sudo sh deploy/setup-vm.sh
```

The installer copies only build inputs into `/opt/bettor-ingestion`, builds the
application image on the VM's architecture, pulls the versioned proxy image,
installs the systemd units, and waits for proxy readiness. It does **not**
enable paid ingestion timers. It refuses to overwrite an existing deployment.
No cloud resources are provisioned by the script.

For a first-time registry installation, use `sudo sh deploy/setup-vm.sh --pull`
instead (see section 3a). This requires only `compose.yaml` and `deploy/`,
pulls the application image, and skips source copying/building. Both installer
modes refuse an existing deployment; updates use the procedure below.

If setup reports `cannot stat '/home/.../Dockerfile'` or a missing deployment
input, the script is misplaced or the checkout is incomplete. It resolves build
inputs relative to its own location, not the current working directory. Keep
the full `odds-pipeline` tree together, including `Dockerfile`, `src`,
`compose.yaml`, and `deploy/setup-vm.sh`. Run the script from that checkout;
do not copy only the script or `deploy` directory to your home directory.
Changing the working directory alone does not fix a relocated script.

Validate from the installed directory:

```sh
cd /opt/bettor-ingestion
sudo docker compose --env-file /etc/bettor-ingestion/compose.env ps
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  run --rm --no-deps odds -m odds_pipeline.ingest_daily --dry-run
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  run --rm --no-deps odds -c \
  'import os, psycopg2; c = psycopg2.connect(os.environ["DATABASE_URL"]); cur = c.cursor(); cur.execute("SELECT 1 FROM game_tracker.games LIMIT 1"); print("Database query succeeded"); c.close()'
sudo systemd-analyze verify /etc/systemd/system/bettor-proxy.service \
  /etc/systemd/system/bettor-ingestion@.service \
  /etc/systemd/system/bettor-odds.timer /etc/systemd/system/bettor-scores.timer
sudo systemd-analyze calendar '*-*-* 12:15:00 UTC'
sudo systemd-analyze calendar '*-*-* *:00/15:00 UTC'
```

The dry run makes no paid request. The connection check performs a read-only
query. Proxy readiness does not prove PostgreSQL password/table permissions;
perform both checks. These checks do not verify Odds API entitlement.

When ready to incur API usage:

```sh
sudo systemctl enable --now bettor-odds.timer bettor-scores.timer
sudo systemctl list-timers 'bettor-*'
```

## 3a. Distribute releases through Docker Hub

This publishes the **ingestion application only**, not the Market Intelligence
web app. Both odds and scores use the same image. Runtime secrets, host
observation, systemd scheduling, and database migrations remain separate.

### A. Build and publish on your workstation

Create the `leewaylee365/bettor-ingestion` repository in Docker Hub (or substitute
a namespace you control). Prefer a private repository. Install/start Docker
Desktop on macOS, or Docker Engine with Buildx on Linux, then from
`odds-pipeline` run:

```sh
docker login --username leewaylee365
sh ./docker-build-push.sh leewaylee365/bettor-ingestion 2026-10-16.1
```

Enter a Docker Hub access token at the password prompt; never put it in the
script or command arguments. The publishing token needs write permission.
The script builds using the Dockerfile and locked dependencies, then pushes
only the explicit release tag. It does not log in, run ingestion, change the
VM, or apply a migration. A failed build/push exits nonzero.

The default target is `linux/amd64` for an x86 Compute Engine VM, even when
building on Apple Silicon. For an ARM VM pass `linux/arm64` as the third
argument. To publish both architectures, pass `linux/amd64,linux/arm64`; the
selected Buildx builder must support both (Docker Desktop normally does).
If needed, create one using `docker buildx create --name bettor-publisher --use`.
Run your tests before publishing; the script does not run the test suite.
The publishing helper itself can be checked without registry access using
`sh tests/test_docker_build_push.sh` (mocked Docker, no build or push).

Never reuse a release tag, including the example tag once published. Docker Hub
tags can be overwritten; for immutable deployment, retrieve the manifest
digest shown by:

```sh
docker buildx imagetools inspect docker.io/leewaylee365/bettor-ingestion:2026-10-16.1
```

Use `docker.io/leewaylee365/bettor-ingestion@sha256:ACTUAL_DIGEST` as
`PIPELINE_IMAGE` if pinning the digest. No credentials or service-account JSON
belong in an image/build context; the Dockerfile copies only explicit
application inputs. Publish only code you are authorized to distribute.

### B. Transfer the host deployment bundle

Create a small archive on the workstation from the same release checkout:

```sh
tar -czf bettor-ingestion-deploy-2026-10-16.1.tar.gz compose.yaml deploy
```

Transfer that archive through your normal SSH/IAP file-transfer mechanism.
On the VM, extract it into a staging directory, not `/opt/bettor-ingestion`:

```sh
mkdir -p ~/bettor-release-2026-10-16.1
tar -xzf bettor-ingestion-deploy-2026-10-16.1.tar.gz \
  -C ~/bettor-release-2026-10-16.1
cd ~/bettor-release-2026-10-16.1
```

This archive contains host scripts and configuration **templates**, not runtime
secrets. The VM still needs Docker/Compose, systemd, host Python 3, and the
Cloud SQL IAM/network setup from section 1.

### C. Configure and install on a new VM

Create the protected environment files using section 2, then edit
`/etc/bettor-ingestion/compose.env` to include:

```dotenv
PIPELINE_IMAGE=docker.io/leewaylee365/bettor-ingestion:2026-10-16.1
CLOUD_SQL_INSTANCE=ac215-l3d-labs:us-east1:l3d-labs-database
CLOUD_SQL_IP_FLAG=--auto-ip
PIPELINE_ENV_FILE=/etc/bettor-ingestion/pipeline.env
```

`--auto-ip` matches this instance's reported public-IP-only configuration.
Use the actual published tag or digest. For a private Docker Hub repository,
authenticate as the same root user that runs setup and future pulls:

```sh
sudo docker login --username leewaylee365
sudo sh deploy/setup-vm.sh --pull
```

Use a read-only pull token on the VM. Protect root's Docker credentials and
prefer a credential helper; without one, Docker's configuration is not an
encrypted secret store. Public images do not require login, but Docker Hub
rate limits still apply.

Perform the dry-run, database-read and systemd checks in section 3 from
`/opt/bettor-ingestion`. For registry deployments, add `--pull never`
to each `docker compose run` invocation after pulling the release image.
Do not pass `--build`; `run` does not support `--no-build`.
Apply the observability migration and
grants from section 5 before enabling the observer/new producers.
Only after validation, enable the odds/scores timers as shown in section 3.
Enabling the persistent odds timer may immediately run a missed slot and incur
API usage.

### D. Update an existing VM without rebuilding

Do **not** rerun the installer on an existing deployment. Extract the matching
release bundle, then stop new launches and wait for active work to finish:

```sh
sudo systemctl stop bettor-odds.timer bettor-scores.timer bettor-observer.timer bettor-observer.service
sudo systemctl is-active bettor-ingestion@odds.service bettor-ingestion@scores.service
```

If either job is `active` or `activating` (oneshot work in progress), wait
until it is inactive or failed before continuing. Do not
interrupt a write merely to upgrade. Record the old `PIPELINE_IMAGE` value
for rollback; also retain the old host deployment bundle.

From the new extracted bundle, install the host files using section 4's
`sudo install` commands (skip its source build), and edit the protected
`compose.env` to set the new `PIPELINE_IMAGE`. Then:

```sh
cd /opt/bettor-ingestion
sudo docker compose --env-file /etc/bettor-ingestion/compose.env config --quiet
sudo docker compose --env-file /etc/bettor-ingestion/compose.env pull odds scores cloud-sql-proxy
sudo systemctl daemon-reload
sudo systemctl restart bettor-proxy.service
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  run --rm --no-deps --pull never odds -m odds_pipeline.ingest_daily --dry-run
```

Repeat the database-read check in section 3, adding `--pull never`.
Set `PIPELINE_IMAGE_VERSION` in `pipeline.env` to the matching release if desired.
Once validated, start the previously enabled odds/scores timers and, after
section 5's prerequisites, the observer timer. Do not add another scheduler.
Images are pulled at deployment time, not on every scheduled run.

```sh
sudo systemctl start bettor-odds.timer bettor-scores.timer
# Only after the observability migration/grants and checks in section 5:
sudo systemctl start bettor-observer.timer
sudo systemctl list-timers 'bettor-*'
```

If validation fails, leave timers stopped, restore the previous image reference
and host bundle, pull that release if necessary, and repeat validation before
starting timers. Image rollback does not undo a schema migration; verify
database compatibility separately. Avoid pruning the previous release image
until the new deployment is verified.

### Schedule semantics

- **Odds:** daily at **12:15 UTC**, collecting the latest elapsed 12:00 UTC
  historical snapshot. All returned upcoming games are included, even months
  ahead. After downtime, a persistent timer runs once; it does not replay
  every missing day. Use an explicit date for historical catch-up.
- **Scores:** trigger at **00/15/30/45 UTC minutes**. On the hour, always fetch
  three days of recent scores. At other quarter-hours, fetch only when the
  database has an unfinished game whose kickoff was within the last six hours.
  Otherwise, skip the API request. There is no persistent catch-up.
- Each service instance is non-overlapping with itself; odds and scores can
  run concurrently. Fixed job container names also prevent duplicate launches.
  Do not run a second scheduler for the same deployment.
- Jobs time out after ten minutes, propagate failures, and remove their
  containers on completion or service cleanup. There are no automatic paid
  retries; alert and investigate failures rather than creating retry storms.
- Keep the proxy running and images built before timer execution. The score
  gate uses the process's current UTC minute: starts delayed beyond the
  quarter-hour minute fail explicitly instead of making an off-schedule poll.

## 4. Operations

```sh
sudo journalctl -u bettor-ingestion@odds.service --since today
sudo journalctl -u bettor-ingestion@scores.service --since today
sudo journalctl CONTAINER_TAG=bettor-bettor-odds --since today
sudo journalctl CONTAINER_TAG=bettor-bettor-scores --since today
sudo journalctl -u bettor-proxy.service --since today
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  -f /opt/bettor-ingestion/compose.yaml logs --tail 100 cloud-sql-proxy
```

Container output is sent to journald, including after one-shot containers are
removed. Configure journal persistence, retention limits, and log shipping on
the host. Service status reports failures, not whether an API response was
complete: alert separately on missing successful executions, stale odds,
unfinished old games, API quota, and proxy/container health.

For manual odds replay (paid), after confirming no odds job is running:

```sh
cd /opt/bettor-ingestion
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  run --rm --no-deps --name bettor-odds odds \
  -m odds_pipeline.ingest_daily --date 2026-10-13
```

For an immediate score refresh at any time, bypass the quarter-hour gate:

```sh
sudo docker compose --env-file /etc/bettor-ingestion/compose.env \
  run --rm --no-deps --name bettor-scores scores -c \
  'from odds_pipeline.score_ingestion import main; main()'
```

The same fixed names prevent overlap with scheduled jobs. Replays can charge
API credits even when database uniqueness constraints prevent duplicate rows.
Outages beyond the score endpoint's three-day window need separate CFBD
reconciliation.

### Updating or rotating credentials

Stop timers first and let running jobs finish:

```sh
sudo systemctl stop bettor-odds.timer bettor-scores.timer
sudo systemctl stop bettor-observer.timer bettor-observer.service
sudo systemctl is-active bettor-ingestion@odds.service bettor-ingestion@scores.service
```

Proceed only when **both** jobs are inactive or failed; a oneshot job is
`activating` while running. Keep the previous application image ID for rollback.
From the updated checkout's `odds-pipeline` directory, build and install:

```sh
sudo docker compose --env-file /etc/bettor-ingestion/compose.env build odds
sudo install -m 644 compose.yaml /opt/bettor-ingestion/compose.yaml
sudo install -d -m 755 /opt/bettor-ingestion/deploy
sudo install -m 644 deploy/host-observer.py /opt/bettor-ingestion/deploy/host-observer.py
sudo install -d -m 700 /var/log/bettor-ingestion
sudo install -m 644 deploy/logrotate.conf /etc/logrotate.d/bettor-ingestion
sudo install -m 644 deploy/systemd/bettor-*.service deploy/systemd/bettor-*.timer \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart bettor-proxy.service
```

For credentials-only changes, edit the protected environment files and skip
the build. New job containers read the new environment file on each run.
If connection settings changed, restart the proxy. Repeat the checks from
section 3, then start both timers. The installed source tree is the initial
build snapshot; build updates from the current checkout, not that stale copy.

To stop all scheduled ingestion:

```sh
sudo systemctl disable --now bettor-odds.timer bettor-scores.timer
```

Stopping timers does not cancel already-running jobs. To stop those explicitly,
stop their `bettor-ingestion@odds` / `bettor-ingestion@scores` services.
Keep database backups and avoid changing schema or deleting containers/data
outside this deployment during maintenance.

## 5. Pipeline observability rollout

The Market Intelligence **Pipelines** page is authenticated and read-only.
The web process never needs the Docker socket, SSH access, systemctl access,
runtime secrets, or permission to run ingestion. It reads run history and a
five-minute host snapshot in PostgreSQL.

Before deploying the new producers or enabling the observer:

1. Back up `bettor_db`. Have a database administrator review and apply
   [`../../Sql/pipeline_ops/001_observability.sql`](../../Sql/pipeline_ops/001_observability.sql)
   while connected to `bettor_db`. It creates tables, indexes and two NOLOGIN
   roles; it does not assign real users. Index creation takes locks: use a
   maintenance window or have the administrator create indexes concurrently
   separately if the tables are busy.
2. Grant `pipeline_ops_writer` to the ingestion DB identity, and
   `pipeline_ops_reader` to the Market Intelligence DB identity, using actual
   quoted role names. Do not grant writer privileges to the web identity.
   Existing ingestion permissions on `game_tracker` are still required.
   The reader role grants only SELECT on the telemetry tables and the three
   `game_tracker` tables used by the dashboard.
3. Upgrade the VM using section 4's stopped-timer procedure. First-time
   deployments still use `setup-vm.sh`. The migration is **never** automatic.
   Optionally add `PIPELINE_IMAGE_VERSION=<release-or-git-sha>` to the protected
   pipeline environment file; absent values remain unknown.
4. Deploy the updated web application using its normal deployment procedure.
5. Validate without a paid fetch:

   ```sh
   sudo systemctl start bettor-observer.service
   sudo journalctl -u bettor-observer.service -n 30 --no-pager
   ```

   Verify a fresh host observation in the authenticated dashboard. Disabled
   ingestion timers should display disabled, not healthy/enabled.
6. Re-enable the schedules only after those checks:

   ```sh
   sudo systemctl enable --now bettor-observer.timer
   sudo systemctl enable --now bettor-odds.timer bettor-scores.timer
   ```

Run telemetry applies to `ingest_daily` and `poll_scores`. Legacy backfill
commands are not automatically instrumented, and previous executions cannot
be reconstructed from existing data. Daily `--date` replays appear as manual
runs. Direct calls to `score_ingestion` remain outside this ledger.
Dry-runs make no telemetry writes.

The ledger records running, succeeded, skipped and failed attempts. A skip
means the quarter-hour live-game gate found no active games; it is not an API
fetch. Counts are actual affected rows returned by SQL across all batches and
are published only **after commit**, not input counts. Duplicate snapshots
therefore report zero written. Provider quota headers are shared across the
key and recorded when present, including on HTTP failures. Missing or invalid
quota values are unknown, not zero. `api_fetched_at` and
`write_committed_at` distinguish valid responses from committed data.

Telemetry persistence is explicitly **fail-open**: ingestion continues if its
ledger write fails, but emits `pipeline_telemetry_unavailable` with a safe
exception category and non-secret run UUID. This avoids interrupting scores
just because the monitoring schema/grant is broken. Do not interpret missing
history as success. A killed process can leave a running row; the dashboard
classifies attempts older than ten minutes as interrupted/unknown rather than
silently marking them successful.

### Troubleshooting: `Unit bettor-observer.timer does not exist`

The host observer units have not been installed, or systemd has not reloaded
them. Pulling the container image does not install host scripts or systemd
units. Previously enabled odds/scores timers are not disabled by this error.

On the VM, change to the extracted release bundle containing the updated
`deploy/` directory, not `/opt/bettor-ingestion`. For example:

```sh
cd ~/bettor-release-2026-10-16.1
ls deploy/host-observer.py \
   deploy/systemd/bettor-observer.service \
   deploy/systemd/bettor-observer.timer \
   deploy/systemd/bettor-failure@.service
```

If any input is missing, transfer and extract the updated host deployment
bundle from section 3a first. Docker Hub does not distribute these host files.
Ensure host Python 3 is installed and the observability migration and writer
grant from section 5 are complete, then install:

```sh
sudo install -d -m 755 /opt/bettor-ingestion/deploy
sudo install -m 644 deploy/host-observer.py \
  /opt/bettor-ingestion/deploy/host-observer.py
sudo install -d -m 700 /var/log/bettor-ingestion
sudo install -m 644 deploy/logrotate.conf \
  /etc/logrotate.d/bettor-ingestion
sudo install -m 644 \
  deploy/systemd/bettor-observer.service \
  deploy/systemd/bettor-observer.timer \
  deploy/systemd/bettor-failure@.service \
  /etc/systemd/system/
sudo systemctl daemon-reload
```

Test once before enabling the timer:

```sh
sudo systemctl start bettor-observer.service
sudo systemctl status bettor-observer.service --no-pager
sudo journalctl -u bettor-observer.service -n 30 --no-pager
```

This collects host state and persists telemetry; it does not call the paid
Odds API. A successful oneshot service normally becomes `inactive (dead)`
afterward with `status=0/SUCCESS`; that inactive state alone is not an error.
Verify a fresh host observation in the dashboard. If the test fails, inspect
the journal and resolve the error before enabling the timer.

After successful validation:

```sh
sudo systemctl enable --now bettor-observer.timer
sudo systemctl list-timers --all 'bettor-*'
```

This repairs only the observer installation. To upgrade ingestion launchers
and proxy failure hooks as well, follow the full stopped-timer update
procedure in section 4.

### Independent monitoring (required for reliable outage detection)

The host launcher assigns the run UUID before Docker starts. It records
launch outcomes (including missing image/Docker errors), container exit
status, and allowlisted safe application events in
`/var/log/bettor-ingestion/events.jsonl` and the journal. Proxy failures have
a systemd failure hook. The five-minute collector logs host state **before**
trying to persist it, so database/proxy outages do not erase the host evidence.
Its database persistence uses a separate one-shot container, without a paid API
request. Failed observation writes are logged explicitly.

Merge [`ops-agent.yaml`](ops-agent.yaml) into the VM's existing
`/etc/google-cloud-ops-agent/config.yaml`; **do not overwrite** unrelated
agent configuration. Restart the Ops Agent after validating the merged
configuration. Give the attached VM service account `roles/logging.logWriter`
and, if collecting host metrics, `roles/monitoring.metricWriter`.
The installer adds [`logrotate.conf`](logrotate.conf) for fourteen daily local
rotations; configure Cloud Logging retention separately.

Create Cloud Monitoring log-based metrics/alerts for:

- `jsonPayload.event="host_job_finished"` with nonzero `exit_status`;
- `host_job_failed`, `host_dependency_failed`, `host_collection_failed`,
  `host_snapshot_persist_failed`, or `pipeline_telemetry_unavailable`;
- missing `host_snapshot` events for more than ten minutes (metric absence),
  independently of the web application's database;
- VM uptime/availability and Ops Agent health.

Also alert on missed odds after **12:30 UTC**, missed score ticks after
**20 minutes**, and API fetch age above **20 minutes** during active games
or **65 minutes** when idle. The page computes these states, but it is not
an alert delivery service. Cloud Monitoring policies, notification channels,
Ops Agent installation, and IAM changes require an operator; this repository
does not silently provision them.

A healthy systemd proxy unit is not proof of database readiness, and a fresh
snapshot does not prove every upstream game/bookmaker was returned. The
dashboard separates execution, fetch, writes, quota and data coverage.
Old unresolved games (kickoff more than six hours ago) need investigation,
not indefinite quarter-hour API polling.

Retain run history for 90 days by policy. No automatic DELETE runs in the
ingestion or web process. An administrator may archive and remove runs older
than 90 days and host observations older than 14 days during maintenance;
perform bounded deletes and keep backups. A migration rollback should disable
the observer and restore the previous image/units first; leave telemetry tables
in place until retention/backups are resolved.
