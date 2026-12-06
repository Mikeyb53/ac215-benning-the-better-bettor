"""Last pipeline step: decides whether a newly trained model and its calibration replace
the ones in production, and promotes them if so.

The candidate (challenger) must pass every check against production (the champion):

  sane calibration     home field, margin spread and model weight within plausible ranges
                       (catches a broken run, not a bad model)
  test MAE             no worse than production's by more than --mae-tolerance points
  backtest margin MAE  no worse than production's by more than --mae-tolerance points

With --team-games-uri and --games-uri (the prepare step's files) the two MAE checks are head
to head: the production model is scored on the same held-out team-games and replayed on the
same held-out games, with the same random samples, as the candidate. That is how a weekly
retraining run is judged, since the champion was usually tested on an earlier season. Without
them, or when production trained on the held-out season, the checks compare the recorded
numbers and only when both runs held out the same season. With no production model yet, the
candidate is promoted on the sanity check alone. Promoting copies the
model, its metadata, the calibration and the backtest report into --production-dir, after
archiving the previous production files under <production-dir>-archive/<time>/ so a
promotion can be rolled back. A model weight of 0 still promotes, with a warning: it is
the honest finding that the model has no edge, and the app shows it as a paper-picks banner.

  python evaluate.py --model-dir outputs --backtest-dir backtest --production-dir production \
                     --team-games-uri prepared/team_games.csv --games-uri prepared/games.csv \
                     --output-dir evaluation --wandb-mode disabled
"""
import argparse
import io
import json
import os
from datetime import datetime, timezone

import joblib
import wandb

from backtest import accuracy, predict_games, replayable
from train import TARGET, load_wandb_key, read_bytes, read_data, save_outputs

MODEL_FILES = ["model.joblib", "feature_columns.json", "metrics.json"]
BACKTEST_FILES = ["calibration.json", "backtest_report.json"]
SANE = {"home_field_pts": (0.0, 6.0), "margin_sd": (8.0, 25.0), "model_weight": (0.0, 1.0)}


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model-dir", required=True, help="the candidate's train.py outputs")
    p.add_argument("--backtest-dir", required=True, help="the candidate's backtest.py outputs")
    p.add_argument("--production-dir", required=True, help="folder or gs:// prefix the app's model is served from")
    p.add_argument("--output-dir", default="evaluation", help="where decision.json goes")
    p.add_argument("--report-dir", default="",
                   help="optional second folder or gs:// prefix for decision.json, where a caller can find it")
    p.add_argument("--team-games-uri", default="", help="prepare.py's team_games.csv, for the head-to-head checks")
    p.add_argument("--games-uri", default="", help="prepare.py's games.csv, for the head-to-head checks")
    p.add_argument("--min-games", type=int, default=3, help="as in backtest.py, so both replay the same games")
    p.add_argument("--n-samples", type=int, default=500, help="as in backtest.py")
    p.add_argument("--seed", type=int, default=42, help="as in backtest.py: the same samples for both models")
    p.add_argument("--mae-tolerance", type=float, default=0.05,
                   help="how many points worse than production a candidate may be and still pass")
    p.add_argument("--promote", choices=["yes", "no"], default="yes",
                   help="no: decide and report, but don't copy anything (a dry run)")
    p.add_argument("--wandb-project", default="better-bettor")
    p.add_argument("--wandb-entity", default=None)
    p.add_argument("--wandb-mode", choices=["online", "offline", "disabled"], default="online")
    p.add_argument("--wandb-secret", default=None)
    return p.parse_args(argv)


def _join(prefix: str, name: str) -> str:
    return f"{prefix.rstrip('/')}/{name}"


def try_read(uri: str) -> bytes | None:
    """The file at uri, or None if there's nothing there (e.g. no production model yet)."""
    try:
        return read_bytes(uri)
    except FileNotFoundError:
        return None
    except Exception as e:                       # GCS raises google.api_core NotFound
        if type(e).__name__ == "NotFound":
            return None
        raise


def read_json(uri: str) -> dict | None:
    data = try_read(uri)
    return None if data is None else json.loads(data)


def load_run(model_dir: str, backtest_dir: str) -> dict | None:
    """The numbers the checks compare, from one run's (or production's) files."""
    metrics = read_json(_join(model_dir, "metrics.json"))
    report = read_json(_join(backtest_dir, "backtest_report.json"))
    calibration = read_json(_join(backtest_dir, "calibration.json"))
    if metrics is None or report is None or calibration is None:
        return None
    return {
        "test_season": metrics["config"].get("test_season"),
        "test_mae": metrics["metrics"]["test/mae"],
        "backtest_season": report["season"],
        "backtest_margin_mae": report["accuracy"]["calibrated"]["model_margin_mae"],
        "calibration": {k: calibration[k] for k in SANE},
        "git_sha": metrics["config"].get("git_sha"),
    }


def check(name: str, passed: bool, detail: str, **values) -> dict:
    return {"name": name, "passed": bool(passed), "detail": detail, **values}


def load_model(model_dir: str):
    model = joblib.load(io.BytesIO(read_bytes(_join(model_dir, "model.joblib"))))
    return model, json.loads(read_bytes(_join(model_dir, "feature_columns.json")))


def head_to_head(args, candidate: dict, production: dict) -> dict:
    """Both models' MAEs on the same held-out data: {metric: (candidate, production, where)}.
    Empty when there's no data to score on, or when production trained on the held-out season,
    since then its numbers would look far better than they are."""
    season = candidate["test_season"]
    if not (args.team_games_uri and args.games_uri) or season is None:
        return {}
    if production["test_season"] is None or int(production["test_season"]) > int(season):
        print(f"Head to head skipped: production held out {production['test_season']}, so it may "
              f"have trained on {season}")
        return {}
    team_games, _ = read_data(args.team_games_uri)
    held_out = team_games[(team_games["Season"] == season)].dropna(subset=[TARGET])
    games = replayable(read_data(args.games_uri)[0], candidate["backtest_season"])
    if held_out.empty or games.empty:
        return {}
    out = {}
    replays = {}
    for name, model_dir in (("candidate", args.model_dir), ("production", args.production_dir)):
        model, cols = load_model(model_dir)
        mae = float((held_out[TARGET] - model.predict(held_out[cols])).abs().mean())
        replay = predict_games(team_games, games, model, cols, candidate["backtest_season"],
                               args.min_games, args.n_samples, args.seed)
        margin_mae = accuracy(replay, candidate["calibration"])["model_margin_mae"]
        replays[name] = (mae, margin_mae, len(replay))
    (c_mae, c_margin, n_games), (p_mae, p_margin, _) = replays["candidate"], replays["production"]
    out["test_mae"] = (c_mae, p_mae, f"head to head on the same {len(held_out)} team-games of {season}")
    out["backtest_margin_mae"] = (c_margin, p_margin, f"head to head on the same {n_games} games of "
                                                      f"{candidate['backtest_season']}")
    return out


def run_checks(candidate: dict, production: dict | None, tolerance: float,
               compared: dict | None = None) -> list[dict]:
    cal = candidate["calibration"]
    out_of_range = {k: v for k, v in cal.items() if not SANE[k][0] <= v <= SANE[k][1]}
    checks = [check("sane_calibration", not out_of_range,
                    f"outside {SANE}: {out_of_range}" if out_of_range else "all settings in range",
                    candidate=cal)]
    if production is None:
        checks.append(check("first_model", True, "no production model yet"))
        return checks
    compared = compared or {}
    for metric, season_key in (("test_mae", "test_season"), ("backtest_margin_mae", "backtest_season")):
        if metric in compared:
            ours, theirs, where = compared[metric]
        elif candidate[season_key] == production[season_key]:
            ours, theirs, where = candidate[metric], production[metric], f"both held out {candidate[season_key]}"
        else:
            checks.append(check(metric, True, f"not compared: candidate held out {candidate[season_key]}, "
                                              f"production {production[season_key]}"))
            continue
        diff = ours - theirs
        checks.append(check(metric, diff <= tolerance,
                            f"{ours:.3f} vs production {theirs:.3f} ({diff:+.3f}, tolerance {tolerance}; {where})",
                            candidate=ours, production=theirs))
    return checks


def warnings_for(candidate: dict) -> list[str]:
    if candidate["calibration"]["model_weight"] == 0:
        return ["The calibrated model weight is 0: the market alone predicted winners better than any blend "
                "with the model, so the app will find no bets with this calibration."]
    return []


def promote(args, decision: dict):
    """Archive what's in production, then copy the candidate's files over it."""
    archive = _join(args.production_dir.rstrip("/") + "-archive", decision["decided_at"].replace(":", ""))
    old = {name: data for name in MODEL_FILES + BACKTEST_FILES + ["promotion.json"]
           if (data := try_read(_join(args.production_dir, name))) is not None}
    if old:
        save_outputs(old, archive)
        decision["archived_previous_to"] = archive
    new = {name: read_bytes(_join(args.model_dir, name)) for name in MODEL_FILES}
    new |= {name: read_bytes(_join(args.backtest_dir, name)) for name in BACKTEST_FILES}
    new["promotion.json"] = json.dumps(decision, indent=2).encode()
    save_outputs(new, args.production_dir)


def main(argv=None) -> dict:
    args = parse_args(argv)
    candidate = load_run(args.model_dir, args.backtest_dir)
    if candidate is None:
        raise SystemExit(f"The candidate is missing metrics.json, backtest_report.json or calibration.json "
                         f"({args.model_dir}, {args.backtest_dir})")
    production = load_run(args.production_dir, args.production_dir)
    compared = head_to_head(args, candidate, production) if production else {}
    checks = run_checks(candidate, production, args.mae_tolerance, compared)
    passed = all(c["passed"] for c in checks)

    decision = {
        "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "promote": passed and args.promote == "yes",
        "passed_checks": passed,
        "checks": checks,
        "warnings": warnings_for(candidate),
        "candidate": {**candidate, "model_dir": args.model_dir, "backtest_dir": args.backtest_dir},
        "production_before": production,
        "production_dir": args.production_dir,
    }
    if decision["promote"]:
        promote(args, decision)
    save_outputs({"decision.json": json.dumps(decision, indent=2).encode()}, args.output_dir)
    if args.report_dir:
        save_outputs({"decision.json": json.dumps(decision, indent=2).encode()}, args.report_dir)

    load_wandb_key(args.wandb_secret)
    run = wandb.init(project=args.wandb_project, entity=args.wandb_entity, mode=args.wandb_mode,
                     job_type="evaluate", config={**vars(args), "git_sha": os.getenv("GIT_SHA", "unknown")})
    run.log({"promoted": int(decision["promote"]), "passed_checks": int(passed),
             **{f"check/{c['name']}": int(c["passed"]) for c in checks}})
    if args.wandb_mode != "disabled":
        run.log({"checks": wandb.Table(columns=["check", "passed", "detail"],
                                       data=[[c["name"], c["passed"], c["detail"]] for c in checks])})
    run.finish()

    verdict = "PROMOTED" if decision["promote"] else ("passed, not promoted (--promote no)" if passed else "REJECTED")
    print(f"{verdict}: " + "; ".join(f"{c['name']} {'ok' if c['passed'] else 'FAILED'} ({c['detail']})" for c in checks))
    for w in decision["warnings"]:
        print("Warning:", w)
    return decision


if __name__ == "__main__":
    main()
