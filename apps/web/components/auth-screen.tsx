"use client";

import { ArrowRight, CheckCircle2, Eye, EyeOff, FileCheck2, LockKeyhole, ShieldCheck, Sparkles } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { FieldError, Input, Label } from "@/components/ui/field";

export function AuthScreen({
  onSignIn,
  onDemo,
  demoAvailable = true,
  expired = false,
}: {
  onSignIn: (email: string, password: string) => Promise<void> | void;
  onDemo?: () => Promise<void> | void;
  demoAvailable?: boolean;
  expired?: boolean;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (!email || !password) return;
    setError(undefined);
    setBusy(true);
    try {
      await onSignIn(email, password);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Sign in could not be completed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="relative min-h-screen overflow-hidden bg-ink text-white">
      <div className="auth-grid pointer-events-none absolute inset-0 opacity-50" />
      <div className="relative mx-auto grid min-h-screen max-w-[1500px] lg:grid-cols-[1.05fr_0.95fr]">
        <section className="flex flex-col justify-between px-6 py-7 sm:px-10 lg:px-16 lg:py-12">
          <a className="flex w-fit items-center gap-3" href="#signin" aria-label="ProcureFlow sign in">
            <span className="grid h-10 w-10 place-items-center rounded-2xl bg-mint text-ink"><Sparkles size={18} /></span>
            <span className="font-display text-xl font-bold tracking-tight">ProcureFlow</span>
          </a>

          <div className="my-16 max-w-2xl lg:my-8">
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.06] px-3 py-1.5 text-xs font-semibold text-mint">
              <ShieldCheck size={14} /> Evidence-first procurement
            </div>
            <h1 className="font-display text-[clamp(2.7rem,5vw,5.7rem)] font-semibold leading-[0.96] tracking-[-0.06em]">
              Decisions that stand up to scrutiny.
            </h1>
            <p className="mt-7 max-w-xl text-base leading-7 text-white/60 sm:text-lg">
              Compare every quotation against the same requirements, trace every claim to source evidence, and keep people in control of every financial action.
            </p>
            <div className="mt-10 grid gap-4 sm:grid-cols-3">
              {[
                [FileCheck2, "Source-linked", "Every extracted claim"],
                [LockKeyhole, "Approval-gated", "Every high-impact action"],
                [CheckCircle2, "Audit-ready", "Every workflow event"],
              ].map(([Icon, title, copy]) => {
                const FeatureIcon = Icon as typeof FileCheck2;
                return (
                  <div className="border-l border-white/15 pl-4" key={String(title)}>
                    <FeatureIcon className="mb-3 text-mint" size={18} />
                    <p className="text-sm font-semibold">{String(title)}</p>
                    <p className="mt-1 text-xs leading-5 text-white/45">{String(copy)}</p>
                  </div>
                );
              })}
            </div>
          </div>

          <p className="text-xs text-white/35">ProcureFlow · Human-governed vendor evaluation</p>
        </section>

        <section className="flex items-center justify-center bg-canvas px-5 py-12 text-ink sm:px-10 lg:rounded-l-[3rem]" id="signin">
          <div className="w-full max-w-md">
            {expired ? (
              <div className="mb-5 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950" role="alert">
                <p className="font-semibold">Your session expired</p>
                <p className="mt-1 text-xs leading-5 text-amber-900/70">Sign in again to protect your approval and audit context.</p>
              </div>
            ) : null}
            <p className="text-xs font-bold uppercase tracking-[0.18em] text-evergreen/70">Secure workspace</p>
            <h2 className="mt-3 font-display text-3xl font-semibold tracking-[-0.04em]">Welcome back</h2>
            <p className="mt-2 text-sm leading-6 text-ink/55">
              {demoAvailable
                ? "Use your organization account, or explore the fully seeded workspace."
                : "Use your organization account to enter the secure workspace."}
            </p>

            <form className="mt-8 space-y-5" noValidate onSubmit={submit}>
              <div>
                <Label htmlFor="email">Work email</Label>
                <Input id="email" onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" type="email" value={email} />
                <FieldError>{submitted && !email ? "Enter your work email." : undefined}</FieldError>
              </div>
              <div>
                <Label htmlFor="password">Password</Label>
                <div className="relative">
                  <Input className="pr-11" id="password" onChange={(event) => setPassword(event.target.value)} placeholder="Enter your password" type={showPassword ? "text" : "password"} value={password} />
                  <button aria-label={showPassword ? "Hide password" : "Show password"} className="absolute inset-y-0 right-0 grid w-11 place-items-center text-ink/45 hover:text-ink" onClick={() => setShowPassword((value) => !value)} type="button">{showPassword ? <EyeOff size={17} /> : <Eye size={17} />}</button>
                </div>
                <FieldError>{submitted && !password ? "Enter your password." : undefined}</FieldError>
              </div>
              <Button className="w-full" loading={busy} type="submit" variant="primary">Sign in securely <ArrowRight size={16} /></Button>
              {error ? <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800" role="alert">{error}</div> : null}
            </form>

            {demoAvailable ? (
              <>
                <div className="my-6 flex items-center gap-3 text-xs text-ink/35"><span className="h-px flex-1 bg-ink/10" />or<span className="h-px flex-1 bg-ink/10" /></div>
                <Button className="w-full bg-white" onClick={() => void onDemo?.()}>
                  <span className="h-2 w-2 rounded-full bg-mint ring-4 ring-mint/20" /> Explore seeded demo
                </Button>
                <div className="mt-4 rounded-xl border border-evergreen/10 bg-evergreen/[0.045] px-3 py-2.5 text-center text-xs leading-5 text-ink/60">
                  <strong className="text-evergreen">Demo mode</strong> · Sample vendors and documents only. No external actions.
                </div>
              </>
            ) : null}
          </div>
        </section>
      </div>
    </main>
  );
}
