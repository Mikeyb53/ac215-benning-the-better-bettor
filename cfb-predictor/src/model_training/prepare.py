"""First pipeline step: checks the training data and fetches the season to backtest.

  0. With --recent-team-games-uri (the app's own CSV, which the ETL rescrapes each week), adds
     the current season's team-games to the training data, so a retraining run backtests and
     calibrates on the latest games. Rows in both files keep the recent copy.
  1. Validates the team-game stats CSV (the training data): required columns, the served
     feature count, duplicate rows, missing scores, and that the backtest season is present.
     Problems that would break training stop the run; the rest go in the report.
  2. Pulls the backtest season's FBS-vs-FBS regular-season games from CFBD, with final
     scores and one sportsbook line per game (DraftKings or FanDuel preferred, as in the app).

  python prepare.py --team-games-uri ../../training/complete_df.csv --season 2025 --output-dir prepared
  python prepare.py --team-games-uri gs://BUCKET/data/complete_df.csv --output-dir gs://BUCKET/runs/RUN/prepared \
                    --cfbd-secret projects/PROJECT/secrets/cfbd-api-key/versions/latest

Writes team_games.csv (rows without a score dropped), games.csv and data_report.json.
"""
import argparse
import json
import os

import pandas as pd
import requests

from train import TARGET, feature_columns, load_secret, read_data, save_outputs

CFBD_URL = "https://api.collegefootballdata.com"
PREFERRED = ["DraftKings", "FanDuel"]      # the same preference as src/etl_worker/odds.py
REQUIRED = ["GameId", "Season", "SeasonType", "Week", "Team", "Opponent", TARGET]
N_FEATURES = 68                            # what the regression service's model expects


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--team-games-uri", required=True, help="team-game stats CSV: a local path or gs://bucket/path")
    p.add_argument("--recent-team-games-uri", default="",
                   help="optional CSV of newer team-games in the same format (the ETL's complete_df.csv) to add")
    p.add_argument("--season", type=int, default=2025, help="the season to backtest")
    p.add_argument("--output-dir", default="prepared", help="local folder or gs:// prefix")
    p.add_argument("--cfbd-secret", default=None,
                   help="Secret Manager version holding the CFBD API key (used when CFBD_API_KEY isn't set)")
    return p.parse_args(argv)


# --- Training data checks --------------------------------------------------------------

def merge_recent(base: pd.DataFrame, recent: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """The training data with the newer file's team-games added; a (GameId, Team) row in both
    keeps the newer copy, since the ETL may have rescraped a game whose stats were corrected."""
    if list(recent.columns) != list(base.columns):
        raise SystemExit("The recent team-games file's columns don't match the training data's: "
                         f"missing {sorted(set(base.columns) - set(recent.columns))}, "
                         f"extra {sorted(set(recent.columns) - set(base.columns))}")
    key = ["GameId", "Team"]
    replaced = base.merge(recent[key], on=key).shape[0]
    merged = pd.concat([base, recent], ignore_index=True).drop_duplicates(subset=key, keep="last")
    report = {"rows_added": len(merged) - len(base), "rows_replaced": replaced,
              "seasons": sorted(int(s) for s in recent["Season"].unique())}
    return merged.reset_index(drop=True), report


def validate(df: pd.DataFrame, season: int) -> tuple[pd.DataFrame, dict]:
    """The cleaned data and a report. Raises SystemExit on problems training can't survive."""
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise SystemExit(f"Training data is missing columns: {missing}")
    cols = feature_columns(df)
    if len(cols) != N_FEATURES:
        raise SystemExit(f"Training data has {len(cols)} features; the regression service expects {N_FEATURES}")
    dupes = int(df.duplicated(subset=["GameId", "Team"]).sum())
    if dupes:
        raise SystemExit(f"Training data has {dupes} duplicate (GameId, Team) rows")
    if season not in set(df["Season"]):
        raise SystemExit(f"Training data has no rows for the backtest season {season}")
    if not (df["Season"] < season).any():
        raise SystemExit(f"Training data has no seasons before {season} to train on")

    no_score = int(df[TARGET].isna().sum())
    clean = df.dropna(subset=[TARGET])
    missing_values = {c: int(n) for c, n in clean[cols].isna().sum().items() if n}
    report = {
        "rows": len(df),
        "rows_without_score_dropped": no_score,
        "features": len(cols),
        "features_with_missing_values": missing_values,
        "rows_by_season": {str(s): int(n) for s, n in clean["Season"].value_counts().sort_index().items()},
        "points_scored": {k: round(float(v), 2) for k, v in clean[TARGET].describe().items()},
    }
    return clean, report


# --- Backtest games from CFBD -----------------------------------------------------------

def _get(path: str, **params) -> list[dict]:
    r = requests.get(f"{CFBD_URL}{path}", params=params, timeout=60,
                     headers={"Authorization": f"Bearer {os.environ['CFBD_API_KEY']}", "accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _provider_rank(name: str | None) -> int:
    for i, p in enumerate(PREFERRED):
        if p.lower() in (name or "").lower():
            return i
    return len(PREFERRED)


def best_line(lines: list[dict]) -> dict | None:
    """The same choice as _best_line in src/etl_worker/odds.py: lines with both moneylines
    first, then DraftKings, then FanDuel."""
    lines = [ln for ln in lines if ln.get("spread") is not None]
    if not lines:
        return None
    lines.sort(key=lambda ln: (ln.get("homeMoneyline") is None or ln.get("awayMoneyline") is None,
                               _provider_rank(ln.get("provider"))))
    return lines[0]


def fetch_games(season: int) -> pd.DataFrame:
    """Completed FBS-vs-FBS regular-season games with final scores and one line each."""
    games = _get("/games", year=season, seasonType="regular", classification="fbs")
    lines = {g["id"]: best_line(g.get("lines") or []) for g in _get("/lines", year=season, seasonType="regular")}
    rows = []
    for g in games:
        if not g.get("completed") or g.get("homeClassification") != "fbs" or g.get("awayClassification") != "fbs":
            continue
        line = lines.get(g["id"]) or {}
        rows.append({
            "game_id": g["id"], "season": g["season"], "week": g["week"], "start_date": g.get("startDate"),
            "home_team": g["homeTeam"], "away_team": g["awayTeam"], "neutral_site": bool(g.get("neutralSite")),
            "home_points": g.get("homePoints"), "away_points": g.get("awayPoints"),
            "provider": line.get("provider"), "home_spread": line.get("spread"),
            "home_moneyline": line.get("homeMoneyline"), "away_moneyline": line.get("awayMoneyline"),
        })
    if not rows:
        raise SystemExit(f"CFBD returned no completed FBS games for {season}")
    return pd.DataFrame(rows)


def games_report(games: pd.DataFrame, team_games: pd.DataFrame, season: int) -> dict:
    stats_teams = set(team_games.loc[team_games["Season"] == season, "Team"])
    game_teams = set(games["home_team"]) | set(games["away_team"])
    return {
        "games": len(games),
        "with_spread": int(games["home_spread"].notna().sum()),
        "with_moneylines": int((games["home_moneyline"].notna() & games["away_moneyline"].notna()).sum()),
        "providers": {str(k): int(v) for k, v in games["provider"].value_counts(dropna=False).items()},
        "weeks": [int(games["week"].min()), int(games["week"].max())],
        # team names must match between CFBD's games and the stats, or those games can't be predicted
        "teams_without_stats": sorted(game_teams - stats_teams),
    }


def main(argv=None) -> dict:
    args = parse_args(argv)
    load_secret("CFBD_API_KEY", args.cfbd_secret)
    if not os.getenv("CFBD_API_KEY"):
        raise SystemExit("Set CFBD_API_KEY or pass --cfbd-secret")

    df, sha = read_data(args.team_games_uri)
    recent_report = None
    if args.recent_team_games_uri:
        recent, recent_sha = read_data(args.recent_team_games_uri)
        df, recent_report = merge_recent(df, recent)
        recent_report |= {"uri": args.recent_team_games_uri, "sha256": recent_sha}
    team_games, data_report = validate(df, args.season)
    games = fetch_games(args.season)
    report = {"season": args.season, "team_games_uri": args.team_games_uri, "team_games_sha256": sha,
              "recent_team_games": recent_report,
              "team_games": data_report, "backtest_games": games_report(games, team_games, args.season)}

    save_outputs({
        "team_games.csv": team_games.to_csv(index=False).encode(),
        "games.csv": games.to_csv(index=False).encode(),
        "data_report.json": json.dumps(report, indent=2).encode(),
    }, args.output_dir)
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main()
