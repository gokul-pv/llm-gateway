/** Light or dark. The page follows the system until somebody chooses the other one. */

import { useSyncExternalStore } from "react";

type Theme = "light" | "dark";

const systemDark = matchMedia("(prefers-color-scheme: dark)");
const root = document.documentElement;
const listeners = new Set<() => void>();

function listen(listener: () => void) {
  listeners.add(listener);
  systemDark.addEventListener("change", listener);
  return () => {
    listeners.delete(listener);
    systemDark.removeEventListener("change", listener);
  };
}

const system = (): Theme => (systemDark.matches ? "dark" : "light");
// public/theme.js puts an earlier choice there before the page is drawn.
const current = () => (root.dataset.theme as Theme | undefined) ?? system();

export function useTheme(): Theme {
  return useSyncExternalStore(listen, current);
}

/** Back to what the system says means: follow the system again, and store nothing. */
function choose(theme: Theme) {
  const same = theme === system();
  if (same) delete root.dataset.theme;
  else root.dataset.theme = theme;
  try {
    if (same) localStorage.removeItem("theme");
    else localStorage.setItem("theme", theme);
  } catch {
    // Then the choice holds until the page is closed.
  }
  for (const listener of listeners) listener();
}

const SUN =
  "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4";
const MOON = "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5";

export function ThemeButton() {
  const other = useTheme() === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      className="round"
      title={`Use the ${other} theme`}
      aria-label={`Use the ${other} theme`}
      onClick={() => choose(other)}
    >
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" aria-hidden="true">
        <path strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" d={other === "light" ? SUN : MOON} />
      </svg>
    </button>
  );
}
