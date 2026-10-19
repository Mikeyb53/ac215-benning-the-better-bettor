"""The script produces text chunks for input to the vector DB.
Chunks are produced from the scraped and merged season dataframe (complete_df) from etl.py and odds.py.
The script reads complete_df on an unaltered copy (the regression model depends on its layout).
"""
import difflib
import pandas as pd


def _num(x, nd=2):
    return "n/a" if pd.isna(x) else f"{x:.{nd}f}"


def _pct(x):
    return "n/a" if pd.isna(x) else f"{x * 100:.1f}%"


# (column, label, higher_is_better, formatter)
SUMMARY_METRICS = [
    ("Offense Ppa", "offensive PPA per play", True, _num),
    ("Offense SuccessRate", "offensive success rate", True, _pct),
    ("Offense Explosiveness", "offensive explosiveness", True, _num),
    ("Offense RushingPlays Ppa", "rushing PPA per play", True, _num),
    ("Offense PassingPlays Ppa", "passing PPA per play", True, _num),
    ("Defense Ppa", "defensive PPA allowed per play", False, _num),
    ("Defense SuccessRate", "opponent success rate allowed", False, _pct),
    ("Defense Explosiveness", "explosiveness allowed", False, _num),
    ("points_scored", "points scored per game", True, lambda x: _num(x, 1)),
    ("points_allowed", "points allowed per game", False, lambda x: _num(x, 1)),
]


def build_documents(df: pd.DataFrame, teams: list[str], season: int, recent_games: int = 3):
    """Returns (documents, unknown_teams). unknown_teams maps bad names -> close matches."""
    df = df[df["Season"] == season].copy()
    if df.empty:
        return [], {t: [] for t in teams}

    # points allowed = the opponent's points in the same game
    opp = df[["GameId", "Team", "points_scored"]].rename(
        columns={"Team": "Opponent", "points_scored": "points_allowed"})
    df = df.merge(opp, on=["GameId", "Opponent"], how="left")

    metrics = [m for m in SUMMARY_METRICS if m[0] in df.columns]
    means = df.groupby("Team")[[m[0] for m in metrics]].mean()
    ranks = pd.DataFrame({
        col: means[col].rank(ascending=not hib, method="min") for col, _, hib, _ in metrics
    })
    n_teams = len(means)

    docs, unknown = [], {}
    for team in teams:
        if team not in means.index:
            unknown[team] = difflib.get_close_matches(team, list(means.index), n=3)
            continue

        tdf = df[df["Team"] == team].sort_values("Week")

        # --- season-to-date summary with league ranks ---
        parts = []
        for col, label, _, fmt in metrics:
            r = ranks.loc[team, col]
            rank_txt = "" if pd.isna(r) else f" (rank {int(r)} of {n_teams})"
            parts.append(f"{label} {fmt(means.loc[team, col])}{rank_txt}")
        summary = (
            f"{season} season-to-date for {team} ({len(tdf)} games played): "
            + "; ".join(parts)
            + ". Rank 1 is best; for defensive metrics, lower values are better. "
              "PPA = predicted points added."
        )
        docs.append({
            "id": f"{season}:{team}:summary",
            "text": summary,
            "metadata": {"team": team, "season": int(season), "type": "season_summary"},
        })

        # --- most recent games ---
        nan = float("nan")
        for _, g in tdf.tail(recent_games).iterrows():
            text = (
                f"Week {int(g['Week'])}, {team} vs {g['Opponent']}: scored {_num(g.get('points_scored', nan), 0)}, "
                f"allowed {_num(g.get('points_allowed', nan), 0)}. "
                f"Offense: PPA {_num(g.get('Offense Ppa', nan))}, success rate {_pct(g.get('Offense SuccessRate', nan))}, "
                f"explosiveness {_num(g.get('Offense Explosiveness', nan))}. "
                f"Defense allowed: PPA {_num(g.get('Defense Ppa', nan))}, success rate {_pct(g.get('Defense SuccessRate', nan))}, "
                f"explosiveness {_num(g.get('Defense Explosiveness', nan))}."
            )
            docs.append({
                "id": f"{season}:{team}:game:{int(g['GameId'])}",
                "text": text,
                "metadata": {"team": team, "season": int(season), "week": int(g["Week"]), "type": "game"},
            })
    return docs, unknown
