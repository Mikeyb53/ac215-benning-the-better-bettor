import { useId } from "react";
import type { Comparison, Side } from "../gametimeComparison";
import type { NodeProbability, NodeProbabilities } from "../comparisonProbabilities";
import { Helmet } from "./Brand";
import { comparisonLabels } from "../comparisonLabels";

const points = { GI: [160, 45], MI: [80, 158], BM: [240, 158] } as const;
const pairs = [["GI", "MI"], ["MI", "BM"], ["BM", "GI"]] as const;
const fills = { GI: "var(--color-crimson-tint)", MI: "var(--color-cream)", BM: "var(--color-chip)" } as const;
type ResultNode = { pick: Side | null; values: string[]; label?: string };

export function CompactAgreement({ title, picks, home, away, statuses, probabilities, homeColors, awayColors, result, animate = false, hideGi = false, hideUnavailable = false }: {
  title: string; picks: Comparison; home: string; away: string;
  statuses: Partial<Record<keyof Comparison, string>>;
  probabilities?: NodeProbabilities; homeColors?: [string, string] | null; awayColors?: [string, string] | null;
  result?: ResultNode;
  animate?: boolean;
  hideGi?: boolean; hideUnavailable?: boolean;
}) {
  const descriptionId = useId();
  const positions: Record<keyof Comparison | "GR", readonly [number, number]> = result
    ? { GI: [70, 85], MI: [210, 85], BM: [350, 85], GR: [490, 85] }
    : { GI: [70, 40], MI: [210, 40], BM: [350, 40], GR: [0, 0] };
  const keys: Array<keyof Comparison | "GR"> = result ? ["GI", "MI", "BM", "GR"] : ["GI", "MI", "BM"];
  if (hideGi) {
    keys.shift();
    positions.MI = [70, 85];
    positions.BM = [280, 85];
    positions.GR = [490, 85];
  }
  const edges: ReadonlyArray<readonly [keyof Comparison | "GR", keyof Comparison | "GR"]> = result
    ? [["GI", "MI"], ["MI", "BM"], ["BM", "GR"], ["GI", "BM"], ["MI", "GR"], ["GI", "GR"]]
    : pairs;
  const selected = (key: keyof Comparison | "GR") => key === "GR" ? result?.pick ?? null : picks[key];
  const description = (key: keyof Comparison | "GR") => (key === "GR" ? result?.label : statuses[key])
    ?? (selected(key) === "home" ? home : selected(key) === "away" ? away : "Undecided");
  const agreeing = edges.filter(([a, b]) => keys.includes(a) && keys.includes(b) && selected(a) !== null && selected(a) === selected(b));
  return <section aria-label={`${title} compact comparison`} className="min-w-0 rounded-xl border border-line bg-panel p-2">
    <h3 className="text-center text-sm font-semibold">{title}</h3>
    <svg viewBox={result ? "0 0 560 160" : "0 0 420 110"} className="mx-auto w-full max-w-md" role="img"
      aria-label={`${title}: ${agreeing.length} agreement edges`} aria-describedby={descriptionId}>
      <desc id={descriptionId}>{keys.map((key) =>
        `${comparisonLabels[key]}: ${description(key)}${key === "GR" ? `, ${result?.values.join(" ")}` : probabilities ? `, ${probabilityDescription(probabilities[key], away, home)}` : ""}.`).join(" ")}</desc>
      {agreeing.map(([a, b]) => result && Math.abs(positions[a][0] - positions[b][0]) > 140
        ? <path key={`${a}-${b}`} d={`M${positions[a][0]} 85 Q${(positions[a][0] + positions[b][0]) / 2} ${Math.abs(positions[a][0] - positions[b][0]) === 420 ? -45 : 5} ${positions[b][0]} 85`}
          fill="none" stroke="currentColor" strokeWidth="2" className={animate ? "agreement-edge-animated" : undefined} />
        : !result && a === "BM" && b === "GI"
        ? <path key={`${a}-${b}`} d="M350 40 Q210 -5 70 40" fill="none" stroke="currentColor" strokeWidth="2"
          className={animate ? "agreement-edge-animated" : undefined} />
        : <line key={`${a}-${b}`} x1={positions[a][0]} y1={positions[a][1]}
          x2={positions[b][0]} y2={positions[b][1]} stroke="currentColor" strokeWidth="2"
          className={animate ? "agreement-edge-animated" : undefined} />)}
      {keys.map((key) => <g key={key}>
        <title>{comparisonLabels[key]}: {description(key)}</title>
        <circle cx={positions[key][0]} cy={positions[key][1]} r="20" fill={key === "GR" ? "var(--color-gain-tint)" : fills[key]} stroke="currentColor" strokeWidth="1.5" />
        <text x={positions[key][0]} y={positions[key][1]} textAnchor="middle" dominantBaseline="central"
          fontSize="10" fontWeight="bold" fill="var(--color-ink)" {...fittedText(comparisonLabels[key], 4, 33)}>{comparisonLabels[key]}</text>
        {probabilities && key !== "GR" && !(hideUnavailable && probabilities[key].kind === "unavailable") && <ProbabilityBar value={probabilities[key]} x={positions[key][0] - 56} y={result ? 123 : 78}
          awayColor={awayColors?.[0]} homeColor={homeColors?.[0]} />}
      </g>)}
    </svg>
  </section>;
}

function fittedText(value: string, maxLength = 18, width = 138) {
  return value.length > maxLength ? { textLength: width, lengthAdjust: "spacingAndGlyphs" as const } : {};
}

function probabilityDescription(value: NodeProbability, away: string, home: string) {
  if (value.kind === "loading") return "probability loading";
  if (value.kind === "unavailable") return "probability unavailable";
  if (value.kind === "partial") return `${value.side === "away" ? away : home} covers ${Math.round(value.probability * 100)}%, not cover ${100 - Math.round(value.probability * 100)}% (${value.continuousApproximation ? "continuous approximation; pushes not modeled" : "includes possible push"})`;
  return `${away} ${Math.round(value.values.away * 100)}%, ${home} ${Math.round(value.values.home * 100)}%${value.conditionalOnNoPush
    ? ", conditional on no push" : `, push ${Math.round(value.values.push * 100)}%`}`;
}

function textColor(color: string | null | undefined, fallback: string) {
  if (!color || !/^#[\da-f]{6}$/i.test(color)) return fallback;
  const channels = [1, 3, 5].map((index) => parseInt(color.slice(index, index + 2), 16) / 255)
    .map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2] > 0.179 ? "#000000" : "#ffffff";
}

function ProbabilityBar({ value, x, y, awayColor, homeColor }: {
  value: NodeProbability; x: number; y: number; awayColor?: string | null; homeColor?: string | null;
}) {
  if (value.kind === "loading" || value.kind === "unavailable") return <text x={x + 56} y={y + 11} textAnchor="middle"
    fontSize="9" fill="var(--color-ink)">{value.kind === "loading" ? "Loading" : "Unavailable"}</text>;
  const away = awayColor && /^#[\da-f]{6}$/i.test(awayColor) ? awayColor : "#a51c30";
  const home = homeColor && /^#[\da-f]{6}$/i.test(homeColor) ? homeColor : "#1d4ed8";
  const segments: { amount: number; fill: string; text: string; label?: string }[] = value.kind === "outcomes"
    ? [{ amount: value.values.away, fill: away, text: textColor(away, "#ffffff") },
       { amount: value.values.home, fill: home, text: textColor(home, "#ffffff") },
       { amount: value.values.push, fill: "var(--color-field)", text: "var(--color-ink)" }]
    : value.side === "away"
      ? [{ amount: value.probability, fill: away, text: textColor(away, "#ffffff") },
         { amount: 1 - value.probability, fill: value.continuousApproximation ? home : "var(--color-field)", text: value.continuousApproximation ? textColor(home, "#ffffff") : "var(--color-ink)", label: `${100 - Math.round(value.probability * 100)}%` }]
      : [{ amount: 1 - value.probability, fill: value.continuousApproximation ? away : "var(--color-field)", text: value.continuousApproximation ? textColor(away, "#ffffff") : "var(--color-ink)", label: `${100 - Math.round(value.probability * 100)}%` },
         { amount: value.probability, fill: home, text: textColor(home, "#ffffff") }];
  let offset = 0;
  return <g aria-hidden="true">
    {segments.map((segment, index) => {
      const width = segment.amount * 112;
      const left = x + offset;
      offset += width;
      const text = segment.label ?? `${Math.round(segment.amount * 100)}%`;
      return <g key={index}>
        <rect x={left} y={y} width={width} height="15" fill={segment.fill} />
        {width >= 10 && <text x={left + width / 2} y={y + 11} textAnchor="middle" fontSize="8"
          fontWeight="bold" fill={segment.text} {...(width < 20 ? { textLength: width - 2, lengthAdjust: "spacingAndGlyphs" as const } : {})}>{text}</text>}
      </g>;
    })}
    <rect x={x} y={y} width="112" height="15" fill="none" stroke="var(--color-ink)" strokeWidth="0.7" />
  </g>;
}

export function Agreement({ title, picks, home, away, values, homeColors, awayColors, result, giUnavailable, probabilities, animate = false, hideGi = false, hideUnavailable = false }: {
  title: string; picks: Comparison; home: string; away: string;
  values: Record<keyof Comparison, string[]>;
  homeColors?: [string, string] | null; awayColors?: [string, string] | null;
  result?: ResultNode;
  giUnavailable?: boolean;
  probabilities?: NodeProbabilities;
  animate?: boolean;
  hideGi?: boolean; hideUnavailable?: boolean;
}) {
  const descriptionId = useId();
  const label = (choice: Side | null) => choice === "home" ? home : choice === "away" ? away : "Undecided";
  const keys: Array<keyof Comparison | "GR"> = result ? ["GI", "MI", "BM", "GR"] : ["GI", "MI", "BM"];
  const positions: Record<keyof Comparison | "GR", readonly [number, number]> = result
    ? { GI: [80, 45], MI: [240, 45], BM: [80, 158], GR: [240, 158] }
    : probabilities ? { GI: [160, 55], MI: [80, 190], BM: [240, 190], GR: [0, 0] }
      : { ...points, GR: [0, 0] };
  if (hideGi) {
    keys.shift();
    positions.MI = [80, 45];
    positions.BM = [240, 45];
    positions.GR = [160, 158];
  }
  const edges: ReadonlyArray<readonly [keyof Comparison | "GR", keyof Comparison | "GR"]> = result
    ? [["GI", "MI"], ["GI", "BM"], ["GI", "GR"], ["MI", "BM"], ["MI", "GR"], ["BM", "GR"]]
    : [...pairs];
  const selected = (key: keyof Comparison | "GR") => key === "GR" ? result?.pick ?? null : picks[key];
  const nodeLabel = (key: keyof Comparison | "GR") => key === "GR" && result?.label
    ? result.label : key === "GI" && giUnavailable ? "Unavailable" : label(selected(key));
  const nodeValues = (key: keyof Comparison | "GR") => key === "GR" ? result?.values ?? [] : values[key];
  return <section aria-label={`${title} comparison`} className="rounded-xl border border-line bg-panel p-3">
    <h3 className="font-semibold">{title}</h3>
    <svg viewBox={probabilities && !result ? "0 0 320 245" : "0 0 320 208"} className="mx-auto w-full max-w-sm" role="img"
      aria-label={`${title}: ${edges.filter(([a, b]) => keys.includes(a) && keys.includes(b) && selected(a) && selected(a) === selected(b)).length} agreement edges`}
      aria-describedby={descriptionId}>
      <desc id={descriptionId}>Values are away then home. {!hideGi && `Mike pick: ${nodeLabel("GI")}, ${title === "Spread" ? "projected spreads and total" : "projected scores"}: ${values.GI.join(" ")}. `}Liwei pick: {nodeLabel("MI")}, {title === "Spread" ? "projected spreads and total" : "projected scores"}: {values.MI.join(" ")}. Pavlos pick: {nodeLabel("BM")}, bookmaker {title.toLowerCase()}: {values.BM.join(" ")}.{result && ` Reima result: ${nodeLabel("GR")}, ${result.values.join(" ")}.`}{probabilities && (hideGi ? ["MI", "BM"] as const : ["GI", "MI", "BM"] as const).map((key) => ` ${comparisonLabels[key]}: ${probabilityDescription(probabilities[key], away, home)}.`)}</desc>
      {edges.map(([a, b]) => keys.includes(a) && keys.includes(b) && selected(a) && selected(a) === selected(b) &&
        <line key={`${a}-${b}`} x1={positions[a][0]} y1={positions[a][1]} x2={positions[b][0]} y2={positions[b][1]} stroke="currentColor" strokeWidth="2"
          className={animate ? "agreement-edge-animated" : undefined} />)}
      {keys.map((key) => <g key={key}>
        <title>{comparisonLabels[key]}: {nodeLabel(key)} · {nodeValues(key).join(" ")}{probabilities && key !== "GR" ? ` · ${probabilityDescription(probabilities[key], away, home)}` : ""}</title>
        <rect x={positions[key][0] - 75} y={positions[key][1] - 40} width="150" height={probabilities && key !== "GR" ? 90 : 80} rx="14" fill={key === "GR" ? "var(--color-gain-tint)" : fills[key]} stroke="currentColor" strokeWidth="1.5" />
        {selected(key) && <svg x={positions[key][0] - 69} y={positions[key][1] - 35} width="25" height="21" viewBox="0 0 25 21" aria-hidden="true">
          <Helmet width={25} mirror={selected(key) === "home"}
            shell={(selected(key) === "home" ? homeColors : awayColors)?.[0]}
            stripe={(selected(key) === "home" ? homeColors : awayColors)?.[1]} />
        </svg>}
        <text x={positions[key][0] + (selected(key) ? 17 : 0)} y={positions[key][1] - 19} textAnchor="middle" fontSize="13" fontWeight="600" fill="var(--color-ink)"
          {...fittedText(nodeLabel(key), selected(key) ? 11 : 18, selected(key) ? 104 : 138)}>{nodeLabel(key)}</text>
        {nodeValues(key).map((value, index) => <text key={index} x={positions[key][0] - (index === 1 ? 10 : 0)} y={positions[key][1] + 1 + index * 19}
          textAnchor="middle" fontSize="14" fontWeight="bold" fill="var(--color-ink)" {...(index === 1 ? fittedText(value, 14, 110) : fittedText(value))}>{value}</text>)}
        {probabilities && key !== "GR" && !(hideUnavailable && probabilities[key].kind === "unavailable") && <ProbabilityBar value={probabilities[key]} x={positions[key][0] - 68}
          y={positions[key][1] + 29} awayColor={awayColors?.[0]} homeColor={homeColors?.[0]} />}
        <circle cx={positions[key][0] + 59} cy={positions[key][1] + (probabilities && key !== "GR" ? 36 : 25)} r="15" fill="var(--color-crimson)" />
        <text x={positions[key][0] + 59} y={positions[key][1] + (probabilities && key !== "GR" ? 39 : 28)} textAnchor="middle" fontSize="8" fontWeight="bold" fill="var(--color-on-crimson)" {...fittedText(comparisonLabels[key], 4, 26)}>{comparisonLabels[key]}</text>
      </g>)}
    </svg>
  </section>;
}
