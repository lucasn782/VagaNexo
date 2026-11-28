"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { ApiError, resetPasswordRequest } from "@/lib/api";

export default function ResetPasswordPage() {
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const extracted = params.get("token");
    if (extracted) {
      window.history.replaceState({}, "", "/reset-password");
      window.setTimeout(() => setToken(extracted), 0);
    }
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage(null);
    setError(null);
    if (!token) {
      setError("The reset link is missing or invalid. Request a new link.");
      return;
    }
    if (password !== confirmation) {
      setError("The passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const result = await resetPasswordRequest(token, password);
      setToken(null);
      setPassword("");
      setConfirmation("");
      setMessage(result.detail);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to reset password. Request a new link and try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <section className="w-full max-w-sm space-y-5 rounded-lg border border-border bg-card p-6 shadow-xs">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold">Choose a new password</h1>
          <p className="text-sm text-muted-foreground">
            The reset link is held in memory and sent only after you submit this form.
          </p>
        </div>
        {message ? (
          <div className="space-y-3">
            <p role="status" className="text-sm">{message}</p>
            <Link href="/login" className="text-sm underline">Continue to sign in</Link>
          </div>
        ) : token ? (
          <form onSubmit={handleSubmit} className="space-y-4">
            <label className="block space-y-1.5 text-sm font-medium" htmlFor="password">
              New password
              <input
                id="password"
                type="password"
                autoComplete="new-password"
                minLength={8}
                maxLength={256}
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-2 font-normal"
              />
            </label>
            <label className="block space-y-1.5 text-sm font-medium" htmlFor="confirm-password">
              Confirm password
              <input
                id="confirm-password"
                type="password"
                autoComplete="new-password"
                minLength={8}
                maxLength={256}
                required
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-2 font-normal"
              />
            </label>
            {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting ? "Updating..." : "Reset password"}
            </Button>
          </form>
        ) : (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
              No reset token was provided. Request a new password reset link.
            </p>
            <Link href="/forgot-password" className="text-sm underline">Request a new link</Link>
          </div>
        )}
        {!message ? (
          <p className="text-center text-sm">
            <Link href="/login" className="underline">Back to sign in</Link>
          </p>
        ) : null}
      </section>
    </main>
  );
}
