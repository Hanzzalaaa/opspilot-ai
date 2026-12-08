"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { Notice } from "@/components/data-state";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, errorMessage, getToken, setSession, type SessionUser } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (getToken()) router.replace("/");
  }, [router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const out = await api<{ token: string; user: SessionUser }>("/api/auth/login", { body: { email, password }, anonymous: true });
      setSession(out.token, out.user);
      router.replace("/");
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-5 flex items-center gap-2">
          <span className="grid size-9 place-items-center rounded-lg bg-rail text-[13px] font-bold text-wait">OP</span>
          <span className="display text-xl font-semibold">OpsPilot</span>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-2xl border border-line bg-surface p-6">
          <div>
            <h1 className="display text-2xl font-semibold">Sign in</h1>
            <p className="mt-1 text-[14px] text-muted">Recruitment, sales and finance automations, with a person approving what matters.</p>
          </div>
          <Field label="Email">
            <Input type="email" autoComplete="username" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label="Password">
            <Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          {error ? <Notice tone="error">{error}</Notice> : null}
          <Button type="submit" variant="primary" busy={busy} className="w-full">
            Sign in
          </Button>
        </form>
        <p className="mt-3 text-xs leading-5 text-muted">
          Demo users are <code className="rounded bg-zinc-100 px-1 font-mono text-[12px] text-ink-2">&lt;role&gt;@opspilot.example</code> — for example admin, recruiter,
          hiring_manager, sales_manager, sdr, account_executive, finance_manager or hr_manager. What you can see depends on the role.
        </p>
      </div>
    </main>
  );
}
