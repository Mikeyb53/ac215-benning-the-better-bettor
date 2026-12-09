import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { api, AccessCodeError, getAccessCode, setAccessCode, type Game } from "../api";
import { SEASON } from "./ThisWeek";
import {
  SubscriberAccessError, subscriberRequest,
  type ComparisonSnapshot, type Plan, type PlanSummary, type Preview, type Totals,
} from "../subscriberApi";
import { GamedayBoard } from "./GamedayBoard";
import { GameplanPreview } from "../components/GameplanPreview";
import { GamehutResults } from "../components/GamehutResults";
import { TeamSearch } from "../components/TeamSearch";
import { useSubscriberSession } from "../useSubscriberSession";
import { parseTeamColors, type TeamColors } from "../teamColors";
import { comparisonLegend } from "../comparisonLabels";

const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const panel = "rounded-2xl border border-line bg-card p-5";
const dollars = (value: string | number | null) => value === null ? "Not settled" : `$${Number(value).toFixed(2)}`;
const date = (value: string) => new Date(value).toLocaleString();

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
    <span>Paper exposure <b>{dollars(totals.wager_stake ?? totals.model_stake)}</b></span>
    <span>Settled rows <b>{totals.wager_stake ? totals.wager_settled_rows : totals.model_settled_rows}</b></span>
    <span>Actual paper net <b>{dollars(totals.wager_stake ? totals.wager_net ?? null : totals.model_net)}</b></span>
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
  const [preview, setPreview] = useState<Preview | null>(null);
  const [giGames, setGiGames] = useState<Game[] | null>(null);
  const [giModelWeight, setGiModelWeight] = useState<number | undefined>();
  const [needsCode, setNeedsCode] = useState<boolean | null>(null);
  const [appliedTeam, setAppliedTeam] = useState(params.get("team") || "");
  const [refresh, setRefresh] = useState(0);
  const previewOwners = useRef<Record<string, string>>({});
  const [selected, setSelected] = useState<{ row_key: string; side: "home" | "away" }[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<Plan | null>(null);
  const saveKey = useRef<{ fingerprint: string; name: string; key: string; snapshot: ComparisonSnapshot } | null>(null);
  useEffect(() => { const name = params.get("team") || ""; setTeam(name); setAppliedTeam(name); }, [params]);
  useEffect(() => {
    let active = true;
    setBusy(true);
    setError("");
    setNeedsCode(null);
    setPreview(null);
    setGiGames(null);
    setGiModelWeight(undefined);
    setSaved(null);
    setSelected([]);
    async function load() {
      try {
        const status = await api.status();
        if (active) setGiModelWeight(status.settings?.model_weight);
        if (status.access_code_required && !getAccessCode()) {
          if (active) setNeedsCode(false);
          return;
        }
        const week = await api.week(SEASON);
        if (!Array.isArray(week.games)) throw new Error("Gameintel returned an invalid game list.");
        const days = week.games.map((game) => game.start_date ? Date.parse(game.start_date) : NaN).filter(Number.isFinite);
        if (week.games.length && days.length !== week.games.length) throw new Error("Gameintel returned games without valid kickoff dates.");
        if (!days.length) {
          if (active) { setGiGames([]); setPreview(null); }
          return;
        }
        const dayMs = 86_400_000;
        const startDate = new Date(Math.min(...days) - dayMs).toISOString().slice(0, 10);
        const endDate = new Date(Math.max(...days) + dayMs).toISOString().slice(0, 10);
        const pages: Preview[] = [];
        const seen = new Set<number>();
        let offset: number | null = 0;
        while (offset !== null && active) {
          if (seen.has(offset)) throw new Error("Preview pagination did not advance.");
          seen.add(offset);
          const page: Preview = await request<Preview>("gameplan/preview", {
            team: null, market: "all", snapshot_mode: "latest", limit: 25, offset, start_date: startDate, end_date: endDate,
          });
          pages.push(page);
          if (page.pagination.next_offset !== null && page.pagination.next_offset <= offset) throw new Error("Preview pagination did not advance.");
          offset = page.pagination.next_offset;
        }
        if (!active) return;
        const first = pages[0];
        const owners: Record<string, string> = {};
        const contests: Preview["contests"] = {};
        for (const page of pages) {
          for (const [id, contest] of Object.entries(page.contests)) {
            if (owners[id]) throw new Error("A contest appeared in multiple preview pages; refresh and try again.");
            owners[id] = page.preview_id;
            contests[id] = contest;
          }
        }
        previewOwners.current = owners;
        setGiGames(week.games);
        setPreview({ ...first, contests, rows: pages.flatMap((page) => page.rows),
          expires_at: pages.reduce((earliest, page) => Date.parse(page.expires_at) < Date.parse(earliest) ? page.expires_at : earliest, first.expires_at),
          pagination: { ...first.pagination, next_offset: null } });
      } catch (e) {
        if (!active) return;
        if (e instanceof AccessCodeError) setNeedsCode(true);
        else setError(e instanceof Error ? e.message : "Preview could not be generated.");
      } finally { if (active) setBusy(false); }
    }
    void load();
    return () => { active = false; };
  }, [request, refresh]);
  async function save(contestId: string, snapshot: ComparisonSnapshot) {
    if (!preview) return;
    const contest = preview.contests[contestId];
    const rows = new Set(preview.rows.filter((row) => row.canonical_contest_id === contestId).map((row) => row.key));
    const selections = selected.filter((item) => rows.has(item.row_key)).sort((a, b) =>
      a.row_key.localeCompare(b.row_key) || a.side.localeCompare(b.side));
    if (!contest || !selections.length) return;
    setError("");
    setBusy(true);
    const previewId = previewOwners.current[contestId];
    if (!previewId) { setError("The contest's preview is unavailable. Refresh and try again."); setBusy(false); return; }
    const fingerprint = JSON.stringify({ preview_id: previewId, selections });
    if (saveKey.current?.fingerprint !== fingerprint) {
      const timestamp = new Date().toISOString();
      const contestName = `${contest.game.away_team} at ${contest.game.home_team}`.slice(0, 120 - timestamp.length - 1);
      saveKey.current = { fingerprint, name: `${contestName} ${timestamp}`, key: crypto.randomUUID(), snapshot };
    }
    try {
      setSaved(await request<Plan>("gameplan/plans", { preview_id: previewId, selections,
        name: saveKey.current.name, idempotency_key: saveKey.current.key, comparison_snapshot: saveKey.current.snapshot }));
      setSelected((items) => items.filter((item) => !rows.has(item.row_key)));
      saveKey.current = null;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Paper plan could not be saved.");
    } finally { setBusy(false); }
  }
  return <>
    <form className={`${panel} flex flex-wrap items-end gap-4`} onSubmit={(e) => { e.preventDefault(); setAppliedTeam(team); }}>
      <button className={button} disabled={busy}>Preview</button>
      <div className="w-full sm:ml-auto sm:w-auto"><TeamSearch value={team} onChange={setTeam} disabled={busy} /></div>
    </form>
    {needsCode !== null && <AccessCodeForm wrong={needsCode} onSubmit={(code) => { setAccessCode(code); setRefresh((n) => n + 1); }} />}
    {error && <ErrorBanner message={error} onRetry={preview ? undefined : () => setRefresh((n) => n + 1)} />}
    {busy && <p role="status">Processing paper scenarios…</p>}
    {giGames && !giGames.length && <EmptyState title="No upcoming Mike games">Gameintel has no games in its current week.</EmptyState>}
    {saved && <section className={panel} role="status">
      <h2 className="text-xl font-bold">Paper plan saved</h2>
      <p>{saved.name}. Predictions and selected quotes are frozen; each selection is a separate $1 paper stake.</p>
      <Link className="font-semibold text-crimson" to={`/gamehut?plan=${saved.plan_id}`}>View in Gamehut</Link>
    </section>}
    {preview && <>
      {giGames && <GameplanPreview preview={preview} giGames={giGames} giModelWeight={giModelWeight} teamFilter={appliedTeam} selected={selected} busy={busy} save={(id, snapshot) => void save(id, snapshot)} toggle={(row_key, side) => {
        if (!busy) setSelected((items) => items.some((item) => item.row_key === row_key && item.side === side)
          ? items.filter((item) => item.row_key !== row_key || item.side !== side) : [...items, { row_key, side }]);
      }} />}
      <section aria-label="Gameplan notes" className="border-t border-line pt-4 text-sm text-muted">
        <p>{preview.notice}</p>
        <p>Preview expires {date(preview.expires_at)}. Only latest snapshots are shown; unavailable prices cannot be saved. Each selected side is a separate $1 paper stake.</p>
      </section>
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
  const [results, setResults] = useState<Record<string, { plan?: Plan; error?: string }>>({});
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [retry, setRetry] = useState(0);
  const [team, setTeam] = useState("");
  const [appliedTeam, setAppliedTeam] = useState("");
  const [teamColors, setTeamColors] = useState<TeamColors>();
  const [colorError, setColorError] = useState("");
  const [colorRetry, setColorRetry] = useState(0);
  const pageSize = 10;
  const listTeam = planId ? "" : appliedTeam;
  useEffect(() => {
    let active = true;
    setColorError("");
    api.teamColors(SEASON).then((data) => {
      const colors = parseTeamColors(data);
      if (active) setTeamColors(colors);
    }).catch((e: unknown) => {
      if (active) setColorError(e instanceof Error ? e.message : "Team colors could not be loaded.");
    });
    return () => { active = false; };
  }, [colorRetry]);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setOffset(0);
      setAppliedTeam(team.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [team]);
  useEffect(() => {
    let active = true;
    setError("");
    setPlan(null);
    setPlans(null);
    setResults({});
    const load = planId ? request<Plan>(`gameplan/plans/${encodeURIComponent(planId)}/results`)
      .then((result) => { if (active) setPlan(result); })
      : request<{ items: PlanSummary[]; total: number }>(
        `gameplan/plans?limit=${pageSize}&offset=${offset}${listTeam ? `&team=${encodeURIComponent(listTeam)}` : ""}`,
      ).then(async (result) => {
        if (!active) return;
        setPlans(result.items);
        setTotal(result.total);
        let index = 0;
        async function worker() {
          while (active && index < result.items.length) {
            const item = result.items[index++];
            try {
              const loaded = await request<Plan>(`gameplan/plans/${encodeURIComponent(item.plan_id)}/results`);
              if (active) setResults((current) => ({ ...current, [item.plan_id]: { plan: loaded } }));
            } catch (e) {
              if (active) setResults((current) => ({ ...current, [item.plan_id]: { error: e instanceof Error ? e.message : "Could not load results." } }));
            }
          }
        }
        await Promise.all(Array.from({ length: Math.min(4, result.items.length) }, () => worker()));
      });
    load.catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [request, planId, offset, retry, listTeam]);
  useEffect(() => { setTeam(""); }, [planId]);
  return <>
    {error && <ErrorBanner message={error} onRetry={() => setRetry((n) => n + 1)} />}
    {!plans && !plan && !error && <p role="status">Loading your paper history…</p>}
    {!planId && <TeamSearch value={team} onChange={setTeam} />}
    {plans?.length === 0 && (appliedTeam ? <p>No saved plans match this team.</p>
      : <EmptyState title="No saved paper plans"><Link className="text-crimson" to="/gameplan">Create your first Gameplan</Link></EmptyState>)}
    {plans?.map((item) => {
      const result = results[item.plan_id];
      return <article className={panel} key={item.plan_id}>
      <h2 className="text-lg font-bold">{item.name}</h2>
      <p className="text-sm text-muted">Saved {date(item.created_at)}</p>
      <p className="text-sm">Frozen paper exposure {dollars(item.summary.all.wager_stake ?? item.summary.all.model_stake)}</p>
      {!result && <p role="status">Loading plan results…</p>}
      {result?.error && <ErrorBanner message={result.error} onRetry={() => setRetry((n) => n + 1)} />}
      {result?.plan && <GamehutResults plan={result.plan} search={appliedTeam} teamColors={teamColors} />}
    </article>;
    })}
    {plans && <div className="flex items-center gap-3">
      <button className={button} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - pageSize))}>Previous plans</button>
      <span className="text-sm">{total} {appliedTeam ? "matching" : "saved"} plans</span>
      <button className={button} disabled={offset + pageSize >= total} onClick={() => setOffset(offset + pageSize)}>Next plans</button>
    </div>}
    {plans && plans.length > 0 && <button className={button} onClick={() => setRetry((n) => n + 1)}>Refresh results</button>}
    {plan && <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-bold">{plan.name}</h2>
        <div className="flex w-full flex-wrap items-center gap-3 sm:w-auto">
          <button className="font-semibold text-crimson" onClick={() => setParams({})}>All my plans</button>
          <TeamSearch value={team} onChange={setTeam} />
        </div>
      </div>
      <p className="text-sm text-muted">Results as of {plan.results_as_of ? date(plan.results_as_of) : "unavailable"}. {plan.results_policy}</p>
      <p role="note" className="rounded-xl bg-warn-tint p-4 text-sm text-warn">{plan.payload.notice}</p>
      {plan.result_summary && <Summary totals={plan.result_summary.all} />}
      <GamehutResults key={plan.plan_id} plan={plan} search={team} teamColors={teamColors} />
      <button className={button} onClick={() => setRetry((n) => n + 1)}>Refresh results</button>
    </>}
    {planId && error && <Link to="/gamehut" className="text-crimson">Back to my plans</Link>}
    <section aria-label="Gamehut notes" className="border-t border-line pt-4 text-xs text-muted">
      <p>{comparisonLegend}</p>
      <p>Your saved paper plans only. Actual scores are read at the current source revision; frozen predictions and quotes are never rewritten. Pending and unresolved results are not counted as profit.</p>
      <p>Helmet colors use unverified word-by-word name matches from the current FBS team catalog, with a shortest-name fallback when a later word has no match. Unmatched or unresolved names use neutral colors.</p>
      <p>Liwei (Market Intelligence) research projections and probabilities are unvalidated, client-supplied snapshots saved separately from the paper-plan forecast; they do not affect settlement. Missing saved probabilities are blank.</p>
      <p>Reima shows the outright winner for moneyline and the actual covering side for the selected spread; a push or unavailable line has no result agreement. Pavlos indicates the bookmaker's favorite, not a predicted cover. Its spread probabilities are conditional on no push.</p>
      {colorError && <p className="text-warn">Team colors unavailable: {colorError} <button type="button" className="underline" onClick={() => setColorRetry((n) => n + 1)}>Retry team colors</button></p>}
    </section>
  </>;
}
