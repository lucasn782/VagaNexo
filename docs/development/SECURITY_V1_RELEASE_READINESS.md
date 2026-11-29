# Account Lifecycle & Security v1 — Release Readiness

**Validation decision:** **VALIDATION BLOCKED**
**Production decision:** **NOT READY**
**Validation branch:** `feat/security-integrated-validation`
**Base revision:** `e7f4033bd73857c1d73fa38473285450a0f27ee7`

## Readiness summary

| Gate | Status | Required evidence/action |
|---|---|---|
| Backend tests/static checks | PASS | 227 passed, 1 skipped; Ruff and mypy passed. |
| Frontend lint/types/build | PASS | All passed after dependency remediation. |
| Alembic migration | PASS | Fresh isolated upgrade to `c6d7e8f9a0b1`. |
| Integrated lifecycle E2E | BLOCKED | E2E-01 passed; E2E-02 through E2E-14 remain unexecuted. |
| Outbox/worker/SMTP | PARTIAL | Retry and recovery observed; exactly-once and production SMTP conditions not established. |
| Redis outage | PASS | Fail-closed response and recovery confirmed in isolated environment. |
| PostgreSQL outage | BLOCKED | Request exceeded 4-second client timeout; define and verify bounded response behavior. |
| Load/capacity | PARTIAL | Short, small synthetic samples only; no SLA/capacity conclusion. |
| Backup/restore | PARTIAL | Small isolated database restore passed; files, keys, MFA records and production recovery remain untested. |
| Secret scanning | BLOCKED | Dedicated scanner unavailable during this run; run an approved scanner on final head. |
| MFA rollout compatibility | BLOCKED — HIGH | Older password-only backend compatibility and minimum-version/enrollment guard unproven. |
| Dependency audit | PASS | Backend and frontend audits reported zero known vulnerabilities after shadcn remediation. |
| Pull request CI | PENDING | Verify all required checks on the final pushed PR SHA. |

## Release blockers

1. Complete browser E2E-02–14 and resolve any failures.
2. Characterize PostgreSQL-outage response and set bounded timeout/recovery expectations.
3. Design, implement, and validate an MFA rollout guard for mixed/older backend versions before enabling active MFA.
4. Run a dedicated secret scan on the exact final commit.
5. Complete required PR CI on that exact SHA.
6. Establish production SMTP, capacity, monitoring, backup, RPO/RTO, key custody, and rollback approvals.

## Decision rule

Do not authorize production release until every blocked gate is closed with evidence linked to the exact release artifact and an accountable reviewer. This document records validation readiness, not deployment authorization.

## Revalidation addendum — 2026-11-29

The browser matrix plus two supplemental lifecycle flows passed 16/16, backend regression passed 230 tests with one platform skip at 87% coverage before two key-version tests were added, frontend lint/typecheck/build passed, and current npm/Python dependency audits reported zero known vulnerabilities. PostgreSQL transient failures now return a bounded generic 503 in the exercised isolated case. Isolated Mailpit outage and recovery were observed through Celery Worker/Beat.

Release remains **BLOCKED — HIGH**. SEC-INT-003 is a confirmed older-backend MFA bypass, not a documentation gap. SEC-INT-006 records an early validation API process that used the local `backend/.env` target `vaganexo` at port 5433; no post-run query was made and the resulting state is unknown. Complete backup/key recovery, extended browser traceability, final-head secret scan and CI remain outstanding. See [PR8 final validation](PR8_FINAL_VALIDATION_REPORT.md). No merge or deployment was performed.
