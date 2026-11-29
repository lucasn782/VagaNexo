# PR #8 — Blocker Resolution Report

**Date:** 2026-11-29
**Branch:** `feat/security-integrated-validation`
**Base:** `e7f4033bd73857c1d73fa38473285450a0f27ee7`
**Initial head:** `f2a0fa70ed19bb5007558d6a24802a7b6227ce56`
**Status:** **VALIDATION BLOCKED** · production **NOT READY**

## Scope and preservation

The existing PR #8 remains open and unmerged. No deployment, main-branch update, new PR, or destructive Compose operation was performed. The isolated Compose project `vaganexo-security-validation` and its named volumes were retained. The former report files for PRs 4–7 were preserved and excluded from staging. Testing used synthetic accounts, `.test` addresses, Mailpit, and explicitly identified isolated services.

An early E2E attempt started the API without an explicit `DATABASE_URL`. The backend settings loaded the local `backend/.env`, whose configured target is `127.0.0.1:5433/vaganexo`. Requests were sent during that window and produced generic database errors. Once the missing override was identified, the API was stopped and all later tests used `127.0.0.1:15432/vaganexo_security_validation`, verified by database identity. No success response or authenticated session was observed in the misconfigured attempts. The prohibited database was not queried to inspect its post-test state; therefore this report cannot assert that it was untouched or rule out a state change. This validation-isolation lapse is SEC-INT-006 and remains a high-severity integrity blocker.

## Finding disposition

| ID | Severity / category | Evidence and disposition |
|---|---|---|
| SEC-INT-001 | High · availability handling | Implemented bounded connection, pool, statement and lock timeouts; transient SQLSTATE/pool failures return generic 503, `Retry-After: 1`, and `Cache-Control: no-store`. A refused PostgreSQL connection returned 503 in 2.035 s; an in-flight request during isolated PostgreSQL shutdown returned 503 in 0.49 s with no session. A 16-request lock contention run returned 16 controlled 503s (2.22–6.22 s); this is characterization, not a global latency guarantee. Regression tests cover classification and configuration. **Resolved for the tested single-request path; stress bound remains limited.** |
| SEC-INT-002 | Medium · dependency risk | `uv audit --locked`: 133 packages, zero known vulnerabilities/adverse statuses. `npm audit --audit-level=moderate`: zero vulnerabilities. **Resolved for the audited lockfiles on this run.** |
| SEC-INT-003 | High · authentication compatibility | Reproduced: backend `5e4bcf5a3ce170fd4800a1dba25a247a0b515bd4` authenticated an MFA-enabled synthetic account against the current schema and created a session without an MFA challenge. Current backend plus current schema required a valid TOTP. **Confirmed and open.** No architecture was implemented pending approval. |
| SEC-INT-004 | High · secret-scanning evidence | Gitleaks v8.30.1 was run on the initial source snapshot plus historical PR4–PR7 reports and on `origin/main..f2a0fa7`; both scans found no leaks. A scan of the eventual final commit is still required after commit creation. **Pre-commit scan passed; final-SHA scan pending.** |
| SEC-INT-005 | High · browser validation | The complete Playwright matrix passed once on the corrected isolated runtime: **16/16**, including E2E-01. Supplementary browser requirements remain partly uncovered and are listed in the final report. **Operational matrix resolved; supplementary coverage remains open.** |
| SEC-INT-006 | High · validation isolation integrity | The early API process lacked an explicit database override and loaded `backend/.env` targeting `vaganexo` on port 5433. Generic database errors occurred during browser attempts. No further access was made after discovery; the database was not queried to assess impact. **Open; post-run state is unknown.** |

## Reproducible results

- Backend regression on allowlisted database `vaganexo_pr8_security_test`: the final rerun after key-version regression additions: **232 passed, 1 platform skip, zero failures; 87% coverage**. Ruff check/format and mypy (86 source files) passed.
- Frontend ESLint, TypeScript, production build, and Playwright matrix passed. The production build required network access for the pinned Next font fetch.
- Playwright was configured for loopback app/API and isolated Mailpit; screenshots, videos and traces were disabled. The final matrix including E2E-EXT-01 (password change/session rotation) and E2E-EXT-02 (recovery-code regeneration/MFA disable) passed **16/16** in 1.2 minutes. A fresh Redis DB namespace was verified empty. Test-only registration/general throttles were increased; the login limiter stayed at its default so E2E-07 exercised the real login denial path.
- Celery Beat ran the one-minute sweep. With only isolated Mailpit stopped, a synthetic registration left one encrypted pending outbox record after one failed SMTP attempt. After Mailpit became healthy, the next Beat sweep delivered it; persisted status was `sent`, attempts 2, encrypted payload cleared. No external email was sent.
- The restore performed previously remains a same-host 77.6 KB logical database restore only. No private file set, keyring, MFA secret/recovery record, or restored replay invalidation was validated.

## MFA architecture decision required

The minimum safe behavior must be enforced at traffic admission and must make rollback to an incompatible binary impossible after MFA activation. A backend-only readiness check or enrollment flag does not protect existing MFA accounts if an old binary can still receive traffic and mint sessions.

Recommended direction for review: a controlled cutover/admission gate that proves all serving replicas use an MFA-enforcing generation, prevents old artifacts from rejoining, and blocks rollback to password-only code after activation. Consider a versioned database-role or database-enforced session-issuance contract if the deployment platform cannot guarantee replica admission and rollback controls. The existing repository does not contain a production deployment controller to enforce either design. No implementation or schema change was made.

Approval is required before implementing a rollout architecture, changing the authentication contract, or altering deployment policy. Until then, SEC-INT-003 remains High and release-blocking.

## Final disposition

The independent browser matrix and several runtime checks are now evidenced, but the report remains **VALIDATION BLOCKED** due to confirmed MFA bypass in an older binary, the SEC-INT-006 validation-target uncertainty, incomplete supplementary and recovery/cryptographic validation, and CI not yet run for the final commit. Keep PR #8 open and do not merge or deploy.
