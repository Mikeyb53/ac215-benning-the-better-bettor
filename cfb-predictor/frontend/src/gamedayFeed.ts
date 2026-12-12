import type { UpcomingGame } from "./subscriberApi";

type FeedPage = { items: UpcomingGame[]; as_of?: string; next_offset?: number | null; truncated?: boolean };

export async function loadGamedayFeed(request: <T>(path: string) => Promise<T>): Promise<UpcomingGame[]> {
  const items: UpcomingGame[] = [];
  let offset = 0;
  let asOf: string | undefined;
  for (;;) {
    const query = new URLSearchParams({ limit: "100" });
    if (offset) {
      if (!asOf) throw new Error("Game feed did not provide a pagination snapshot.");
      query.set("offset", String(offset));
      query.set("as_of", asOf);
    }
    const data = await request<FeedPage>(`gameday/games?${query}`);
    if (!Array.isArray(data.items)) throw new Error("Game feed returned an invalid game list.");
    items.push(...data.items);
    asOf ??= data.as_of;
    if (data.truncated) throw new Error("Game feed exceeds the pagination limit; not all weeks are available.");
    if (data.next_offset === undefined && data.items.length === 100) {
      throw new Error("Game feed does not support pagination; not all weeks are available.");
    }
    if (data.next_offset == null) return items;
    if (!Number.isInteger(data.next_offset) || data.next_offset <= offset) throw new Error("Game feed returned an invalid next page.");
    offset = data.next_offset;
  }
}
