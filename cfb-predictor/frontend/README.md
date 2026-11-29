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

Gametime, Gameplan and Gamehut share Gameintel's crimson/cream React shell and navigation:

- `/gametime` (`/gameday` redirects here): scheduled and recently started canonical games, Market Intelligence and current-week Gameintel score
  forecasts, and the most recently observed eligible bookmaker snapshot on each card. Scores
  from the two models are not interchangeable. Gameintel requires its existing access code;
  each Gameintel team name must appear in the corresponding oriented market team name,
  ignoring case and extra whitespace. Only unique matches within one UTC day are shown.
  These are unverified substring matches, not confirmed identities; names that differ
  otherwise, ambiguous matches and games outside the current-week slate are unavailable.
  The expanded analysis displays the matched Gameintel matchup for comparison.
  Upcoming and Started tabs separate games by the feed's status; Upcoming is selected
  by default. Search filters the selected tab across both team names within the first
  100 eligible games returned by the feed. Switching tabs preserves the search and resets
  pagination; cards load in pages of 10 with at most two analysis requests in flight per page. Kickoff
  uses the latest observed source schedule in the browser's local timezone, falling back
  to the conservative cutoff when no observation is available. The source-reported time
  is not independently verified; conflicting times are not shown on the card. A started label
  means the source-reported kickoff has passed, not confirmation of live status; games
  remain visible for six hours unless an unambiguous final score is available. Current
  analysis after the conservative cutoff is not a frozen pregame forecast, and displayed
  odds are pregame observations, not live or executable prices.
  Stacked Moneyline and Spread comparison panels appear on each card, with a shared
  bookmaker selector and no separate projected-scores panel. Each node shows its pick
  using the matched Gameintel team name, or the market team name if no match is available;
  ties and unavailable picks are undecided. Moneyline nodes show GI and MI projected
  scores; Spread nodes show each model's projected away/home spreads (opponent score
  minus own score) and projected total score. A missing model score makes both
  spreads and the total unavailable. BM nodes show the selected bookmaker's
  moneyline prices or spread lines and prices. Numeric pairs always follow away/home
  order; a dash means unavailable.
  Open "View analysis" for analysis,
  quote observation details and historical bookmaker charts in place.
  GI (Gameintel) and MI (Market Intelligence) moneyline selections use their predicted scores; BM uses the selected book's
  moneyline favorite. Spread selections compare the score margins against that same book's
  home spread, while BM denotes the spread favorite. Lines connect agreeing nodes; ties,
  pushes and unavailable data have no selection. The bookmaker defaults to the latest
  observation and can be changed. Historical charts show loaded bookmaker snapshots and
  raw implied probabilities including vig, not validated model probabilities. History is
  paged, and a visible warning appears if the API's offset bound is reached. Dashed
  reference lines show current GI and MI probabilities, not historical model forecasts.
  GI is uncalibrated; its spread estimate includes market blending and is shown only when
  its original line equals the selected book's line. MI is a research-only empirical
  margin-residual estimate, not a validated or calibrated probability. It requires a current
  forecast and at least 100 chronological calibration games; spread estimates use the
  selected book's current spread. Push probability is excluded from plotted side lines.
- `/gameplan`: filter by team/market, preview latest snapshots, select eligible $1 paper
  scenarios and save an immutable, named plan. Conditional payouts are not statistical EV.
- `/gamehut`: list only your own saved plans and read current actual results against their
  frozen quotes/predictions. Pending results are not counted as profit.

The screens require an active subscriber account. Every API call rechecks approval;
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
