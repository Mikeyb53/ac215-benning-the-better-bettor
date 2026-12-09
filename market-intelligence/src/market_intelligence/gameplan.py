"""Server-owned, immutable upcoming paper scenarios; never executable wagers."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
import math
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from market_intelligence.auth import Principal, require_team_member
from market_intelligence.game_replay import (
    MODEL_CONFIG, build_projection, market_favorite, model_picks, net_profit,
    settle_moneyline, settle_spread, valid_american,
)

UTC = timezone.utc
SPORT = "americanfootball_ncaaf"
NOTICE = (
    "Paper scenario captured now at displayed historical odds, not a prequote forecast "
    "or executable wager. Every selected snapshot/market/side is a separate $1 paper stake. "
    "Conditional net gains are not statistical EV; no calibrated probabilities or numeric injury adjustments. "
    "Totals are unavailable. Spread baseline is always-home, not a market prediction."
)


def serial(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(type(value).__name__)


def freeze(value):
    return json.loads(json.dumps(value, default=serial, allow_nan=False))


def conflict(reason):
    raise HTTPException(409, reason)


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    team: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    kickoff_from: datetime | None = None
    kickoff_to: datetime | None = None
    bookmakers: list[str] = Field(default_factory=list, max_length=50)
    market: Literal["all", "moneyline", "spread"] = "all"
    snapshot_mode: Literal["latest", "all"] = "latest"
    as_of: datetime | None = None
    agreement: Literal["all", "agreement", "disagreement", "unavailable"] = "all"
    freshness: Literal["all", "fresh", "stale"] = "all"
    forecast: Literal["all", "available", "unavailable"] = "all"
    limit: int = Field(default=10, ge=1, le=25)
    offset: int = Field(default=0, ge=0, le=1000000)

    @model_validator(mode="after")
    def dates(self):
        for value in (self.as_of, self.kickoff_from, self.kickoff_to):
            if value is not None and value.utcoffset() is None:
                raise ValueError("timestamps require a timezone")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must precede end_date")
        if self.kickoff_from and self.kickoff_to and self.kickoff_from > self.kickoff_to:
            raise ValueError("kickoff_from must precede kickoff_to")
        return self


class WagerSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_key: str
    side: Literal["home", "away"]


class SnapshotOutcomes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    home: float = Field(ge=0, le=1, allow_inf_nan=False)
    away: float = Field(ge=0, le=1, allow_inf_nan=False)
    push: float = Field(ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def total(self):
        if abs(self.home + self.away + self.push - 1) >= 0.001:
            raise ValueError("outcome probabilities must sum to one")
        return self


class SnapshotProbability(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["outcomes", "partial"]
    values: SnapshotOutcomes | None = None
    conditionalOnNoPush: bool | None = None
    side: Literal["home", "away"] | None = None
    probability: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    continuousApproximation: bool | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.kind == "outcomes":
            valid = self.values is not None and self.side is None and self.probability is None and self.continuousApproximation is None
        else:
            valid = self.values is None and self.side is not None and self.probability is not None and self.conditionalOnNoPush is None
        if not valid:
            raise ValueError("invalid probability shape")
        return self


class SnapshotPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    home_points: float = Field(ge=0, le=1000, allow_inf_nan=False)
    away_points: float = Field(ge=0, le=1000, allow_inf_nan=False)


class SnapshotSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prediction: SnapshotPrediction | None
    moneyline: SnapshotProbability | None
    spread: dict[str, SnapshotProbability | None] = Field(max_length=2000)

    @model_validator(mode="after")
    def projection_required(self):
        if self.prediction is None and (self.moneyline is not None or any(self.spread.values())):
            raise ValueError("probabilities require a matching projection")
        return self


class ComparisonSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contest_id: str = Field(min_length=1, max_length=128)
    gi: SnapshotSource
    mi: SnapshotSource
    mi_as_of: datetime | None

    @model_validator(mode="after")
    def timezone_required(self):
        if self.mi_as_of is not None and self.mi_as_of.utcoffset() is None:
            raise ValueError("MI timestamp requires a timezone")
        return self


class SaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: UUID
    row_keys: list[str] = Field(default_factory=list, max_length=2000)
    selections: list[WagerSelection] = Field(default_factory=list, max_length=2000)
    name: str = Field(min_length=1, max_length=120)
    idempotency_key: str = Field(min_length=8, max_length=128)
    confirm_all_snapshots: bool = False
    parent_plan_id: UUID | None = None
    comparison_snapshot: ComparisonSnapshot | None = None

    @model_validator(mode="after")
    def unique(self):
        pairs = [(selection.row_key, selection.side) for selection in self.selections]
        if (bool(self.row_keys) == bool(self.selections) or len(set(self.row_keys)) != len(self.row_keys)
                or len(set(pairs)) != len(pairs) or not self.name.strip()):
            raise ValueError("select unique rows and a nonblank name")
        return self


def selected_wagers(rows, selections):
    by_key = {row["key"]: row for row in rows}
    result = []
    for selection in selections:
        row = by_key.get(selection.row_key)
        if row is None:
            conflict("Unknown selection; create a new preview.")
        quote = row["quote"]
        if row["market"] == "moneyline":
            price = quote.get(f"{selection.side}_h2h_price")
        elif row["market"] == "spread":
            home, away = quote.get("home_spread"), quote.get("away_spread")
            if (not isinstance(home, (int, float)) or isinstance(home, bool) or not math.isfinite(home)
                    or not isinstance(away, (int, float)) or isinstance(away, bool) or not math.isfinite(away)
                    or Decimal(str(home)) != -Decimal(str(away))):
                conflict("Spread lines are unavailable or invalid; create a new preview.")
            price = quote.get(f"{selection.side}_spread_price")
        else:
            conflict("Unsupported wager market.")
        if valid_american(price) is None:
            conflict("Selected price is unavailable or invalid; create a new preview.")
        result.append({**row, "wager_pick": selection.side, "wager_price": price})
    return result


def money(price, outcome):
    value = net_profit(price, outcome)
    return str(value) if value is not None else None


def settle_strategy(row, strategy, score, complete, pending):
    outcome = None
    pick = row[f"{strategy}_pick"]
    if complete and pick:
        if row["market"] == "moneyline":
            outcome = settle_moneyline(pick, score["home_score"], score["away_score"])
        else:
            outcome = settle_spread(score["home_score"], score["away_score"], row["quote"]["home_spread"])
            if pick == "away" and outcome in ("win", "loss"):
                outcome = "loss" if outcome == "win" else "win"
    row[f"{strategy}_actual"] = outcome or (
        "unavailable" if not pick else "pending" if pending else "unresolved"
    )
    row[f"{strategy}_comparison"] = {"win": "match", "loss": "mismatch", "push": "push"}.get(outcome, row[f"{strategy}_actual"])
    row[f"{strategy}_net"] = money(row[f"{strategy}_price"], outcome)


def scenarios(model, baseline, model_price, baseline_price, *, spread):
    if model is None or baseline is None:
        return []
    pairs = [("win", "win"), ("loss", "loss")] if model == baseline else [
        ("win", "loss"), ("loss", "win")
    ]
    if spread:
        pairs.append(("push", "push"))
    return [
        {"model": a, "baseline": b, "model_net": money(model_price, a),
         "baseline_net": money(baseline_price, b)}
        for a, b in pairs
    ]


def clean_quote(quote):
    return {
        key: None if isinstance(value, float) and not math.isfinite(value) else value
        for key, value in quote.items()
    }


def quote_row(game, quote, projection, market, now):
    quote = clean_quote(quote)
    picks = model_picks(projection.get("forecast"), quote)
    model = picks[f"{market}_pick"]
    model_price = picks[f"{market}_odds"]
    if market == "moneyline":
        if any(valid_american(quote.get(f"{side}_h2h_price")) is None for side in ("home", "away")):
            baseline, baseline_price = None, None
        else:
            baseline, baseline_price = market_favorite(quote)
        label = "Unique moneyline favorite"
    else:
        valid_lines = (
            quote.get("home_spread") is not None and quote.get("away_spread") is not None
            and Decimal(str(quote["home_spread"])) == -Decimal(str(quote["away_spread"]))
        )
        baseline = "home" if valid_lines and valid_american(quote.get("home_spread_price")) is not None else None
        baseline_price = quote.get("home_spread_price") if baseline else None
        label = "Always-home spread benchmark (not market prediction)"
    age = (now - quote["snapshot_timestamp"]).total_seconds()
    agreement = "unavailable" if model is None or baseline is None else (
        "agreement" if model == baseline else "disagreement"
    )
    return {
        "key": f'{game["canonical_contest_id"]}:{quote["snapshot_id"]}:{market}',
        "canonical_contest_id": game["canonical_contest_id"], "market": market,
        "quote": quote, "model_pick": model, "model_price": model_price,
        "baseline_pick": baseline, "baseline_price": baseline_price, "baseline_label": label,
        "agreement": agreement, "age_seconds": round(age), "freshness": "fresh" if age <= 900 else "stale",
        "no_wager_reason": None if model else (
            projection.get("status_reason") or "No valid model side, two-sided line, or selected price."
        ),
        "conditional_net": {"win": money(model_price, "win"), "loss": money(model_price, "loss"),
                            "push": money(model_price, "push") if market == "spread"
                            and quote.get("home_spread") is not None
                            and float(quote["home_spread"]).is_integer() else None},
        "paired_scenarios": scenarios(
            model, baseline, model_price, baseline_price,
            spread=market == "spread" and quote.get("home_spread") is not None
            and float(quote["home_spread"]).is_integer(),
        ),
        "actual": "pending", "executable": False,
    }


def summary(rows):
    groups = {}
    for group in ("all", "agreement", "disagreement", "unavailable"):
        selected = rows if group == "all" else [r for r in rows if r["agreement"] == group]
        result = {"rows": len(selected), "unique_contests": len({r["canonical_contest_id"] for r in selected}),
                  "model_stake": sum(r["model_pick"] is not None for r in selected),
                  "baseline_stake": sum(r["baseline_pick"] is not None for r in selected)}
        for strategy in ("model", "baseline", "wager"):
            if strategy == "wager":
                result["wager_stake"] = sum(r.get("wager_pick") is not None for r in selected)
            settled = [r for r in selected if r.get(f"{strategy}_net") is not None]
            result[f"{strategy}_settled_rows"] = len(settled)
            result[f"{strategy}_net"] = str(sum((Decimal(r[f"{strategy}_net"]) for r in settled), Decimal(0))) if settled else None
            for outcome in ("win", "loss", "push", "pending", "unresolved", "unavailable"):
                result[f"{strategy}_{outcome}"] = sum(r.get(f"{strategy}_actual") == outcome for r in selected)
        paired = [r for r in selected if r.get("model_net") is not None and r.get("baseline_net") is not None]
        result["paired_settled_rows"] = len(paired)
        for strategy in ("model", "baseline"):
            result[f"paired_{strategy}_net"] = str(sum((Decimal(r[f"{strategy}_net"]) for r in paired), Decimal(0))) if paired else None
        result["paired_model_minus_baseline_net"] = str(sum(
            (Decimal(r["model_net"]) - Decimal(r["baseline_net"]) for r in paired),
            Decimal(0),
        )) if paired else None
        groups[group] = result
    return groups


def _unique_identity_candidate(candidates: list[dict]) -> dict | None:
    return candidates[0] if len(candidates) == 1 else None


class GameplanRepository:
    def __init__(self, database):
        self.database = database

    @contextmanager
    def transaction(self, *, readonly=False, saving=False):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL " +
                               ("READ COMMITTED" if saving else "REPEATABLE READ") +
                               (" READ ONLY" if readonly else ""))
                cursor.execute("SET LOCAL statement_timeout = '15s'")
                yield cursor
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    @staticmethod
    def rows(cursor):
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def preview(self, request: PreviewRequest, creator: str):
        with self.transaction() as c:
            c.execute("SELECT clock_timestamp()")
            now = c.fetchone()[0]
            asof = request.as_of or now
            if asof > now:
                raise HTTPException(422, "Quote as_of cannot be in the future.")
            where, params = ["sport_key=%s", "commence_time>%s"], [SPORT, now]
            for sql, value in (
                ("(home_team ILIKE %s OR away_team ILIKE %s)", request.team),
                ("(commence_time AT TIME ZONE 'UTC')::date >= %s", request.start_date),
                ("(commence_time AT TIME ZONE 'UTC')::date <= %s", request.end_date),
                ("commence_time >= %s", request.kickoff_from), ("commence_time <= %s", request.kickoff_to),
            ):
                if value:
                    where.append(sql)
                    params.extend([f"%{value}%"] * 2 if "ILIKE" in sql else [value])
            clause = " AND ".join(where)
            c.execute("SELECT count(*) FROM market_intel.canonical_contests WHERE " + clause, tuple(params))
            total = c.fetchone()[0]
            c.execute("SELECT * FROM market_intel.canonical_contests WHERE " + clause +
                      " ORDER BY commence_time,canonical_contest_id LIMIT %s OFFSET %s",
                      tuple(params + [request.limit, request.offset]))
            games = self.rows(c)
            # One point-in-time history read and shared fit/evaluation cache for this entire page.
            c.execute("""SELECT *,last_update AS score_last_update
                FROM market_intel.contest_scores_at(%s)
                WHERE sport_key=%s AND completed AND last_update<=%s AND commence_time<%s
                ORDER BY commence_time DESC,game_id DESC LIMIT 5001""", (now, SPORT, now, now))
            history = self.rows(c)
            history_limited = len(history) > 5000
            history = history[:5000]
            cache, contests, rows, training_snapshots = {}, {}, [], {}
            for game in games:
                projection = build_projection({"game": game, "history": history}, as_of=now, phase="gameplan", model_cache=cache)
                projection["generated_at"] = now
                projection["model_config"] = MODEL_CONFIG
                projection["training_cutoff"] = now
                projection["training_window_limit"] = 5000
                projection["training_window_limited"] = history_limited
                if game["mapping_status"] not in ("exact", "reconciled"):
                    projection.update(forecast=None, status="unavailable", status_reason="Ambiguous contest mapping.")
                training_snapshots[projection["training_data_hash"]] = projection.pop("training_data_snapshot")
                contests[game["canonical_contest_id"]] = {"game": game, "projection": projection}
                book_sql = " AND bookmaker_key=ANY(%s)" if request.bookmakers else ""
                distinct = "DISTINCT ON (bookmaker_key)" if request.snapshot_mode == "latest" else ""
                c.execute(f"""SELECT {distinct} * FROM market_intel.gameday_quote_history
                    WHERE canonical_contest_id=%s AND snapshot_timestamp<=%s
                    AND snapshot_timestamp<commence_time AND snapshot_timestamp<quote_source_kickoff
                    AND bookmaker_key IS NOT NULL {book_sql}
                    ORDER BY bookmaker_key,snapshot_timestamp DESC,snapshot_id DESC LIMIT 2001""",
                    tuple([game["canonical_contest_id"], asof] + ([request.bookmakers] if request.bookmakers else [])))
                quotes = self.rows(c)
                previous_row_count = len(rows)
                if len(quotes) > 2000:
                    raise HTTPException(413, "Preview exceeds 2000 snapshots per contest; narrow bookmakers/as_of or use latest.")
                for quote in quotes:
                    for market in ("moneyline", "spread") if request.market == "all" else (request.market,):
                        row = quote_row(game, quote, projection, market, now)
                        if game["mapping_status"] not in ("exact", "reconciled"):
                            row.update(baseline_pick=None, baseline_price=None, agreement="unavailable")
                        available = "available" if projection["forecast"] else "unavailable"
                        if (request.agreement not in ("all", row["agreement"])
                            or request.freshness not in ("all", row["freshness"])
                            or request.forecast not in ("all", available)):
                            continue
                        rows.append(row)
                if not quotes:
                    contests[game["canonical_contest_id"]]["no_quote_reason"] = "No eligible pregame quotes."
                elif len(rows) == previous_row_count:
                    contests[game["canonical_contest_id"]]["no_quote_reason"] = "No rows match the quote/forecast filters."
            if len(rows) > 2000:
                raise HTTPException(413, "Preview exceeds 2000 rows; narrow filters or reduce page size.")
            c.execute("SELECT clock_timestamp()")
            generated_at = c.fetchone()[0]
            for contest in contests.values():
                contest["projection"]["generated_at"] = generated_at
            preview_id = str(uuid4())
            payload = freeze({
                "preview_id": preview_id, "created_by": creator, "generated_at": generated_at,
                "expires_at": generated_at + timedelta(minutes=15), "quote_as_of": asof,
                "training_snapshots": training_snapshots,
                "filters": request.model_dump(mode="json"), "contests": contests, "rows": rows,
                "summary": summary(rows), "notice": NOTICE,
                "pagination": {"total_contests": total, "limit": request.limit, "offset": request.offset,
                               "next_offset": request.offset + request.limit if request.offset + request.limit < total else None,
                               "row_limit": 2000},
            })
            c.execute("""INSERT INTO market_intel.gameplan_previews
                (preview_id,created_by,expires_at,payload) VALUES (%s,%s,%s,%s::jsonb)""",
                (preview_id, creator, generated_at + timedelta(minutes=15), json.dumps(payload)))
            return payload

    def save(self, request: SaveRequest, creator: str):
        body = request.model_dump(mode="json")
        if body["comparison_snapshot"] is None:
            body.pop("comparison_snapshot")
        body["row_keys"] = sorted(body["row_keys"])
        if body["selections"]:
            body["selections"] = sorted(body["selections"], key=lambda item: (item["row_key"], item["side"]))
        else:
            body.pop("selections")
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        with self.transaction(saving=True) as c:
            # Serialize retries across processes, before establishing the transaction snapshot.
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (creator + ":" + request.idempotency_key,))
            c.execute("SELECT * FROM market_intel.gameplans WHERE created_by=%s AND idempotency_key=%s",
                      (creator, request.idempotency_key))
            existing = self.rows(c)
            if existing:
                if existing[0]["request_hash"] != digest:
                    conflict("Idempotency key already used for a different request.")
                return freeze(existing[0])
            c.execute("SELECT payload,expires_at FROM market_intel.gameplan_previews WHERE preview_id=%s AND created_by=%s",
                      (str(request.preview_id), creator))
            preview = c.fetchone()
            if not preview:
                raise HTTPException(404, "Preview not found.")
            payload, expires = preview
            if request.selections:
                rows = selected_wagers(payload["rows"], request.selections)
            else:
                selected = set(request.row_keys)
                rows = [r for r in payload["rows"] if r["key"] in selected]
                if len(rows) != len(selected) or any(r["model_pick"] is None for r in rows):
                    conflict("Unknown or unavailable selections; no-wager rows cannot be saved.")
            if request.comparison_snapshot:
                snapshot = request.comparison_snapshot
                if {row["canonical_contest_id"] for row in rows} != {snapshot.contest_id}:
                    conflict("Comparison snapshot must belong to the selected contest.")
                row_keys = {row["key"] for row in rows}
                if not set(snapshot.gi.spread).issubset(row_keys) or not set(snapshot.mi.spread).issubset(row_keys):
                    conflict("Comparison snapshot contains unselected quotes.")
            if payload["filters"]["snapshot_mode"] == "all" and not request.confirm_all_snapshots:
                conflict("Explicit confirmation required: every snapshot repeats the $1 exposure.")
            if request.parent_plan_id:
                c.execute("SELECT 1 FROM market_intel.gameplans WHERE plan_id=%s AND created_by=%s",
                          (str(request.parent_plan_id), creator))
                if c.fetchone() is None:
                    raise HTTPException(404, "Parent plan not found.")
            # Prevent ingestion/mapping/quote changes between revalidation and insert.
            c.execute("SELECT market_intel.gameplan_lock_sources()")
            contests = {k: v for k, v in payload["contests"].items() if any(r["canonical_contest_id"] == k for r in rows)}
            if request.comparison_snapshot:
                contests[request.comparison_snapshot.contest_id] = {
                    **contests[request.comparison_snapshot.contest_id],
                    "comparison_snapshot": request.comparison_snapshot.model_dump(mode="json", exclude_none=True),
                }
            c.execute("SELECT * FROM market_intel.canonical_contests WHERE canonical_contest_id=ANY(%s)", (list(contests),))
            current_contests = {r["canonical_contest_id"]: r for r in self.rows(c)}
            for key, contest in contests.items():
                current = current_contests.get(key)
                if not current or freeze(current) != contest["game"]:
                    conflict("Contest grouping, provenance, or kickoff changed. Create a new preview.")
            c.execute("""SELECT * FROM market_intel.gameday_quote_history WHERE snapshot_id=ANY(%s)""",
                      (list({r["quote"]["snapshot_id"] for r in rows}),))
            current_quotes = {
                (r["snapshot_id"], r["canonical_contest_id"]): freeze(clean_quote(r))
                for r in self.rows(c)
            }
            for row in rows:
                current = current_quotes.get((row["quote"]["snapshot_id"], row["canonical_contest_id"]))
                if current != row["quote"]:
                    conflict("Selected quote changed. Create a new preview.")
                q = row["quote"]
                quote_at = datetime.fromisoformat(q["snapshot_timestamp"])
                if not (quote_at <= datetime.fromisoformat(payload["quote_as_of"])
                        and quote_at < datetime.fromisoformat(q["commence_time"])
                        and quote_at < datetime.fromisoformat(q["quote_source_kickoff"])):
                    conflict("Invalid pregame quote.")
            c.execute("SELECT clock_timestamp()")
            actual_now = c.fetchone()[0]
            if actual_now >= expires or any(actual_now >= datetime.fromisoformat(v["game"]["commence_time"]) for v in contests.values()):
                conflict("Preview expired or kickoff passed. Create a new preview.")
            plan_id = str(uuid4())
            frozen = {**payload, "contests": contests, "rows": rows, "summary": summary(rows),
                      "training_snapshots": {
                          key: value for key, value in payload["training_snapshots"].items()
                          if any(v["projection"]["training_data_hash"] == key for v in contests.values())
                      },
                      "confirmed_all_snapshots": request.confirm_all_snapshots}
            frozen_json = json.dumps(frozen)
            earliest_kickoff = min(datetime.fromisoformat(v["game"]["commence_time"]) for v in contests.values())
            c.execute("""INSERT INTO market_intel.gameplans
                (plan_id,parent_plan_id,preview_id,created_by,name,idempotency_key,request_hash,payload)
                SELECT %s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s::jsonb
                WHERE clock_timestamp()<%s AND clock_timestamp()<%s RETURNING *""",
                (plan_id, str(request.parent_plan_id) if request.parent_plan_id else None,
                 str(request.preview_id), creator, request.name.strip(), request.idempotency_key, digest,
                 frozen_json, earliest_kickoff, expires))
            inserted = self.rows(c)
            if not inserted:
                conflict("Preview expired or kickoff passed before insert. Create a new preview.")
            return freeze(inserted[0])

    def plans(self, creator, limit, offset, *, created_from=None, created_to=None, name=None, team=None):
        where, params = ["created_by=%s"], [creator]
        for sql, value in (("created_at>=%s", created_from), ("created_at<=%s", created_to),
                           ("name ILIKE %s", f"%{name}%" if name else None)):
            if value is not None:
                where.append(sql)
                params.append(value)
        if team:
            where.append("""EXISTS (
                SELECT 1 FROM jsonb_each(payload->'contests') AS contest(id, value)
                WHERE strpos(lower(contest.value->'game'->>'home_team'), lower(%s)) > 0
                   OR strpos(lower(contest.value->'game'->>'away_team'), lower(%s)) > 0
            )""")
            params.extend([team, team])
        clause = " AND ".join(where)
        with self.transaction(readonly=True) as c:
            c.execute("SELECT count(*) FROM market_intel.gameplans WHERE " + clause, tuple(params))
            total = c.fetchone()[0]
            c.execute("""SELECT plan_id,parent_plan_id,name,created_by,created_at,payload->'summary' AS summary
                FROM market_intel.gameplans WHERE """ + clause + " ORDER BY created_at DESC,plan_id LIMIT %s OFFSET %s",
                tuple(params + [limit, offset]))
            return freeze({"items": self.rows(c), "total": total, "limit": limit, "offset": offset, "creator": creator})

    def detail(self, plan_id, creator, *, results=False):
        with self.transaction(readonly=True) as c:
            c.execute("SELECT * FROM market_intel.gameplans WHERE plan_id=%s AND created_by=%s", (str(plan_id), creator))
            found = self.rows(c)
            if not found:
                raise HTTPException(404, "Plan not found.")
            plan = freeze(found[0])
            if not results:
                return plan
            c.execute("SELECT clock_timestamp()")
            now = c.fetchone()[0]
            c.execute("""SELECT * FROM market_intel.contest_scores_at(%s)
                WHERE canonical_contest_id=ANY(%s)""", (now, list(plan["payload"]["contests"])))
            scores = {r["canonical_contest_id"]: r for r in self.rows(c)}
            frozen_games = [
                {
                    "frozen_id": canonical_id,
                    "sport_key": contest["game"].get("sport_key"),
                    "home_team": contest["game"].get("home_team"),
                    "away_team": contest["game"].get("away_team"),
                    "kickoff": contest["game"].get("commence_time"),
                }
                for canonical_id, contest in plan["payload"]["contests"].items()
            ]
            c.execute(
                """WITH frozen AS (
                       SELECT * FROM jsonb_to_recordset(%s::jsonb) AS f(
                           frozen_id text, sport_key text, home_team text,
                           away_team text, kickoff timestamptz
                       )
                   )
                   SELECT f.frozen_id, current.canonical_contest_id AS identity_canonical_id,
                          current.mapping_status AS identity_mapping_status,
                          current.source_game_ids AS identity_source_game_ids,
                          score.*
                   FROM frozen f
                   JOIN market_intel.canonical_contests current
                     ON current.sport_key=f.sport_key
                    AND current.home_team=f.home_team
                    AND current.away_team=f.away_team
                    AND current.commence_time >=
                        (((f.kickoff AT TIME ZONE 'UTC')::date - 1)::timestamp AT TIME ZONE 'UTC')
                    AND current.commence_time <
                        (((f.kickoff AT TIME ZONE 'UTC')::date + 2)::timestamp AT TIME ZONE 'UTC')
                   LEFT JOIN LATERAL market_intel.contest_scores_at(%s) score
                     ON score.canonical_contest_id=current.canonical_contest_id""",
                (json.dumps(frozen_games), now),
            )
            identity_candidates: dict[str, list[dict]] = {}
            for candidate in self.rows(c):
                identity_candidates.setdefault(candidate["frozen_id"], []).append(candidate)
            for row in plan["payload"]["rows"]:
                contest = plan["payload"]["contests"][row["canonical_contest_id"]]
                score = scores.get(row["canonical_contest_id"])
                same = score and score["source_game_ids"] == contest["game"]["source_game_ids"]
                identity_method = "exact_source_ids" if same else None
                identity_mapping_status = score.get("mapping_status") if same else None
                if not same:
                    candidate = _unique_identity_candidate(
                        identity_candidates.get(row["canonical_contest_id"], [])
                    )
                    if candidate:
                        score = candidate
                        identity_method = "composite_teams_and_date_within_one_day"
                        identity_mapping_status = score["identity_mapping_status"]
                mapping_valid = identity_mapping_status in ("exact", "reconciled")
                complete = mapping_valid and score and score.get("completed") is True
                pending = mapping_valid and (
                    now < datetime.fromisoformat(contest["game"]["commence_time"])
                    or not score
                    or score.get("score_status") == "no_eligible_score"
                )
                row["actual_availability_reason"] = (
                    "Composite matchup/date identity is missing or ambiguous." if not mapping_valid
                    else "Awaiting an eligible final score." if pending
                    else score.get("score_status") if score else "no_eligible_score"
                )
                row["result_identity_method"] = identity_method
                row["result_provenance"] = freeze(score) if score else None
                for strategy in ("model", "baseline", "wager") if "wager_pick" in row else ("model", "baseline"):
                    settle_strategy(row, strategy, score, complete, pending)
            plan["results_as_of"] = now.isoformat()
            plan["results_policy"] = "Current actual source revision; frozen predictions and quotes, never reconstructed. Plan is not mutated."
            plan["result_summary"] = summary(plan["payload"]["rows"])
            return plan


def install_routes(app, store, *, prefix="/api/v1/gameplan", authorize=require_team_member):
    def call(operation):
        try:
            return operation(store())
        except HTTPException:
            raise
        except Exception:
            logging.getLogger(__name__).warning("Gameplan operation unavailable")
            raise HTTPException(503, "Gameplan temporarily unavailable; verify manual migration 008 and runtime grants.") from None

    @app.post(f"{prefix}/preview")
    def preview(body: PreviewRequest, principal: Principal = Depends(authorize)):
        return call(lambda s: s.preview(body, principal.email))

    @app.post(f"{prefix}/plans", status_code=201)
    def save(body: SaveRequest, principal: Principal = Depends(authorize)):
        return call(lambda s: s.save(body, principal.email))

    @app.get(f"{prefix}/plans")
    def plans(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
              created_from: datetime | None = None, created_to: datetime | None = None,
              name: str | None = Query(None, max_length=120),
              team: str | None = Query(None, max_length=100),
              principal: Principal = Depends(authorize)):
        for value in (created_from, created_to):
            if value is not None and value.utcoffset() is None:
                raise HTTPException(422, "Created timestamps require a timezone.")
        if created_from and created_to and created_from > created_to:
            raise HTTPException(422, "created_from must precede created_to.")
        return call(lambda s: s.plans(principal.email, limit, offset,
                                     created_from=created_from, created_to=created_to, name=name,
                                     team=team.strip() if team else None))

    @app.get(f"{prefix}/plans/{{plan_id}}")
    def detail(plan_id: UUID, principal: Principal = Depends(authorize)):
        return call(lambda s: s.detail(plan_id, principal.email))

    @app.get(f"{prefix}/plans/{{plan_id}}/results")
    def results(plan_id: UUID, principal: Principal = Depends(authorize)):
        return call(lambda s: s.detail(plan_id, principal.email, results=True))
