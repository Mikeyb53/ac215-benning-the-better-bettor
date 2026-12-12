import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { Agreement, CompactAgreement } from "./Agreement";

it("renders compact circles with only agreeing picks connected", () => {
  const { rerender } = render(<CompactAgreement title="Moneyline" home="Home" away="Away"
    picks={{ GI: "home", MI: "home", BM: "away" }} statuses={{}} />);
  const diagram = screen.getByRole("img", { name: "Moneyline: 1 agreement edges" });
  expect(diagram.querySelectorAll("circle")).toHaveLength(3);
  expect(diagram.querySelectorAll("line")).toHaveLength(1);
  expect(diagram).toHaveAccessibleDescription("Mike: Home. Liwei: Home. Pavlos: Away.");
  rerender(<CompactAgreement title="Moneyline" home="Home" away="Away"
    picks={{ GI: "home", MI: null, BM: "home" }} statuses={{}} />);
  const across = screen.getByRole("img", { name: "Moneyline: 1 agreement edges" });
  expect(across.querySelector("path")).toHaveAttribute("d", "M350 40 Q210 -5 70 40");
  rerender(<CompactAgreement title="Moneyline" home="Home" away="Away"
    picks={{ GI: "home", MI: "home", BM: "home" }} statuses={{}} />);
  expect(screen.getByRole("img", { name: "Moneyline: 3 agreement edges" }).querySelectorAll("line, path")).toHaveLength(3);
  rerender(<CompactAgreement title="Moneyline" home="Home" away="Away"
    picks={{ GI: null, MI: null, BM: null }} statuses={{ GI: "Loading", MI: "Analysis failed" }} />);
  expect(screen.getByRole("img", { name: "Moneyline: 0 agreement edges" }))
    .toHaveAccessibleDescription("Mike: Loading. Liwei: Analysis failed. Pavlos: Undecided.");
});

it("keeps compact bars in separate columns and animates only agreement edges in either mode", () => {
  const props = { title: "Moneyline", home: "Home", away: "Away",
    picks: { GI: "home", MI: "away", BM: "home" } as const,
    probabilities: {
      GI: { kind: "outcomes", values: { away: 0.4, home: 0.6, push: 0 } } as const,
      MI: { kind: "loading" } as const,
      BM: { kind: "outcomes", values: { away: 0.3, home: 0.7, push: 0 } } as const,
    } };
  const { rerender } = render(<CompactAgreement {...props} statuses={{}} animate />);
  const diagram = screen.getByRole("img", { name: "Moneyline: 1 agreement edges" });
  expect(diagram).toHaveAccessibleDescription(/Mike: Home, Away 40%, Home 60%/);
  expect(diagram).toHaveAccessibleDescription(/Liwei: Away, probability loading/);
  expect(diagram.querySelector("path.agreement-edge-animated")).toBeInTheDocument();
  const rects = Array.from(diagram.querySelectorAll("rect[height='15']"));
  expect(rects.some((rect) => rect.getAttribute("x") === "14")).toBe(true);
  expect(rects.some((rect) => rect.getAttribute("x") === "294")).toBe(true);
  expect(within(diagram).getByText("Loading")).toBeInTheDocument();
  rerender(<CompactAgreement {...props} statuses={{}} animate={false} />);
  expect(screen.getByRole("img").querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
  rerender(<Agreement {...props} values={{ GI: [], MI: [], BM: [] }} animate />);
  expect(screen.getByRole("img").querySelectorAll("line.agreement-edge-animated")).toHaveLength(1);
  rerender(<Agreement {...props} values={{ GI: [], MI: [], BM: [] }} animate={false} />);
  expect(screen.getByRole("img").querySelectorAll(".agreement-edge-animated")).toHaveLength(0);
});

it("shows ordered node values and matching edges accessibly", () => {
  const { rerender } = render(<Agreement title="Spread" home="Home" away="Away"
    picks={{ GI: "home", MI: "home", BM: "away" }}
    homeColors={["#ba0c2f", "#ffffff"]} awayColors={["#00274c", "#ffcb05"]}
    values={{ GI: ["+7.0 / -7.0", "Total: 41.0"], MI: ["— / —", "Total: —"], BM: ["+3 (+105) /", "-3 (-115)"] }} />);
  const diagram = screen.getByRole("img", { name: "Spread: 1 agreement edges" });
  expect(diagram).toHaveAccessibleDescription(/Values are away then home/);
  expect(diagram).toHaveAccessibleDescription(/Mike pick: Home/);
  expect(diagram).toHaveAccessibleDescription(/Mike pick: Home, projected spreads and total: \+7.0 \/ -7.0 Total: 41.0/);
  expect(diagram).toHaveAccessibleDescription(/Pavlos pick: Away/);
  expect(within(diagram).getAllByText("Home")).toHaveLength(2);
  expect(within(diagram).getByText("Away")).toBeInTheDocument();
  expect(diagram).toHaveAccessibleDescription(/bookmaker spread: \+3 \(\+105\) \/ -3 \(-115\)/);
  expect(within(diagram).getByText("+7.0 / -7.0")).toBeInTheDocument();
  expect(within(diagram).getByText("Total: —")).toBeInTheDocument();
  const helmets = diagram.querySelectorAll("g > svg[aria-hidden=true] > svg");
  expect(helmets).toHaveLength(3);
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#ba0c2f");
  expect(helmets[0].querySelector("g")).toHaveAttribute("transform", "translate(64 0) scale(-1 1)");
  expect(helmets[2].querySelector("g > path:first-child")).toHaveAttribute("fill", "#00274c");
  expect(helmets[2].querySelector("g > path:nth-child(2)")).toHaveAttribute("stroke", "#ffcb05");
  for (const text of ["Home", "Away", "+7.0 / -7.0", "Total: 41.0", "— / —", "Total: —", "+3 (+105) /", "-3 (-115)"]) {
    for (const node of within(diagram).getAllByText(text)) {
      expect(node).toHaveAttribute("fill", "var(--color-ink)");
    }
  }
  for (const key of ["Mike", "Liwei", "Pavlos"]) {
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
  expect(within(diagram).getByText("A very long home university name")).toHaveAttribute("textLength", "104");
  expect(diagram).toHaveAccessibleDescription(/Mike pick: Undecided/);
  const helmets = diagram.querySelectorAll("g > svg[aria-hidden=true] > svg");
  expect(helmets).toHaveLength(1);
  expect(helmets[0].querySelector("g > path:first-child")).toHaveAttribute("fill", "#D9CDB9");
});

it("draws all six agreements with a result node and none for an unavailable result", () => {
  const props = { title: "Moneyline", home: "Home", away: "Away", picks: { GI: "home", MI: "home", BM: "home" } as const,
    values: { GI: ["1 / 2"], MI: ["1 / 2"], BM: ["+120 / -140"] } };
  const { rerender } = render(<Agreement {...props} result={{ pick: "home", values: ["1 / 2"] }} />);
  const diagram = screen.getByRole("img", { name: "Moneyline: 6 agreement edges" });
  expect(diagram.querySelectorAll("line")).toHaveLength(6);
  expect(diagram).toHaveAccessibleDescription(/Raima result: Home, 1 \/ 2/);
  expect(within(diagram).getByText("Raima")).toBeInTheDocument();
  rerender(<Agreement {...props} giUnavailable picks={{ GI: null, MI: null, BM: null }}
    result={{ pick: null, label: "Unavailable", values: ["Final unavailable"] }} />);
  expect(screen.getByRole("img", { name: "Moneyline: 0 agreement edges" })).toHaveAccessibleDescription(/Raima result: Unavailable/);
});

it("renders four compact result nodes with separate probability columns and all matching edges", () => {
  const { rerender } = render(<CompactAgreement title="Moneyline" home="Home" away="Away" statuses={{ GI: "Not saved" }}
    picks={{ GI: "home", MI: "home", BM: "home" }} result={{ pick: "home", values: ["21 / 24"] }}
    probabilities={{ GI: { kind: "unavailable" }, MI: { kind: "unavailable" },
      BM: { kind: "outcomes", values: { away: 0.4, home: 0.6, push: 0 } } }} animate />);
  const diagram = screen.getByRole("img", { name: "Moneyline: 6 agreement edges" });
  expect(diagram.querySelectorAll("circle")).toHaveLength(4);
  expect(diagram.querySelectorAll(".agreement-edge-animated")).toHaveLength(6);
  expect(diagram).toHaveAccessibleDescription(/Raima: Home, 21 \/ 24/);
  expect(diagram.querySelector("rect[x='294'][height='15']")).toBeInTheDocument();
  rerender(<CompactAgreement title="Moneyline" home="Home" away="Away" statuses={{}}
    picks={{ GI: null, MI: null, BM: null }} result={{ pick: null, label: "Tie", values: ["21 / 21"] }} />);
  expect(screen.getByRole("img", { name: "Moneyline: 0 agreement edges" })).toHaveAccessibleDescription(/Raima: Tie, 21 \/ 21/);
});

it.each([
  ["away", 0.55, "Away covers 55%, not cover 45%"],
  ["home", 0.585, "Home covers 59%, not cover 41%"],
  ["away", 0, "Away covers 0%, not cover 100%"],
  ["home", 1, "Home covers 100%, not cover 0%"],
] as const)("shows GI %s cover and its complement", (side, probability, description) => {
  render(<Agreement title="Spread" home="Home" away="Away" picks={{ GI: side, MI: null, BM: null }}
    values={{ GI: ["+3 / -3"], MI: ["Unavailable"], BM: ["Unavailable"] }}
    probabilities={{ GI: { kind: "partial", side, probability }, MI: { kind: "unavailable" }, BM: { kind: "unavailable" } }} />);
  const diagram = screen.getByRole("img", { name: "Spread: 0 agreement edges" });
  expect(diagram).toHaveAccessibleDescription(expect.stringContaining(`${description} (includes possible push)`));
  if ((1 - probability) * 112 >= 10) {
    expect(within(diagram).getByText(`${100 - Math.round(probability * 100)}%`)).toBeInTheDocument();
  }
});

it.each(["home", "away"] as const)("colors the approximate %s complement as the opponent in both layouts", (side) => {
 const props = {
   title: "Spread", home: "Home", away: "Away",
   homeColors: ["#ffffff", "#000000"] as [string, string], awayColors: ["#00274c", "#ffffff"] as [string, string],
   picks: { GI: side, MI: null, BM: null },
   probabilities: { GI: { kind: "partial", side, probability: 0.6, continuousApproximation: true },
     MI: { kind: "unavailable" }, BM: { kind: "unavailable" } },
 } as const;
 const { rerender } = render(<CompactAgreement {...props} statuses={{}} />);
 const check = () => {
   const diagram = screen.getByRole("img", { name: "Spread: 0 agreement edges" });
   const complement = within(diagram).getByText("40%");
   expect(complement.parentElement?.querySelector("rect")).toHaveAttribute("fill", side === "home" ? "#00274c" : "#ffffff");
   expect(complement).toHaveAttribute("fill", side === "home" ? "#ffffff" : "#000000");
   expect(diagram).toHaveAccessibleDescription(/continuous approximation; pushes not modeled/);
 };
 check();
 rerender(<Agreement {...props} values={{ GI: [], MI: [], BM: [] }} />);
 check();
 rerender(<Agreement {...props} values={{ GI: [], MI: [], BM: [] }}
   probabilities={{ ...props.probabilities, GI: { kind: "partial", side, probability: 0.6 } }} />);
 expect(within(screen.getByRole("img")).getByText("40%").parentElement?.querySelector("rect"))
   .toHaveAttribute("fill", "var(--color-field)");
});
