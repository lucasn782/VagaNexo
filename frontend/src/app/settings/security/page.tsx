"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { MfaSettings } from "@/components/auth/mfa-settings";
import {
  ApiError,
  changePasswordRequest,
  fetchAuthSessions,
  revokeAuthSession,
  revokeOtherAuthSessions,
  type AuthSessionSummary,
} from "@/lib/api";

export default function SecuritySettingsPage() {
  const router = useRouter();
  const [sessions, setSessions] = useState<AuthSessionSummary[]>([]);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const loadSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      setSessions(await fetchAuthSessions());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load sessions.");
    } finally {
      setLoadingSessions(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchAuthSessions()
      .then((items) => {
        if (active) setSessions(items);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Unable to load sessions.");
        }
      })
      .finally(() => {
        if (active) setLoadingSessions(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handlePasswordChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    if (newPassword !== confirmation) {
      setError("The passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await changePasswordRequest(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmation("");
      setMessage("Password changed. Other active sessions were signed out.");
      await loadSessions();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to change password.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRevoke(session: AuthSessionSummary) {
    setError(null);
    try {
      await revokeAuthSession(session.id);
      await loadSessions();
      if (session.is_current) {
        router.replace("/login");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to revoke session.");
    }
  }

  async function handleRevokeOthers() {
    if (!window.confirm("Sign out all other active sessions?")) {
      return;
    }
    setError(null);
    setMessage(null);
    try {
      const result = await revokeOtherAuthSessions();
      setMessage(`${result.revoked_count} other session(s) signed out.`);
      await loadSessions();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to revoke sessions.");
    }
  }

  return (
    <main className="mx-auto max-w-3xl space-y-6 p-6">
      <header className="flex items-center justify-between border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold">Security settings</h1>
          <p className="text-sm text-muted-foreground">Manage sign-in verification, passwords, and sessions.</p>
        </div>
        <Link href="/" className="text-sm underline">Back to profiles</Link>
      </header>

      {message ? <p role="status" className="text-sm">{message}</p> : null}
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}

      <MfaSettings onSessionsChanged={loadSessions} />

      <section className="space-y-4 rounded-lg border border-border bg-card p-5">
        <h2 className="font-medium">Change password</h2>
        <form onSubmit={handlePasswordChange} className="grid gap-3 sm:grid-cols-2">
          <input
            aria-label="Current password"
            type="password"
            autoComplete="current-password"
            required
            value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)}
            placeholder="Current password"
            className="rounded-md border border-input bg-background px-3 py-2 text-sm"
          />
          <input
            aria-label="New password"
            type="password"
            autoComplete="new-password"
            minLength={8}
            maxLength={256}
            required
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            placeholder="New password"
            className="rounded-md border border-input bg-background px-3 py-2 text-sm"
          />
          <input
            aria-label="Confirm new password"
            type="password"
            autoComplete="new-password"
            minLength={8}
            maxLength={256}
            required
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder="Confirm new password"
            className="rounded-md border border-input bg-background px-3 py-2 text-sm"
          />
          <Button type="submit" disabled={submitting}>
            {submitting ? "Updating..." : "Change password"}
          </Button>
        </form>
      </section>

      <section className="space-y-4 rounded-lg border border-border bg-card p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="font-medium">Active sessions</h2>
            <p className="text-sm text-muted-foreground">Review and revoke sessions for this account.</p>
          </div>
          <Button variant="outline" onClick={() => void handleRevokeOthers()}>
            Sign out other sessions
          </Button>
        </div>
        {loadingSessions ? (
          <p className="text-sm text-muted-foreground">Loading sessions...</p>
        ) : sessions.length === 0 ? (
          <p className="text-sm text-muted-foreground">No active sessions.</p>
        ) : (
          <ul className="space-y-3">
            {sessions.map((session) => (
              <li key={session.id} className="flex flex-col justify-between gap-3 rounded-md border border-border p-3 sm:flex-row sm:items-center">
                <div className="text-sm">
                  <p className="font-medium">
                    {session.user_agent_summary || "Unknown device"}
                    {session.is_current ? " · This device" : ""}
                  </p>
                  <p className="text-muted-foreground">
                    {session.ip_prefix || "Unknown network"} · Last active {new Date(session.last_seen_at).toLocaleString()}
                  </p>
                </div>
                <Button variant="outline" size="sm" onClick={() => void handleRevoke(session)}>
                  Revoke
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
