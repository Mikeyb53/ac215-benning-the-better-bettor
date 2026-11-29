import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import Markdown from "react-markdown";
import { AccessCodeError, api, getAccessCode, setAccessCode, type Matchup as MatchupData, type Turn } from "../api";
import { percent, price, signed } from "../cards";
import { Helmet } from "../components/Brand";
import { MarginChart } from "../components/MarginChart";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { useSlip } from "../useSlip";
import { SEASON } from "./ThisWeek";

type Load =
  | { state: "loading" }
  | { state: "needs-code"; wrong: boolean }
  | { state: "error"; message: string }
  | { state: "ready"; matchup: MatchupData };

const SUGGESTIONS = ["Why does the model disagree with the market?", "What could go wrong with this pick?",
  "How should I think about bet size here?"];

const TOPIC_NAMES: Record<string, string> = {
  disclaimer: "Disclaimer", responsible_gambling: "Responsible gambling", model_edge: "Model edge",
  passing: "When to pass", vig: "The vig", variance: "Variance", expected_value: "Expected value",
  kelly_criterion: "Kelly sizing", cfb_specifics: "College football quirks",
};

export function Matchup() {
  const [params] = useSearchParams();
  const home = params.get("home") ?? "";
  const away = params.get("away") ?? "";
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [analysis, setAnalysis] = useState("");
  const [writing, setWriting] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [chat, setChat] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const abort = useRef<AbortController | null>(null);
  // Team colors come with the week's games; opened straight from a link, the helmets stay neutral.
  const { week } = useSlip();
  const game = week?.games.find((g) => g.home_team === home && g.away_team === away);
  const colors = { [home]: game?.home_colors ?? null, [away]: game?.away_colors ?? null };

  const start = useCallback(async () => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setLoad({ state: "loading" });
    setAnalysis("");
    setStreamError(null);
    setChat([]);
    setWriting(true);
    try {
      await api.predictStream(home, away, SEASON, {
        onMatchup: (m) => setLoad({ state: "ready", matchup: m }),
        onText: (t) => setAnalysis((a) => a + t),
        onError: setStreamError,
      }, controller.signal);
    } catch (e) {
      if (controller.signal.aborted) return;
      if (e instanceof AccessCodeError) setLoad({ state: "needs-code", wrong: !!getAccessCode() });
      else setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) });
    } finally {
      if (!controller.signal.aborted) setWriting(false);
    }
  }, [home, away]);

  useEffect(() => {
    if (!home || !away) return;
    void start();
    return () => abort.current?.abort();
  }, [home, away, start]);

  const ask = async (q: string) => {
    if (load.state !== "ready" || !q.trim() || asking || writing) return;
    const history: Turn[] = [{ role: "assistant", content: analysis }, ...chat];
    setChat((c) => [...c, { role: "user", content: q.trim() }, { role: "assistant", content: "" }]);
    setQuestion("");
    setAsking(true);
    const append = (text: string) => setChat((c) => [...c.slice(0, -1), { role: "assistant", content: c[c.length - 1].content + text }]);
    try {
      await api.ask(load.matchup.context, history, q.trim(), { onText: append, onError: append });
    } catch (e) {
      append(e instanceof Error ? e.message : String(e));
    } finally {
      setAsking(false);
    }
  };

  if (!home || !away) {
    return <EmptyState title="Pick a game first">Open a game from Gameintel to see its matchup page.</EmptyState>;
  }

  return (
    <>
      <Link to="/" className="text-sm font-semibold text-crimson no-underline">← Gameintel</Link>
      <h1 className="m-0 text-[32px] font-bold tracking-tight">{away} at {home}</h1>

      {load.state === "needs-code" && (
        <AccessCodeForm wrong={load.wrong} onSubmit={(code) => { setAccessCode(code); void start(); }} />
      )}
      {load.state === "error" && <ErrorBanner message={load.message} onRetry={() => void start()} />}
      {load.state === "loading" && (
        <div aria-busy="true" aria-label="Loading the matchup" className="h-72 animate-pulse rounded-2xl border border-line bg-card" />
      )}

      {load.state === "ready" && (
        <div className="flex flex-wrap items-start gap-5">
          <div className="flex min-w-0 flex-[999_1_560px] flex-col gap-5">
            <Scoreboard m={load.matchup} home={home} away={away} colors={colors} />
            <LinesTable m={load.matchup} home={home} />
            <section className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-6">
              <h2 className="m-0 text-base font-semibold text-muted">How the margin could land</h2>
              {Number.isFinite(load.matchup.betting_analysis.margin_sd) && load.matchup.betting_analysis.margin_sd > 0 ? (
                <MarginChart home={home} away={away} margin={load.matchup.betting_analysis.predicted_margin_home}
                  sd={load.matchup.betting_analysis.margin_sd} homeSpread={load.matchup.odds.home_spread}
                  homeWinProb={load.matchup.betting_analysis.model_home_win_prob} />
              ) : (
                <p className="m-0 text-sm text-muted">Margin chart unavailable: the model's margin uncertainty is missing or invalid.</p>
              )}
            </section>
            <ModelDoesntKnow m={load.matchup} />
          </div>

          <aside aria-label="Betting coach" className="flex min-w-0 flex-[1_1_380px] flex-col gap-4 rounded-2xl border border-line bg-card p-6">
            <div className="flex items-center justify-between">
              <h2 className="m-0 text-lg font-bold">Betting coach</h2>
              {writing && <span className="text-xs font-semibold text-crimson">Writing…</span>}
            </div>
            <div className="coach text-[15px] leading-relaxed text-ink" aria-live="polite">
              {analysis ? <Markdown>{analysis}</Markdown> : writing && <p className="m-0 text-muted">The coach is reading the numbers…</p>}
            </div>
            {streamError && <ErrorBanner message={streamError} onRetry={() => void start()} />}
            <div className="flex flex-wrap gap-1.5 text-xs">
              <span className="font-semibold text-muted">Sources:</span>
              {[`${away} stats`, `${home} stats`, ...load.matchup.coach_topics.map((t) => `Guide: ${TOPIC_NAMES[t] ?? t}`)].map((s) => (
                <span key={s} className="rounded-full bg-chip px-2 py-0.5 text-ink">{s}</span>
              ))}
            </div>
            <hr className="m-0 border-line" />
            <AskTheCoach chat={chat} question={question} setQuestion={setQuestion} busy={asking || writing}
              onAsk={(q) => void ask(q)} />
          </aside>
        </div>
      )}
    </>
  );
}

type TeamColors = Record<string, [string, string] | null>;

function Scoreboard({ m, home, away, colors }: { m: MatchupData; home: string; away: string; colors: TeamColors }) {
  const a = m.betting_analysis;
  const margin = a.predicted_margin_home;
  const marketHome = a.moneyline?.market_home_win_prob_no_vig ?? null;
  const side = (team: string, mirror: boolean) => {
    const range = m.predicted_range_50[team];
    return (
      <div className="flex flex-col items-center gap-1.5">
        <Helmet width={80} mirror={mirror} shell={colors[team]?.[0]} stripe={colors[team]?.[1]} />
        <span className="text-base font-semibold">{team}</span>
        <span className="text-5xl font-bold leading-none">{m.predicted_score[team].toFixed(1)}</span>
        {range && <span className="text-[13px] text-muted">50% range {Math.round(range[0])}–{Math.round(range[1])}</span>}
      </div>
    );
  };
  return (
    <section className="flex flex-col gap-5 rounded-2xl border border-line bg-card p-6">
      <h2 className="m-0 text-base font-semibold text-muted">Model prediction</h2>
      <div className="grid grid-cols-3 items-center gap-4 text-center">
        {side(away, false)}
        <div className="flex flex-col items-center gap-1.5">
          <span className="text-[13px] text-muted">Predicted margin</span>
          <span className="text-2xl font-bold text-crimson">
            {Math.abs(margin) < 0.05 ? "Even" : `${margin > 0 ? home : away} by ${Math.abs(margin).toFixed(1)}`}
          </span>
          <span className="text-[13px] text-muted">Line: {home} {signed(m.odds.home_spread)}</span>
        </div>
        {side(home, true)}
      </div>
      <div className="flex flex-col gap-2.5 rounded-xl bg-panel p-4">
        <span className="text-sm font-semibold">{home} win chance</span>
        <Bar label="Model" value={a.model_home_win_prob} className="bg-crimson" />
        {marketHome !== null && <Bar label="Market (no-vig)" value={marketHome} className="bg-market" />}
      </div>
    </section>
  );
}

function Bar({ label, value, className }: { label: string; value: number; className: string }) {
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className={`w-28 font-semibold ${label === "Model" ? "text-crimson" : "text-muted"}`}>{label}</span>
      <div className="h-2.5 flex-1 rounded-full bg-line">
        <div className={`h-2.5 rounded-full ${className}`} style={{ width: `${Math.round(value * 100)}%` }} />
      </div>
      <b className="w-11 text-right">{percent(value)}</b>
    </div>
  );
}

function LinesTable({ m, home }: { m: MatchupData; home: string }) {
  const { spread, moneyline } = m.betting_analysis;
  const ev = (x: number) => <span className={`font-bold ${x > 0 ? "text-gain" : "text-loss"}`}>{percent(x, true)}</span>;
  const mlMarket = moneyline ? (moneyline.pick === home ? moneyline.market_home_win_prob_no_vig : moneyline.market_away_win_prob_no_vig) : 0;
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-line bg-card p-6">
      <h2 className="m-0 text-base font-semibold text-muted">Our side of each bet</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] border-collapse text-[15px]">
          <thead>
            <tr className="text-left text-[13px] text-muted">
              <th className="py-2 font-semibold">Bet</th><th className="font-semibold">Price</th>
              <th className="font-semibold">Our chance</th><th className="font-semibold">Market chance</th>
              <th className="font-semibold">Expected return</th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-t border-line">
              <td className="py-3.5 font-semibold">{spread.pick} {signed(spread.pick_line)}</td><td>{price(-110)}</td>
              <td>{percent(spread.cover_prob)}</td><td>50%</td><td>{ev(spread["expected_value_per_$1"])}</td>
            </tr>
            {moneyline && (
              <tr className="border-t border-line">
                <td className="py-3.5 font-semibold">{moneyline.pick} ML</td><td>{price(moneyline.price)}</td>
                <td>{percent(moneyline.win_prob)}</td><td>{percent(mlMarket)}</td><td>{ev(moneyline["expected_value_per_$1"])}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="m-0 text-[13px] text-muted">
        Line from {m.odds.provider ?? "the sportsbook"}. “Our chance” blends the model with the market. A negative
        expected return means the price is worse than our estimate.
      </p>
    </section>
  );
}

function ModelDoesntKnow({ m }: { m: MatchupData }) {
  const items = Object.entries(m.news).flatMap(([team, news]) => news.map((n) => ({ team, ...n })));
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-line bg-card p-6">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-lg font-bold">What the model doesn’t know</h2>
        <p className="m-0 text-sm text-muted">News the statistics can’t see. Unverified; the prediction doesn’t account for it.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2.5">
          <h3 className="m-0 text-sm font-bold">Availability</h3>
          <p className="m-0 rounded-xl border border-dashed border-field p-3.5 text-sm text-muted">
            Key injuries from our market-intelligence service. <b className="text-ink">Coming in Milestone 5.</b>
          </p>
        </div>
        <div className="flex flex-col gap-2.5">
          <h3 className="m-0 text-sm font-bold">Recent news</h3>
          {items.length === 0 ? (
            <p className="m-0 text-sm text-muted">No recent news found for either team.</p>
          ) : items.map((n) => (
            <a key={n.url} href={n.url} target="_blank" rel="noopener noreferrer"
              className="flex flex-col gap-0.5 rounded-xl bg-panel p-3 no-underline">
              <span className="text-sm font-semibold text-ink">{n.title}</span>
              <span className="text-xs text-muted">{n.team} · {n.date}</span>
            </a>
          ))}
        </div>
      </div>
    </section>
  );
}

type AskProps = { chat: Turn[]; question: string; setQuestion: (q: string) => void; busy: boolean; onAsk: (q: string) => void };

function AskTheCoach({ chat, question, setQuestion, busy, onAsk }: AskProps) {
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onAsk(question);
  };
  return (
    <div className="flex flex-col gap-3">
      <h3 className="m-0 text-[15px] font-bold">Ask the coach</h3>
      {chat.map((t, i) => (
        <div key={i} className={t.role === "user"
          ? "max-w-[85%] self-end rounded-2xl rounded-br-sm bg-crimson px-3.5 py-2.5 text-sm text-on-crimson"
          : "coach max-w-[90%] self-start rounded-2xl rounded-bl-sm bg-chip px-3.5 py-2.5 text-sm leading-normal"}>
          {t.role === "user" ? t.content : t.content ? <Markdown>{t.content}</Markdown> : "…"}
        </div>
      ))}
      {chat.length === 0 && (
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTIONS.map((s) => (
            <button key={s} type="button" disabled={busy} onClick={() => onAsk(s)}
              className="rounded-full border border-field bg-card px-2.5 py-1.5 text-[13px] text-ink disabled:opacity-50">
              {s}
            </button>
          ))}
        </div>
      )}
      <form onSubmit={submit} className="flex gap-2">
        <label className="flex flex-1">
          <span className="sr-only">Ask a question about this game</span>
          <input type="text" maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about this game…" className="flex-1 rounded-[10px] border border-field px-3 py-2.5 text-sm" />
        </label>
        <button type="submit" disabled={busy || !question.trim()}
          className="rounded-[10px] bg-crimson px-4 py-2.5 text-sm font-semibold text-on-crimson disabled:opacity-50">
          Send
        </button>
      </form>
    </div>
  );
}
