import { useId } from "react";
import type { Comparison, Side } from "../gametimeComparison";

const points = { GI: [160, 45], MI: [80, 158], BM: [240, 158] } as const;
const pairs = [["GI", "MI"], ["MI", "BM"], ["BM", "GI"]] as const;
const fills = { GI: "var(--color-crimson-tint)", MI: "var(--color-cream)", BM: "var(--color-chip)" } as const;

function fittedText(value: string, maxLength = 18, width = 138) {
  return value.length > maxLength ? { textLength: width, lengthAdjust: "spacingAndGlyphs" as const } : {};
}

export function Agreement({ title, picks, home, away, values }: {
  title: string; picks: Comparison; home: string; away: string;
  values: Record<keyof Comparison, string[]>;
}) {
  const descriptionId = useId();
  const label = (choice: Side | null) => choice === "home" ? home : choice === "away" ? away : "Undecided";
  return <section aria-label={`${title} comparison`} className="rounded-xl border border-line bg-panel p-3">
    <h3 className="font-semibold">{title}</h3>
    <svg viewBox="0 0 320 208" className="mx-auto w-full max-w-sm" role="img"
      aria-label={`${title}: ${pairs.filter(([a, b]) => picks[a] && picks[a] === picks[b]).length} agreement edges`}
      aria-describedby={descriptionId}>
      <desc id={descriptionId}>Values are away then home. GI pick: {label(picks.GI)}, {title === "Spread" ? "projected spreads and total" : "projected scores"}: {values.GI.join(" ")}. MI pick: {label(picks.MI)}, {title === "Spread" ? "projected spreads and total" : "projected scores"}: {values.MI.join(" ")}. BM pick: {label(picks.BM)}, bookmaker {title.toLowerCase()}: {values.BM.join(" ")}.</desc>
      {pairs.map(([a, b]) => picks[a] && picks[a] === picks[b] &&
        <line key={`${a}-${b}`} x1={points[a][0]} y1={points[a][1]} x2={points[b][0]} y2={points[b][1]} stroke="currentColor" strokeWidth="2" />)}
      {(Object.keys(points) as (keyof Comparison)[]).map((key) => <g key={key}>
        <title>{key}: {label(picks[key])} · {values[key].join(" ")}</title>
        <rect x={points[key][0] - 75} y={points[key][1] - 40} width="150" height="80" rx="14" fill={fills[key]} stroke="currentColor" strokeWidth="1.5" />
        <text x={points[key][0]} y={points[key][1] - 19} textAnchor="middle" fontSize="13" fontWeight="600" fill="var(--color-ink)"
          {...fittedText(label(picks[key]))}>{label(picks[key])}</text>
        {values[key].map((value, index) => <text key={index} x={points[key][0] - (index === 1 ? 10 : 0)} y={points[key][1] + 1 + index * 19}
          textAnchor="middle" fontSize="14" fontWeight="bold" fill="var(--color-ink)" {...(index === 1 ? fittedText(value, 14, 110) : fittedText(value))}>{value}</text>)}
        <circle cx={points[key][0] + 59} cy={points[key][1] + 25} r="12" fill="var(--color-crimson)" />
        <text x={points[key][0] + 59} y={points[key][1] + 29} textAnchor="middle" fontSize="10" fontWeight="bold" fill="var(--color-on-crimson)">{key}</text>
      </g>)}
    </svg>
  </section>;
}
