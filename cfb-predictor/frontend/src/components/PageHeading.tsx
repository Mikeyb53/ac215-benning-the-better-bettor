import type { ReactNode } from "react";

export function PageHeading({ eyebrow, title, subtitle }: {
  eyebrow?: string; title: ReactNode; subtitle: ReactNode;
}) {
  return <div>
    {eyebrow && <span className="text-sm font-semibold text-crimson">{eyebrow}</span>}
    <div className="flex flex-wrap items-baseline gap-x-4">
      <h1 className="m-0 mt-1 text-[32px] font-bold tracking-tight">{title}</h1>
      <span className="ml-auto text-right text-sm text-muted">Mike - GameIntel · Liwei - MarketIntel · Dilzafer - NewsAggregator</span>
    </div>
    <div className="flex flex-wrap items-baseline gap-x-4 text-sm text-muted">
      <span>{subtitle}</span>
      <span className="ml-auto text-right">Pavlos - BookMaker · Raima - GameResult</span>
    </div>
  </div>;
}
