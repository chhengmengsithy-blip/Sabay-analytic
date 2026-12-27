"use client";

/**
 * The profile page: the account's identity and its logo.
 *
 * The logo is a preset — one colour, one icon — chosen from the grid and saved
 * to the account; it then shows in the top bar and the account menu. Nothing is
 * uploaded, so there is nothing to moderate and nothing extra to fetch. The
 * name is the only other editable field; the email and the plan are facts, not
 * preferences, so they render read-only.
 */

import { useEffect, useState } from "react";
import {
  Activity,
  Brain,
  CandlestickChart,
  Check,
  CircleUserRound,
  Mail,
  Shield,
  ShieldCheck,
  TrendingUp,
  UserRound,
  Zap,
  type LucideIcon,
} from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Avatar } from "@/components/app/avatar";
import { Badge, Field, PageHead, Panel, SectionTitle } from "@/components/app/ui";
import { deskApi, type Profile } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";

// The picker shows the same lucide marks the Avatar component renders, so what
// the user clicks is exactly what then sits in the top bar — emoji glyphs here
// looked nothing like the disc they produced.
const ICON_MARKS: Record<string, LucideIcon> = {
  candlestick: CandlestickChart,
  trending: TrendingUp,
  activity: Activity,
  zap: Zap,
  shield: Shield,
  brain: Brain,
};

// The swatches use the same token classes the disc itself renders, so the
// little circle is a true preview of the result in either theme.
const COLOR_SWATCH: Record<string, string> = {
  gold: "bg-gold-400",
  jade: "bg-jade-400",
  coral: "bg-bear-500",
  amber: "bg-btc-500",
};

function memberSince(ms: number): string {
  return new Date(ms).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "Asia/Phnom_Penh",
  });
}

export default function ProfilePage() {
  const profile = useApi(() => deskApi.profile(), []);
  // The plan name alone says nothing a trader can act on; the daily ceilings are
  // what they actually run into, so they sit right beside it.
  const me = useApi(() => deskApi.me(), []);
  const [name, setName] = useState<string>("");
  const [avatar, setAvatar] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // F-09 e-mail verification: send a 6-digit code, then confirm it.
  const [verifyStage, setVerifyStage] = useState<"idle" | "sent">("idle");
  const [verifyCode, setVerifyCode] = useState("");
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [verifyNote, setVerifyNote] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  // The form loads once; afterwards it is the user's draft, so a refetch never
  // overwrites what they are typing.
  useEffect(() => {
    const data = profile.data;
    if (data && !dirty) {
      setName(data.user.name);
      setAvatar(data.user.avatar);
    }
  }, [profile.data, dirty]);

  function pick(preset: string | null) {
    setAvatar(preset);
    setDirty(true);
    setSaved(false);
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await deskApi.patchProfile({ name, avatar });
      setDirty(false);
      setSaved(true);
      profile.reload();
      // The shell fetched /me long ago; the top bar and the account menu would
      // keep the old logo until a full reload. One event, and they follow now.
      window.dispatchEvent(new CustomEvent("sabay:profile-updated", { detail: { name, avatar } }));
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setSaving(false);
    }
  }

  async function sendVerifyCode() {
    setVerifyBusy(true);
    setVerifyError(null);
    setVerifyNote(null);
    try {
      const result = await deskApi.requestEmailVerification();
      if (result.already_verified) {
        profile.reload();
        return;
      }
      setVerifyStage("sent");
      if (result.sent) {
        const minutes = Math.max(1, Math.round((result.expires_in ?? 900) / 60));
        setVerifyNote(`Code sent — it expires in ${minutes} minutes.`);
      } else if (result.delivery === "not_configured") {
        setVerifyNote("Email delivery is not configured on this desk yet — ask an admin to verify the account.");
      } else {
        setVerifyNote("The email could not be sent right now. Try again in a moment.");
      }
      if (result.debug_code) setVerifyNote((previous) => `${previous} Dev code: ${result.debug_code}`);
    } catch (cause) {
      setVerifyError(errorMessage(cause));
    } finally {
      setVerifyBusy(false);
    }
  }

  async function confirmVerifyCode() {
    const code = verifyCode.trim();
    if (!code) return;
    setVerifyBusy(true);
    setVerifyError(null);
    try {
      await deskApi.confirmEmailVerification(code);
      setVerifyStage("idle");
      setVerifyCode("");
      setVerifyNote(null);
      profile.reload();
    } catch (cause) {
      setVerifyError(errorMessage(cause));
    } finally {
      setVerifyBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Profile"
        title="Your account"
        sub="Who the desk says you are, and the logo it shows next to it. Changes here follow you across every page."
        right={
          <Async query={profile}>
            {(data) => <Badge tone="neutral">{data.user.plan} plan</Badge>}
          </Async>
        }
      />

      <ActionError message={error} />

      {/* the account, as one band: who, on what plan, since when — before any form */}
      <Async query={profile}>
        {(data) => (
          <div className="relative overflow-hidden rounded-xl border border-[color-mix(in_srgb,var(--d3-text)_0.1%,transparent)] bg-[var(--d3-surface-2)] p-4">
            <span
              aria-hidden
              className="absolute inset-y-0 left-0 w-[3px]"
              style={{ background: "linear-gradient(180deg, #f0b90b, rgba(240,185,11,0.15))" }}
            />
            <div
              aria-hidden
              className="pointer-events-none absolute -right-12 -top-16 h-40 w-40 rounded-full bg-[#f0b90b]/[0.07] blur-3xl"
            />
            <div className="relative flex flex-wrap items-center gap-4">
              <Avatar
                preset={avatar}
                googlePicture={data.user.google_picture}
                initials={(name || data.user.email).slice(0, 2).toUpperCase()}
                size={56}
              />
              <div className="min-w-0">
                <p className="truncate font-display text-[19px] font-bold tracking-[-0.01em] text-[var(--d3-text)]">
                  {name || data.user.email}
                </p>
                <p className="mt-0.5 truncate font-mono text-[12px] text-[var(--d3-text-3)]">{data.user.email}</p>
              </div>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <span className="rounded-full border border-[#f0b90b]/30 bg-[#f0b90b]/10 px-2.5 py-[3px] font-mono text-[11px] tracking-[0.14em] text-[var(--accent)] uppercase">
                  {data.user.plan} plan
                </span>
                {data.user.is_admin ? (
                  <span className="rounded-full border border-[#a06bff]/30 bg-[#a06bff]/10 px-2.5 py-[3px] font-mono text-[11px] tracking-[0.14em] text-[#c9b8ff] uppercase">
                    staff
                  </span>
                ) : null}
                <span className="rounded-full border border-white/[0.09] bg-white/[0.03] px-2.5 py-[3px] font-mono text-[11px] text-[var(--d3-text-3)]">
                  member since {memberSince(data.user.member_since)}
                </span>
              </div>
            </div>
          </div>
        )}
      </Async>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        {/* ── the account logo ─────────────────────────────── */}
        <Panel>
          <SectionTitle right={<CircleUserRound className="h-3.5 w-3.5 text-[var(--accent)]" />}>
            Account logo
          </SectionTitle>
          <Async query={profile}>
            {(data) => {
              const colors = data.avatar_presets.colors;
              const icons = data.avatar_presets.icons;
              return (
                <div className="space-y-4">
                  {/* The disc as the rest of the desk sees it: the Google photo
                      when the account signed in with Google, else the preset. */}
                  <div className="flex items-center gap-3 border-b border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] pb-4">
                    <Avatar
                      preset={avatar}
                      googlePicture={data.user.google_picture}
                      initials={(name || data.user.email).slice(0, 2).toUpperCase()}
                      size={56}
                    />
                    <div className="min-w-0">
                      <p className="truncate font-mono text-[14px] text-[var(--d3-text)]">{name || data.user.email}</p>
                      <p className="mt-0.5 font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                        {avatar
                          ? `logo · ${avatar.replace("/", " / ")}`
                          : data.user.google_picture
                            ? "logo · google photo"
                            : "logo · initials disc"}
                      </p>
                    </div>
                  </div>
                  {data.user.google_picture ? (
                    <p className="text-[13px] text-[var(--d3-text-3)]">
                      Your Google account photo shows until you pick a logo below. Reset your logo to go
                      back to it.
                    </p>
                  ) : null}

                  <p className="text-[13px] text-[var(--d3-text-3)]">
                    Pick a colour, then a mark. Tap the first swatch again to go back to your initials.
                  </p>

                  <div className="space-y-3">
                    <div className="flex flex-wrap gap-2">
                      {colors.map((color) => {
                        const active = (avatar ?? "").split("/")[0] === color;
                        return (
                          <button
                            key={color}
                            type="button"
                            aria-pressed={active}
                            aria-label={`${color} colour`}
                            onClick={() => pick(`${color}/${(avatar ?? "gold/candlestick").split("/")[1] || "candlestick"}`)}
                            className={`h-8 w-8 rounded-full border-2 transition-transform hover:scale-110 ${
                              active ? "scale-110 border-[#f0b90b]" : "border-transparent"
                            } ${COLOR_SWATCH[color] ?? "bg-gold-400"}`}
                          />
                        );
                      })}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {icons.map((icon) => {
                        const active = (avatar ?? "").split("/")[1] === icon;
                        const Mark = ICON_MARKS[icon];
                        return (
                          <button
                            key={icon}
                            type="button"
                            aria-pressed={active}
                            onClick={() => pick(`${(avatar ?? "gold").split("/")[0] || "gold"}/${icon}`)}
                            className={`grid h-9 w-9 place-items-center rounded-lg border transition-colors ${
                              active
                                ? "border-gold-400 bg-gold-400/15 text-gold-300"
                                : "border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] text-[var(--d3-text-2)] hover:border-gold-400/50 hover:text-[var(--d3-text)]"
                            }`}
                            title={icon}
                          >
                            {Mark ? <Mark className="h-4 w-4" strokeWidth={1.9} /> : null}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              );
            }}
          </Async>
        </Panel>

        {/* ── identity ─────────────────────────────────────── */}
        <Panel>
          <SectionTitle right={<UserRound className="h-3.5 w-3.5 text-[var(--accent)]" />}>Identity</SectionTitle>
          <Async query={profile}>
            {(data: Profile) => (
              <div className="space-y-4">
                <Field label="Display name">
                  <input
                    value={name}
                    maxLength={120}
                    onChange={(event) => {
                      setName(event.target.value);
                      setDirty(true);
                      setSaved(false);
                    }}
                    className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)] focus:border-[#f0b90b]/50 focus:outline-none"
                  />
                </Field>

                <Field label="Email">
                  <div className="flex items-center gap-2">
                    <input
                      readOnly
                      value={data.user.email}
                      className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                    />
                    {data.user.email_verified ? (
                      <Badge tone="jade">
                        <Check className="h-3 w-3" /> verified
                      </Badge>
                    ) : (
                      <Badge tone="amber">unverified</Badge>
                    )}
                  </div>
                </Field>

                {!data.user.email_verified && (
                  <div className="space-y-2 rounded-lg border border-[#ff9f43]/25 bg-[#ff9f43]/[0.06] p-3">
                    <p className="text-[12px] text-[#ffb36b]">
                      Verify your email to unlock the free trial and referral signups.
                    </p>
                    {verifyStage === "idle" ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={verifyBusy}
                          onClick={() => void sendVerifyCode()}
                          className="deck-cta disabled:opacity-50"
                        >
                          {verifyBusy ? "Sending…" : "Send code"}
                        </button>
                        <a
                          href={deskApi.connectGoogleHref}
                          className="text-[12px] text-[var(--accent)] underline-offset-2 hover:underline"
                        >
                          Connect Google instead
                        </a>
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          value={verifyCode}
                          onChange={(event) => setVerifyCode(event.target.value)}
                          inputMode="numeric"
                          autoComplete="one-time-code"
                          maxLength={12}
                          placeholder="6-digit code"
                          className="w-36 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)] focus:border-[#f0b90b]/50 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={verifyBusy || !verifyCode.trim()}
                          onClick={() => void confirmVerifyCode()}
                          className="deck-cta disabled:opacity-50"
                        >
                          {verifyBusy ? "Checking…" : "Verify"}
                        </button>
                        <button
                          type="button"
                          disabled={verifyBusy}
                          onClick={() => void sendVerifyCode()}
                          className="text-[12px] text-[var(--accent)] underline-offset-2 hover:underline disabled:opacity-50"
                        >
                          Resend
                        </button>
                      </div>
                    )}
                    {verifyNote && <p className="text-[12px] text-[var(--accent)]">{verifyNote}</p>}
                    {verifyError && <p className="text-[12px] text-[#ff6b6b]">{verifyError}</p>}
                  </div>
                )}

                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <Fact label="Plan" value={data.user.plan} />
                  <Fact
                    label="Signals / day"
                    value={me.data ? ceiling(me.data.usage.signals.limit) : "—"}
                  />
                  <Fact
                    label="Credits / day"
                    value={me.data ? ceiling(me.data.usage.credits.limit) : "—"}
                  />
                  <Fact label="Member since" value={memberSince(data.user.member_since)} />
                  <Fact
                    label="Role"
                    value={data.user.is_admin ? "staff" : "trader"}
                    icon={data.user.is_admin ? <ShieldCheck className="h-3 w-3" /> : undefined}
                  />
                </div>

                <div className="flex items-center gap-3 border-t border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] pt-3">
                  <button
                    type="button"
                    disabled={saving || !dirty}
                    onClick={() => void save()}
                    className="deck-cta disabled:opacity-50"
                  >
                    {saving ? "Saving…" : "Save changes"}
                  </button>
                  {saved ? <Badge tone="jade">saved</Badge> : null}
                  <span className="ml-auto flex items-center gap-1.5 text-[12px] text-[var(--d3-text-3)]">
                    <Mail className="h-3.5 w-3.5" /> the email cannot change here
                  </span>
                </div>
              </div>
            )}
          </Async>
        </Panel>
      </div>

      {/* ── today's usage, straight from the account ──────── */}
      <Panel>
        <SectionTitle right={<CircleUserRound className="h-3.5 w-3.5 text-[var(--accent)]" />}>
          Today on this account
        </SectionTitle>
        <Async query={profile}>
          {(data) => (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <UsageMeter label="Signals" used={data.usage.signals.used} limit={data.limits.unlimited ? -1 : data.usage.signals.limit} />
              <UsageMeter label="Chat credits" used={data.usage.credits.used} limit={data.limits.unlimited ? -1 : data.usage.credits.limit} />
              <UsageMeter label="Analyzer reads" used={data.usage.analyzer.used} limit={data.limits.unlimited ? -1 : data.usage.analyzer.limit} />
              <UsageMeter label="Chart shots" used={data.usage.shots.used} limit={data.limits.unlimited ? -1 : data.usage.shots.limit} />
            </div>
          )}
        </Async>
      </Panel>
    </div>
  );
}

/** A daily cap: 0 or a sentinel like 100000 means the plan has no ceiling. */
function ceiling(limit: number) {
  return limit <= 0 || limit >= 10_000 ? "unlimited" : String(limit);
}

function Fact({ label, value, icon }: { label: string; value: string; icon?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.09%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.02%,transparent)] px-3 py-2">
      <p className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">{label}</p>
      <p className="mt-0.5 flex items-center gap-1.5 font-mono text-[13px] text-[var(--d3-text)] capitalize">
        {icon}
        {value}
      </p>
    </div>
  );
}

function UsageMeter({ label, used, limit }: { label: string; used: number; limit: number }) {
  // limit -1 means unlimited: show the count without a bar that pretends to end.
  const unlimited = limit < 0;
  const pct = unlimited ? 0 : Math.min(100, (used / Math.max(1, limit)) * 100);
  return (
    <div className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.09%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.02%,transparent)] p-3">
      <div className="flex items-center justify-between">
        <span className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">{label}</span>
        <span className="font-mono text-[13px] text-[var(--d3-text)]">
          {used}
          <span className="text-[var(--d3-text-3)]"> / {unlimited ? "∞" : limit}</span>
        </span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-300">
        <div
          className="h-full rounded-full bg-gradient-to-r from-[#f0b90b] to-[#f0b90b]/50 transition-[width]"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
