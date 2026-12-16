"use client";

import { useEffect, useState } from "react";
import { Download, KeyRound, LogOut, Trash2, UserRound } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Field, PageHead, Panel, SectionTitle, Toggle } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { signOut } from "@/lib/sign-out";
import { useApi } from "@/lib/use-api";

type SettingsPayload = {
  settings: {
    symbol: string;
    timeframe: string;
    playbook: string;
    risk: string;
    mode: string;
    target_range: string;
    notifications: { email: boolean; telegram: boolean; regime_change: boolean; plan_level: boolean };
    telegram: { linked: boolean; linked_at: number | null };
    updated_at: number;
  };
  usage: Record<string, unknown>;
};

export default function SettingsPage() {
  const me = useApi(() => deskApi.me(), []);
  const config = useApi(() => deskApi.settings(), []);
  const [prefs, setPrefs] = useState<SettingsPayload["settings"]["notifications"] | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [purgeWindow, setPurgeWindow] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    if (config.data?.settings.notifications) setPrefs(config.data.settings.notifications);
  }, [config.data]);

  async function save(next: SettingsPayload["settings"]["notifications"]) {
    setPrefs(next);
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      await deskApi.patchSettings({ notifications: next });
      setSaved(true);
      config.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setSaving(false);
    }
  }

  async function exportData() {
    setError(null);
    try {
      const payload = await deskApi.exportData();
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "sabay-export.json";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function deleteAccount() {
    setError(null);
    try {
      await deskApi.deleteAccount();
      setPurgeWindow(true);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Settings"
        title="Account and notifications"
        sub="These switches change what reaches you, not what the desk publishes. Every change is saved to your account immediately."
        right={
          <Async query={me}>
            {(data) => <Badge tone="neutral">{data.user.email}</Badge>}
          </Async>
        }
      />

      <ActionError message={error} />

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <SectionTitle right={<UserRound className="h-3.5 w-3.5 text-[#eec163]" />}>Profile</SectionTitle>
          <Async query={me}>
            {(data) => (
              <div className="space-y-3">
                <Field label="Email">
                  <input
                    readOnly
                    value={data.user.email}
                    className="w-full rounded-lg border border-[#fafafa]/[0.12] bg-[#17171b] px-3 py-2 text-[14px] text-[#fafafa]"
                  />
                </Field>
                <div className="grid grid-cols-2 gap-3 text-[14px]">
                  <div className="rounded-md bg-[#fafafa]/[0.025] px-2.5 py-2">
                    <p className="font-mono text-[12px] text-[#71717a] uppercase">Email verified</p>
                    <p className="text-[#0ecb81]">{data.user.email_verified ? "Yes" : "No"}</p>
                  </div>
                  <div className="rounded-md bg-[#fafafa]/[0.025] px-2.5 py-2">
                    <p className="font-mono text-[12px] text-[#71717a] uppercase">Plan</p>
                    <p className="capitalize text-[#d5dbd1]">{data.user.plan}</p>
                  </div>
                </div>
              </div>
            )}
          </Async>
        </Panel>

        <Panel>
          <SectionTitle right={saving ? <Badge tone="gold">saving…</Badge> : saved ? <Badge tone="jade">saved</Badge> : null}>
            Notifications
          </SectionTitle>
          <Async query={config}>
            {(data) => {
              const value = prefs ?? data.settings.notifications;
              return (
                <>
                  <Toggle label="Email alerts" hint="Plan levels, fills and weekly summaries." on={value.email} onToggle={() => save({ ...value, email: !value.email })} />
                  <Toggle label="Telegram alerts" hint={data.settings.telegram.linked ? "Bot is linked." : "Link the bot in the Telegram tab first."} on={value.telegram} onToggle={() => save({ ...value, telegram: !value.telegram })} />
                  <Toggle label="Regime change alerts" hint="Trend flips on a watchlist symbol." on={value.regime_change} onToggle={() => save({ ...value, regime_change: !value.regime_change })} />
                  <Toggle label="Plan level alerts" hint="Re-checks when price reaches an armed plan." on={value.plan_level} onToggle={() => save({ ...value, plan_level: !value.plan_level })} />
                  {!value.plan_level ? (
                    <p className="mt-3 rounded-md border border-warn-400/25 bg-warn-400/[0.06] px-3 py-2 text-[14px] leading-relaxed text-[#ff9f43]">
                      With plan alerts off, cards show a level to watch and you must press Analyze yourself when price arrives.
                    </p>
                  ) : null}
                </>
              );
            }}
          </Async>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <SectionTitle right={<KeyRound className="h-3.5 w-3.5 text-[#eec163]" />}>Security</SectionTitle>
          <ul className="space-y-2 text-[14px] leading-relaxed text-[#9aa6b5]">
            <li className="flex justify-between gap-3">
              <span>Session cookie</span>
              <Badge tone="jade">HttpOnly</Badge>
            </li>
            <li className="flex justify-between gap-3">
              <span>Sign-in methods</span>
              <span className="font-mono text-[#d5dbd1]">email · Google</span>
            </li>
            <li className="flex justify-between gap-3">
              <span>Data boundary</span>
              <span className="font-mono text-[#d5dbd1]">your account only</span>
            </li>
          </ul>
          <p className="mt-3 text-[13px] leading-relaxed text-[#71717a]">
            Passwords are stored as scrypt hashes; sessions are opaque tokens stored hashed, never in plain text.
          </p>
          {/* The one control a shared machine needs. It ends the session on the
              server as well as here, so the cookie is unusable afterwards. */}
          <button
            type="button"
            onClick={() => {
              setSigningOut(true);
              void signOut();
            }}
            disabled={signingOut}
            className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-[#fafafa]/[0.14] px-3 py-1.5 text-[14px] text-[#d5dbd1] transition-colors hover:border-[#e3af35]/40 disabled:opacity-60"
          >
            <LogOut className="h-3.5 w-3.5" />
            {signingOut ? "Signing out…" : "Sign out of this device"}
          </button>
        </Panel>

        <Panel>
          <SectionTitle right={<Download className="h-3.5 w-3.5 text-[#a1a1aa]" />}>Your data</SectionTitle>
          <p className="text-[14px] leading-relaxed text-[#9aa6b5]">
            Export everything the desk knows about you: trades, journal entries, alerts and chat history. The download is generated by
            the API from your account, not from the browser.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={exportData}
              className="rounded-lg border border-[#fafafa]/[0.14] px-3 py-1.5 text-[14px] text-[#d5dbd1] hover:border-[#e3af35]/40"
            >
              Download my data (JSON)
            </button>
          </div>
          <div className="mt-4 rounded-lg border border-[#f6465d]/24 bg-[#f6465d]/[0.06] p-3">
            <p className="flex items-center gap-1.5 text-[14px] font-medium text-[#f6465d]">
              <Trash2 className="h-3.5 w-3.5" /> Delete account
            </p>
            <p className="mt-1 text-[14px] leading-relaxed text-[#9aa6b5]">
              Deletion starts a 30-day purge window. Trades already counted in the public record stay counted — they are anonymous.
            </p>
            <button
              type="button"
              onClick={deleteAccount}
              className="mt-2 rounded-lg border border-[#f6465d]/40 px-3 py-1.5 text-[14px] text-[#f6465d] hover:bg-[#f6465d]/10"
            >
              {purgeWindow ? "Request received — 30-day window started" : "Delete account"}
            </button>
          </div>
        </Panel>
      </div>
    </div>
  );
}
