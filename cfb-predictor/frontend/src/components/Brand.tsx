// The logo mark and the team helmet: small SVG drawings, so they stay sharp at any size.

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 28 28" aria-hidden="true">
      <rect width="28" height="28" rx="8" fill="#A51C30" />
      <ellipse cx="14" cy="14" rx="10.5" ry="6.5" transform="rotate(-35 14 14)" fill="#F4EFE3" />
      <polyline points="8.5,17 11.5,14.5 14,16 19,10.5" stroke="#A51C30" strokeWidth="2" fill="none"
        strokeLinecap="round" strokeLinejoin="round" />
      <polyline points="16.4,10.4 19,10.5 19.1,13.1" stroke="#A51C30" strokeWidth="2" fill="none"
        strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

type HelmetProps = {
  /** Shell and stripe colours: the team's primary and alternate (from CFBD). Neutral when unknown. */
  shell?: string;
  stripe?: string;
  width?: number;
  /** Face left instead of right (the home team on a matchup page). */
  mirror?: boolean;
};

export function Helmet({ shell = "#D9CDB9", stripe = "#A51C30", width = 44, mirror = false }: HelmetProps) {
  return (
    <svg width={width} height={(width * 52) / 64} viewBox="0 0 64 52" aria-hidden="true">
      <g transform={mirror ? "translate(64 0) scale(-1 1)" : undefined}>
        <path d="M6 30 C6 13 19 4 33 4 C47 4 56 13 57 25 L57 31 L46 31 L43 38 L30 42 L18 42 C10 42 6 37 6 30 Z"
          fill={shell} stroke="#1F1A17" strokeOpacity="0.3" strokeWidth="1.5" />
        <path d="M14 12 C22 5 38 4 50 12" stroke={stripe} strokeWidth="5" fill="none" strokeLinecap="round" />
        <circle cx="28" cy="28" r="3.5" fill="#1F1A17" fillOpacity="0.35" />
        <path d="M57 25 H63 V40 H47 M57 31 H63 M52 31 V40" stroke="#8C8279" strokeWidth="2.6" fill="none"
          strokeLinejoin="round" />
      </g>
    </svg>
  );
}
