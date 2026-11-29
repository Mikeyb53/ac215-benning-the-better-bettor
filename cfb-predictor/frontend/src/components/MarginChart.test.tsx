import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { marginDomain, marginTicks } from "../cards";
import { MarginChart } from "./MarginChart";

describe("MarginChart", () => {
  it("labels each side with the model's win chance and marks the prediction and the line", () => {
    const { container } = render(<MarginChart home="Ohio State" away="Michigan" margin={6.3} sd={17.05}
      homeSpread={-3.5} homeWinProb={0.645} />);
    const exactly = (text: string) => (_: string, el: Element | null) => el?.tagName === "SPAN" && el.textContent === text;
    expect(screen.getByText(exactly("Ohio State wins 65%"))).toBeInTheDocument();
    expect(screen.getByText(exactly("Michigan wins 36%"))).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName(
      "Predicted margin: Ohio State by 6.3. Ohio State wins 65% of the time, Michigan 36%.");
    expect(screen.getByText(/The line \(Ohio State −3.5\)/)).toBeInTheDocument();
    expect(screen.getByText("Even")).toBeInTheDocument();
    // The line sits at a 3.5-point home margin, left of the model's 6.3
    const at = (mark: string) => Number(container.querySelector(`[data-mark=${mark}]`)?.getAttribute("x1"));
    expect(at("line")).toBeLessThan(at("model"));
  });

  it("names the away team when it's favored, and skips the line when there is none", () => {
    const { container } = render(<MarginChart home="Navy" away="Army" margin={-4} sd={15} homeSpread={null} homeWinProb={0.39} />);
    expect(screen.getByRole("img")).toHaveAccessibleName("Predicted margin: Army by 4.0. Navy wins 39% of the time, Army 61%.");
    expect(container.querySelector("[data-mark=line]")).toBeNull();
    expect(screen.queryByText(/The line/)).toBeNull();
  });

  it("spans the curve and always shows zero and the line", () => {
    expect(marginDomain(6, 15, -3)).toEqual([-31.5, 43.5]);
    expect(marginDomain(30, 5, 0)).toEqual([-7, 42.5]);         // zero widens a lopsided game's range
    expect(marginTicks(-30, 15)).toEqual([-28, -14, 0, 14]);
  });
});
