import type { Game } from "../api";
import type { Contest } from "../subscriberApi";
import { Helmet } from "./Brand";

export function ContestHeading({ game, gameintel }: { game: Contest; gameintel?: Game }) {
  return <>
    <span className="inline-flex items-center gap-1">
      <Helmet shell={gameintel?.away_colors?.[0]} stripe={gameintel?.away_colors?.[1]} />
      {gameintel?.away_team ?? game.away_team}
    </span>
    <span>at</span>
    <span className="inline-flex items-center gap-1">
      <Helmet shell={gameintel?.home_colors?.[0]} stripe={gameintel?.home_colors?.[1]} mirror />
      {gameintel?.home_team ?? game.home_team}
    </span>
  </>;
}
