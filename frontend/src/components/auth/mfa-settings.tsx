"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError, setInMemoryCsrfToken, type MfaMethod } from "@/lib/api";

type Status = { enabled: boolean; recovery_codes_remaining: number };
type Enrollment = { enrollment_id: string; manual_key: string; qr_png: string; expires_in: number };
type Rotation = { csrf_token: string; recovery_codes: string[] };
type Action = "start" | "confirm" | "cancel" | "disable" | "regenerate";
const prefix = "/api/v1/auth/mfa";
const paths: Record<Action, string> = {
  start: "/enrollment/start", confirm: "/enrollment/confirm", cancel: "/enrollment/cancel",
  disable: "/disable", regenerate: "/recovery-codes/regenerate",
};

function post<T>(action: Action, body: object) {
  return apiRequest<T>(prefix + paths[action], {
    method: "POST", body: JSON.stringify(body), cache: "no-store",
  });
}

export function MfaSettings({ onSessionsChanged }: { onSessionsChanged: () => Promise<void> }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [enrollment, setEnrollment] = useState<Enrollment | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [method, setMethod] = useState<MfaMethod>("totp");
  const [operation, setOperation] = useState<"disable" | "regenerate">("regenerate");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest<Status>(prefix + "/status", { cache: "no-store" })
      .then((result) => { if (active) setStatus(result); })
      .catch(() => { if (active) setError("Unable to load two-factor settings."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!enrollment) return;
    const timer = window.setTimeout(() => {
      setEnrollment(null);
      setCode("");
      setError("Setup expired. Start setup again.");
    }, enrollment.expires_in * 1000);
    return () => window.clearTimeout(timer);
  }, [enrollment]);

  async function perform(action: Action) {
    setBusy(true);
    setError("");
    setFeedback("");
    try {
      if (action === "start") {
        setEnrollment(await post<Enrollment>(action, { current_password: password }));
      } else if (action === "cancel") {
        await post<void>(action, { enrollment_id: enrollment?.enrollment_id });
        setEnrollment(null);
      } else {
        const proof = action === "confirm"
          ? { enrollment_id: enrollment?.enrollment_id, code }
          : { current_password: password, method, code };
        const result = await post<Rotation>(action, proof);
        setInMemoryCsrfToken(result.csrf_token);
        setEnrollment(null);
        setCodes(result.recovery_codes);
        setStatus({ enabled: action !== "disable", recovery_codes_remaining: result.recovery_codes.length });
        await onSessionsChanged();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to update two-factor authentication.");
    } finally {
      setPassword("");
      setCode("");
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void perform(enrollment ? "confirm" : status?.enabled ? operation : "start");
  }

  return (
    <section className="space-y-4 rounded-lg border border-border bg-card p-5">
      <h2 className="font-medium">Two-factor authentication</h2>
      {status && <p className="text-sm">{status.enabled
        ? `Enabled · ${status.recovery_codes_remaining} unused recovery codes`
        : "Disabled"}</p>}
      {codes.length > 0 ? (
        <div className="space-y-2">
          <p className="text-sm">Save these recovery codes now. Each works once and will not be shown again.</p>
          <ul className="space-y-1 font-mono text-xs">{codes.map((item) => <li key={item}>{item}</li>)}</ul>
          <Button type="button" variant="outline" onClick={async () => {
            try {
              await navigator.clipboard.writeText(codes.join("\n"));
              setFeedback("Recovery codes copied.");
            } catch {
              setError("Copy failed. Select the codes and copy them manually.");
            }
          }}>Copy recovery codes</Button>
          <Button type="button" variant="ghost" onClick={() => {
            setCodes([]);
            setFeedback("");
          }}>Done</Button>
        </div>
      ) : status && (
        <form onSubmit={submit} className="space-y-3">
          {enrollment ? (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element -- Secret QR is generated locally and never sent to an image optimizer. */}
              <img alt="Scan this QR code in your authenticator app" width={192} height={192}
                src={`data:image/png;base64,${enrollment.qr_png}`} />
              <p className="break-all text-sm">Manual key <code>{enrollment.manual_key}</code></p>
            </>
          ) : (
            <label className="block text-sm">Current password
              <input className="mt-1 block w-full rounded border bg-background p-2"
                type="password" autoComplete="current-password" required maxLength={256}
                value={password} onChange={(event) => setPassword(event.target.value)} disabled={busy} />
            </label>
          )}
          {status.enabled && <>
            <label className="block text-sm">Action
              <select className="mt-1 block w-full rounded border bg-background p-2"
                value={operation} onChange={(event) => setOperation(event.target.value === "disable" ? "disable" : "regenerate")} disabled={busy}>
                <option value="regenerate">Replace recovery codes</option>
                <option value="disable">Disable two-factor authentication</option>
              </select>
            </label>
            <label className="block text-sm">Verification method
              <select className="mt-1 block w-full rounded border bg-background p-2"
                value={method} onChange={(event) => {
                  setMethod(event.target.value === "totp" ? "totp" : "recovery_code");
                  setCode("");
                }} disabled={busy}>
                <option value="totp">Authenticator app</option>
                <option value="recovery_code">Recovery code</option>
              </select>
            </label>
          </>}
          {(enrollment || status.enabled) && (
            <label className="block text-sm">{enrollment || method === "totp" ? "Six-digit code" : "Recovery code"}
              <input className="mt-1 block w-full rounded border bg-background p-2"
                autoComplete="off" spellCheck={false} autoCapitalize="none"
                inputMode={enrollment || method === "totp" ? "numeric" : "text"}
                maxLength={enrollment || method === "totp" ? 6 : 35}
                pattern={enrollment || method === "totp" ? "[0-9]{6}" : undefined}
                value={code} onChange={(event) => setCode(event.target.value)} disabled={busy} required />
            </label>
          )}
          <Button type="submit" disabled={busy}>{enrollment ? "Confirm setup" :
            status.enabled ? (operation === "disable" ? "Disable" : "Replace codes") : "Start setup"}</Button>
          {enrollment && <Button type="button" variant="ghost" disabled={busy}
            onClick={() => void perform("cancel")}>Cancel setup</Button>}
        </form>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {feedback && <p role="status" className="text-sm">{feedback}</p>}
    </section>
  );
}
