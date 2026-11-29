import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { Agreement } from "./Agreement";

it("shows ordered node values and matching edges accessibly", () => {
  const { rerender } = render(<Agreement title="Spread" home="Home" away="Away"
    picks={{ GI: "home", MI: "home", BM: "away" }}
    values={{ GI: ["+7.0 / -7.0", "Total: 41.0"], MI: ["— / —", "Total: —"], BM: ["+3 (+105) /", "-3 (-115)"] }} />);
  const diagram = screen.getByRole("img", { name: "Spread: 1 agreement edges" });
  expect(diagram).toHaveAccessibleDescription(/Values are away then home/);
  expect(diagram).toHaveAccessibleDescription(/GI pick: Home/);
  expect(diagram).toHaveAccessibleDescription(/GI pick: Home, projected spreads and total: \+7.0 \/ -7.0 Total: 41.0/);
  expect(diagram).toHaveAccessibleDescription(/BM pick: Away/);
  expect(within(diagram).getAllByText("Home")).toHaveLength(2);
  expect(within(diagram).getByText("Away")).toBeInTheDocument();
  expect(diagram).toHaveAccessibleDescription(/bookmaker spread: \+3 \(\+105\) \/ -3 \(-115\)/);
  expect(within(diagram).getByText("+7.0 / -7.0")).toBeInTheDocument();
  expect(within(diagram).getByText("Total: —")).toBeInTheDocument();
  for (const text of ["Home", "Away", "+7.0 / -7.0", "Total: 41.0", "— / —", "Total: —", "+3 (+105) /", "-3 (-115)"]) {
    for (const node of within(diagram).getAllByText(text)) {
      expect(node).toHaveAttribute("fill", "var(--color-ink)");
    }
  }
  for (const key of ["GI", "MI", "BM"]) {
    const badge = within(diagram).getByText(key);
    expect(badge).toHaveAttribute("fill", "var(--color-on-crimson)");
    expect(badge.previousElementSibling).toHaveAttribute("fill", "var(--color-crimson)");
  }
  expect(within(diagram).getByText("+3 (+105) /")).toBeInTheDocument();
  expect(within(diagram).getByText("-3 (-115)")).toBeInTheDocument();
  rerender(<Agreement title="Spread" home="Home" away="Away"
    picks={{ GI: "home", MI: "home", BM: "home" }}
    values={{ GI: ["+7.0 / -7.0", "Total: 41.0"], MI: ["— / —", "Total: —"], BM: ["+4 (—) /", "-4 (—)"] }} />);
  expect(screen.getByRole("img", { name: "Spread: 3 agreement edges" })).toHaveAccessibleDescription(/bookmaker spread: \+4 \(—\) \/ -4 \(—\)/);
});

it("shows undecided picks and fits long names within the node", () => {
  render(<Agreement title="Moneyline" home="A very long home university name" away="Away"
    picks={{ GI: null, MI: "home", BM: null }}
    values={{ GI: ["Unavailable"], MI: ["17 / 24"], BM: ["— / —"] }} />);
  const diagram = screen.getByRole("img", { name: "Moneyline: 0 agreement edges" });
  expect(within(diagram).getAllByText("Undecided")).toHaveLength(2);
  expect(within(diagram).getByText("A very long home university name")).toHaveAttribute("textLength", "138");
  expect(diagram).toHaveAccessibleDescription(/GI pick: Undecided/);
});
