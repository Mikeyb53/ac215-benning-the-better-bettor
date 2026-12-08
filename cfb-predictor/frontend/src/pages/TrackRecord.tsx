import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Performance, type WeekRecord } from "../api";
import { percent, weekLabel } from "../cards";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { SEASON } from "./ThisWeek";

const MINUS = "−";
const money = (x: number) => `${x < 0 ? MINUS : x > 0 ? "+" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
const plainMoney = (x: number) => `$${x.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
const orDash = <T,>(x: T | null | undefined, f: (v: T) => string) => (x === null || x === undefined ? "–" : f(x));

type Load = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; perf: Performance };

export function TrackRecord() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [grading, setGrading] = useState(false);
  const [gradeError, setGradeError] = useState<string | null>(null);
  const [needsCode, setNeedsCode] = useState(false);

  const fetchRecord = useCallback(async () => {
    setLoad({ state: "loading" });
    try {
      setLoad({ state: "ready", perf: await api.performance(SEASON) });
    } catch (e) {
      setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) });
    }
  }, []);

  useEffect(() => {
    void fetchRecord();
  }, [fetchRecord]);

  const update = async () => {
    setGrading(true);
    setGradeError(null);
    try {
      setLoad({ state: "ready", perf: await api.grade(SEASON) });
      setNeedsCode(false);
    } catch (e) {
      if (e instanceof AccessCodeError) setNeedsCode(true);
      else setGradeError(e instanceof Error ? e.message : String(e));
    } finally {
      setGrading(false);
    }
  };

  const hasWeeks = load.state === "ready" && load.perf.weeks.length > 0;
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h1 className="m-0 text-[32px] font-bold tracking-tight">{SEASON} track record</h1>
          <p className="m-0 text-[15px] text-muted">Every locked plan, graded against final scores and closing lines · paper picks</p>
        </div>
        {hasWeeks && (
          <button type="button" onClick={() => void update()} disabled={grading}
            className="rounded-[10px] bg-crimson px-4 py-2.5 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50">
            {grading ? "Grading…" : "Update results"}
          </button>
        )}
      </div>

      {needsCode && <AccessCodeForm wrong={!!getAccessCode()} onSubmit={(code) => { setAccessCode(code); void update(); }} />}
      {gradeError && <ErrorBanner message={gradeError} onRetry={() => void update()} />}
      {load.state === "error" && <ErrorBanner message={load.message} onRetry={() => void fetchRecord()} />}
      {load.state === "loading" && (
        <div aria-busy="true" aria-label="Loading the track record" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => <div key={i} className="h-28 animate-pulse rounded-2xl border border-line bg-card" />)}
        </div>
      )}
      {load.state === "ready" && !hasWeeks && (
        <EmptyState title="No locked weeks yet">
          Lock a plan on the <Link to="/slip" className="font-semibold text-crimson">Bet slip</Link> before kickoff, then
          come back after the games to grade it.
        </EmptyState>
      )}
      {load.state === "ready" && hasWeeks && <Record perf={load.perf} />}
    </>
  );
}

function Record({ perf }: { perf: Performance }) {
  const t = perf.totals;
  const graded = perf.weeks.filter((w) => w.graded);
  const kpis = [
    { label: "Return on stakes", value: orDash(t.roi, (r) => percent(r, true)),
      note: graded.length ? `${money(t.profit)} on ${plainMoney(t.staked)} staked` : "nothing graded yet" },
    { label: "Record", value: `${t.record.win}–${t.record.loss}–${t.record.push}`,
      note: t.record.pending ? `won–lost–pushed · ${t.record.pending} pending` : "bets won–lost–pushed" },
    { label: "Beat the close", value: orDash(t.beat_closing_line_pct, percent), note: "bets at a better price than closing" },
    { label: "Margin error", value: t.model.model_mae === null ? "–" : `${t.model.model_mae} / ${t.model.market_mae}`,
      note: `points: model / closing line${t.model.ats_win_pct === null ? "" :
        ` · model ${percent(t.model.ats_win_pct)} against the spread in ${t.model.games} games`}` },
  ];
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {kpis.map((k) => (
          <div key={k.label} className="flex flex-col gap-1.5 rounded-2xl border border-line bg-card p-5">
            <span className="text-[13px] font-semibold text-muted">{k.label}</span>
            <span className="text-[32px] font-bold tracking-tight">{k.value}</span>
            <span className="text-[13px] text-muted">{k.note}</span>
          </div>
        ))}
      </div>
      {graded.length > 0 && <ProfitChart weeks={graded} />}
      <WeekTable weeks={perf.weeks} />
    </>
  );
}

/** Cumulative profit after each graded week, as a line around the break-even mark. */
function ProfitChart({ weeks }: { weeks: WeekRecord[] }) {
  let running = 0;
  const points = weeks.map((w) => ({ week: w.week, total: (running += w.graded ? w.profit : 0) }));
  const values = [0, ...points.map((p) => p.total)];
  const hi = Math.max(...values), lo = Math.min(...values);
  const span = hi - lo || 1;
  const W = 800, H = 200, pad = 20;
  const x = (i: number) => (points.length === 1 ? W / 2 : pad + (i * (W - 2 * pad)) / (points.length - 1));
  const y = (v: number) => pad + ((hi - v) * (H - 2 * pad)) / span;
  const last = points[points.length - 1];
  return (
    <section className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="m-0 text-base font-semibold text-muted">Profit over the season</h2>
        <span className="text-[13px] text-muted">After {weekLabel(last.week).toLowerCase()}: <b className={last.total >= 0 ? "text-gain" : "text-loss"}>{money(last.total)}</b></span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img"
        aria-label={`Cumulative profit by week: ${points.map((p) => `${weekLabel(p.week).toLowerCase()} ${money(p.total)}`).join(", ")}`}>
        <line x1={pad} x2={W - pad} y1={y(0)} y2={y(0)} stroke="var(--color-market)" strokeDasharray="4 4" />
        <polyline points={points.map((p, i) => `${x(i)},${y(p.total)}`).join(" ")} fill="none" stroke="var(--color-crimson)" strokeWidth={3} strokeLinejoin="round" />
        {points.map((p, i) => <circle key={p.week} cx={x(i)} cy={y(p.total)} r={4} fill="var(--color-crimson)" />)}
      </svg>
      <div className="flex justify-between text-[13px] text-muted">
        <span>{weekLabel(points[0].week)}</span><span>Dashed line: break-even</span><span>{weekLabel(last.week)}</span>
      </div>
    </section>
  );
}

/** The Week column: "9", or "Bowl 1" for a postseason week. */
function shortWeek(week: number): string {
  return weekLabel(week).replace(/^Week /, "").replace(" week", "");
}

function WeekTable({ weeks }: { weeks: WeekRecord[] }) {
  const rows = [...weeks].sort((a, b) => b.week - a.week);
  return (
    <section className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-6">
      <h2 className="m-0 text-base font-semibold text-muted">By week</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-[15px]">
          <thead>
            <tr className="text-left text-[13px] text-muted">
              <th className="py-2 font-semibold">Week</th><th className="font-semibold">Bets W–L–P</th>
              <th className="font-semibold">Staked</th><th className="font-semibold">Profit</th><th className="font-semibold">ROI</th>
              <th className="font-semibold">Beat the close</th><th className="font-semibold">Margin error: model / line</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((w) => w.graded ? (
              <tr key={w.week} className="border-t border-line">
                <td className="py-3.5 font-semibold">{shortWeek(w.week)}{!w.complete && <span className="ml-2 text-xs font-normal text-muted">partly graded</span>}</td>
                <td>{w.record.win}–{w.record.loss}–{w.record.push}</td>
                <td>{plainMoney(w.staked)}</td>
                <td className={`font-bold ${w.profit >= 0 ? "text-gain" : "text-loss"}`}>{money(w.profit)}</td>
                <td>{orDash(w.roi, (r) => percent(r, true))}</td>
                <td>{orDash(w.beat_closing_line_pct, percent)}</td>
                <td>{w.model.model_mae === null ? "–" : `${w.model.model_mae} / ${w.model.market_mae}`}</td>
              </tr>
            ) : (
              <tr key={w.week} className="border-t border-line text-muted">
                <td className="py-3.5 font-semibold text-ink">{shortWeek(w.week)}</td>
                <td colSpan={6}>Locked: {w.bets} {w.bets === 1 ? "bet" : "bets"}, {plainMoney(w.total_staked)} staked · waiting for final scores. Press Update results after the games.</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="m-0 text-[13px] text-muted">“Beat the close” is the share of bets placed at a better price than the closing line, a sign of real skill even when results are noisy.</p>
    </section>
  );
}
