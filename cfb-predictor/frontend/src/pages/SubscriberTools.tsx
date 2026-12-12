import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { AccessCodeForm, EmptyState, ErrorBanner } from "../components/Notices";
import { api, AccessCodeError, getAccessCode, setAccessCode, type Game, type Week, type WeekWindow } from "../api";
import { gameWeek, overlappingGameintelWeeks } from "../gameWeeks";
import { loadGamedayFeed } from "../gamedayFeed";
import { SEASON } from "./ThisWeek";
import {
  SubscriberAccessError, subscriberRequest,
  type ComparisonSnapshot, type Plan, type PlanSummary, type Preview, type Totals, type UpcomingGame,
} from "../subscriberApi";
import { GamedayBoard } from "./GamedayBoard";
import { GameplanPreview } from "../components/GameplanPreview";
import { GamehutResults } from "../components/GamehutResults";
import { TeamSearch } from "../components/TeamSearch";
import { useSubscriberSession } from "../useSubscriberSession";
import { parseTeamColors, type TeamColors } from "../teamColors";
import { PageHeading } from "../components/PageHeading";

const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const panel = "rounded-2xl border border-line bg-card p-5";
const dollars = (value: string | number | null) => value === null ? "Not settled" : `$${Number(value).toFixed(2)}`;
const date = (value: string) => new Date(value).toLocaleString();

function useRequest() {
  const { session, signOut } = useSubscriberSession();
  return useCallback(async <T,>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> => {
    if (!session) throw new SubscriberAccessError("Log in to access subscriber tools.");
    try {
      return await subscriberRequest<T>(session.credential, path, body, signal);
    } catch (error) {
      if (error instanceof SubscriberAccessError) signOut();
      throw error;
    }
  }, [session, signOut]);
}

function Access({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  const { session } = useSubscriberSession();
  return <>
    <PageHeading eyebrow="Better Bettor · Subscriber tools" title={title} subtitle={subtitle} />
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
  const { session, signOut } = useSubscriberSession();
  const [params] = useSearchParams();
  const selectedGame = params.get("game");
  const legacyTeam = !selectedGame && !!params.get("team");
  const [team, setTeam] = useState(params.get("team") || "");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [giGames, setGiGames] = useState<Game[] | null>(null);
  const [giModelWeight, setGiModelWeight] = useState<number | undefined>();
  const [needsCode, setNeedsCode] = useState<boolean | null>(null);
  const [appliedTeam, setAppliedTeam] = useState(params.get("team") || "");
  const [refresh, setRefresh] = useState(0);
  const [gameTab, setGameTab] = useState<"upcoming" | number>("upcoming");
  const [feed, setFeed] = useState<UpcomingGame[] | null>(null);
  const [feedError, setFeedError] = useState("");
  const [feedRetry, setFeedRetry] = useState(0);
  const weeksCache = useRef(new Map<number, Promise<Week>>());
  const windowsCache = useRef<Promise<WeekWindow[]> | null>(null);
  const previewOwners = useRef<Record<string, string>>({});
  const [selected, setSelected] = useState<{ row_key: string; side: "home" | "away" }[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<Plan | null>(null);
  const saveKey = useRef<{ fingerprint: string; name: string; key: string; snapshot: ComparisonSnapshot } | null>(null);
  useEffect(() => { const name = params.get("team") || ""; setTeam(name); setAppliedTeam(name); }, [params]);
  useEffect(() => {
    if (legacyTeam) return;
    let active = true;
    const controller = new AbortController();
    setFeed(null);
    setFeedError("");
    loadGamedayFeed((path) => request(path, undefined, controller.signal))
      .then((items) => { if (active) setFeed(items); })
      .catch((e: unknown) => { if (active) setFeedError(e instanceof Error ? e.message : "Game feed unavailable."); });
    return () => { active = false; controller.abort(); };
  }, [request, feedRetry, legacyTeam]);
  const tabGames = useMemo(() => {
    if (!feed) return [];
    if (selectedGame) return feed.filter((game) => game.game_id === selectedGame);
    const now = new Date();
    return feed.filter((game) => {
      const week = gameWeek(game, now);
      return gameTab === "upcoming" ? (week === null || week <= 0) && game.game_status !== "started" : week === gameTab;
    });
  }, [feed, selectedGame, gameTab]);
  const weekOffsets = Array.from({ length: Math.max(0, ...(feed ?? []).map((game) => gameWeek(game, new Date()) ?? 0)) },
    (_, index) => index + 1);
  useEffect(() => {
    if (!legacyTeam && !feed) return;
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
        if (status.access_code_required && !getAccessCode() && !session) {
          if (active) setNeedsCode(false);
          return;
        }
        if (!legacyTeam && !tabGames.length) {
          if (selectedGame) throw new Error("The selected game is no longer available in the Gametime feed.");
          if (active) setGiGames([]);
          return;
        }
        let giGames: Game[];
        const selectedOffset = selectedGame && tabGames[0] ? gameWeek(tabGames[0], new Date()) : null;
        const offsets = selectedGame ? [selectedOffset ?? 0] : gameTab === "upcoming"
          ? [...new Set(tabGames.map((game) => gameWeek(game, new Date()) ?? 0))] : [gameTab];
        if (!legacyTeam) {
          if (!windowsCache.current) {
            windowsCache.current = api.weekWindows(SEASON, session?.credential).then((result) => {
              if (!Array.isArray(result.windows)) throw new Error("Gameintel returned an invalid week calendar.");
              return result.windows;
            }).catch((error: unknown) => { windowsCache.current = null; throw error; });
          }
          const windows = await windowsCache.current;
          const weeks = [...new Set(offsets.flatMap((offset) => overlappingGameintelWeeks(windows, offset, new Date())))];
          if (offsets.some((offset) => offset > 0) && !weeks.length) throw new Error("No Gameintel calendar windows cover this week.");
          if (!active) return;
          const slates = await Promise.all(weeks.map((week) => {
            const cached = weeksCache.current.get(week);
            if (cached) return cached;
            const pending = api.week(SEASON, week, false, session?.credential).then((result) => {
              if (!Array.isArray(result.games) || result.week !== week) throw new Error("Gameintel returned an invalid game list.");
              return result;
            }).catch((error: unknown) => { weeksCache.current.delete(week); throw error; });
            weeksCache.current.set(week, pending);
            return pending;
          }));
          const defaultSlate = offsets.some((offset) => offset <= 0) ? await api.week(SEASON, undefined, false, session?.credential) : null;
          if (defaultSlate && !Array.isArray(defaultSlate.games)) throw new Error("Gameintel returned an invalid game list.");
          const seen = new Set<number>();
          giGames = [...(defaultSlate?.games ?? []), ...slates.flatMap((week) => week.games)].filter((game) => {
            if (game.game_id == null) return true;
            if (seen.has(game.game_id)) return false;
            seen.add(game.game_id);
            return true;
          });
        } else {
          const week = await api.week(SEASON, undefined, false, session?.credential);
          if (!Array.isArray(week.games)) throw new Error("Gameintel returned an invalid game list.");
          giGames = week.games;
        }
        const days = (legacyTeam ? giGames.map((game) => game.start_date) : tabGames.map((game) => game.display_commence_time ?? game.commence_time))
          .map((value) => value ? Date.parse(value) : NaN).filter(Number.isFinite);
        if (days.length !== (legacyTeam ? giGames.length : tabGames.length)) throw new Error("Games have invalid kickoff dates.");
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
          const targetTeam = selectedGame ? tabGames[0]?.home_team : undefined;
          const page: Preview = await request<Preview>("gameplan/preview", {
            team: targetTeam && targetTeam.length <= 100 ? targetTeam : null,
            market: "all", snapshot_mode: "latest", limit: 25, offset, start_date: startDate, end_date: endDate,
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
            if (legacyTeam || tabGames.some((game) => game.game_id === contest.game.game_id || game.canonical_contest_id === id)) {
              contests[id] = contest;
            }
          }
        }
        if (selectedGame && !Object.keys(contests).length) {
          throw new Error("The selected game is not available in Gameplan; it may already have started.");
        }
        previewOwners.current = owners;
        setGiGames(giGames);
        setPreview({ ...first, contests, rows: pages.flatMap((page) => page.rows).filter((row) => row.canonical_contest_id in contests),
          expires_at: pages.reduce((earliest, page) => Date.parse(page.expires_at) < Date.parse(earliest) ? page.expires_at : earliest, first.expires_at),
          pagination: { ...first.pagination, next_offset: null } });
      } catch (e) {
        if (!active) return;
        if (e instanceof SubscriberAccessError) { signOut(); setError(e.message); }
        else if (e instanceof AccessCodeError) setNeedsCode(true);
        else setError(e instanceof Error ? e.message : "Preview could not be generated.");
      } finally { if (active) setBusy(false); }
    }
    void load();
    return () => { active = false; };
  }, [request, refresh, feed, tabGames, gameTab, selectedGame, legacyTeam, session, signOut]);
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
    {!selectedGame && !legacyTeam && <div role="group" aria-label="Game week" className="flex flex-wrap gap-2">
      {(["upcoming", ...weekOffsets] as const).map((tab) => <button key={tab} type="button" aria-pressed={gameTab === tab}
        className={`rounded-full border px-4 py-2 text-sm font-semibold ${gameTab === tab
          ? "border-crimson bg-crimson text-on-crimson" : "border-field bg-card text-ink"}`}
        onClick={() => setGameTab(tab)}>{tab === "upcoming" ? "Upcoming" : `${tab}+wk`}</button>)}
    </div>}
    {feedError && <ErrorBanner message={feedError} onRetry={() => setFeedRetry((n) => n + 1)} />}
    {!legacyTeam && !feed && !feedError && <p role="status">Loading games…</p>}
    {selectedGame ? <Link className="font-semibold text-crimson" to="/gameplan">View all upcoming games</Link>
      : <form className={`${panel} flex flex-wrap items-end gap-4`} onSubmit={(e) => { e.preventDefault(); setAppliedTeam(team); }}>
      <button className={button} disabled={busy}>Preview</button>
      <div className="w-full sm:ml-auto sm:w-auto"><TeamSearch value={team} onChange={setTeam} disabled={busy} /></div>
    </form>}
    {needsCode !== null && <AccessCodeForm wrong={needsCode} onSubmit={(code) => { setAccessCode(code); setRefresh((n) => n + 1); }} />}
    {error && <ErrorBanner message={error} onRetry={preview ? undefined : () => setRefresh((n) => n + 1)} />}
    {busy && <p role="status">Processing paper scenarios…</p>}
    {giGames && !giGames.length && !preview && <EmptyState title="No games">No games are available for this selection.</EmptyState>}
    {saved && <section className={panel} role="status">
      <h2 className="text-xl font-bold">Paper plan saved</h2>
      <p>{saved.name}. Predictions and selected quotes are frozen; each selection is a separate $1 paper stake.</p>
      <Link className="font-semibold text-crimson" to={`/gamehut?plan=${saved.plan_id}`}>View in Gamehut</Link>
    </section>}
    {preview && <>
      {giGames && <GameplanPreview preview={preview} giGames={giGames} giModelWeight={giModelWeight} teamFilter={selectedGame ? "" : appliedTeam} singleGame={!!selectedGame} selected={selected} busy={busy} save={(id, snapshot) => void save(id, snapshot)} toggle={(row_key, side) => {
        if (!busy) setSelected((items) => items.some((item) => item.row_key === row_key && item.side === side)
          ? items.filter((item) => item.row_key !== row_key || item.side !== side) : [...items, { row_key, side }]);
      }} />}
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
      {plan.result_summary && <Summary totals={plan.result_summary.all} />}
      <GamehutResults key={plan.plan_id} plan={plan} search={team} teamColors={teamColors} />
      <button className={button} onClick={() => setRetry((n) => n + 1)}>Refresh results</button>
    </>}
    {planId && error && <Link to="/gamehut" className="text-crimson">Back to my plans</Link>}
    <section aria-label="Gamehut notes" className="border-t border-line pt-4 text-xs text-muted">
      <details>
      <summary className="cursor-pointer font-semibold">Disclaimer</summary>
      {plan && <p>{plan.payload.notice}</p>}
      <p>Your saved paper plans only. Actual scores are read at the current source revision; frozen predictions and quotes are never rewritten. Pending and unresolved results are not counted as profit.</p>
      <p>Helmet colors use unverified word-by-word name matches from the current FBS team catalog, with a shortest-name fallback when a later word has no match. Unmatched or unresolved names use neutral colors.</p>
      <p>Mike (Gameintel) and Liwei (Market Intelligence) projections and probabilities are unverified, client-supplied snapshots saved separately from the paper-plan forecast; they do not affect settlement. Spread probabilities are shown only for the matching saved quote. Missing saved probabilities are blank.</p>
      <p>Raima shows the outright winner for moneyline and the actual covering side for the selected spread; a push or unavailable line has no result agreement. Pavlos indicates the bookmaker's favorite, not a predicted cover. Its spread probabilities are conditional on no push.</p>
      </details>
    </section>
    {colorError && <p className="text-warn">Team colors unavailable: {colorError} <button type="button" className="underline" onClick={() => setColorRetry((n) => n + 1)}>Retry team colors</button></p>}
  </>;
}
