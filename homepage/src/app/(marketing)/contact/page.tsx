import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Contact",
  description: "How to reach the desk about data, billing or a bug.",
};

const CHANNELS = [
  {
    label: "Product and data questions",
    detail: "support@sabay-analytics.app",
    note: "Include the symbol, timeframe and the exact time you saw the problem. A screenshot of the status chip helps more than a paragraph.",
  },
  {
    label: "Billing",
    detail: "billing@sabay-analytics.app",
    note: "Send the email address on the account. We do not ask for card numbers by email and never will.",
  },
  {
    label: "Security",
    detail: "security@sabay-analytics.app",
    note: "If you think you found a vulnerability, report it here before disclosing it publicly.",
  },
];

export default function ContactPage() {
  return (
    <div className="mx-auto max-w-3xl px-5 py-16 sm:px-8">
      <p className="font-mono text-[12px] tracking-[0.2em] text-white/45 uppercase">Contact</p>
      <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-4xl">Talk to the desk.</h1>
      <p className="mt-4 text-[16px] leading-relaxed text-white/65">
        There is no live-chat widget pretending to be a person. These are the three mailboxes that
        are actually read.
      </p>

      <div className="mt-10 space-y-6">
        {CHANNELS.map((channel) => (
          <div key={channel.label} className="rounded-xl border border-white/10 p-5">
            <p className="font-mono text-[12px] tracking-[0.16em] text-white/40 uppercase">
              {channel.label}
            </p>
            <a
              href={`mailto:${channel.detail}`}
              className="mt-1.5 inline-block text-[16px] text-white/90 underline decoration-white/20 underline-offset-4 transition-colors hover:text-white hover:decoration-white/60"
            >
              {channel.detail}
            </a>
            <p className="mt-2 text-[14px] leading-relaxed text-white/55">{channel.note}</p>
          </div>
        ))}
      </div>

      <p className="mt-10 text-[14px] text-white/45">
        We cannot tell you what to trade, and we will not comment on whether to hold a position.
      </p>
    </div>
  );
}
