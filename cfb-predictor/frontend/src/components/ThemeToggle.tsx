import { useEffect, useState } from "react";
import { chooseTheme, currentTheme, followSystem } from "../theme";

/** A switch in the header between the light and dark themes. */
export function ThemeToggle() {
  const [theme, setTheme] = useState(currentTheme);
  useEffect(() => followSystem(setTheme), []);
  const dark = theme === "dark";
  return (
    <button type="button" aria-pressed={dark} aria-label="Dark theme" title={dark ? "Switch to light" : "Switch to dark"}
      onClick={() => {
        const next = dark ? "light" : "dark";
        chooseTheme(next);
        setTheme(next);
      }}
      className="flex size-10 items-center justify-center rounded-full border border-line text-muted hover:text-ink">
      {dark ? (
        // Sun: the way back to light
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="4.5" />
          <path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8" />
        </svg>
      ) : (
        // Moon
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" aria-hidden="true">
          <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
        </svg>
      )}
    </button>
  );
}
