import type { NodeProbabilities, NodeProbability } from "../comparisonProbabilities";
import { comparisonLabels } from "../comparisonLabels";

function description(value: NodeProbability, away: string, home: string) {
  if (value.kind === "loading" || value.kind === "unavailable") return value.kind;
  if (value.kind === "partial") {
    const cover = Math.round(value.probability * 100);
    return `${value.side === "away" ? away : home} covers ${cover}%, not cover ${100 - cover}% (${value.continuousApproximation ? "continuous approximation; pushes not modeled" : "includes possible push"})`;
  }
  const { values } = value;
  return `${away} ${Math.round(values.away * 100)}%, ${home} ${Math.round(values.home * 100)}%, push ${Math.round(values.push * 100)}%${value.conditionalOnNoPush ? ", conditional on no push" : ""}`;
}

function Bar({ label, value, away, home, awayColor, homeColor }: {
  label: string; value: NodeProbability; away: string; home: string; awayColor: string; homeColor: string;
}) {
  const segments = value.kind === "outcomes"
    ? [{ amount: value.values.away, color: awayColor }, { amount: value.values.home, color: homeColor },
      { amount: value.values.push, color: "var(--color-field)" }]
    : value.kind === "partial"
      ? value.side === "away"
        ? [{ amount: value.probability, color: awayColor }, { amount: 1 - value.probability, color: value.continuousApproximation ? homeColor : "var(--color-field)", complement: true }]
        : [{ amount: 1 - value.probability, color: value.continuousApproximation ? awayColor : "var(--color-field)", complement: true }, { amount: value.probability, color: homeColor }]
      : [];
  let offset = 0;
  return <div className="flex items-center gap-2" role="group" aria-label={`${label}: ${description(value, away, home)}`}>
    <span className="w-12 shrink-0 text-xs font-bold">{label}</span>
    {segments.length ? <svg viewBox="0 0 400 24" preserveAspectRatio="none" className="h-6 min-w-0 flex-1" aria-hidden="true">
      {segments.map((segment, index) => {
        const width = segment.amount * 400;
        const left = offset;
        offset += width;
        const percent = segment.complement && value.kind === "partial"
          ? 100 - Math.round(value.probability * 100) : Math.round(segment.amount * 100);
        return <g key={index}>
          <rect x={left} width={width} height="24" fill={segment.color} />
          {width >= 14 && <text x={left + width / 2} y="17" textAnchor="middle" fontSize="14" fontWeight="bold"
            fill="white" stroke="#000" strokeWidth="2.5" paintOrder="stroke"
            {...(width < 32 ? { textLength: width - 2, lengthAdjust: "spacingAndGlyphs" as const } : {})}>{percent}%</text>}
        </g>;
      })}
      <rect width="400" height="24" fill="none" stroke="var(--color-ink)" />
    </svg> : <span className="text-xs text-muted">{value.kind === "loading" ? "Loading" : "Unavailable"}</span>}
  </div>;
}

export function WinProbabilityBars({ title, away, home, probabilities, awayColor, homeColor }: {
  title: string; away: string; home: string; probabilities: NodeProbabilities;
  awayColor?: string | null; homeColor?: string | null;
}) {
  const color = (value: string | null | undefined, fallback: string) =>
    value && /^#[\da-f]{6}$/i.test(value) ? value : fallback;
  return <div className="space-y-1" role="group" aria-label={`${title} probabilities`}>
    {(["GI", "MI", "BM"] as const).filter((key) => probabilities[key].kind !== "unavailable")
      .map((key) => <Bar key={key} label={comparisonLabels[key]} value={probabilities[key]}
        away={away} home={home} awayColor={color(awayColor, "#a51c30")} homeColor={color(homeColor, "#1d4ed8")} />)}
  </div>;
}
