import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { EmptyState, ErrorBanner } from "../components/Notices";
import {
  SubscriberAccessError, subscriberRequest, type Contest,
  type Plan, type PlanSummary, type Preview, type ScenarioRow, type Totals,
} from "../subscriberApi";
import { GamedayBoard } from "./GamedayBoard";
import { useSubscriberSession } from "../useSubscriberSession";

const field = "rounded-lg border border-field bg-card px-3 py-2 text-ink";
const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const panel = "rounded-2xl border border-line bg-card p-5";
const dollars = (value: string | number | null) => value === null ? "Not settled" : `$${Number(value).toFixed(2)}`;
const date = (value: string) => new Date(value).toLocaleString();
const matchup = (game: Contest) => `${game.away_team} at ${game.home_team}`;

function useRequest() {
  const { session, signOut } = useSubscriberSession();
  return useCallback(async <T,>(path: string, body?: unknown): Promise<T> => {
    if (!session) throw new SubscriberAccessError("Log in to access subscriber tools.");
    try {
      return await subscriberRequest<T>(session.credential, path, body);
    } catch (error) {
      if (error instanceof SubscriberAccessError) signOut();
      throw error;
    }
  }, [session, signOut]);
}

function Access({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  const { session } = useSubscriberSession();
  return <>
    <div>
      <span className="text-sm font-semibold text-crimson">Better Bettor · Subscriber tools</span>
      <h1 className="mt-1 text-[32px] font-bold tracking-tight">{title}</h1>
      <p className="text-sm text-muted">{subtitle}</p>
    </div>
    {session
      ? <div key={session.subscriber_id} className="flex flex-col gap-6">{children}</div>
      : <EmptyState title={`Log in to use ${title}`}>Use Log in or Sign up in the header with your preapproved Google account.</EmptyState>}
  </>;
}

function Summary({ totals }: { totals: Totals }) {
  return <div className="flex flex-wrap gap-6 rounded-xl bg-panel p-4 text-sm">
    <span>Paper exposure <b>{dollars(totals.model_stake)}</b></span>
    <span>Settled rows <b>{totals.model_settled_rows}</b></span>
    <span>Actual model net <b>{dollars(totals.model_net)}</b></span>
  </div>;
}

function Rows({ preview, selected, toggle, results = false }: {
  preview: Preview; selected?: string[]; toggle?: (key: string) => void; results?: boolean;
}) {
  return <div className="grid gap-4 md:grid-cols-2">
    {preview.rows.map((row: ScenarioRow) => {
      const game = preview.contests[row.canonical_contest_id].game;
      const pick = row.model_pick ? game[`${row.model_pick}_team`] : "No paper pick";
      return <article key={row.key} className={panel} aria-label={`${matchup(game)} ${row.market}`}>
        <h3 className="m-0 text-lg font-semibold">{matchup(game)}</h3>
        <p className="text-sm text-muted">{date(game.commence_time)} · {row.market} · {row.quote.bookmaker_title || row.quote.bookmaker_key}</p>
        <p className="font-semibold text-crimson">{pick} {row.model_price === null ? "" : `(${row.model_price > 0 ? "+" : ""}${row.model_price})`}</p>
        <p className="text-sm text-muted">Observed {date(row.quote.snapshot_timestamp)} · {row.freshness}</p>
        <p className="text-sm">{row.agreement} · {row.baseline_label}</p>
        {row.market === "spread" && <p className="text-sm">Home spread {row.quote.home_spread} · away spread {row.quote.away_spread}</p>}
        {row.no_wager_reason && <p className="text-sm text-warn">{row.no_wager_reason}</p>}
        {results ? <>
          <p className="text-sm font-semibold">Result: {row.model_actual} · Net: {dollars(row.model_net ?? null)}</p>
          <p className="text-sm text-muted">{row.actual_availability_reason}</p>
        </> : <p className="text-sm">Conditional $1 net: win {row.conditional_net.win === null ? "unavailable" : dollars(row.conditional_net.win)}, loss {row.conditional_net.loss === null ? "unavailable" : dollars(row.conditional_net.loss)}. Not statistical EV.</p>}
        {toggle && <label className="flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" disabled={!row.model_pick} checked={selected?.includes(row.key) ?? false} onChange={() => toggle(row.key)} />
          Select $1 paper scenario
        </label>}
      </article>;
    })}
  </div>;
}

export function Gametime() {
  return <Access title="Gametime" subtitle="Against all Odds"><GamedayBoard /></Access>;
}

export function Gameplan() {
  return <Access title="Gameplan" subtitle="Lock and Loaded"><GameplanContent /></Access>;
}

function GameplanContent() {
  const request = useRequest();
  const [params] = useSearchParams();
  const [team, setTeam] = useState(params.get("team") || "");
  const [market, setMarket] = useState("all");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<Plan | null>(null);
  const saveKey = useRef<{ body: string; key: string } | null>(null);
  const nextOffset = preview?.pagination.next_offset;
  useEffect(() => { setTeam(params.get("team") || ""); }, [params]);

  async function generate(offset = 0) {
    setBusy(true);
    setError("");
    setPreview(null);
    setSaved(null);
    setSelected([]);
    try {
      setPreview(await request<Preview>("gameplan/preview", {
        team: team.trim() || null, market, snapshot_mode: "latest", limit: 10, offset,
      }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Preview could not be generated.");
    } finally { setBusy(false); }
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!preview) return;
    setError("");
    setBusy(true);
    const body = { preview_id: preview.preview_id, row_keys: [...selected].sort(), name: name.trim() };
    const fingerprint = JSON.stringify(body);
    if (saveKey.current?.body !== fingerprint) saveKey.current = { body: fingerprint, key: crypto.randomUUID() };
    try {
      setSaved(await request<Plan>("gameplan/plans", { ...body, idempotency_key: saveKey.current.key }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Paper plan could not be saved.");
    } finally { setBusy(false); }
  }
  return <>
    <form className={`${panel} flex flex-wrap items-end gap-4`} onSubmit={(e) => { e.preventDefault(); void generate(); }}>
      <label className="flex flex-col gap-1 text-sm font-medium">Team
        <input className={field} value={team} maxLength={100} placeholder="All teams" onChange={(e) => setTeam(e.target.value)} disabled={busy} />
      </label>
      <label className="flex flex-col gap-1 text-sm font-medium">Market
        <select className={field} value={market} onChange={(e) => setMarket(e.target.value)} disabled={busy}>
          <option value="all">Moneyline and spread</option><option value="moneyline">Moneyline</option><option value="spread">Spread</option>
        </select>
      </label>
      <button className={button} disabled={busy}>Preview paper scenarios</button>
      <Link to="/gamehut" className="text-sm font-semibold text-crimson">My saved plans and results</Link>
    </form>
    {error && <ErrorBanner message={error} />}
    {busy && <p role="status">Processing paper scenarios…</p>}
    {saved && <section className={panel} role="status">
      <h2 className="text-xl font-bold">Paper plan saved</h2>
      <p>{saved.name}. Predictions and selected quotes are frozen; each selection is a separate $1 paper stake.</p>
      <Link className="font-semibold text-crimson" to={`/gamehut?plan=${saved.plan_id}`}>View in Gamehut</Link>
    </section>}
    {preview && !saved && <>
      <p role="note" className="rounded-xl border border-warn-line bg-warn-tint p-4 text-sm text-warn">{preview.notice}</p>
      <p className="text-sm text-muted">Preview expires {date(preview.expires_at)}. Only latest snapshots are shown; unavailable picks cannot be saved.</p>
      {Object.entries(preview.contests).filter(([, contest]) => contest.no_quote_reason).map(([id, contest]) =>
        <p key={id} className="text-sm text-warn">{matchup(contest.game)}: {contest.no_quote_reason}</p>)}
      {!preview.rows.length && <EmptyState title="No paper scenarios">No eligible quotes match these filters. Try a different team or market.</EmptyState>}
      <Rows preview={preview} selected={selected} toggle={(key) => {
        if (!busy) setSelected((items) => items.includes(key) ? items.filter((item) => item !== key) : [...items, key]);
      }} />
      {!!preview.rows.length && <form className={`${panel} flex flex-wrap items-end gap-4`} onSubmit={(e) => void save(e)}>
        <label className="flex flex-col gap-1 text-sm font-medium">Plan name
          <input required maxLength={120} className={field} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} />
        </label>
        <p className="text-sm">Selected exposure: {dollars(selected.length)}</p>
        <button className={button} disabled={busy || !selected.length || !name.trim()}>Save my paper plan</button>
      </form>}
      {nextOffset !== undefined && nextOffset !== null && <button className={button} disabled={busy} onClick={() => void generate(nextOffset)}>Next contests</button>}
    </>}
  </>;
}

export function Gamehut() {
  return <Access title="Gamehut" subtitle="Game Rewind"><GamehutContent /></Access>;
}

function GamehutContent() {
  const request = useRequest();
  const [params, setParams] = useSearchParams();
  const planId = params.get("plan");
  const [plans, setPlans] = useState<PlanSummary[] | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    setPlan(null);
    setPlans(null);
    const load = planId
      ? request<Plan>(`gameplan/plans/${encodeURIComponent(planId)}/results`).then((result) => { if (active) setPlan(result); })
      : request<{ items: PlanSummary[]; total: number }>(`gameplan/plans?limit=25&offset=${offset}`).then((result) => {
        if (active) { setPlans(result.items); setTotal(result.total); }
      });
    load.catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [request, planId, offset, retry]);
  return <>
    <p className="text-sm text-muted">Your saved paper plans only. Actual scores are read at the current source revision; frozen predictions and quotes are never rewritten. Pending and unresolved results are not counted as profit.</p>
    {error && <ErrorBanner message={error} onRetry={() => setRetry((n) => n + 1)} />}
    {!plans && !plan && !error && <p role="status">Loading your paper history…</p>}
    {plans?.length === 0 && <EmptyState title="No saved paper plans"><Link className="text-crimson" to="/gameplan">Create your first Gameplan</Link></EmptyState>}
    {plans?.map((item) => <article className={panel} key={item.plan_id}>
      <h2 className="text-lg font-bold">{item.name}</h2>
      <p className="text-sm text-muted">Saved {date(item.created_at)}</p>
      <p className="text-sm">Frozen paper exposure {dollars(item.summary.all.model_stake)}</p>
      <Link className="font-semibold text-crimson" to={`/gamehut?plan=${item.plan_id}`}>View results</Link>
    </article>)}
    {plans && <div className="flex items-center gap-3">
      <button className={button} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous plans</button>
      <span className="text-sm">{total} saved plans</span>
      <button className={button} disabled={offset + 25 >= total} onClick={() => setOffset(offset + 25)}>Next plans</button>
    </div>}
    {plan && <>
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-bold">{plan.name}</h2>
        <button className="font-semibold text-crimson" onClick={() => setParams({})}>All my plans</button>
      </div>
      <p className="text-sm text-muted">Results as of {plan.results_as_of ? date(plan.results_as_of) : "unavailable"}. {plan.results_policy}</p>
      <p role="note" className="rounded-xl bg-warn-tint p-4 text-sm text-warn">{plan.payload.notice}</p>
      {plan.result_summary && <Summary totals={plan.result_summary.all} />}
      <Rows preview={plan.payload} results />
      <button className={button} onClick={() => setRetry((n) => n + 1)}>Refresh results</button>
    </>}
    {planId && error && <Link to="/gamehut" className="text-crimson">Back to my plans</Link>}
  </>;
}
