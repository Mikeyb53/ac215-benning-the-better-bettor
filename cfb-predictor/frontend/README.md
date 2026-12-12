# Gameintel frontend

Gameintel is the Better Bettor college football predictor frontend. The web app uses React and
TypeScript, built with Vite and styled with Tailwind CSS. It talks only to the
orchestrator's API, always through `/api/...`:

- **In development**, the Vite dev server forwards `/api` to the orchestrator that Docker Compose
  publishes on `http://localhost:8003` (set `API_TARGET` to use another one).
- **In the container**, nginx serves the built app on port 80 and forwards `/api` to `API_UPSTREAM`
  (`http://orchestrator:8000` in Docker Compose).

| Folder | What's in it |
|---|---|
| `src/api.ts` | The API client and the response types |
| `src/cards.ts` | Turns API responses into what the screens show (plain functions, easy to test) |
| `src/components/` | Building blocks: layout, game card, logo and helmet, notices |
| `src/pages/` | One file per screen |
| `src/index.css` | The crimson-and-cream palette as Tailwind theme colors, and its dark-theme values |
| `src/theme.ts`, `components/ThemeToggle.tsx` | Light or dark: the saved choice or the system setting (applied before first paint by `index.html`) |

## Unified subscriber workflow

The header offers Google login and staff-preapproved signup. Subscriber accounts are a separate
foundation: they do not replace the CFB access code, grant access to Market Intelligence
analyst endpoints, or create a portfolio. The existing Market Intelligence team allowlist remains
in force. The Google ID token is held only in the open page's memory and expires; sign-out clears
that page's state, but does not revoke a token already issued by Google.
After login, the header shows the verified email's local part and an icon-only sign-out button.

Gametime, Gameplan, Gamehut and public PlayerIntel share Gameintel's crimson/cream
React shell, Tailwind theme, dark mode and navigation:
General paper-analysis and educational disclaimers appear in the shared footer;
data-specific limitations remain alongside the relevant results.

- `/gametime` (`/gameday` redirects here): scheduled and recently started canonical games, Market Intelligence and Gameintel score
  forecasts, and the most recently observed eligible bookmaker snapshot on each card. Scores
  from the two models are not interchangeable. Card headings use matched Gameintel names and
  helmets, or MI names and best-effort team-catalog helmet colors without a match. Expanded analysis identifies the
  original MI contest. Approved subscribers use their sign-in for read-only Gameintel projections;
  staff refresh and other protected operations still require the access code when configured.
  each Gameintel team name must appear in the corresponding market team name,
  ignoring case and extra whitespace, with App State treated as Appalachian State.
  Reversed home/away matches are realigned to the market orientation, including team colors
  and home probabilities; the Gameintel forecast is not recalculated for the change in venue.
  Matching prefers the original Gameintel orientation when both market orientations exist.
  Only unique matches within one UTC day are shown. These are unverified substring matches,
  not confirmed identities; other differing names, ambiguous matches and games skipped by Gameintel are unavailable.
  The expanded analysis displays the matched Gameintel matchup for comparison.
  Upcoming and Started separate current-week games by feed status; Upcoming is selected
  by default. Future local Monday–Sunday calendar weeks have `1+wk`, `2+wk`, and
  subsequent tabs through the last week present in the eligible feed. Games remain
  in their week when a Mike pick is unavailable. Tabs request Gameintel's CFBD-derived
  regular/postseason windows overlapping the local week (including the date-matching margin),
  deduplicate their projections, and cache them while the page is open. The browser reports
  calendar or slate errors and allows retry; no stats refresh is triggered. Upcoming and Started
  also include Gameintel's default upcoming slate. Invalid kickoff dates remain in the
  status tabs. Team-catalog matches are unverified and can be incorrect; unknown
  colors use neutral helmets. Within each tab, a team appears in at most one game:
  conflicts are resolved before search and pagination by preferring a unique oriented
  Gameintel match, then the earliest reported kickoff (game ID breaks ties).
  Team identity uses case- and whitespace-normalized exact market names, not aliases.
  When conflicts are hidden, the notes show their count; results can change when
  Gameintel finishes loading or is unavailable. Search filters the selected tab across both team names
  and all fetched feed pages. Switching tabs preserves the search and resets
  pagination; cards display in pages of 10. To order the selected filtered list, analysis
  loads for all matching games with at most two requests in flight. Once Gameintel and
  a game's analysis finish loading, games with at least two undecided picks in either
  comparison are hidden; the notes report the number hidden. Remaining games are
  ordered by kickoff. Date headings are repeated if a group spans multiple pages. Every
  card starts collapsed, showing GI, MI and BM circle nodes in separate columns,
  probability bars, and agreement edges for both Moneyline and Spread. Agreement
  edges animate by default in both compact and expanded views; the page toggle
  disables animation and reduced-motion preferences are respected. Use the card's
  top-right control to expand the full diagrams.
  Informational limitations and footnotes are collapsed under Disclaimer; retryable
  errors, unavailable data, and imminent kickoff warnings remain visible. PlayerIntel
  report footnote links open its Disclaimer automatically.
  Loading or failed requests are not classified as undecided. Changing bookmakers can
  cause a game to be hidden; a manually chosen card state is retained. Kickoff
  uses the latest observed source schedule in the browser's local timezone for the date
  heading and card time, falling back
  to the conservative cutoff when no observation is available. The source-reported time
  is not independently verified; conflicting times are not shown on the card. A started label
  means the source-reported kickoff has passed, not confirmation of live status; games
  remain visible for six hours unless an unambiguous final score is available. Current
  analysis after the conservative cutoff is not a frozen pregame forecast, and displayed
  odds are pregame observations, not live or executable prices.
  One game appears per row; Moneyline and Spread panels sit side by side on wider screens
  and stack on narrow screens, with a shared
  bookmaker selector and no separate projected-scores panel. Each node shows its pick
  using the matched Gameintel team name and helmet, or the market team name and
  best-effort catalog colors if no match is available;
  ties and unavailable picks are undecided. Moneyline nodes show GI and MI projected
  scores; Spread nodes show each model's projected away/home spreads (opponent score
  minus own score) and projected total score. A missing model score makes both
  spreads and the total unavailable. BM nodes show the selected bookmaker's
  moneyline prices or spread lines and prices. Numeric pairs always follow away/home
  order; a dash means unavailable.
  The top-right book icon opens analysis, quote observation details and historical
  bookmaker charts in place; the document-plus icon creates a paper plan and the
  chevron expands or collapses the card. The shared comparison notes appear once
  at the bottom of the page.
  GI (Gameintel) and MI (Market Intelligence) moneyline selections use their predicted scores; BM uses the selected book's
  moneyline favorite. Spread selections compare the score margins against that same book's
  home spread, while BM denotes the spread favorite. Lines connect agreeing nodes; ties,
  pushes and unavailable data have no selection. The bookmaker defaults to DraftKings
  when an eligible quote is available; otherwise it uses the latest eligible observation.
  The selection can be changed and is passed to askDilzafer. Historical charts show loaded bookmaker snapshots and
  raw implied probabilities including vig, not validated model probabilities. History is
  paged, and a visible warning appears if the API's offset bound is reached. Dashed
  reference lines show current GI and MI probabilities, not historical model forecasts.
  Each comparison node includes a probability bar ordered away, home, then push,
  colored by helmet shell with fallback colors when unmatched. Narrow segments may
  not fit a label; the complete percentages remain in the diagram description.
  Moneyline uses MI's current research estimate, GI's experimental probability,
  and the selected book's no-vig odds. Spread uses MI's selected-quote cover
  probabilities, GI's selected-side estimate recalculated at the selected line
  and blended using its configured model weight with the bookmaker's two no-vig
  spread prices, with its inferred not-cover complement shown in the opponent's color, and no-vig bookmaker probabilities
  conditional on no push. GI matches are unverified, and MI estimates are unvalidated.
  Missing or invalid probabilities remain unavailable.
  GI is uncalibrated; its spread estimate uses the displayed GI score margin and a
  continuous normal approximation that does not explicitly model pushes. It requires
  a valid model weight, margin standard deviation, two opposing lines and prices.
  MI is a research-only empirical
  margin-residual estimate, not a validated or calibrated probability. It requires a current
  forecast and at least 100 chronological calibration games; spread estimates use the
  selected book's current spread. Push probability is excluded from plotted side lines.
- `/gameplan`: filter by team and preview both markets for games grouped by browser-local date and
  kickoff. Without a selected game, Upcoming and `1+wk`, `2+wk`, and subsequent tabs
  cover the same local calendar weeks as Gametime's scheduled feed. Tabs load
  all overlapping Gameintel slates and matching preview pages; switching tabs clears
  unsaved selections. A Gametime game link opens only that exact contest, including when
  its Mike projection is unavailable. The back link returns to the full upcoming list.
  Selected games that have started or are no longer in the eligible feed may be unavailable.
  Legacy team links retain the default Gameintel-week preview.
  In the tabbed list, games require a unique Gameintel match and usable GI moneyline and selected
  bookmaker spread picks; GI matches use unverified name/date
  matching. The team filter applies to this same GI-eligible list. Every contest
  retains its own page's preview ID for saving, and the earliest preview expiry
  applies to the combined display. Access-code or loading errors are shown, not
  treated as an empty GI slate. Bookmakers with unavailable GI spread picks are
  disabled to keep selected wagers accessible, except for a directly selected game.
  Contest headings use matched Gameintel team names and helmets; unmatched contests
  retain MI names with neutral helmets; bookmaker and scenario details use MI names.
  A per-contest selector switches between bookmakers' latest eligible pregame snapshots;
  it displays both teams' moneyline, spreads, prices, no-vig market win chances and
  conditional $1 net win/loss values. The page header identifies the comparison sources.
  Quote freshness is summarized in the page notes rather than on each card. Select either or both sides beside the corresponding
  price. Selections from other bookmakers remain selected when switching, and their count
  remains visible. The save icon next to kickoff saves only that contest's selected $1
  paper wagers as an immutable plan named for the contest and save timestamp. The chosen
  side and price are frozen and settled separately from the MI model pick. Conditional
  payouts are not statistical EV.
  GI moneyline win probabilities use the relevant Gameintel week data
  and the same unique but unverified team-name matching as Gametime. MI probabilities come
  from a separate current Gametime research estimate, when available. They are unvalidated
  and not part of the frozen Gameplan forecast. Saving also captures available GI values and
  the current MI research projection with its probabilities for every selected book, as
  client-supplied, unverified comparison snapshots that never affect settlement. Retrying
  the same save retains its original snapshot. Saving waits for comparison loading to
  finish; failed or unavailable estimates are omitted. Each book
  groups Moneyline and Spread numbers beneath their respective probability charts. Each
  chart stacks GI, MI and BM bars, with percentages ordered away, home, then push.
  Narrow segments may not fit a label; complete values are available to screen readers.
  GI spread probabilities use the selected line, displayed score margin, configured model
  weight and no-vig bookmaker prices, as in Gametime. The continuous approximation does
  not model pushes; the inferred not-cover complement uses the opponent's color.
  Missing inputs leave GI unavailable. No-vig BM probabilities are conditional on no push. MI spread estimates
  require a current detail quote for the same bookmaker and spread line. The away and home
  segments use matched Gameintel helmet shell colors when available, or fallback colors.
  Once loading completes, unavailable GI, MI and BM bars are hidden. Within each date,
  cards missing any Moneyline or Spread probability move to the bottom, retaining kickoff
  order within each group; changing bookmakers can change the order. Unavailable prices
  remain indicated.
- `/gamehut`: list only your own saved plans and read current actual results against their
  frozen quotes/predictions. Games are grouped by local kickoff date and initially show
  compact Moneyline and Spread comparisons; expand a game to see detailed diagrams,
  bookmaker selection and a saved paper results table ordered by Moneyline then Spread.
  Helmets use primary and alternate colors from the current FBS team catalog. Saved
  team names are matched word by word from the start until one catalog entry remains.
  If a later word eliminates all candidates, the shortest normalized name from the
  previous filter is selected, with catalog order breaking ties. A missing first-word
  match or ambiguity after the name is exhausted remains neutral. Matches are not
  identity-verified.
  Catalog failures are reported and can be retried without changing saved plans.
  The table shows each frozen selection, line, odds, result and net. Agreement animation can be toggled.
  An unavailable current quote lookup uses saved quotes without a notice; other lookup
  failures are reported outside the game cards with the affected game.
  Bookmaker bars use the selected quote's implied probabilities. Mike uses the saved
  Gameintel projection and moneyline probability when present; its saved spread probability
  is shown only for its saved selected quote. No current Gameintel projection is substituted.
  MI uses the saved research
  projection and its saved moneyline probability when present; its saved spread probability
  is shown only for its saved selected quote. No current MI estimate is substituted.
  Missing probabilities remain blank, and older plans fall back to their paper-plan forecast.
  Each contest has Moneyline and Spread comparison diagrams:
  Mike is hidden when no projection was saved, and Raima uses identity-verified final scores: the outright
  winner for moneyline and the actual covering side at the selected line for spread.
  A spread push or unavailable line has no Raima agreement. Pavlos represents the
  bookmaker's favorite, not a predicted cover. Agreement lines indicate the same
  team, not settlement of the saved wagers.
  Current bookmaker snapshots are selectable when the subscriber Gametime endpoint still
  has the contest; the most recent current quote is selected by default. Saved quotes are
  also selectable and are used as fallback when current quotes are unavailable. Diagram
  picks respond to the selected quote, but saved scenario results and net amounts always use
  the original frozen selections and quotes. Pending results are not counted as profit.
  The team search filters owned saved plans across pages using their frozen contest
  team names; matching games appear inline in compact form. Existing plan links
  still open a single plan, where team search filters its games without changing totals.

Gametime, Gameplan and Gamehut require an active subscriber account. Every subscriber API call rechecks approval;
revocation/expired authentication clears the client session. Subscriber plans are owned by
`subscriber:<subscriber UUID>`, separate from email-owned analyst plans. Gamehut does not
expose staff replay runs or other users' plans. The legacy analyst dashboard remains separate.

The orchestrator proxies explicit `/subscriber/config`, `/subscriber/me`, `/subscriber/signup`,
`/subscriber/gameday/games[/{game_id}[/odds-history]]`, and `/subscriber/gameplan/...` routes
to Market Intelligence's subscriber endpoints; there is no generic analyst proxy.
Configure `SUBSCRIBER_API_URL` as that service's base URL; set
`SUBSCRIBER_SERVICE_AUTH=true` for a private Cloud Run service and grant the orchestrator service
account Cloud Run invoker access. The proxy uses its own service ID token for Cloud Run and
forwards the browser's Google ID token separately for application verification. Leave the URL
unset to fail closed. Configure the Google OAuth client with the frontend's actual browser origin.
Production also requires the manual subscriber database migration and grants described in the
Market Intelligence README. Do not expose service-account keys to the browser.

## Public PlayerIntel

`/playerintel` is a public React screen; it does not require Google sign-in or the
CFB access code. It uses the same theme tokens, card styling, controls, error/retry
components and shared layout as Gametime. Player/team/status filters query the
server, with 25 reports per page. Source citations and observed times remain in
each card. Approval, confidence, claim, publication-time, unresolved-game, conflict
and stale-report caveats appear only in the bottom **Notes and source limitations**
section, with numbered links from each report and links back.

The browser calls `/api/playerintel/injuries`. The orchestrator exposes only that
fixed GET proxy, forwarding filters/pagination to `/api/v1/playerintel/injuries`.
Set `PLAYERINTEL_API_URL` on the orchestrator to the PlayerIntel service or split
gateway base URL, **not the default MI monolith**, which does not include this
profile. The existing `SUBSCRIBER_SERVICE_AUTH` switch also controls service-to-service
Cloud Run authentication for this endpoint; the token audience is the PlayerIntel
upstream URL. No browser user token is forwarded for public reads. An unset
upstream or service outage returns an explicit 503, not an empty list.

For local development with the split gateway, use
`PLAYERINTEL_API_URL=http://host.docker.internal:18080` for a Docker Desktop
orchestrator, or `http://127.0.0.1:18080` for a host process, with
`SUBSCRIBER_SERVICE_AUTH=false`. Vite's normal `/api` proxy remains unchanged.
Set `PLAYERINTEL_FRONTEND_URL=http://localhost:3000/playerintel` on the MI
PlayerIntel service so its old standalone page URL redirects to the React app.
Use the deployed frontend's absolute URL outside local development.

### askDilzafer

Approved subscribers can choose an upcoming game on PlayerIntel or open askDilzafer
on an upcoming Gametime card. The PlayerIntel chat card is hidden while signed out;
injury reports remain public. Both use the same React chat widget, cite player-news
snippets, preserve up to three prior exchanges for follow-ups, and keep warnings
in a collapsed Disclaimer footnote. On PlayerIntel, chat warnings appear in the page
footnote; on Gametime they remain in the chat's Disclaimer. The main tab headers identify Mike, Liwei and Dilzafer
alongside the title, and Pavlos and Raima alongside the subtitle. On Gametime the chat appears beneath the
moneyline and spread charts in both compact and expanded cards. Each chat question invokes the GameIntel
betting coach and combines its output with Liwei's forecast, an observed Pavlos
bookmaker quote, and cited PlayerIntel news. Gametime uses its selected bookmaker;
PlayerIntel uses the latest eligible quote. GameIntel's team/date match is unverified,
and its coach may use a different sportsbook quote. News is not a numerical model
adjustment. The comparison is educational, not a recommendation to wager, and consumes
the same subscriber question budget and paid model resources. Markdown tables in
answers and coach output are scrollable on narrow screens. The comparison has a
2,000-token output limit; if either model call reaches its limit, an error is shown
instead of an incomplete answer. Retrying consumes another question and model call.
Started games are not eligible. It uses no playoff classification.

The legacy-compatible endpoint `/api/subscriber/askmike` uses the existing subscriber token flow but targets
`PLAYERINTEL_API_URL`, not the core subscriber upstream. The server rechecks
approval and game eligibility, restricts Vertex retrieval to current matching
PlayerIntel files, and enforces 20 questions/hour/subscriber across replicas.
Unavailable configuration produces an explicit error/retry state; absent cited
evidence produces an insufficient-evidence answer. No report is invented to fill
a missing source. This does not claim model-generated answers are independently
verified. See [RAG activation and limitations](../../market-intelligence/deploy/split/PLAYERINTEL.md#askdilzafer-upcoming-game-subscriber-only-rag-chat).

## Run it

With the backend running (`docker compose up -d` from `cfb-predictor/`):

```bash
npm install
npm run dev          # http://localhost:3000
```

Or the whole app, frontend included: `docker compose up --build -d`, then open http://localhost:3000.

## Check it

```bash
npm run lint         # ESLint
npm run typecheck    # TypeScript
npm test             # Vitest + Testing Library (the API is faked)
npm run coverage     # the same, with a coverage report in coverage/
```
