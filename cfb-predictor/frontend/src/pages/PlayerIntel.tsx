import { useEffect, useRef, useState, type FormEvent } from "react";
import { EmptyState, ErrorBanner } from "../components/Notices";
import { UpcomingAskMike } from "../components/AskMike";
import { injuryStatuses, playerintelRequest, type InjuryListing, type PlayerFilters } from "../playerintelApi";
import { PageHeading } from "../components/PageHeading";

const button = "rounded-lg bg-crimson px-4 py-2 font-semibold text-on-crimson hover:bg-crimson-dark disabled:opacity-50";
const field = "w-full rounded-lg border border-field bg-card px-3 py-2 text-base text-ink";
const initialFilters: PlayerFilters = { player: "", team: "", status: "" };
const warningLabels: Record<string, string> = {
  automatically_approved: "Automatically approved; not independently verified.",
  publication_time_unverified: "Source publication time is unverified; observed time is when this report was processed.",
  low_confidence: "Low-confidence extraction.",
  unconfirmed_report: "The source claim is unconfirmed.",
  unresolved_game: "The affected game could not be resolved.",
  conflicting_reports: "Other reports contain conflicting player statuses.",
  stale_report: "This observation is more than seven days old.",
};
const notice = "Automatically approved source reports, not independently verified medical facts. Reports may be incomplete, conflicting, or outdated. No forecast adjustment is made.";

export function PlayerIntel() {
  const [draft, setDraft] = useState(initialFilters);
  const [query, setQuery] = useState({ filters: initialFilters, offset: 0 });
  const [retry, setRetry] = useState(0);
  const [listing, setListing] = useState<InjuryListing | null>(null);
  const [error, setError] = useState("");
  const [chatDisclaimerTarget, setChatDisclaimerTarget] = useState<HTMLDivElement | null>(null);
  const notesRef = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    function revealLinkedNote() {
      if (/^#player-note-\d+$/.test(window.location.hash) && notesRef.current) {
        notesRef.current.open = true;
      }
    }
    revealLinkedNote();
    window.addEventListener("hashchange", revealLinkedNote);
    return () => window.removeEventListener("hashchange", revealLinkedNote);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setListing(null);
    setError("");
    playerintelRequest(query.filters, query.offset, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setListing(result); })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "PlayerIntel could not load reports.");
      });
    return () => controller.abort();
  }, [query, retry]);

  function search(event: FormEvent) {
    event.preventDefault();
    setQuery({ filters: { ...draft, player: draft.player.trim(), team: draft.team.trim() }, offset: 0 });
  }

  return <>
    <PageHeading eyebrow="Better Bettor · Market Intelligence" title="PlayerIntel"
      subtitle="College football injury and availability reports" />
    <UpcomingAskMike disclaimerTarget={chatDisclaimerTarget} />
    <form onSubmit={search} className="flex flex-wrap items-end gap-4 rounded-2xl border border-line bg-card p-5" aria-label="Filter injury reports">
      <label className="grid min-w-0 flex-1 basis-48 gap-1 text-sm font-medium">
        Player
        <input className={field} maxLength={100} value={draft.player}
          onChange={(event) => setDraft({ ...draft, player: event.target.value })} />
      </label>
      <label className="grid min-w-0 flex-1 basis-48 gap-1 text-sm font-medium">
        Team
        <input className={field} maxLength={100} value={draft.team}
          onChange={(event) => setDraft({ ...draft, team: event.target.value })} />
      </label>
      <label className="grid min-w-0 flex-1 basis-40 gap-1 text-sm font-medium">
        Status
        <select className={field} value={draft.status} onChange={(event) => {
          const value = event.target.value;
          setDraft({ ...draft, status: injuryStatuses.find((status) => status === value) ?? "" });
        }}>
          <option value="">All statuses</option>
          {injuryStatuses.map((status) => <option key={status} value={status}>{status}</option>)}
        </select>
      </label>
      <button className={button} type="submit">Search</button>
    </form>

    {error && <ErrorBanner message={error} onRetry={() => setRetry((value) => value + 1)} />}
    {!listing && !error && <p role="status">Loading injury reports…</p>}
    {listing && <>
      <p role="status" aria-live="polite" className="text-sm text-muted">
        {listing.items.length ? `Reports ${query.offset + 1}–${query.offset + listing.items.length}` : "No injury reports found."}
      </p>
      {!listing.items.length && <EmptyState title="No injury reports">
        Try different filters. Feed articles may contain no injury claims, or ingestion may not yet be enabled.
      </EmptyState>}
      <section aria-label="Injury reports" className="grid gap-4">
        {listing.items.map((item, index) => {
          const note = query.offset + index + 1;
          return <article key={item.signal_id} aria-label={`${item.player_name}${item.team_name ? ` - ${item.team_name}` : ""}`}
            className="min-w-0 break-words rounded-2xl border border-line bg-card p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-xl font-bold">{item.player_name} <sup className="text-xs font-normal">
                  <a id={`report-${note}`} href={`#player-note-${note}`} aria-label={`Notes for ${item.player_name}`}
                    onClick={() => { if (notesRef.current) notesRef.current.open = true; }}
                    className="text-crimson underline">[{note}]</a>
                </sup></h2>
                {item.team_name && <p className="text-sm text-muted">{item.team_name}</p>}
              </div>
              <span className="rounded-full bg-chip px-3 py-1 text-sm font-semibold capitalize">
                Reported status: {item.status_normalized}
              </span>
            </div>
            <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
              <span>Observed <time dateTime={item.observed_at}>{new Date(item.observed_at).toLocaleString()}</time></span>
              {item.affected_game_date && <span>Game date: {item.affected_game_date}</span>}
            </div>
            <blockquote className="my-4 border-l-2 border-field pl-4 text-sm">{item.evidence_quote}</blockquote>
            <a href={item.source_url} rel="noopener noreferrer" className="break-words text-sm font-semibold text-crimson underline">
              {item.title || "Read source report"}
            </a>
          </article>;
        })}
      </section>
    </>}
    <nav aria-label="Report pages" className="flex flex-wrap gap-3">
      <button className={button} type="button" disabled={query.offset === 0 || (!listing && !error)}
        onClick={() => setQuery({ ...query, offset: Math.max(0, query.offset - 25) })}>Previous</button>
      <button className={button} type="button" disabled={!listing?.has_more || query.offset >= 10000}
        onClick={() => setQuery({ ...query, offset: query.offset + 25 })}>Next</button>
    </nav>
    <section aria-label="PlayerIntel notes" className="border-t border-line pt-4 text-xs text-muted">
      <details ref={notesRef}>
      <summary className="cursor-pointer font-semibold">Disclaimer</summary>
      <p className="mt-2">{listing?.notice || notice}</p>
      <p className="mt-2">Source: <a className="text-crimson underline" href="https://collegefootballnews.com/feed">College Football News</a>.
        {" "}Ingestion schedule: {listing?.schedule || "00:00, 06:00, 12:00, 18:00 UTC"} when enabled.
        Only injury claims found in feed content are listed, not every player or full articles.</p>
      <div ref={setChatDisclaimerTarget} />
      {!!listing?.items.length && <ol className="mt-3 grid list-decimal gap-2 pl-5" start={query.offset + 1}>
        {listing.items.map((item, index) => <li key={item.signal_id} id={`player-note-${query.offset + index + 1}`} className="scroll-mt-6">
          <b>{item.player_name}{item.team_name ? ` - ${item.team_name}` : ""}:</b>
          {" "}Confidence: {item.confidence}; claim: {item.claim_state}.
          {!item.affected_game_date && " Game date not stated."}
          {item.warnings.map((warning) => ` ${warningLabels[warning] || warning.replaceAll("_", " ")} `).join("")}
          {" "}<a href={`#report-${query.offset + index + 1}`} className="text-crimson underline" aria-label={`Back to ${item.player_name}`}>Back to report</a>
        </li>)}
      </ol>}
      </details>
    </section>
  </>;
}
