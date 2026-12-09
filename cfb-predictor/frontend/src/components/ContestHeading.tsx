import type { Game } from "../api";
import type { Contest } from "../subscriberApi";
import { Helmet } from "./Brand";

export function ContestHeading({ game, gameintel, awayColors, homeColors }: {
  game: Contest; gameintel?: Game; awayColors?: [string, string]; homeColors?: [string, string];
}) {
  const away = awayColors ?? gameintel?.away_colors;
  const home = homeColors ?? gameintel?.home_colors;
  return <>
    <span className="inline-flex items-center gap-1">
      <Helmet shell={away?.[0]} stripe={away?.[1]} />
      {gameintel?.away_team ?? game.away_team}
    </span>
    <span>at</span>
    <span className="inline-flex items-center gap-1">
      <Helmet shell={home?.[0]} stripe={home?.[1]} mirror />
      {gameintel?.home_team ?? game.home_team}
    </span>
  </>;
}
