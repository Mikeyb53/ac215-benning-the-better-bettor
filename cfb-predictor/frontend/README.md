# Better Bettor frontend

The web app: React + TypeScript, built with Vite and styled with Tailwind CSS. It talks only to the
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
