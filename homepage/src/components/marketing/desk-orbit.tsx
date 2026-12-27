import { LogoMark } from "@/components/brand/logo";
import { cn } from "@/lib/utils";
import s from "./desk-orbit.module.css";

/**
 * The desk constellation: the six agents that answer one read, laid on the
 * same orbit the brand mark uses. Purely decorative — the labels name the real
 * desks so the illustration also explains the product.
 */

const DESKS = [
  { name: "Technical", tone: "#38bdf8", angle: -150 },
  { name: "Fundamental", tone: "#a78bfa", angle: -30 },
  { name: "Sentiment", tone: "#f472b6", angle: -90 },
  { name: "News", tone: "#fb923c", angle: 30 },
  { name: "Risk", tone: "#f43f5e", angle: 150 },
  { name: "Signal", tone: "#f0b90b", angle: 90 },
] as const;

export function DeskOrbit({ className }: { className?: string }) {
  return (
    <div className={cn(s.stage, className)} aria-hidden>
      <div className={s.glow} />
      <div className={cn(s.ring, s.ringA)} />
      <div className={cn(s.ring, s.ringB)} />
      <div className={cn(s.ring, s.ringC)} />

      <div className={s.core}>
        <LogoMark size={54} glow={false} />
        <span className={s.coreTag}>Six desks</span>
        <span className={s.coreSub}>One verdict</span>
      </div>

      {DESKS.map((desk) => {
        const rad = (desk.angle * Math.PI) / 180;
        const left = 50 + Math.cos(rad) * 35;
        const top = 50 + Math.sin(rad) * 39;
        return (
          <span
            key={desk.name}
            className={s.pill}
            style={{ left: `${left}%`, top: `${top}%`, "--tone": desk.tone } as React.CSSProperties}
          >
            <span className={s.dot} />
            {desk.name}
          </span>
        );
      })}
    </div>
  );
}
