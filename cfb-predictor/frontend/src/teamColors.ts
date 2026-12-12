export type TeamColors = Record<string, [string, string]>;

const normalize = (name: string) => name.trim().replace(/\s+/g, " ").toLocaleLowerCase("en-US");

export function matchTeamColors(name: string, catalog: TeamColors): [string, string] | undefined {
  const target = normalize(name);
  if (!target) return undefined;
  const exact = Object.entries(catalog).filter(([school]) => normalize(school) === target);
  if (exact.length === 1) return exact[0][1];
  const words = target.split(" ");
  let matches = Object.entries(catalog).map(([school, colors]) => {
    const normalizedSchool = normalize(school);
    return { words: normalizedSchool.split(" "), length: normalizedSchool.length, colors };
  });
  for (const [index, word] of words.entries()) {
    const nextMatches = matches.filter((entry) => entry.words[index] === word);
    if (nextMatches.length === 1) return nextMatches[0].colors;
    if (nextMatches.length === 0) {
      if (index === 0) return undefined;
      return matches.reduce((shortest, entry) => entry.length < shortest.length ? entry : shortest).colors;
    }
    matches = nextMatches;
  }
  return undefined;
}

export function parseTeamColors(data: unknown): TeamColors {
  if (!data || typeof data !== "object" || !("teams" in data)
      || !data.teams || typeof data.teams !== "object" || Array.isArray(data.teams)) {
    throw new Error("Team color catalog has an invalid format.");
  }
  const result: TeamColors = {};
  for (const [name, colors] of Object.entries(data.teams)) {
    if (!name.trim() || !Array.isArray(colors) || colors.length !== 2
        || !colors.every((color) => typeof color === "string" && /^#[\da-f]{6}$/i.test(color))) {
      throw new Error("Team color catalog contains invalid colors.");
    }
    result[name] = [colors[0], colors[1]];
  }
  return result;
}
