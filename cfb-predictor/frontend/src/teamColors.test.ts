import { expect, it } from "vitest";
import { matchTeamColors, parseTeamColors } from "./teamColors";

it("narrows team matches one word at a time until unique", () => {
  const colors = parseTeamColors({ teams: {
    Miami: ["#112233", "#abcdef"], "Miami Ohio": ["#aa0000", "#ffffff"],
    "Ohio State": ["#bb0000", "#eeeeee"], "Ohio University": ["#123456", "#654321"],
    "Georgia Southern": ["#101010", "#fafafa"], "Georgia State": ["#222222", "#dddddd"],
  } });
  expect(matchTeamColors(" OHIO   STATE Buckeyes ", colors)).toEqual(["#bb0000", "#eeeeee"]);
  expect(matchTeamColors("Miami Ohio", colors)).toEqual(["#aa0000", "#ffffff"]);
  expect(matchTeamColors("Miami Ohio RedHawks", colors)).toEqual(["#aa0000", "#ffffff"]);
  expect(matchTeamColors("Georgia Southern Eagles", colors)).toEqual(["#101010", "#fafafa"]);
  expect(matchTeamColors("Miami Dolphins", colors)).toEqual(["#112233", "#abcdef"]);
  expect(matchTeamColors("Miami", colors)).toEqual(["#112233", "#abcdef"]);
  expect(matchTeamColors("Ohio", colors)).toBeUndefined();
  expect(matchTeamColors("Unknown Team", colors)).toBeUndefined();
  expect(matchTeamColors("", colors)).toBeUndefined();
});

it("falls back to the first shortest candidate from the last nonempty filter", () => {
  const colors = parseTeamColors({ teams: {
    "North Carolina State": ["#111111", "#222222"],
    "North Carolina": ["#333333", "#444444"],
    "North Dakota": ["#555555", "#666666"],
  } });
  expect(matchTeamColors("NORTH Carolina Tar Heels", colors)).toEqual(["#333333", "#444444"]);
  const tied = parseTeamColors({ teams: {
    "West Tech": ["#111111", "#222222"],
    "West City": ["#333333", "#444444"],
  } });
  expect(matchTeamColors("West Eagles", tied)).toEqual(["#111111", "#222222"]);
  expect(matchTeamColors("West", tied)).toBeUndefined();
  expect(matchTeamColors("Unknown Eagles", tied)).toBeUndefined();
  expect(matchTeamColors("Unknown Eagles", {})).toBeUndefined();
});

it("returns the sole candidate as soon as the first word identifies it", () => {
  const colors = parseTeamColors({ teams: { "Louisiana Tech": ["#123456", "#abcdef"] } });
  expect(matchTeamColors("Louisiana Bulldogs", colors)).toEqual(["#123456", "#abcdef"]);
  expect(matchTeamColors("Louisianan Bulldogs", colors)).toBeUndefined();
});

it("rejects malformed catalog data rather than fabricating colors", () => {
  expect(() => parseTeamColors({ teams: { School: ["red", "#ffffff"] } })).toThrow(/invalid colors/);
  expect(() => parseTeamColors({ teams: [] })).toThrow(/invalid format/);
});
