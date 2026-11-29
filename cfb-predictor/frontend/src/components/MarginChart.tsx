// The predicted final margin as one curve: the same normal distribution the betting math uses, so
// the shaded share on each side of zero is exactly the model's win chance shown above it.
import { marginDomain, marginTicks, percent, signed } from "../cards";

type Props = {
  home: string;
  away: string;
  /** Predicted home-minus-away margin, home field included. */
  margin: number;
  /** Standard deviation of the final margin around the prediction (the calibrated MARGIN_SD). */
  sd: number;
  /** The sportsbook's home spread, e.g. −3.5 = home favored by 3.5; null without a line. */
  homeSpread: number | null;
  /** P(home wins), the model alone. */
  homeWinProb: number;
};

const W = 600;
const H = 170;
const PAD = { left: 12, right: 12, top: 12, bottom: 8 };
const STEPS = 120;

export function MarginChart({ home, away, margin, sd, homeSpread, homeWinProb }: Props) {
  const lineAt = homeSpread === null ? null : -homeSpread;   // home covers when the margin beats this
  const [lo, hi] = marginDomain(margin, sd, lineAt);
  const x = (v: number) => PAD.left + ((v - lo) / (hi - lo)) * (W - PAD.left - PAD.right);
  const pdf = (v: number) => Math.exp(-0.5 * ((v - margin) / sd) ** 2);
  const y = (d: number) => H - PAD.bottom - d * (H - PAD.top - PAD.bottom);
  const base = y(0);

  // One filled area per side of zero, so each team's share is its own colour.
  const area = (from: number, to: number) => {
    if (to <= from) return "";
    const pts = Array.from({ length: STEPS + 1 }, (_, i) => from + ((to - from) * i) / STEPS);
    return `M${x(from)},${base} ` + pts.map((v) => `L${x(v).toFixed(1)},${y(pdf(v)).toFixed(1)}`).join(" ") + ` L${x(to)},${base} Z`;
  };
  const curve = Array.from({ length: STEPS * 2 + 1 }, (_, i) => lo + ((hi - lo) * i) / (STEPS * 2))
    .map((v, i) => `${i ? "L" : "M"}${x(v).toFixed(1)},${y(pdf(v)).toFixed(1)}`).join(" ");
  const favored = margin >= 0 ? home : away;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex justify-between gap-4 text-sm">
        <span><span className="mr-1.5 inline-block size-2.5 rounded-sm bg-market" />{away} wins <b>{percent(1 - homeWinProb)}</b></span>
        <span>{home} wins <b className="text-crimson">{percent(homeWinProb)}</b><span className="ml-1.5 inline-block size-2.5 rounded-sm bg-crimson" /></span>
      </div>
      <div>
        <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" role="img"
          aria-label={`Predicted margin: ${Math.abs(margin) < 0.05 ? "even" : `${favored} by ${Math.abs(margin).toFixed(1)}`}. ` +
            `${home} wins ${percent(homeWinProb)} of the time, ${away} ${percent(1 - homeWinProb)}.`}>
          <path d={area(lo, Math.min(0, hi))} fill="var(--color-market)" fillOpacity={0.35} />
          <path d={area(Math.max(0, lo), hi)} fill="var(--color-crimson)" fillOpacity={0.25} />
          <path d={curve} fill="none" stroke="var(--color-ink)" strokeWidth={1.5} />
          <line x1={PAD.left} x2={W - PAD.right} y1={base} y2={base} stroke="var(--color-field)" />
          {marginTicks(lo, hi).map((t) => (
            <line key={t} x1={x(t)} x2={x(t)} y1={base} y2={base + 5} stroke="var(--color-field)" />
          ))}
          <line x1={x(0)} x2={x(0)} y1={PAD.top} y2={base} stroke="var(--color-muted)" strokeWidth={1} />
          {lineAt !== null && (
            <line data-mark="line" x1={x(lineAt)} x2={x(lineAt)} y1={PAD.top} y2={base}
              stroke="var(--color-ink)" strokeWidth={2} strokeDasharray="5 4" />
          )}
          <line data-mark="model" x1={x(margin)} x2={x(margin)} y1={y(1)} y2={base} stroke="var(--color-crimson)" strokeWidth={2.5} />
        </svg>
        {/* Tick labels in HTML, so they stay readable however small the chart is drawn */}
        <div aria-hidden="true" className="relative h-4 text-xs text-muted">
          {marginTicks(lo, hi).map((t) => (
            <span key={t} className="absolute -translate-x-1/2" style={{ left: `${(x(t) / W) * 100}%` }}>
              {t === 0 ? "Even" : Math.abs(t)}
            </span>
          ))}
        </div>
      </div>
      <div className="flex justify-between text-xs text-muted">
        <span>← {away} wins by</span><span>{home} wins by →</span>
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px]">
        <span><span className="mr-1.5 inline-block h-0.5 w-4 bg-crimson align-middle" />Our predicted margin</span>
        {homeSpread !== null && (
          <span><span className="mr-1.5 inline-block w-4 border-t-2 border-dashed border-ink align-middle" />
            The line ({home} {signed(homeSpread)}): {home} covers to the right of it</span>
        )}
      </div>
      <p className="m-0 text-[13px] text-muted">
        How likely each final margin is. Football is noisy: about two games in three finish within {Math.round(sd)} points
        of the prediction. Win chances here are the model alone, before blending with the market.
      </p>
    </div>
  );
}
