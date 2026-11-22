// Stands in for the ETL worker (/slate) and the regression service (/predict_batch) during the
// end-to-end tests, so they need no CFBD key or model file. Everything else is real: the browser
// drives the real frontend, which calls the real orchestrator, which calls this server.
// Usage: node e2e/fake-upstreams.mjs [port]   (default 8101)
import http from "node:http";

const PORT = Number(process.argv[2] ?? 8101);
const DAY = 24 * 60 * 60 * 1000;
const kickoff = (days, hour) => {
  const d = new Date(Date.now() + days * DAY);
  d.setUTCHours(hour, 0, 0, 0);
  return d.toISOString();
};

// Week 12 of 2026, always in the future so a plan can be locked. Spreads are the home team's; the
// app adds 3 points of home field to the predicted margin. Edges of 7+ points are "caution".
// [away, home, home spread, home ML, away ML, predicted home, predicted away]
const MATCHUPS = [
  ["Michigan", "Ohio State", -3.5, -165, 140, 28.0, 24.5],    // margin 6.5 vs 3.5: a 3-point edge, value
  ["Alabama", "Auburn", 5.5, 180, -215, 18.0, 30.0],          // Alabama by 9 vs 5.5: a 3.5-point edge, value
  ["Oregon", "Washington", 4.5, 160, -190, 14.0, 34.0],       // Oregon by 17 vs 4.5: caution
  ["Texas A&M", "Texas", -6.5, -250, 205, 27.0, 23.5],        // margin 6.5 vs 6.5: no bet
];

const games = MATCHUPS.map(([away, home, spread, hml, aml], i) => ({
  game_id: 9001 + i,
  home_team: home,
  away_team: away,
  start_date: kickoff(3, 17 + i),
  neutral_site: false,
  completed: false,
  home_points: null,
  away_points: null,
  odds: { provider: "DraftKings", as_of: new Date().toISOString(), home_spread: spread, home_moneyline: hml, away_moneyline: aml },
}));

const predictions = MATCHUPS.map(([away, home, , , , hs, as]) => ({
  home_team: home, away_team: away, home_score: hs, away_score: as,
  home_range_50: [hs - 6, hs + 6], away_range_50: [as - 6, as + 6],
}));

const send = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
};

http.createServer((req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  if (url.pathname === "/health") return send(res, 200, { status: "ok" });
  if (url.pathname === "/slate") return send(res, 200, { season: 2026, week: 12, games });
  if (url.pathname === "/predict_batch") return send(res, 200, { predictions, skipped: [] });
  send(res, 404, { detail: `The fake upstream doesn't serve ${url.pathname}` });
}).listen(PORT, () => console.log(`fake ETL and regression on http://localhost:${PORT}`));
