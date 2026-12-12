# Market Intelligence performance and scaling review

Reviewed December 9, 2026. This is an analysis for later consideration, not an
approved implementation or deployment plan. Production settings and workloads
may change; revalidate them before acting.

## Conclusion

Three workload-specific services are a reasonable design to test, but the
available evidence does not establish that three services are optimal. The
strongest initial case is isolating background replay from interactive traffic.
An alternative is to start with two services and split the background workloads
only if their measured resource needs justify it.

A separate Cloud SQL Auth Proxy for each service is not required. The current
Cloud SQL path uses the Python Connector directly; adding a proxy to that path
would be redundant and would not provide connection pooling.

## Current deployment and observations

The production `market-intel` Cloud Run service currently combines interactive
APIs, report processing, and replay tasks in one application. The inspected
revision had one vCPU, 512 MiB of memory, a concurrency limit of 80 per
instance, and a maximum of 20 instances. Those limits are not measurements of
actual throughput or database usage.

The Cloud SQL instance was PostgreSQL 18 with 4 vCPU and 16 GiB of memory,
configured for zonal availability. The report-processing Cloud Tasks queue had
configured ceilings of 1,000 concurrent dispatches and 500 dispatches per
second. These are ceilings, not evidence that the queue reached them.

The replay scheduler was enabled every five minutes. Its inspected configuration
allowed a capture limit of 25 and up to two replay runs per tick. The odds
pipeline runs separately on a VM and uses its own Cloud SQL Auth Proxy.

### Request-log sample

Cloud Run request logs were queried from December 2, 2026 at 18:46:53 UTC
through December 9, 2026 at 18:46:53 UTC, with a 10,000-entry cap. The query
returned 3,450 requests for revision `market-intel-00031-cut`. Percentiles are
derived from these heterogeneous requests, not a controlled load test.

| Workload | Requests | Observed responses | p95 latency |
| --- | ---: | --- | ---: |
| Subscriber Gameday games | 1,074 | 939 HTTP 200, 117 HTTP 404, 18 HTTP 503 | 9.62 s |
| Subscriber Gameplan | 282 | 275 HTTP 200, 7 HTTP 201 | 6.14 s |
| Scheduled replay ticks | 2,015 | 1,824 HTTP 200, 191 HTTP 500 | 4.81 s |
| Other requests | 79 | 79 HTTP 200 | 0.24 s |

Across all requests, observed p50 was 3.02 s, p95 was 6.03 s, and p99 was
12.17 s. All 191 replay 500s occurred on December 4. The cause of those
failures, and of the Gameday 503s, was not established. The 404s may reflect
invalid or stale game IDs and should not automatically be classified as
outages. No `/tasks/process` requests appeared in the grouped sample; the
sample does not establish long-term processing demand.

Actual instance utilization, Cloud SQL connection counts, database CPU and I/O,
locks, and slow-query behavior were not measured in this review. A concurrency
limit of 80 across 20 instances is not a guarantee of effective capacity or a
measurement of simultaneous database connections.

## Potential sources of contention

- The [application](src/market_intelligence/api.py) registers interactive
  routes, the report task, and the replay tick in the same service. Synchronous
  route handlers run in FastAPI's thread pool and share instance resources.
- A [Gameday game read](src/market_intelligence/domain/gameday.py) loads historical
  games, quotes, and injuries before producing a forecast. The browser limits
  its own concurrent game fetches, but that is not an aggregate user limit.
- A [Gameplan preview](src/market_intelligence/domain/plans.py) reads history,
  calculates projections, runs quote queries, and writes a preview inside a
  transaction. This can hold a connection during computation and may result in
  repeated queries per game. Its SQL statement timeout is not an end-to-end
  request timeout.
- [Replay processing](src/market_intelligence/domain/game_replay.py) can process
  batches while holding a database connection. The project README records
  historical timeout and memory warnings, but these do not prove the cause of
  the observed errors.
- [Report processing](src/market_intelligence/services/core/processor.py) combines remote
  fetching, extraction, Gemini, storage, and RAG operations, giving it a
  distinct and potentially bursty workload profile.
- The [Dockerfile](Dockerfile) starts one Uvicorn process and caps numerical
  library threads. High request concurrency does not ensure the instance has
  enough CPU or memory to serve compute-heavy work efficiently.

These are hypotheses to validate with metrics and profiling, not diagnosed
causes of the observed errors.

## Candidate service boundaries

| Candidate | Responsibility | Primary goal |
| --- | --- | --- |
| Interactive API | Subscriber and analyst APIs, including Gameday and Gameplan | Protect user-facing latency |
| Report worker | `/tasks/process`, document processing and indexing | Independently bound report and external API concurrency |
| Replay worker | `/tasks/game-replay/tick`, capture and replay batches | Bound replay CPU, memory, duration, and database pressure |

This separation is not implemented. Deploying the same image three times
without changing routing, initialization, authentication, and caller targets
would not provide the intended isolation. Preserve task authentication and
OIDC audiences, subscriber authorization, retry behavior, and idempotency.
Verify replay claiming and scheduling behavior before allowing multiple
workers. Separate identities and least-privilege database grants should be
considered for each workload.

All services would still share Cloud SQL capacity. Splitting services can
increase the number of instances and connections, so it can worsen database
contention unless scaling and connections are bounded. It also introduces
deployment, monitoring, and cost overhead.

## Cloud SQL connectivity and connection budget

The [database factory](src/market_intelligence/shared/database.py) uses the Cloud SQL
Python Connector with `pg8000` and IAM database authentication on its Cloud SQL
path. If `DATABASE_URL` is configured, it instead uses `psycopg2` with that
URL. Connections are opened and closed per operation; no application
connection pool was identified. A Cloud Run Cloud SQL attachment alone does not
establish which path is in use.

For each workload, choose one appropriate connectivity path: the existing
Python Connector or a Cloud SQL Auth Proxy. A proxy provides authenticated,
encrypted connectivity, but it does not pool database connections, increase
database capacity, or create a missing network path. If proxies are selected for
GKE, sidecars would typically be replicated with pods; use automatic IAM
authentication when required.

Consider bounded application pools and checkout timeouts, then size them
together with instance limits. Account for each process and pool, including
overlapping revisions or rollouts:

```text
sum(max simultaneous instances x processes per instance x pool limit per process)
  + odds pipeline and other clients
  + administrative, migration, and monitoring reserve
  <= verified safe Cloud SQL connection budget
```

The safe budget must be measured and chosen with headroom; the formula is not a
claim that the current application already uses pools.

References: [Cloud SQL connectors](https://cloud.google.com/sql/docs/postgres/connect-connectors)
and [Cloud SQL connection management](https://cloud.google.com/sql/docs/postgres/manage-connections).

## Evaluation before a decision

1. Investigate the December 4 replay 500s with correlated request and
   sanitized application logs. Determine whether failures came from application
   errors, resource limits, timeouts, or another cause before assigning blame.
2. Measure per-route request rates, p50/p95/p99 latency, error rates excluding
   expected 404s, replay success, queue age, instance CPU and memory, cold
   starts, Cloud SQL connections, locks, query latency, CPU, and I/O.
3. Use isolated staging data to compare the current service, a two-service
   design, and a three-service design under the same interactive, report, and
   replay workloads. Do not run uncontrolled load tests against production.
4. Agree on latency, throughput, queue-age, error-rate, connection, and cost
   targets before evaluating results. Check task retry/idempotency and behavior
   during failures and deployment overlap.
5. If isolation is justified, tune service concurrency, instance limits,
   queue dispatch, and connection pools against the shared database budget.
   Roll out incrementally and verify authenticated user and worker flows with a
   rollback path.

No code, cloud configuration, queues, or traffic were changed as part of this
review.
