// Light or dark. index.html applies the saved choice (or the system setting) before the first
// paint; the header toggle saves a choice, and without one the page follows the system setting.
export type Theme = "light" | "dark";

export const THEME_KEY = "bettor-theme";

/** The visitor's saved choice, or null to follow the system. Storage can be blocked: then there's no choice. */
export function savedTheme(): Theme | null {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

export function systemTheme(): Theme {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
}

/** Applies the theme and remembers it for the next visit. */
export function chooseTheme(theme: Theme) {
  applyTheme(theme);
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Private window or blocked storage: the choice lasts for this page only.
  }
}

/** Follows changes to the system setting while no choice is saved. Returns the unsubscribe. */
export function followSystem(onChange: (t: Theme) => void): () => void {
  const query = window.matchMedia?.("(prefers-color-scheme: dark)");
  if (!query) return () => {};
  const listener = () => {
    if (savedTheme()) return;
    applyTheme(systemTheme());
    onChange(systemTheme());
  };
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}
