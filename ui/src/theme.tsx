// Light and dark themes. The choice is the system's until the user picks one;
// a pick is remembered in this browser. The theme is an attribute on <html>,
// and styles.css defines the tokens for each.

import { useCallback, useEffect, useState } from "react";

import { Icon } from "./components/Icon";

export type Theme = "light" | "dark";

const KEY = "onramp.theme";

function saved(): Theme | null {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null; // storage unavailable: follow the system
  }
}

function systemTheme(): Theme {
  return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
}

/** Set the theme on <html>. Called once before the first render, to avoid a flash. */
// eslint-disable-next-line react-refresh/only-export-components -- the setter belongs with its toggle
export function applyTheme(theme: Theme = saved() ?? systemTheme()): Theme {
  document.documentElement.dataset.theme = theme;
  return theme;
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(() => applyTheme());

  // Follow the system while the user has not chosen.
  useEffect(() => {
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!media?.addEventListener) return;
    const onChange = () => {
      if (saved() === null) setTheme(applyTheme());
    };
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  const toggle = useCallback(() => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // not remembered, still applied
    }
    setTheme(applyTheme(next));
  }, [theme]);

  const other = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      className="icon-button"
      onClick={toggle}
      aria-label={`Switch to ${other} theme`}
      title={`Switch to ${other} theme`}
    >
      <Icon name={theme === "dark" ? "sun" : "moon"} />
    </button>
  );
}
