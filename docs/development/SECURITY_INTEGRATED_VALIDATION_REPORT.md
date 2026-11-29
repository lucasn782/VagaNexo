# Account Lifecycle & Security — Integrated Validation Report

**Run date:** 2026-11-29
**Branch:** `feat/security-integrated-validation`
**Base:** `e7f4033bd73857c1d73fa38473285450a0f27ee7` (PR #7 merge)
**Classification:** **VALIDATION BLOCKED**
**Production readiness:** **NOT READY**

## Scope and isolation

Validation used the dedicated Compose project `vaganexo-security-validation`, database `vaganexo_security_validation`, and separate Redis, Mailpit, ports, broker namespace, and named volumes. The existing `vaganexo` database and shared volumes were not queried for testing, migrated, stopped, or modified. All accounts, addresses, credentials, and messages were synthetic. Temporary keys, load-user credentials, logs, and the database dump were kept outside the repository. The isolated validation volumes were preserved.

## Results

| Area | Result | Evidence and limits |
|---|---|---|
| Backend suite | PASS | 227 passed, 1 skipped; 87% coverage. MFA and auth concurrency modules also passed in a targeted rerun. |
| Backend static checks | PASS | Ruff check/format and mypy; mypy covered 86 source files. |
| Frontend static/build | PASS | ESLint, Next type generation, TypeScript, production build. |
| Alembic | PASS | Fresh isolated database upgraded through `c6d7e8f9a0b1`. |
| Browser lifecycle | PARTIAL | E2E-01 registration → email verification → password setup → login → authenticated profile passed. |
| Outbox/Celery/SMTP | PARTIAL | Real isolated delivery, retry after Mailpit outage, and recovery passed. Exactly-once, TLS SMTP, duplicate-send and worker/broker failure cases were not established. |
| Redis outage | PASS | Production-mode API failed closed with 503; no account was created during outage; Redis recovery verified. |
| PostgreSQL outage | PARTIAL | Client timed out at 4 seconds without a response; no partial account persisted; recovery and subsequent registration passed. Outage response latency/status needs follow-up. |
| Load | PARTIAL | Short 1- and 5-user login runs had zero failures; maximum run was 28 samples. These results do not establish capacity or an SLA. |
| Deadlocks/locks | PASS, limited | No deadlocks or lock waits observed in the low-concurrency isolated run. |
| Backup/restore | PARTIAL | 77,600-byte synthetic DB dump restored to a separate isolated DB; schema head and row counts verified. No private file or key recovery tested. |
| Dependency audit | PASS | `uv audit --locked` found zero known issues; npm audit found zero after updating `shadcn` to 4.23.1. |
| Secret scanning | BLOCKED | Gitleaks and detect-secrets were unavailable; no dedicated scanner result is claimed. |
| PR CI | PENDING | Must be assessed on the final pushed PR head; prior main CI is not evidence for this branch. |

## Browser scenario matrix

| Scenario | Status | Detail |
|---|---|---|
| E2E-01 registration, verification, password setup, login and session cookie | PASS | Executed in Chromium against isolated API/services; no session cookie before verification; HttpOnly and SameSite=Lax observed; browser storage contained no persistent auth token/credential. |
| E2E-02 invalid verification token | PENDING | Not executed. |
| E2E-03 expired verification token | PENDING | Not executed. |
| E2E-04 replayed verification token | PENDING | Not executed. |
| E2E-05 duplicate registration | PENDING | Not executed in browser. |
| E2E-06 invalid login | PENDING | Not executed in browser. |
| E2E-07 rate limiting in browser | PENDING | Not executed. |
| E2E-08 MFA enrollment | PENDING | Not executed. |
| E2E-09 MFA challenge | PENDING | Not executed. |
| E2E-10 invalid MFA code | PENDING | Not executed. |
| E2E-11 recovery code use/replay | PENDING | Not executed. |
| E2E-12 session logout/revocation | PENDING | Not executed. |
| E2E-13 password reset lifecycle | PENDING | Not executed. |
| E2E-14 account/session lifecycle across browser restart | PENDING | Not executed. |

The exact scenario descriptions above are the operational matrix for completion; they do not assert coverage beyond E2E-01.

## Findings and follow-up

1. **SEC-INT-001 — PostgreSQL outage response remains uncharacterized.** A request exceeded a four-second client timeout during isolated database downtime. No partial account was observed; service recovery was verified. Capture server-side timeout behavior and define an operational response objective before release.
2. **SEC-INT-002 — Dependency audit finding resolved.** Four moderate npm findings in the `shadcn` development dependency chain were removed by pinning `shadcn` 4.23.1 in dev dependencies. Full and production-only audits then reported zero findings; frontend build checks passed afterward.
3. **SEC-INT-003 — MFA rollout compatibility risk.** An older password-only backend may accept login against a schema containing active MFA credentials. No minimum-version or enrollment gate has been demonstrated. Require a reviewed rollout guard and compatibility validation before production rollout.
4. **SEC-INT-004 — Secret scanner unavailable.** Install/run an approved Gitleaks or detect-secrets scan on the final head and record the result.
5. **SEC-INT-005 — Browser matrix incomplete.** Complete E2E-02 through E2E-14 and capture results on the final PR head.

## Decision

This run is **VALIDATION BLOCKED** because acceptance-critical browser scenarios, secret scanning, PostgreSQL outage behavior, and MFA rollout compatibility remain unresolved or unverified. Production release is **NOT READY**. See [operational runbook](SECURITY_OPERATIONAL_RUNBOOK.md), [performance report](SECURITY_PERFORMANCE_REPORT.md), [backup and recovery](SECURITY_BACKUP_AND_RECOVERY.md), [deployment plan](SECURITY_DEPLOYMENT_PLAN.md), [password policy proposal](SECURITY_PASSWORD_POLICY_PROPOSAL.md), and [release readiness](SECURITY_V1_RELEASE_READINESS.md).

## Revalidation addendum — 2026-11-29

The browser matrix and the two supplementary flows passed **16/16**. Backend regression passed 230 tests with one platform skip at 87% coverage before two added key-version tests; frontend lint, typecheck and production build passed. Current npm/Python audits reported zero known vulnerabilities. PostgreSQL transient failures now return a bounded generic 503 in the exercised isolated cases. Isolated Mailpit outage and recovery were observed through Celery Worker/Beat.

The classification remains **VALIDATION BLOCKED / NOT READY**. SEC-INT-003 was conclusively reproduced: the prior backend can create an authenticated session for an MFA-enabled account without the second factor. A separate early test-process misconfiguration used the local `backend/.env` target `vaganexo` on port 5433; the database was not inspected after that event, so its state cannot be asserted. See [PR8 blocker resolution](PR8_BLOCKER_RESOLUTION_REPORT.md) and [final validation](PR8_FINAL_VALIDATION_REPORT.md) for evidence and remaining gaps. This addendum is not release approval.
