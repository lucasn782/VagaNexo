"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/components/auth/auth-provider";
import { ApiError, type MfaMethod } from "@/lib/api";

export default function MfaLoginPage() {
  const { verifyMfa, cancelMfa, challengeExpiresAt, phase } = useAuth();
  const [method, setMethod] = useState<MfaMethod>("totp");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (challengeExpiresAt === null) return;
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, challengeExpiresAt - Date.now()));
    return () => window.clearTimeout(timer);
  }, [challengeExpiresAt]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await verifyMfa(method, code);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to verify your code.");
    } finally {
      setCode("");
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true);
    try {
      await cancelMfa();
    } catch {
      setError("Could not cancel sign-in. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <section className="w-full max-w-sm space-y-4 rounded-lg border border-border bg-card p-6">
        <h1 className="text-xl font-semibold">Verify your sign-in</h1>
        {expired || phase !== "mfa_required" ? (
          <p>Start a new sign-in to get a fresh challenge.</p>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <label className="block text-sm">
              Verification method
              <select className="mt-1 block w-full rounded border bg-background p-2"
                value={method} onChange={(event) => {
                  setMethod(event.target.value === "totp" ? "totp" : "recovery_code");
                  setCode("");
                }} disabled={busy}>
                <option value="totp">Authenticator app</option>
                <option value="recovery_code">Recovery code</option>
              </select>
            </label>
            <label className="block text-sm">
              {method === "totp" ? "Six-digit code" : "Recovery code"}
              <input className="mt-1 block w-full rounded border bg-background p-2"
                inputMode={method === "totp" ? "numeric" : "text"}
                autoComplete={method === "totp" ? "one-time-code" : "off"}
                autoCapitalize="none" spellCheck={false} maxLength={method === "totp" ? 6 : 35}
                pattern={method === "totp" ? "[0-9]{6}" : undefined}
                value={code} onChange={(event) => setCode(event.target.value)} required disabled={busy} />
            </label>
            <Button type="submit" disabled={busy}>Verify code</Button>
          </form>
        )}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="button" variant="outline" onClick={cancel} disabled={busy}>Return to sign-in</Button>
      </section>
    </main>
  );
}
