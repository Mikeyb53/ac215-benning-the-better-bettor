import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { THEME_KEY, savedTheme } from "../theme";
import { ThemeToggle } from "./ThemeToggle";

// This Node has no usable localStorage, so each test gets an in-memory one.
beforeEach(() => {
  const items = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => items.get(k) ?? null,
    setItem: (k: string, v: string) => void items.set(k, v),
    clear: () => items.clear(),
  });
});

afterEach(() => {
  delete document.documentElement.dataset.theme;
  vi.unstubAllGlobals();
});

describe("ThemeToggle", () => {
  it("switches to dark and back, and remembers the choice", async () => {
    document.documentElement.dataset.theme = "light";
    render(<ThemeToggle />);
    const toggle = screen.getByRole("button", { name: "Dark theme" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");

    await userEvent.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(savedTheme()).toBe("light");
  });

  it("starts from the theme index.html applied", () => {
    document.documentElement.dataset.theme = "dark";
    render(<ThemeToggle />);
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true");
  });

  it("follows the system setting until a choice is saved", () => {
    let fire = () => {};
    let dark = false;
    vi.stubGlobal("matchMedia", () => ({
      get matches() { return dark; },
      addEventListener: (_: string, f: () => void) => { fire = f; },
      removeEventListener: () => {},
    }));
    document.documentElement.dataset.theme = "light";
    render(<ThemeToggle />);
    dark = true;
    fire();
    expect(document.documentElement.dataset.theme).toBe("dark");
    localStorage.setItem(THEME_KEY, "light");
    dark = false;
    fire();
    expect(document.documentElement.dataset.theme).toBe("dark");    // a saved choice wins
  });

  it("ignores a saved value it doesn't know", () => {
    localStorage.setItem(THEME_KEY, "sepia");
    expect(savedTheme()).toBeNull();
  });
});
