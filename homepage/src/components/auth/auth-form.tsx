"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  Eye,
  EyeOff,
  Info,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
  User,
  X,
} from "lucide-react";
import { deskApi, DeskApiError, type TwoFactorChallenge } from "@/lib/desk-api";
import { GoogleMark } from "@/components/auth/google-mark";
import { Turnstile } from "@/components/auth/turnstile";
import { GiftIcon } from "@/components/festive/gift";

type Mode = "signin" | "signup";

const EMAIL_RE = /^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z0-9-]{2,24}$/;

const PASSWORD_HINTS = [
  { label: "Weak", tone: "bg-bear-500" },
  { label: "Almost there", tone: "bg-btc-500" },
  { label: "Good", tone: "bg-gold-400" },
  { label: "Strong", tone: "bg-jade-400" },
] as const;

/** Rough, honest strength score: length first, then variety. */
function scorePassword(value: string) {
  let score = 0;
  if (value.length >= 8) score += 1;
  if (value.length >= 12) score += 1;
  if (/[a-z]/.test(value) && /[A-Z]/.test(value)) score += 1;
  if (/\d/.test(value) && /[^A-Za-z0-9]/.test(value)) score += 1;
  return Math.min(score, 4);
}

function describe(err: unknown) {
  if (err instanceof DeskApiError) {
    if (err.code === "offline") return "The desk API is not reachable. Start it with backend/run.ps1.";
    if (err.code === "rate_limited") {
      const retry = (err.details as { retry_in_ms?: number } | undefined)?.retry_in_ms;
      if (typeof retry === "number" && retry > 0) {
        const seconds = Math.ceil(retry / 1000);
        const label = seconds >= 60 ? `${Math.ceil(seconds / 60)} min` : `${seconds} s`;
        return `Too many attempts. Try again in ${label}.`;
      }
      return "Too many attempts. Wait a minute and try again.";
    }
    return err.message;
  }
  return "Something went wrong. Try again.";
}

export function AuthForm({
  initialMode = "signin",
  signedOut = false,
}: {
  initialMode?: Mode;
  signedOut?: boolean;
}) {
  const router = useRouter();
  const ids = useId();

  const [mode, setMode] = useState<Mode>(initialMode);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [forgot, setForgot] = useState(false);
  const [keepSignedIn, setKeepSignedIn] = useState(true);
  const [terms, setTerms] = useState(true);

  /* 2FA step two: password accepted, waiting for the e-mailed code. */
  const [challenge, setChallenge] = useState<TwoFactorChallenge | null>(null);
  const [code, setCode] = useState("");
  /* Self-service reset: step one asks for the e-mail, step two takes the code + new password. */
  const [resetStep, setResetStep] = useState<"email" | "code">("email");
  const [resetCode, setResetCode] = useState("");
  const [resetPassword, setResetPassword] = useState("");
  const [resetConfirm, setResetConfirm] = useState("");
  const [resetHint, setResetHint] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  /* Honeypot: a hidden field only bots fill. Sent as `website`; the API rejects
     a non-empty value before it spends any work on the request. */
  const [honeypot, setHoneypot] = useState("");
  /* Turnstile (optional): the API tells us whether the widget is on. Tokens are
     single-use, so every failed submit bumps the reset counter for a fresh one. */
  const [captcha, setCaptcha] = useState<{ configured: boolean; site_key: string } | null>(null);
  const [captchaToken, setCaptchaToken] = useState("");
  const [captchaReset, setCaptchaReset] = useState(0);

  const [google, setGoogle] = useState<"checking" | "ready" | "off" | "error">("checking");
  const [googleBusy, setGoogleBusy] = useState(false);
  const [handoff, setHandoff] = useState<string | null>(null);

  /* The API is the only party that knows whether OAuth credentials exist, so
   * the button's promise is checked before it is offered. */
  useEffect(() => {
    let live = true;
    deskApi
      .googleStatus()
      .then((s) => live && setGoogle(s.configured ? "ready" : "off"))
      .catch(() => live && setGoogle("error"));
    return () => {
      live = false;
    };
  }, []);

  /* Is the human check switched on for this server? Off by default. */
  useEffect(() => {
    let live = true;
    deskApi
      .turnstile()
      .then((config) => live && setCaptcha(config))
      .catch(() => live && setCaptcha(null));
    return () => {
      live = false;
    };
  }, []);

  /* Landing back from Google: either a one-time ticket to trade for a session,
   * or a reason the attempt stopped. Read from the URL directly so this page
   * needs no Suspense boundary for `useSearchParams`. */
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const ticket = params.get("handoff");
    const message = params.get("message");
    if (message) setError(message);
    if (!ticket) return;

    setHandoff(ticket);
    setBusy(true);
    deskApi
      .googleExchange(ticket)
      .then((res) => {
        window.history.replaceState({}, "", window.location.pathname);
        router.replace(res.next || "/dashboard");
        router.refresh();
      })
      .catch((err) => {
        setError(describe(err));
        setBusy(false);
        setHandoff(null);
        window.history.replaceState({}, "", window.location.pathname);
      });
  }, [router]);

  /* Already signed in? `/login` is a dead end then — the desk is where the
   * session already works. Skipped when a Google handoff is being completed,
   * because that visit is deliberately re-identifying the browser. */
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("handoff") || params.get("message")) return;
    let live = true;
    deskApi
      .me()
      .then(() => {
        if (!live) return;
        router.replace("/dashboard");
        router.refresh();
      })
      .catch(() => {
        /* not signed in — the form is the right place to be */
      });
    return () => {
      live = false;
    };
  }, [router]);

  const score = useMemo(() => scorePassword(password), [password]);
  const emailValid = EMAIL_RE.test(email.trim());
  const confirmState: "empty" | "match" | "mismatch" = !confirm
    ? "empty"
    : confirm === password
      ? "match"
      : "mismatch";

  function switchMode(next: Mode) {
    if (next === mode) return;
    setMode(next);
    setError(null);
    setForgot(false);
    setPassword("");
    setConfirm("");
    setCaptchaToken("");
    setCaptchaReset((value) => value + 1);
  }

  function refreshCaptcha() {
    setCaptchaToken("");
    setCaptchaReset((value) => value + 1);
  }

  function captchaBlocks(): boolean {
    if (!captcha?.configured || captchaToken) return false;
    setError("Complete the human check above before continuing.");
    return true;
  }

  function startGoogle() {
    if (google !== "ready") return;
    setError(null);
    setGoogleBusy(true);
    window.location.href = "/api/desk/auth/google/start?next=%2Fdashboard";
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;

    // The form is `noValidate` so the desk's own voice reports problems instead
    // of the browser's tooltip. These checks cover everything the API would
    // reject anyway, so a typo never costs a round trip.
    const address = email.trim();
    if (!EMAIL_RE.test(address)) {
      setError("Enter a valid email address, like you@example.com.");
      return;
    }
    // The 10-character policy is for NEW passwords only: an existing account
    // (e.g. the demo login) must still be able to sign in with its old password.
    if (mode === "signup" && password.length < 10) {
      setError("Passwords are at least 10 characters.");
      return;
    }
    if (mode === "signup" && (!/[A-Za-z]/.test(password) || !/\d/.test(password))) {
      setError("Use at least one letter and one number.");
      return;
    }
    if (mode === "signup" && !confirm) {
      setError("Repeat your password in the confirm box.");
      return;
    }
    if (mode === "signup" && confirm !== password) {
      setError("The two passwords do not match.");
      return;
    }
    if (mode === "signup" && !terms) {
      setError("Please accept the terms and the risk disclosure to continue.");
      return;
    }

    if (captchaBlocks()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "signin") {
        const result = await deskApi.login(address, password, honeypot, captchaToken);
        if ("two_factor_required" in result) {
          setChallenge(result);
          setCode("");
          setBusy(false);
          return;
        }
      } else {
        await deskApi.register(address, name.trim() || address.split("@")[0], password, honeypot, captchaToken);
      }
      router.push("/dashboard");
      router.refresh();
    } catch (err) {
      setError(describe(err));
      setBusy(false);
      refreshCaptcha();
    }
  }

  async function submitChallenge(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !challenge) return;
    const trimmed = code.trim();
    if (!/^\d{4,8}$/.test(trimmed)) {
      setError("Enter the code from your email.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await deskApi.twoFactorVerify(challenge.email, trimmed);
      router.push("/dashboard");
      router.refresh();
    } catch (err) {
      setError(describe(err));
      setBusy(false);
    }
  }

  async function requestResetCode() {
    const address = email.trim();
    if (!EMAIL_RE.test(address)) {
      setError("Enter a valid email address, like you@example.com.");
      return;
    }
    if (captchaBlocks()) return;
    setBusy(true);
    setError(null);
    setResetHint(null);
    try {
      const result = await deskApi.forgotPassword(address, honeypot, captchaToken);
      if (result.delivery === "not_configured" && !result.debug_code) {
        setError(
          "Email delivery is not configured on this server yet. Ask desk staff to reset your password, or sign in with Google if your address is linked.",
        );
        setBusy(false);
        return;
      }
      setResetStep("code");
      setResetHint(
        result.debug_code
          ? `Dev mode — your code is ${result.debug_code}`
          : "If that address has an account, a 6-digit code is on its way. It expires in 15 minutes.",
      );
      refreshCaptcha();
    } catch (err) {
      setError(describe(err));
      refreshCaptcha();
    } finally {
      setBusy(false);
    }
  }

  async function submitReset() {
    if (busy) return;
    const address = email.trim();
    if (!/^\d{4,8}$/.test(resetCode.trim())) {
      setError("Enter the 6-digit code from the email.");
      return;
    }
    if (resetPassword.length < 10) {
      setError("Passwords are at least 10 characters.");
      return;
    }
    if (!/[A-Za-z]/.test(resetPassword) || !/\d/.test(resetPassword)) {
      setError("Use at least one letter and one number.");
      return;
    }
    if (resetPassword !== resetConfirm) {
      setError("The two passwords do not match.");
      return;
    }
    if (captchaBlocks()) return;
    setBusy(true);
    setError(null);
    try {
      await deskApi.resetPassword(address, resetCode.trim(), resetPassword, honeypot, captchaToken);
      refreshCaptcha();
      setForgot(false);
      setResetStep("email");
      setResetCode("");
      setResetPassword("");
      setResetConfirm("");
      setResetHint(null);
      setPassword("");
      setNotice("Password updated. Sign in with your new password.");
    } catch (err) {
      setError(describe(err));
      refreshCaptcha();
    } finally {
      setBusy(false);
    }
  }

  function cancelForgot() {
    setForgot(false);
    setResetStep("email");
    setResetCode("");
    setResetPassword("");
    setResetConfirm("");
    setResetHint(null);
    if (error) setError(null);
  }

  const disabledGoogle = googleBusy || busy || google !== "ready";

  return (
    <div className="w-full max-w-[27.5rem]">
      <div className="relative w-full overflow-hidden rounded-[22px] border border-white/[0.11] bg-[linear-gradient(180deg,rgba(21,27,38,0.97),rgba(12,16,23,0.99))] p-6 shadow-[inset_0_1px_0_rgba(255,255,255,0.07),0_50px_100px_-48px_rgba(0,0,0,0.95)] backdrop-blur-xl sm:p-8">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-x-10 top-0 h-px bg-gradient-to-r from-transparent via-[#f0b90b]/85 to-transparent"
        />
        <span
          aria-hidden
          className="pointer-events-none absolute -top-28 left-1/2 h-52 w-[72%] -translate-x-1/2 rounded-full bg-[#f0b90b]/[0.07] blur-3xl"
        />
        <header className="relative">
          {/* Below lg the marketing panel is hidden, and its <h1> with it — which
              left the page with no heading at all on a phone. This one is
              screen-reader only and hidden again at lg, so exactly one h1 is in
              the accessibility tree at every breakpoint. */}
          <h1 className="sr-only lg:hidden">
            {mode === "signin" ? "Sign in to SABAY Analytics" : "Create a SABAY Analytics account"}
          </h1>
          <p className="flex items-center gap-1.5 font-mono text-[10px] tracking-[0.24em] text-[#e9bd4f] uppercase">
            {mode === "signup" ? <GiftIcon className="h-3.5 w-3.5" /> : null}
            {mode === "signin" ? "Desk access" : "Free plan"}
          </p>
          <h2
            className="mt-2.5 text-[2.15rem] leading-[1.04] tracking-[-0.02em] text-[#f8f6f0] sm:text-[2.4rem]"
            style={{ fontFamily: "var(--font-serif-face), Georgia, serif", fontWeight: 400 }}
          >
            {mode === "signin" ? (
              <>
                Welcome <em className="text-[#e9bd4f]" style={{ fontStyle: "italic" }}>back</em>
              </>
            ) : (
              <>
                Open your <em className="text-[#e9bd4f]" style={{ fontStyle: "italic" }}>desk</em>
              </>
            )}
          </h2>
          <p className="mt-2.5 text-[14px] leading-[1.65] text-[#a7b1be]">
            {mode === "signin"
              ? "Sign in to pick the desk back up where you left it."
              : "Three reads a day, the live scanner and the public record. No card."}
          </p>
        </header>

        <div
          role="tablist"
          aria-label="Authentication mode"
          className="mt-6 grid grid-cols-2 gap-1 rounded-[12px] border border-white/[0.09] bg-black/25 p-1"
        >
          {(
            [
              { id: "signin", label: "Sign in" },
              { id: "signup", label: "Create account" },
            ] as const
          ).map((tab) => {
            const active = mode === tab.id;
            return (
              <button
                key={tab.id}
                role="tab"
                type="button"
                aria-selected={active}
                onClick={() => switchMode(tab.id)}
                className={[
                  "rounded-[9px] px-3 py-2.5 text-[13.5px] font-medium transition-all duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]",
                  // The selected tab was a dark pill on a dark track, so the two
                  // read as equal buttons. It now carries the brand accent.
                  //
                  // These are literals, not theme tokens, on purpose: this card
                  // is a dark island that stays dark in both themes (the
                  // generator pins its literals), so a token here would flip to
                  // ink while the card stayed black — which is exactly the
                  // dark-on-dark this replaces.
                  active
                    ? "bg-[#f0b90b]/[0.16] text-[#fbf6e6] shadow-[inset_0_0_0_1px_rgba(240,185,11,0.5)]"
                    : "text-[#98a3b0] hover:text-[#e8ecf1]",
                ].join(" ")}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Google, in the three states the server can actually be in. A dead
            button is never shown: that reads as a broken product. */}
        {google === "off" || google === "error" ? (
          <div className="mt-5 mb-3 flex items-center gap-2.5 rounded-[12px] border border-white/[0.09] bg-white/[0.03] px-3.5 py-2.5">
            <Info className="h-4 w-4 shrink-0 text-[#98a3b0]" aria-hidden />
            <p className="text-[12px] leading-relaxed text-[#a6b1bd]">
              {google === "off"
                ? "Google sign-in is unavailable — continue with your email below."
                : "Couldn't reach the sign-in server to check Google — continue with your email below."}
            </p>
          </div>
        ) : (
          <button
            type="button"
            onClick={startGoogle}
            disabled={disabledGoogle}
            aria-describedby="google-state"
            className={[
              "group mt-4 flex h-12 w-full items-center justify-center gap-2.5 rounded-[12px] border px-4 text-[14px] font-medium transition-all duration-200",
              "border-white/[0.15] bg-white/[0.05] text-[#f7f8fb]",
              "hover:border-white/[0.28] hover:bg-white/[0.09] active:translate-y-px",
              "disabled:cursor-progress disabled:opacity-60",
            ].join(" ")}
          >
            {googleBusy || google === "checking" ? (
              <Loader2 className="h-4 w-4 animate-spin text-[#a6b1bd]" aria-hidden />
            ) : (
              <GoogleMark className="h-[17px] w-[17px]" />
            )}
            {google === "checking"
              ? "Checking Google sign-in…"
              : mode === "signin"
                ? "Continue with Google"
                : "Sign up with Google"}
          </button>
        )}

        <p id="google-state" className="sr-only">
          {google === "off"
            ? "Google sign-in is not configured on this server."
            : google === "error"
              ? "Google sign-in availability could not be checked because the server is unreachable."
              : "Google sign-in opens a consent screen on accounts.google.com."}
        </p>

        {/* The divider only earns its space when there is a second option above it. */}
        {google === "off" || google === "error" ? null : (
          <div className="my-5 flex items-center gap-3">
            <span className="h-px flex-1 bg-white/[0.10]" />
            <span className="font-mono text-[10px] tracking-[0.2em] text-[#8f9aa8] uppercase">
              or with email
            </span>
            <span className="h-px flex-1 bg-white/[0.10]" />
          </div>
        )}

        {signedOut && !error ? (
          <div
            role="status"
            className="mt-4 mb-4 flex items-start gap-2.5 rounded-[12px] border border-[#0ecb81]/25 bg-[#0ecb81]/[0.07] px-3.5 py-3"
          >
            <Check className="mt-px h-4 w-4 shrink-0 text-[#0ecb81]" aria-hidden />
            <p className="text-[13px] leading-relaxed text-[#a9d8c8]">
              Signed out. The session was ended on the server, not just hidden in this tab.
            </p>
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="mt-4 mb-4 flex items-start gap-2.5 rounded-[12px] border border-[#ff6b7d]/25 bg-[#ff6b7d]/[0.07] px-3.5 py-3"
          >
            <AlertCircle className="mt-px h-4 w-4 shrink-0 text-[#ff6b7d]" aria-hidden />
            <p className="text-[13px] leading-relaxed text-[#ffa7ad]">{error}</p>
          </div>
        ) : null}

        {notice ? (
          <div
            role="status"
            className="mt-4 mb-4 flex items-start gap-2.5 rounded-[12px] border border-[#0ecb81]/25 bg-[#0ecb81]/[0.07] px-3.5 py-3"
          >
            <Check className="mt-px h-4 w-4 shrink-0 text-[#0ecb81]" aria-hidden />
            <p className="text-[13px] leading-relaxed text-[#a9d8c8]">{notice}</p>
          </div>
        ) : null}

        {handoff ? (
          <div className="mt-4 mb-4 flex items-center gap-2.5 rounded-[12px] border border-[#d4a017]/30 bg-[#d4a017]/[0.08] px-3.5 py-3">
            <Loader2 className="h-4 w-4 animate-spin text-[#f0b90b]" aria-hidden />
            <p className="text-[13px] text-[#e0cd9f]">Completing sign-in with Google…</p>
          </div>
        ) : null}

        {challenge ? (
          <form onSubmit={submitChallenge} noValidate className="space-y-4">
            <div className="rounded-[10px] border border-white/[0.10] bg-white/[0.03] p-3.5">
              <p className="flex items-center gap-1.5 text-[13px] font-semibold text-[#e4e9ef]">
                <ShieldCheck className="h-3.5 w-3.5 text-[#25dca0]" aria-hidden />
                Two-factor sign-in
              </p>
              <p className="mt-1.5 text-[12.5px] leading-relaxed text-[#a6b1bd]">
                {challenge.sent
                  ? `A 6-digit code was sent to ${challenge.email}. It expires in ${Math.round(challenge.expires_in / 60)} minutes.`
                  : `Email delivery is not configured, so no code could be sent to ${challenge.email}. Ask desk staff to disable 2FA for this account.`}
              </p>
              {challenge.debug_code ? (
                <p className="mt-2 font-mono text-[11px] text-[#f0b90b]">Dev mode — your code is {challenge.debug_code}</p>
              ) : null}
            </div>
            <Field
              id={`${ids}-code`}
              label="Email code"
              icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
              autoComplete="one-time-code"
              inputMode="numeric"
              placeholder="000000"
              value={code}
              onChange={(v) => {
                setCode(v.replace(/[^0-9]/g, "").slice(0, 8));
                if (error) setError(null);
              }}
              required
            />
            <div className="flex items-center gap-2">
              <button
                type="submit"
                disabled={busy}
                className="group flex h-12 flex-1 items-center justify-center gap-2 rounded-[12px] bg-gradient-to-b from-[#f6c84a] to-[#e2a90a] px-4 text-[14.5px] font-semibold text-[#17140b] shadow-[0_1px_0_rgba(255,255,255,0.4)_inset,0_20px_40px_-22px_rgba(240,185,11,0.75)] transition-all duration-200 hover:from-[#f9d267] hover:to-[#eeb71b] active:translate-y-px disabled:opacity-60"
              >
                {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
                Verify and sign in
              </button>
              <button
                type="button"
                onClick={() => {
                  setChallenge(null);
                  setCode("");
                  setError(null);
                }}
                className="h-12 rounded-[12px] border border-white/[0.14] px-4 text-[13px] text-[#a6b1bd] transition-colors hover:border-white/25 hover:text-[#e4e9ef]"
              >
                Back
              </button>
            </div>
          </form>
        ) : (
        <form onSubmit={submit} noValidate className="space-y-4">
          {mode === "signup" ? (
            <Field
              id={`${ids}-name`}
              label="Name"
              icon={<User className="h-[15px] w-[15px]" aria-hidden />}
              autoComplete="name"
              placeholder="Dara Sok"
              value={name}
              onChange={setName}
              required
            />
          ) : null}

          <Field
            id={`${ids}-email`}
            label="Email"
            type="email"
            icon={<Mail className="h-[15px] w-[15px]" aria-hidden />}
            autoComplete="email"
            inputMode="email"
            placeholder="you@example.com"
            value={email}
            onChange={setEmail}
            required
            trailing={
              emailValid ? (
                <Check className="h-3.5 w-3.5 text-[#25dca0]" strokeWidth={3} aria-label="Looks valid" />
              ) : undefined
            }
          />

          {forgot ? (
            <div className="rounded-[10px] border border-white/[0.10] bg-white/[0.03] p-3.5">
              {resetStep === "email" ? (
                <>
                  <p className="text-[13px] font-semibold text-[#e4e9ef]">Reset your password</p>
                  <p className="mt-1.5 text-[12.5px] leading-relaxed text-[#a6b1bd]">
                    Enter your account email above and we will send a 6-digit code to reset the
                    password. If your address is linked to Google you can also sign in with Google.
                  </p>
                  <button
                    type="button"
                    onClick={() => void requestResetCode()}
                    disabled={busy}
                    className="mt-3 inline-flex h-9 items-center gap-1.5 rounded-[10px] bg-gradient-to-b from-[#f6c84a] to-[#e2a90a] px-3.5 text-[13px] font-semibold text-[#17140b] hover:from-[#f9d267] hover:to-[#eeb71b] disabled:opacity-60"
                  >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : null}
                    Send reset code
                  </button>
                </>
              ) : (
                <div className="space-y-3">
                  <p className="text-[13px] font-semibold text-[#e4e9ef]">Enter the code and a new password</p>
                  {resetHint ? <p className="text-[12px] leading-relaxed text-[#a6b1bd]">{resetHint}</p> : null}
                  <Field
                    id={`${ids}-reset-code`}
                    label="Reset code"
                    icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    placeholder="000000"
                    value={resetCode}
                    onChange={(v) => {
                      setResetCode(v.replace(/[^0-9]/g, "").slice(0, 8));
                      if (error) setError(null);
                    }}
                    required
                  />
                  <Field
                    id={`${ids}-reset-password`}
                    label="New password"
                    type="password"
                    icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
                    autoComplete="new-password"
                    placeholder="At least 10 characters"
                    value={resetPassword}
                    onChange={(v) => {
                      setResetPassword(v);
                      if (error) setError(null);
                    }}
                    required
                    minLength={10}
                  />
                  <Field
                    id={`${ids}-reset-confirm`}
                    label="Confirm new password"
                    type="password"
                    icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
                    autoComplete="new-password"
                    placeholder="Repeat your new password"
                    value={resetConfirm}
                    onChange={(v) => {
                      setResetConfirm(v);
                      if (error) setError(null);
                    }}
                    required
                    minLength={10}
                  />
                  <button
                    type="button"
                    onClick={() => void submitReset()}
                    disabled={busy}
                    className="inline-flex h-10 items-center gap-1.5 rounded-[10px] bg-gradient-to-b from-[#f6c84a] to-[#e2a90a] px-3.5 text-[13px] font-semibold text-[#17140b] hover:from-[#f9d267] hover:to-[#eeb71b] disabled:opacity-60"
                  >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : null}
                    Set new password
                  </button>
                </div>
              )}
              <button
                type="button"
                onClick={cancelForgot}
                className="mt-2.5 inline-flex items-center gap-1 text-[12.5px] font-medium text-[#f0b90b] hover:text-[#e6cd9b]"
              >
                Back to sign in
                <ArrowRight className="h-3 w-3" aria-hidden />
              </button>
            </div>
          ) : (
            <>
              <Field
                id={`${ids}-password`}
                label="Password"
                type={showPassword ? "text" : "password"}
                icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
                autoComplete={mode === "signin" ? "current-password" : "new-password"}
                placeholder={mode === "signin" ? "••••••••" : "At least 10 characters"}
                value={password}
                onChange={(v) => {
                  setPassword(v);
                  if (error) setError(null);
                }}
                onKeyUp={(e) => setCapsLock(e.getModifierState?.("CapsLock") ?? false)}
                required
                minLength={10}
                trailing={
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    className="grid h-8 w-8 place-items-center rounded-[8px] text-[#7c8794] transition-colors hover:bg-white/[0.07] hover:text-[#e4e9ef]"
                  >
                    {showPassword ? <EyeOff className="h-[16px] w-[16px]" /> : <Eye className="h-[16px] w-[16px]" />}
                  </button>
                }
              />

              {/* Sign-up only: a second look at the password, because a typo here
                  is the most common way a new account gets locked out. */}
              {mode === "signup" ? (
                <>
                  <Field
                    id={`${ids}-confirm`}
                    label="Confirm password"
                    type={showConfirm ? "text" : "password"}
                    icon={<Lock className="h-[15px] w-[15px]" aria-hidden />}
                    autoComplete="new-password"
                    placeholder="Repeat your password"
                    value={confirm}
                    onChange={(v) => {
                      setConfirm(v);
                      if (error) setError(null);
                    }}
                    required
                    minLength={10}
                    aria-invalid={confirmState === "mismatch"}
                    aria-describedby={`${ids}-confirm-state`}
                    trailing={
                      <div className="flex items-center gap-1">
                        {confirmState === "match" ? (
                          <Check className="h-3.5 w-3.5 text-[#25dca0]" strokeWidth={3} aria-hidden />
                        ) : null}
                        {confirmState === "mismatch" ? (
                          <X className="h-3.5 w-3.5 text-[#ff6b7d]" strokeWidth={3} aria-hidden />
                        ) : null}
                        <button
                          type="button"
                          onClick={() => setShowConfirm((v) => !v)}
                          aria-label={showConfirm ? "Hide password confirmation" : "Show password confirmation"}
                          aria-pressed={showConfirm}
                          className="grid h-8 w-8 place-items-center rounded-[8px] text-[#7c8794] transition-colors hover:bg-white/[0.07] hover:text-[#e4e9ef]"
                        >
                          {showConfirm ? <EyeOff className="h-[16px] w-[16px]" /> : <Eye className="h-[16px] w-[16px]" />}
                        </button>
                      </div>
                    }
                  />
                  <p
                    id={`${ids}-confirm-state`}
                    aria-live="polite"
                    className={[
                      "flex items-center gap-1.5 font-mono text-[9.5px] tracking-[0.12em] uppercase transition-colors",
                      confirmState === "match"
                        ? "text-[#25dca0]"
                        : confirmState === "mismatch"
                          ? "text-[#ff6b7d]"
                          : "text-[#6f7a76]",
                    ].join(" ")}
                  >
                    {confirmState === "match"
                      ? "Passwords match"
                      : confirmState === "mismatch"
                        ? "Passwords do not match yet"
                        : "Both boxes must be identical"}
                  </p>
                </>
              ) : null}
            </>
          )}

          {mode === "signup" && password && !forgot ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2.5">
                <div className="flex flex-1 gap-1" aria-hidden>
                  {[0, 1, 2, 3].map((i) => (
                    <span
                      key={i}
                      className={[
                        "h-[3px] flex-1 rounded-full transition-colors duration-300",
                        i < score ? PASSWORD_HINTS[Math.max(score - 1, 0)].tone : "bg-white/[0.10]",
                      ].join(" ")}
                    />
                  ))}
                </div>
                <span className="w-[74px] text-right font-mono text-[9.5px] tracking-[0.12em] text-[#98a3b0] uppercase">
                  {PASSWORD_HINTS[Math.max(score - 1, 0)].label}
                </span>
              </div>
              <ul className="grid grid-cols-2 gap-x-4 gap-y-1">
                {[
                  ["10+ characters", password.length >= 10],
                  ["Upper and lower case", /[a-z]/.test(password) && /[A-Z]/.test(password)],
                  ["A number", /\d/.test(password)],
                  ["A symbol", /[^A-Za-z0-9]/.test(password)],
                ].map(([label, met]) => (
                  <li
                    key={String(label)}
                    className={[
                      "flex items-center gap-1.5 text-[11.5px] transition-colors",
                      met ? "text-[#25dca0]" : "text-[#6f7a76]",
                    ].join(" ")}
                  >
                    <Check
                      className={["h-2.5 w-2.5", met ? "opacity-100" : "opacity-35"].join(" ")}
                      strokeWidth={3.5}
                      aria-hidden
                    />
                    {label}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {capsLock && !forgot ? (
            <p className="font-mono text-[9.5px] tracking-[0.12em] text-[#e6b45c] uppercase">Caps Lock is on</p>
          ) : null}

          {mode === "signin" && !forgot ? (
            <div className="flex items-center justify-between pt-0.5">
              <Checkbox
                label="Keep me signed in"
                checked={keepSignedIn}
                onChange={(e) => setKeepSignedIn(e.currentTarget.checked)}
              />
              <button
                type="button"
                onClick={() => {
                  setForgot(true);
                  setResetStep("email");
                  setResetHint(null);
                  setError(null);
                  setNotice(null);
                }}
                className="text-[13px] text-[#98a3b0] underline decoration-white/20 underline-offset-4 transition-colors hover:text-[#f0b90b]"
              >
                Forgot password?
              </button>
            </div>
          ) : null}

          {mode === "signup" && !forgot ? (
            <Checkbox
              align="start"
              checked={terms}
              onChange={(e) => setTerms(e.currentTarget.checked)}
              label={
                <>
                  I accept the{" "}
                  <Link
                    href="/legal/terms"
                    className="text-[#ccd3db] underline decoration-white/25 underline-offset-2 hover:text-[#f0b90b]"
                  >
                    Terms
                  </Link>{" "}
                  and the{" "}
                  <Link
                    href="/legal/risk"
                    className="text-[#ccd3db] underline decoration-white/25 underline-offset-2 hover:text-[#f0b90b]"
                  >
                    risk disclosure
                  </Link>
                  .
                </>
              }
            />
          ) : null}

          <input
            type="text"
            name="website"
            tabIndex={-1}
            autoComplete="off"
            aria-hidden="true"
            value={honeypot}
            onChange={(event) => setHoneypot(event.target.value)}
            className="pointer-events-none absolute -left-[9999px] h-0 w-0 opacity-0"
          />

          {captcha?.configured ? (
            <div className="space-y-1.5">
              <Turnstile siteKey={captcha.site_key} onToken={setCaptchaToken} resetKey={captchaReset} />
              <p className="text-center font-mono text-[9.5px] tracking-[0.14em] text-[#7c8794] uppercase">
                Human verification
              </p>
            </div>
          ) : null}

          {!forgot ? (
            <button
              type="submit"
              disabled={busy}
              className="group mt-3 flex h-12 w-full items-center justify-center gap-2 rounded-[12px] bg-gradient-to-b from-[#f6c84a] to-[#e2a90a] px-4 text-[14.5px] font-semibold text-[#17140b] shadow-[0_1px_0_rgba(255,255,255,0.4)_inset,0_20px_40px_-22px_rgba(240,185,11,0.75)] transition-all duration-200 hover:from-[#f9d267] hover:to-[#eeb71b] active:translate-y-px disabled:opacity-60"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
              {mode === "signin" ? "Sign in to the desk" : "Create my account"}
              {!busy ? (
                <ArrowRight className="h-3.5 w-3.5 transition-transform duration-200 group-hover:translate-x-0.5" aria-hidden />
              ) : null}
            </button>
          ) : null}
        </form>
        )}

        {/* The tab switch above already offers both modes. A second "Create an
            account" link at the bottom of the same card gave a new visitor two
            competing ways to do the same thing, so the card closes on the
            server-side facts instead. */}
        <p className="relative mt-6 flex items-center justify-center gap-2 border-t border-white/[0.08] pt-5 text-center text-[12.5px] text-[#96a1ae]">
          <ShieldCheck className="h-4 w-4 text-[#25dca0]/80" aria-hidden />
          Session stays on this device until you sign out
        </p>
      </div>

      <p className="mx-auto mt-5 flex max-w-[24rem] items-center justify-center gap-1.5 text-center text-[12.5px] leading-relaxed text-[#8f9aa8]">
        <ShieldCheck className="h-3 w-3 shrink-0 text-[#25dca0]/60" aria-hidden />
        Analysis and education only — the desk never places an order.
      </p>
    </div>
  );
}

/* ── checkbox — the native box, painted in the brand accent ───────── */

function Checkbox({
  label,
  align = "center",
  ...props
}: { label: React.ReactNode; align?: "center" | "start" } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label
      className={[
        "group inline-flex cursor-pointer gap-2 text-[13px] leading-relaxed text-[#a6b1bd] transition-colors hover:text-[#e4e9ef]",
        align === "center" ? "items-center" : "items-start",
      ].join(" ")}
    >
      <span className={["relative grid h-3.5 w-3.5 shrink-0 place-items-center", align === "start" ? "mt-0.5" : ""].join(" ")}>
        <input
          type="checkbox"
          className="peer absolute inset-0 h-full w-full cursor-pointer appearance-none rounded-[4px] border border-white/25 bg-white/[0.04] transition-colors checked:border-[#f0b90b] checked:bg-[#f0b90b] focus-visible:ring-2 focus-visible:ring-[#f0b90b]/40 focus-visible:ring-offset-1 focus-visible:ring-offset-[#141a26]"
          {...props}
        />
        <Check
          className="pointer-events-none relative h-2.5 w-2.5 translate-y-px text-[#1a1d23] opacity-0 transition-opacity peer-checked:opacity-100"
          strokeWidth={4}
          aria-hidden
        />
      </span>
      <span>{label}</span>
    </label>
  );
}

/* ── one field, shared by every input on the card ─────────────────── */

function Field({
  id,
  label,
  icon,
  trailing,
  value,
  onChange,
  ...props
}: {
  id: string;
  label: string;
  icon: React.ReactNode;
  trailing?: React.ReactNode;
  value: string;
  onChange: (value: string) => void;
} & Omit<React.InputHTMLAttributes<HTMLInputElement>, "id" | "value" | "onChange">) {
  return (
    <div>
      <label
        htmlFor={id}
        className="mb-2 block font-mono text-[10px] tracking-[0.2em] text-[#9ba6b4] uppercase"
      >
        {label}
      </label>
      <div className="group flex items-center gap-3 rounded-[12px] border border-white/[0.12] bg-white/[0.04] px-3.5 transition-all duration-200 focus-within:border-[#e9bd4f]/80 focus-within:bg-white/[0.065] focus-within:shadow-[0_0_0_3px_rgba(233,189,79,0.14)]">
        <span className="text-[#7c8794] transition-colors group-focus-within:text-[#f0b90b]">{icon}</span>
        <input
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="h-12 min-w-0 flex-1 bg-transparent text-[14.5px] text-[#f2f3ee] outline-none placeholder:text-[#5f6a66]"
          {...props}
        />
        {trailing}
      </div>
    </div>
  );
}
