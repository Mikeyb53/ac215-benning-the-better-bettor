# `game_tracker` schema

This document describes the PostgreSQL `game_tracker` schema in the `bettor_db`
database. The schema stores NCAAF games, final scores, and point-in-time betting
market data. The relationship and column descriptions below are based on
[`Sql/setup_bb_historical_odds.sql`](./Sql/setup_bb_historical_odds.sql); split
semantics are also checked against
[`Sql/update_game_split_category.sql`](./Sql/update_game_split_category.sql).

## Entity relationships

Pipeline execution telemetry lives in the separate `pipeline_ops` schema,
created by [`pipeline_ops/001_observability.sql`](./pipeline_ops/001_observability.sql).
`runs` stores attempts and measured committed row effects; `host_observations`
stores bounded systemd snapshots. Neither table has a foreign key to games:
an attempt can fail before any game exists, and successful empty or duplicate
responses must remain visible. These tables do not change the relationships
below or invent historical executions from market/score timestamps. See the
[VM observability rollout](../odds-pipeline/deploy/README.md#5-pipeline-observability-rollout)
for grants, monitoring, and retention.

```mermaid
erDiagram
    sports o|--o{ games : classifies
    games ||--o| scores : has
    games o|--o{ market_snapshots : observed_in
    bookmakers o|--o{ market_snapshots : quotes

    sports {
        varchar sport_key PK
        varchar group_name
        varchar title
    }
    games {
        varchar game_id PK
        varchar sport_key FK
        varchar home_team
        varchar away_team
        timestamptz commence_time
        int season_year "generated"
        varchar split_category "generated"
    }
    scores {
        varchar game_id PK,FK
        int home_score
        int away_score
        boolean completed
        timestamptz last_update
    }
    bookmakers {
        varchar bookmaker_key PK
        varchar title
    }
    market_snapshots {
        bigint snapshot_id PK
        varchar game_id FK
        varchar bookmaker_key FK
        timestamptz snapshot_timestamp
        float home_spread
        int home_spread_price
        float away_spread
        int away_spread_price
        int home_h2h_price
        int away_h2h_price
    }
```

`games.sport_key`, `market_snapshots.game_id`, and
`market_snapshots.bookmaker_key` are nullable foreign keys in the DDL.
`scores.game_id` is required because it is the primary key as well as a foreign
key, so a game can have zero or one score row. A game can have many market
snapshots, and a bookmaker can quote many games over time. Together, `games`
and `bookmakers` have a many-to-many relationship through `market_snapshots`.

## Tables

### `sports`

One row per sport:

| Column | Type | Constraint / meaning |
|---|---|---|
| `sport_key` | `VARCHAR(50)` | Primary key |
| `group_name` | `VARCHAR(50)` | Descriptive group; nullable |
| `title` | `VARCHAR(100)` | Display name; nullable |

### `games`

One row per scheduled game. The current ingestion uses a SHA-256-derived
16-character `game_id` based on the home team, away team, and commence time.

| Column | Type | Constraint / meaning |
|---|---|---|
| `game_id` | `VARCHAR(64)` | Primary key |
| `sport_key` | `VARCHAR(50)` | Nullable foreign key to `sports.sport_key` |
| `home_team` | `VARCHAR(100)` | Required |
| `away_team` | `VARCHAR(100)` | Required |
| `commence_time` | `TIMESTAMP WITH TIME ZONE` | Required game start |
| `season_year` | `INT` | Stored generated column: year of `commence_time` in UTC |
| `split_category` | `VARCHAR(15)` | Stored generated training-data split |

The split is calculated from the UTC game date:

| Category | Rule |
|---|---|
| `TRAIN` | June 6, 2020 UTC or later, and UTC year 2020–2023 |
| `VALIDATION` | UTC year 2024 or 2025 |
| `TEST` | UTC year 2026 |
| `OTHER` | Any other game date |

### `scores`

At most one score record per game. Both scores and `completed` are nullable in
the DDL; `completed` defaults to `FALSE` when omitted.

| Column | Type | Constraint / meaning |
|---|---|---|
| `game_id` | `VARCHAR(64)` | Primary key and foreign key to `games.game_id` |
| `home_score` | `INT` | Nullable |
| `away_score` | `INT` | Nullable |
| `completed` | `BOOLEAN` | Nullable; default `FALSE` |
| `last_update` | `TIMESTAMP WITH TIME ZONE` | Nullable score update time |

### `bookmakers`

One row per bookmaker:

| Column | Type | Constraint / meaning |
|---|---|---|
| `bookmaker_key` | `VARCHAR(50)` | Primary key |
| `title` | `VARCHAR(100)` | Display name; nullable |

### `market_snapshots`

One row per game, bookmaker, and snapshot time. The unique constraint
`(game_id, bookmaker_key, snapshot_timestamp)` prevents duplicate observations
for the same combination when the key columns are populated. The foreign keys
to games and bookmakers are nullable in the DDL.

| Column | Type | Constraint / meaning |
|---|---|---|
| `snapshot_id` | `BIGSERIAL` | Primary key |
| `game_id` | `VARCHAR(64)` | Nullable foreign key to `games.game_id` |
| `bookmaker_key` | `VARCHAR(50)` | Nullable foreign key to `bookmakers.bookmaker_key` |
| `snapshot_timestamp` | `TIMESTAMP WITH TIME ZONE` | Required observation time |
| `home_spread`, `away_spread` | `FLOAT` | Point spread for each team; nullable |
| `home_spread_price`, `away_spread_price` | `INT` | American odds for each spread; nullable |
| `home_h2h_price`, `away_h2h_price` | `INT` | Head-to-head / moneyline odds; nullable |

Spread and head-to-head values are nullable because a returned bookmaker quote
may not include every market. The ingestion stores both market types when
available and leaves absent market fields null.

## Ingestion and data behavior

- Historical odds ingestion writes the sport, game, bookmaker, and
  `market_snapshots` rows. It uses the snapshot timestamp returned by the odds
  service and ignores duplicate snapshot rows on conflict.
- Score ingestion stores scores against existing or newly matched games.
  Score rows are upserted by `game_id`, with update-time checks preventing an
  older result from replacing a newer one.
- The implementation is in
  [`odds_ingestion.py`](./odds-pipeline/src/odds_pipeline/odds_ingestion.py)
  and [`score_ingestion.py`](./odds-pipeline/src/odds_pipeline/score_ingestion.py).

## Live data profile

The following is an aggregate snapshot queried from `bettor_db` through the
local Cloud SQL proxy on **October 12, 2026**. Counts will change as ingestion
runs; this is not a permanent data guarantee.

| Table / measure | Observed value |
|---|---:|
| `sports` | 1 row |
| `bookmakers` | 26 rows |
| `games` | 6,411 rows |
| `scores` | 6,040 rows |
| `market_snapshots` | 252,472 rows |
| Game sport represented | 1 (`americanfootball_ncaaf`) |
| Games with at least one market snapshot | 6,394 (17 have none) |
| Distinct snapshot timestamps | 528 |
| Snapshot date range (UTC) | 2020-08-30 11:55 through 2026-10-11 11:55:36 |
| Games with a stored score | 6,040 |
| Games with no stored score | 371 |
| Stored score rows marked completed | 6,040 of 6,040 |
| Stored score rows missing either side's score | 0 |

### Games by UTC season year

| Year | Split | Games | Games with scores | Games with snapshots | Market snapshots |
|---:|---|---:|---:|---:|---:|
| 2020 | `TRAIN` | 650 | 566 | 641 | 20,933 |
| 2021 | `TRAIN` | 1,009 | 941 | 1,007 | 47,577 |
| 2022 | `TRAIN` | 936 | 906 | 935 | 55,366 |
| 2023 | `TRAIN` | 1,015 | 989 | 1,010 | 45,497 |
| 2024 | `VALIDATION` | 1,111 | 1,082 | 1,111 | 31,615 |
| 2025 | `VALIDATION` | 1,097 | 1,066 | 1,097 | 36,101 |
| 2026 | `TEST` | 593 | 490 | 593 | 15,383 |
| **Total** |  | **6,411** | **6,040** | **6,394** | **252,472** |

Game commence times span **2020-09-04 00:00 UTC** through
**2026-12-12 20:00 UTC**. The 2026 rows include future-scheduled games as of
the profile query, so not every game is expected to have a score yet.

### Market availability

Of 252,472 snapshot rows, 247,616 contain both home and away spread points;
4,856 contain neither spread point. 222,667 contain both home and away
head-to-head prices; 29,805 contain neither. These aggregate counts illustrate
why market columns are nullable and why analysis should filter for the markets
it requires.

## Data interpretation notes

- `season_year` is the UTC calendar year, not a separately inferred NCAA
  football season label.
- The generated split is a time-based data split. It is not a randomized
  partition and its year boundaries are fixed in the generated-column
  expression.
- The schema does not enforce that `sport_key`, score values, or market
  foreign-key columns are non-null. Current ingestion supplies the related
  identifiers, but consumers should account for nullability in the database
  definition.
- The 371 games without score rows are an observed database gap at profile
  time; this count alone does not establish whether a game has not been played
  or could not be matched by a score source.
