"use client";

import { useEffect, useState } from "react";
import { Snowflake } from "lucide-react";
import { cn } from "@/lib/utils";
import s from "@/components/festive/festive.module.css";

/** localStorage key; "on" opts into the seasonal layer (absent = quiet by default). */
export const WINTER_KEY = "sabay-winter";

function applyWinter(off: boolean) {
  const root = document.documentElement;
  if (off) root.dataset.winter = "off";
  else delete root.dataset.winter;
}

/**
 * The Snow switch for the seasonal layer.
 *
 * Off hides the ambience — snowfall, frost drift, garlands, sleigh, pines,
 * baubles, the hat on the logo and the icicles on the terminal controls — and
 * stops the snow canvas in JavaScript. Text greetings stay: they do not move.
 *
 * The paint-time script in `layout.tsx` has already set `data-winter` from
 * storage before first paint, so this only reads the stored choice on mount
 * and writes it on click; nothing flashes.
 */
export function WinterToggle({ className }: { className?: string }) {
  const [off, setOff] = useState(true);

  useEffect(() => {
    try {
      setOff(window.localStorage.getItem(WINTER_KEY) !== "on");
    } catch {
      /* storage blocked: the desk stays quiet for this visit */
    }
  }, []);

  const toggle = () => {
    const next = !off;
    setOff(next);
    try {
      if (next) window.localStorage.setItem(WINTER_KEY, "on");
      else window.localStorage.setItem(WINTER_KEY, "off");
    } catch {
      /* storage blocked: still applies for this visit */
    }
    applyWinter(next);
  };

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label="Snow effects"
      aria-pressed={!off}
      title={off ? "Turn the falling snow back on" : "Turn the snow, lights and ornaments off"}
      className={cn(s.snowToggle, className)}
    >
      <Snowflake aria-hidden className="h-3 w-3" />
      Snow
      <span aria-hidden className={cn(s.snowTrack, off && s.snowTrackOff)}>
        <span className={cn(s.snowKnob, off && s.snowKnobOff)} />
      </span>
    </button>
  );
}
