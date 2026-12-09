import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { WinProbabilityBars } from "./WinProbabilityBars";

it("stacks GI, MI and BM bars with in-bar percentages and accessible push outcomes", () => {
  const { container } = render(<WinProbabilityBars title="Spread" away="Away" home="Home"
    probabilities={{
      GI: { kind: "partial", side: "home", probability: 0.585 },
      MI: { kind: "outcomes", values: { away: 0.374, home: 0.611, push: 0.015 } },
      BM: { kind: "outcomes", values: { away: 0.421, home: 0.579, push: 0 }, conditionalOnNoPush: true },
    }} awayColor="#00274c" homeColor="#ba0c2f" />);
  const group = screen.getByRole("group", { name: "Spread probabilities" });
  const bars = within(group).getAllByRole("group");
  expect(bars.map((bar) => bar.querySelector("span")?.textContent)).toEqual(["Mike", "Liwei", "Pavlos"]);
  expect(bars[0]).toHaveAccessibleName("Mike: Home covers 59%, not cover 41% (includes possible push)");
  expect(bars[0].querySelectorAll("rect")[0]).toHaveAttribute("fill", "var(--color-field)");
  expect(bars[1]).toHaveAccessibleName("Liwei: Away 37%, Home 61%, push 2%");
  expect(bars[2]).toHaveAccessibleName("Pavlos: Away 42%, Home 58%, push 0%, conditional on no push");
  expect(bars[1].querySelectorAll("rect")[0]).toHaveAttribute("fill", "#00274c");
  expect(bars[1].querySelectorAll("rect")[1]).toHaveAttribute("fill", "#ba0c2f");
  expect(bars[1].querySelector("svg")).toHaveTextContent("37%");
  expect(bars[1].querySelector("svg")).toHaveTextContent("61%");
  expect(container.textContent).not.toContain("Away");
  expect(container.textContent).not.toContain("Home");
});

it.each(["home", "away"] as const)("uses opponent color for the approximate %s complement", (side) => {
  render(<WinProbabilityBars title="Spread" away="Away" home="Home" awayColor="#00274c" homeColor="#ba0c2f"
    probabilities={{ GI: { kind: "partial", side, probability: 0.6, continuousApproximation: true },
      MI: { kind: "unavailable" }, BM: { kind: "unavailable" } }} />);
  const gi = screen.getByRole("group", { name: /Mike: .*covers 60%, not cover 40% \(continuous approximation; pushes not modeled\)/ });
  expect(gi.querySelectorAll("rect")[0]).toHaveAttribute("fill", "#00274c");
  expect(gi.querySelectorAll("rect")[1]).toHaveAttribute("fill", "#ba0c2f");
  expect(gi).toHaveTextContent("40%");
});

it("shows loading but hides unavailable sources without inventing probabilities", () => {
  render(<WinProbabilityBars title="Moneyline" away="Away" home="Home" probabilities={{
    GI: { kind: "unavailable" }, MI: { kind: "loading" },
    BM: { kind: "outcomes", values: { away: 0, home: 1, push: 0 } },
  }} awayColor="invalid" />);
  expect(screen.queryByRole("group", { name: "Mike: unavailable" })).not.toBeInTheDocument();
  expect(screen.getByRole("group", { name: "Liwei: loading" })).toHaveTextContent("Loading");
  expect(screen.getByRole("group", { name: /Pavlos: Away 0%, Home 100%/ })).toHaveTextContent("100%");
});
