import type { Metadata } from "next";
import { DeskShell } from "@/components/app/shell";
import { BootGate } from "@/components/brand/boot-gate";

export const metadata: Metadata = {
  title: "Desk",
  description: "SABAY-style trading desk: cards, plans, alerts and the audit trail behind them.",
};

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <BootGate>
      <DeskShell>{children}</DeskShell>
    </BootGate>
  );
}
