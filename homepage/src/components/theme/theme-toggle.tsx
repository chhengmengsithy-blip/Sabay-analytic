"use client";

import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { cn } from "@/lib/utils";

type Theme = "light" | "dark";

const STORAGE_KEY = "sabay-theme";

function preferred(): Theme {
  if (typeof window === "undefined") return "dark";
  const stored = window.localStorage.getItem(STORAGE_KEY);
  if (stored === "light" || stored === "dark") return stored;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/**
 * Two-state theme switch.
 *
 * The paint-time script in `layout.tsx` has already set `data-theme`, so this
 * only reads the resolved value on mount and writes it on click. The icon is
 * a CSS cross-fade rather than two mounted icons, so switching costs no layout.
 */
export function ThemeToggle({ className, label = "Switch theme" }: { className?: string; label?: string }) {
  const [theme, setTheme] = useState<Theme>("dark");
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setTheme(preferred());
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem(STORAGE_KEY, theme);
  }, [theme, mounted]);

  // Follow the OS when the visitor has never made a choice.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = (event: MediaQueryListEvent) => {
      if (!window.localStorage.getItem(STORAGE_KEY)) {
        const next: Theme = event.matches ? "light" : "dark";
        setTheme(next);
        document.documentElement.dataset.theme = next;
      }
    };
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);

  return (
    <button
      type="button"
      onClick={() => setTheme((current) => (current === "dark" ? "light" : "dark"))}
      className={cn(
        "theme-toggle group relative grid h-9 w-9 shrink-0 place-items-center rounded-full",
        "border border-[color:var(--line-2)] bg-[color:var(--surface-2)]/60",
        "text-[color:var(--text-3)] transition-colors duration-200",
        "hover:border-[color:var(--accent)]/45 hover:text-[color:var(--text-1)]",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[color:var(--accent)]",
        className,
      )}
      aria-label={`${label} — currently ${theme}`}
      title={theme === "dark" ? "Switch to light" : "Switch to dark"}
      data-theme-state={theme}
    >
      <Sun
        aria-hidden
        className="theme-toggle__sun absolute h-[15px] w-[15px] transition-all duration-300"
      />
      <Moon
        aria-hidden
        className="theme-toggle__moon absolute h-[15px] w-[15px] transition-all duration-300"
      />
    </button>
  );
}

/** Inline script string, injected before paint to prevent a theme flash. */
export const THEME_SCRIPT = `(function(){try{
  var k='${STORAGE_KEY}';
  var s=localStorage.getItem(k);
  var t=(s==='light'||s==='dark')?s:(window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
  document.documentElement.dataset.theme=t;
  if(localStorage.getItem('sabay-winter')!=='on')document.documentElement.dataset.winter='off';
}catch(e){document.documentElement.dataset.theme='dark';}})();`;
