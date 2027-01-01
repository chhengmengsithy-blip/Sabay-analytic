"use client";

import { useEffect, useState } from "react";
import { Download, KeyRound, Lock, LogOut, Send, ShieldCheck, Trash2, UserRound } from "lucide-react";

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
  const telegram = useApi(() => deskApi.telegram(), []);
  const [tgChatId, setTgChatId] = useState("");
  const [tgBusy, setTgBusy] = useState<"link" | "test" | "unlink" | null>(null);
  const [tgNote, setTgNote] = useState<string | null>(null);
  const [tgError, setTgError] = useState<string | null>(null);
  const [prefs, setPrefs] = useState<SettingsPayload["settings"]["notifications"] | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [purgeWindow, setPurgeWindow] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  /* password change */
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [passwordNote, setPasswordNote] = useState<string | null>(null);

  /* two-factor setup */
  const [twoFaStage, setTwoFaStage] = useState<"idle" | "code" | "disable">("idle");
  const [twoFaCode, setTwoFaCode] = useState("");
  const [twoFaPassword, setTwoFaPassword] = useState("");
  const [twoFaHint, setTwoFaHint] = useState<string | null>(null);
  const [twoFaBusy, setTwoFaBusy] = useState(false);
  const [twoFaNote, setTwoFaNote] = useState<string | null>(null);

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

  async function changePassword() {
    setError(null);
    setPasswordNote(null);
    if (newPassword.length < 10) {
      setError("Passwords are at least 10 characters.");
      return;
    }
    if (!/[A-Za-z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setError("Use at least one letter and one number.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("The two new passwords do not match.");
      return;
    }
    setPasswordBusy(true);
    try {
      await deskApi.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordNote("Password changed. Other devices have been signed out.");
      me.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setPasswordBusy(false);
    }
  }

  async function startTwoFactor() {
    setError(null);
    setTwoFaNote(null);
    setTwoFaHint(null);
    setTwoFaBusy(true);
    try {
      const result = await deskApi.twoFactorSend();
      if (result.already_enabled) {
        setTwoFaStage("idle");
        me.reload();
        return;
      }
      if (result.delivery === "not_configured" && !result.debug_code) {
        setError("Email delivery is not configured on this server (SPT_SMTP_*), so the code cannot be sent.");
        return;
      }
      setTwoFaStage("code");
      setTwoFaCode("");
      setTwoFaHint(
        result.debug_code
          ? `Dev mode — your code is ${result.debug_code}`
          : "A 6-digit code is on its way to your email. It expires in 15 minutes.",
      );
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setTwoFaBusy(false);
    }
  }

  async function confirmTwoFactor() {
    setError(null);
    setTwoFaNote(null);
    if (!/^\d{4,8}$/.test(twoFaCode.trim())) {
      setError("Enter the code from your email.");
      return;
    }
    setTwoFaBusy(true);
    try {
      await deskApi.twoFactorConfirm(twoFaCode.trim());
      setTwoFaStage("idle");
      setTwoFaCode("");
      setTwoFaHint(null);
      setTwoFaNote("Two-factor sign-in is on.");
      me.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setTwoFaBusy(false);
    }
  }

  async function linkTelegram() {
    setTgBusy("link");
    setTgNote(null);
    setTgError(null);
    try {
      const result = await deskApi.telegramLink(tgChatId.trim());
      setTgChatId("");
      setTgNote(result.title ? `Connected to ${result.title} (chat ${result.chat_id}).` : `Connected to chat ${result.chat_id}.`);
      telegram.reload();
      config.reload();
    } catch (cause) {
      setTgError(errorMessage(cause));
    } finally {
      setTgBusy(null);
    }
  }

  async function unlinkTelegram() {
    setTgBusy("unlink");
    setTgNote(null);
    setTgError(null);
    try {
      await deskApi.telegramUnlink();
      setTgNote("Telegram disconnected. Alerts stay in the app only.");
      telegram.reload();
      config.reload();
    } catch (cause) {
      setTgError(errorMessage(cause));
    } finally {
      setTgBusy(null);
    }
  }

  async function testTelegram() {
    setTgBusy("test");
    setTgNote(null);
    setTgError(null);
    try {
      const result = await deskApi.telegramTest();
      setTgNote(`Test message delivered (message ${result.message_id}).`);
    } catch (cause) {
      setTgError(errorMessage(cause));
    } finally {
      setTgBusy(null);
    }
  }

  async function disableTwoFactor() {
    setError(null);
    setTwoFaNote(null);
    setTwoFaBusy(true);
    try {
      await deskApi.twoFactorDisable(twoFaPassword);
      setTwoFaStage("idle");
      setTwoFaPassword("");
      setTwoFaNote("Two-factor sign-in is off.");
      me.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setTwoFaBusy(false);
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
          <SectionTitle right={<UserRound className="h-3.5 w-3.5 text-[var(--accent)]" />}>Profile</SectionTitle>
          <Async query={me}>
            {(data) => (
              <div className="space-y-3">
                <Field label="Email">
                  <input
                    readOnly
                    value={data.user.email}
                    className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                  />
                </Field>
                <div className="grid grid-cols-2 gap-2 text-[14px]">
                  <div
                    className="rounded-lg border border-white/[0.07] bg-[var(--d3-surface-2)] px-2.5 py-2"
                    style={{ borderTopColor: "#25dca0", borderTopWidth: 2 }}
                  >
                    <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">Email verified</p>
                    <p className="mt-0.5 font-medium" style={{ color: data.user.email_verified ? "#25dca0" : "#ff9f43" }}>
                      {data.user.email_verified ? "Yes" : "No"}
                    </p>
                  </div>
                  <div
                    className="rounded-lg border border-white/[0.07] bg-[var(--d3-surface-2)] px-2.5 py-2"
                    style={{ borderTopColor: "#fbd34d", borderTopWidth: 2 }}
                  >
                    <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">Plan</p>
                    <p className="mt-0.5 font-medium capitalize text-[var(--accent)]">{data.user.plan}</p>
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
                  <Toggle label="Telegram alerts" hint={data.settings.telegram.linked ? "Bot is linked." : "Link the bot in the Telegram panel below."} on={value.telegram} onToggle={() => save({ ...value, telegram: !value.telegram })} />
                  <Toggle label="Regime change alerts" hint="Trend flips on a watchlist symbol." on={value.regime_change} onToggle={() => save({ ...value, regime_change: !value.regime_change })} />
                  <Toggle label="Plan level alerts" hint="Re-checks when price reaches an armed plan." on={value.plan_level} onToggle={() => save({ ...value, plan_level: !value.plan_level })} />
                  {!value.plan_level ? (
                    <p className="mt-3 rounded-md border border-warn-400/25 bg-warn-400/[0.06] px-3 py-2 text-[14px] leading-relaxed text-[var(--warn)]">
                      With plan alerts off, cards show a level to watch and you must press Analyze yourself when price arrives.
                    </p>
                  ) : null}
                </>
              );
            }}
          </Async>
        </Panel>
      </div>

      <div id="telegram" className="scroll-mt-24">
        <Panel>
          <SectionTitle
            right={
              <span className="flex items-center gap-2">
                <Send className="h-3.5 w-3.5 text-[var(--accent)]" />
                <Async query={telegram}>
                  {(tg) => (
                    <Badge tone={tg.linked ? "jade" : tg.configured ? "gold" : "warn"}>
                      {tg.linked ? "linked" : tg.configured ? "ready to link" : "not configured"}
                    </Badge>
                  )}
                </Async>
              </span>
            }
          >
            Telegram alerts
          </SectionTitle>
          <Async query={telegram}>
            {(tg) => (
              <div className="space-y-4">
                {!tg.configured ? (
                  <p className="rounded-md border border-warn-400/30 bg-warn-400/[0.06] px-3 py-2.5 text-[13.5px] leading-relaxed text-[var(--warn)]">
                    Telegram delivery is not configured on this server yet (SPT_TELEGRAM_BOT_TOKEN is missing). In-app alerts still
                    work; linking and test sending stay off until the server has a bot token.
                  </p>
                ) : null}

                {tg.linked ? (
                  <div className="flex flex-wrap items-center gap-3 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2.5">
                    <div className="min-w-0">
                      <p className="text-[13.5px] font-medium text-[var(--d3-text)]">Linked to chat {tg.chat_id}</p>
                      <p className="mt-0.5 text-[12.5px] text-[var(--d3-text-3)]">
                        Plan alerts, re-check results, signal outcomes and news leans arrive here.
                      </p>
                    </div>
                    <div className="ml-auto flex gap-2">
                      <button
                        type="button"
                        onClick={() => void testTelegram()}
                        disabled={tgBusy !== null}
                        className="rounded-lg border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--accent)] disabled:opacity-50"
                      >
                        {tgBusy === "test" ? "Sending…" : "Send test"}
                      </button>
                      <button
                        type="button"
                        onClick={() => void unlinkTelegram()}
                        disabled={tgBusy !== null}
                        className="rounded-lg border border-[var(--d3-line-2)] px-3 py-1.5 text-[12.5px] text-[var(--d3-text-2)] disabled:opacity-50"
                      >
                        {tgBusy === "unlink" ? "Working…" : "Disconnect"}
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-[minmax(0,260px)_auto] sm:items-end">
                    <Field label="Telegram chat id">
                      <input
                        value={tgChatId}
                        onChange={(event) => setTgChatId(event.target.value)}
                        placeholder="e.g. 123456789"
                        inputMode="numeric"
                        disabled={!tg.configured}
                        className="w-full rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 py-2 text-[13.5px] text-[var(--d3-text)] outline-none focus:border-[var(--accent)] disabled:opacity-50"
                      />
                    </Field>
                    <button
                      type="button"
                      onClick={() => void linkTelegram()}
                      disabled={!tg.configured || tgBusy !== null || !tgChatId.trim()}
                      className="h-[38px] rounded-lg bg-[var(--accent)] px-4 text-[13px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
                    >
                      {tgBusy === "link" ? "Verifying…" : "Connect Telegram"}
                    </button>
                  </div>
                )}

                {tgNote ? <p className="text-[13px] text-[var(--bull)]">{tgNote}</p> : null}
                {tgError ? <p className="text-[13px] text-[var(--bear)]">{tgError}</p> : null}

                <div className="grid gap-3 lg:grid-cols-2">
                  <div>
                    <p className="d3-label text-[12px] text-[var(--d3-text-3)]">How to connect</p>
                    <ol className="mt-1.5 list-decimal space-y-1 pl-4 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
                      <li>Open the desk&apos;s Telegram bot and press Start.</li>
                      <li>Find your chat id (e.g. send the bot a message and ask @userinfobot, or read getUpdates).</li>
                      <li>Paste the chat id above and press Connect — the desk verifies the chat before saving anything.</li>
                    </ol>
                  </div>
                  <div>
                    <p className="d3-label text-[12px] text-[var(--d3-text-3)]">Alert formats the desk sends</p>
                    <ul className="mt-1.5 space-y-1.5">
                      {tg.messages.map((message, index) => (
                        <li key={index} className="rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-1.5">
                          <span className="font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                            {message.kind}
                          </span>
                          <p className="mt-0.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">{message.body}</p>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
                <p className="font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">
                  Never share your password in Telegram. The desk never asks for it there.
                </p>
              </div>
            )}
          </Async>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <SectionTitle right={<Lock className="h-3.5 w-3.5 text-[var(--accent)]" />}>Password</SectionTitle>
          <Async query={me}>
            {(data) => (
              <div className="space-y-3">
                {data.user.password_weak ? (
                  <p className="rounded-md border border-warn-400/30 bg-warn-400/[0.07] px-3 py-2 text-[13.5px] leading-relaxed text-[var(--warn)]">
                    Your password is from an older policy and can be guessed quickly. Change it below to protect the account.
                  </p>
                ) : null}
                <Field label="Current password">
                  <input
                    type="password"
                    autoComplete="current-password"
                    value={currentPassword}
                    onChange={(event) => setCurrentPassword(event.target.value)}
                    className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                  />
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="New password">
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.target.value)}
                      placeholder="At least 10 characters"
                      className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                    />
                  </Field>
                  <Field label="Confirm new password">
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(event) => setConfirmPassword(event.target.value)}
                      placeholder="Repeat it"
                      className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                    />
                  </Field>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void changePassword()}
                    disabled={passwordBusy || !currentPassword || !newPassword || !confirmPassword}
                    className="rounded-lg border border-[#f0b90b]/40 px-3 py-1.5 text-[14px] text-[var(--accent)] transition-colors hover:bg-[#f0b90b]/10 disabled:opacity-50"
                  >
                    {passwordBusy ? "Saving…" : "Change password"}
                  </button>
                  {passwordNote ? <Badge tone="jade">{passwordNote}</Badge> : null}
                </div>
                <p className="text-[13px] leading-relaxed text-[var(--d3-text-3)]">
                  At least 10 characters with letters and numbers. Changing the password signs out your other devices.
                </p>
              </div>
            )}
          </Async>
        </Panel>

        <Panel>
          <SectionTitle
            right={
              <Async query={me}>
                {(data) => (
                  <Badge tone={data.user.two_factor_enabled ? "jade" : "neutral"}>
                    {data.user.two_factor_enabled ? "ON" : "OFF"}
                  </Badge>
                )}
              </Async>
            }
          >
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent)]" /> Two-factor sign-in
            </span>
          </SectionTitle>
          <Async query={me}>
            {(data) => {
              if (data.user.two_factor_enabled) {
                return (
                  <div className="space-y-3">
                    <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
                      Signing in needs your password and a 6-digit code sent to {data.user.email}.
                    </p>
                    {twoFaStage === "disable" ? (
                      <>
                        <Field label="Confirm with your password">
                          <input
                            type="password"
                            autoComplete="current-password"
                            value={twoFaPassword}
                            onChange={(event) => setTwoFaPassword(event.target.value)}
                            className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 text-[14px] text-[var(--d3-text)]"
                          />
                        </Field>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void disableTwoFactor()}
                            disabled={twoFaBusy || !twoFaPassword}
                            className="rounded-lg border border-[#f6465d]/40 px-3 py-1.5 text-[14px] text-[var(--d3-coral)] transition-colors hover:bg-[#f6465d]/10 disabled:opacity-50"
                          >
                            {twoFaBusy ? "Turning off…" : "Turn off 2FA"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setTwoFaStage("idle");
                              setTwoFaPassword("");
                            }}
                            className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-1.5 text-[14px] text-[var(--d3-text-2)]"
                          >
                            Cancel
                          </button>
                        </div>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setTwoFaStage("disable")}
                        className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-1.5 text-[14px] text-[var(--d3-text-2)] transition-colors hover:border-[#f0b90b]/40"
                      >
                        Turn off 2FA
                      </button>
                    )}
                    {twoFaNote ? <Badge tone="jade">{twoFaNote}</Badge> : null}
                  </div>
                );
              }
              return (
                <div className="space-y-3">
                  <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
                    Add a 6-digit code sent to {data.user.email} on top of your password when signing in.
                    Recommended for staff accounts.
                  </p>
                  {twoFaStage === "code" ? (
                    <>
                      {twoFaHint ? <p className="text-[13px] leading-relaxed text-[#a6b1bd]">{twoFaHint}</p> : null}
                      <Field label="Email code">
                        <input
                          inputMode="numeric"
                          autoComplete="one-time-code"
                          placeholder="000000"
                          value={twoFaCode}
                          onChange={(event) => setTwoFaCode(event.target.value.replace(/[^0-9]/g, "").slice(0, 8))}
                          className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[14px] text-[var(--d3-text)]"
                        />
                      </Field>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => void confirmTwoFactor()}
                          disabled={twoFaBusy || !twoFaCode}
                          className="rounded-lg border border-[#0ecb81]/40 px-3 py-1.5 text-[14px] text-[#2fbc92] transition-colors hover:bg-[#0ecb81]/10 disabled:opacity-50"
                        >
                          {twoFaBusy ? "Confirming…" : "Confirm and enable"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setTwoFaStage("idle");
                            setTwoFaCode("");
                            setTwoFaHint(null);
                          }}
                          className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-1.5 text-[14px] text-[var(--d3-text-2)]"
                        >
                          Cancel
                        </button>
                      </div>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void startTwoFactor()}
                      disabled={twoFaBusy}
                      className="rounded-lg border border-[#f0b90b]/40 px-3 py-1.5 text-[14px] text-[var(--accent)] transition-colors hover:bg-[#f0b90b]/10 disabled:opacity-50"
                    >
                      {twoFaBusy ? "Sending code…" : "Enable two-factor"}
                    </button>
                  )}
                  {twoFaNote ? <Badge tone="jade">{twoFaNote}</Badge> : null}
                </div>
              );
            }}
          </Async>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <SectionTitle right={<KeyRound className="h-3.5 w-3.5 text-[var(--accent)]" />}>Security</SectionTitle>
          <ul className="space-y-2 text-[14px] leading-relaxed text-[var(--d3-text-2)]">
            <li className="flex justify-between gap-3">
              <span>Session cookie</span>
              <Badge tone="jade">HttpOnly</Badge>
            </li>
            <li className="flex justify-between gap-3">
              <span>Sign-in methods</span>
              <span className="font-mono text-[var(--d3-text-2)]">email · Google</span>
            </li>
            <li className="flex justify-between gap-3">
              <span>Two-factor</span>
              <Async query={me}>
                {(data) => (
                  <Badge tone={data.user.two_factor_enabled ? "jade" : "neutral"}>
                    {data.user.two_factor_enabled ? "on" : "off"}
                  </Badge>
                )}
              </Async>
            </li>
            <li className="flex justify-between gap-3">
              <span>Data boundary</span>
              <span className="font-mono text-[var(--d3-text-2)]">your account only</span>
            </li>
          </ul>
          <p className="mt-3 text-[13px] leading-relaxed text-[var(--d3-text-3)]">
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
            className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-1.5 text-[14px] text-[var(--d3-text-2)] transition-colors hover:border-[#f0b90b]/40 disabled:opacity-60"
          >
            <LogOut className="h-3.5 w-3.5" />
            {signingOut ? "Signing out…" : "Sign out of this device"}
          </button>
        </Panel>

        <Panel>
          <SectionTitle right={<Download className="h-3.5 w-3.5 text-[var(--d3-text-3)]" />}>Your data</SectionTitle>
          <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
            Export everything the desk knows about you: trades, journal entries, alerts and chat history. The download is generated by
            the API from your account, not from the browser.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={exportData}
              className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-1.5 text-[14px] text-[var(--d3-text-2)] hover:border-[#f0b90b]/40"
            >
              Download my data (JSON)
            </button>
          </div>
          <div className="mt-4 rounded-lg border border-[#f6465d]/24 bg-[#f6465d]/[0.06] p-3">
            <p className="flex items-center gap-1.5 text-[14px] font-medium text-[var(--d3-coral)]">
              <Trash2 className="h-3.5 w-3.5" /> Delete account
            </p>
            <p className="mt-1 text-[14px] leading-relaxed text-[var(--d3-text-2)]">
              Deletion starts a 30-day purge window. Trades already counted in the public record stay counted — they are anonymous.
            </p>
            <button
              type="button"
              onClick={deleteAccount}
              className="mt-2 rounded-lg border border-[#f6465d]/40 px-3 py-1.5 text-[14px] text-[var(--d3-coral)] hover:bg-[#f6465d]/10"
            >
              {purgeWindow ? "Request received — 30-day window started" : "Delete account"}
            </button>
          </div>
        </Panel>
      </div>
    </div>
  );
}
