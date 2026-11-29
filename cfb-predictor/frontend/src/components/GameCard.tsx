import { Link } from "react-router";
import { Helmet } from "./Brand";
import { matchupPath, percent, type GameCardData } from "../cards";

const TAGS = {
  value: { text: "Value", className: "bg-gain-tint text-gain" },
  caution: { text: "Caution: far from market", className: "bg-warn-tint text-warn" },
  none: { text: "No value bet", className: "bg-chip text-muted" },
};

function TeamRow({ name, score, colors }: { name: string; score: number; colors: [string, string] | null }) {
  return (
    <div className="flex items-center gap-3">
      <Helmet shell={colors?.[0]} stripe={colors?.[1]} />
      <span className="flex-1 text-base font-semibold">{name}</span>
      <span className="text-xl font-semibold">{score.toFixed(1)}</span>
    </div>
  );
}

function ChanceBar({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <div className="flex items-center gap-2.5 text-[13px]">
      <span className={`w-14 font-semibold ${label === "Model" ? "text-crimson" : "text-muted"}`}>{label}</span>
      <div className="h-2 flex-1 rounded-full bg-line">
        <div className={`h-2 rounded-full ${color}`} style={{ width: `${Math.round(value * 100)}%` }} />
      </div>
      <span className="w-9 text-right font-bold">{percent(value)}</span>
    </div>
  );
}

type Props = { card: GameCardData; inSlip: boolean; onToggleSlip: (gameId: number) => void };

export function GameCard({ card, inSlip, onToggleSlip }: Props) {
  const tag = TAGS[card.tag];
  return (
    <article aria-label={`${card.away} ${card.neutral ? "vs" : "at"} ${card.home}`}
      className="flex flex-col gap-4 rounded-2xl border border-line bg-card p-5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] text-muted">{card.kickoff}</span>
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${tag.className}`}>{tag.text}</span>
      </div>
      <div className="flex flex-col gap-2.5">
        <TeamRow name={card.away} score={card.awayScore} colors={card.awayColors} />
        <TeamRow name={card.home} score={card.homeScore} colors={card.homeColors} />
        <span className="text-xs text-muted">Predicted score · line {card.lineLabel}</span>
      </div>
      <div className="flex flex-col gap-2 rounded-xl bg-panel p-3">
        <span className="text-[13px] font-semibold">{card.winChance.team} win chance</span>
        <ChanceBar label="Model" value={card.winChance.model} color="bg-crimson" />
        {card.winChance.market !== null && <ChanceBar label="Market" value={card.winChance.market} color="bg-market" />}
      </div>
      {card.bet ? (
        <div className="flex items-baseline justify-between gap-2 text-sm">
          <span><span className="text-muted">Best bet</span> <b>{card.bet.label}</b></span>
          <span className="font-bold text-gain">{percent(card.bet.ev, true)} EV</span>
        </div>
      ) : (
        <p className="m-0 text-sm text-muted">No bet clears our expected-value bar.</p>
      )}
      <div className="flex gap-2">
        <button type="button" disabled={!card.bet} onClick={() => onToggleSlip(card.gameId)} aria-pressed={inSlip}
          className={`flex-1 rounded-[10px] border px-3.5 py-2.5 text-[15px] font-semibold disabled:cursor-not-allowed disabled:opacity-40 ${
            inSlip ? "border-crimson bg-card text-crimson" : "border-crimson bg-crimson text-on-crimson hover:bg-crimson-dark"}`}>
          {inSlip ? "In slip ✓" : "Add to slip"}
        </button>
        <Link to={matchupPath(card.home, card.away)}
          className="flex-1 rounded-[10px] border border-field bg-card px-3.5 py-2.5 text-center text-[15px] font-semibold text-ink no-underline hover:border-ink">
          Details
        </Link>
      </div>
    </article>
  );
}

export function GameCardSkeleton() {
  return (
    <div aria-hidden="true" className="flex animate-pulse flex-col gap-4 rounded-2xl border border-line bg-card p-5">
      <div className="h-4 w-1/3 rounded bg-chip" />
      <div className="h-9 rounded bg-chip" />
      <div className="h-9 rounded bg-chip" />
      <div className="h-20 rounded-xl bg-panel" />
      <div className="h-10 rounded-[10px] bg-chip" />
    </div>
  );
}
