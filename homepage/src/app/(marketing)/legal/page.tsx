import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Legal",
  description: "Terms, privacy and the risk disclosure, in plain language.",
};

const DOCS = [
  {
    href: "/legal/terms",
    title: "Terms of use",
    body: "What you may do with the platform, what a subscription covers, and why the analysis is not advice.",
  },
  {
    href: "/legal/privacy",
    title: "Privacy",
    body: "The four things stored about you, where they live, and how to have them deleted.",
  },
  {
    href: "/legal/risk",
    title: "Risk disclosure",
    body: "Leverage, delays in public data, and the fact that no confidence score is a probability of profit.",
  },
];

export default function LegalIndexPage() {
  return (
    <div className="mx-auto max-w-3xl px-5 py-16 sm:px-8">
      <p className="font-mono text-[12px] tracking-[0.2em] text-white/45 uppercase">Legal</p>
      <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-4xl">The boring pages.</h1>
      <p className="mt-4 text-[16px] leading-relaxed text-white/65">
        Written to be read, not to be skipped. If any of it is unclear, ask before you pay.
      </p>

      <div className="mt-10 divide-y divide-white/10 border-y border-white/10">
        {DOCS.map((doc) => (
          <Link key={doc.href} href={doc.href} className="group flex flex-col gap-1 py-5">
            <span className="text-[16px] font-semibold text-white group-hover:text-[#e3af35]">
              {doc.title}
            </span>
            <span className="text-[15px] leading-relaxed text-white/60">{doc.body}</span>
          </Link>
        ))}
      </div>
    </div>
  );
}
