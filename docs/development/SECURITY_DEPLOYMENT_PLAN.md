# Account Lifecycle & Security — Deployment Plan

**Status:** planning only · **Production readiness:** NOT READY

No deployment was performed as part of this validation. The isolated Compose environment must not be treated as production configuration.

## Release gates

1. Complete browser E2E-02 through E2E-14 and an approved secret scan on the final PR head.
2. Define and verify database-outage timeouts, error response, and recovery behavior (SEC-INT-001).
3. Resolve the high-risk MFA compatibility question: establish a minimum backend version and a controlled enrollment/rollout gate so older password-only code cannot bypass active MFA. Test mixed-version behavior before any schema/data activation.
4. Approve production SMTP, TLS, sender identity, retry, retention, and alerting configuration. Validate permanent failures and duplicate delivery semantics.
5. Define SLOs, capacity targets, production backup/RPO/RTO, key custody and restore procedures.
6. Obtain passing CI for the final PR commit and independent review of the resulting evidence.

## Proposed staged rollout after gates pass

1. **Preflight:** confirm artifact SHA, CI, schema compatibility, service versions, feature flags, secrets/key references, SMTP, backups, and rollback owner.
2. **Schema:** apply only reviewed backward-compatible migrations; verify migration head and health before enabling behavior.
3. **Canary:** enable for an internal synthetic cohort; inspect registration, verification, login, MFA challenge, outbox delivery, error rates, and lock metrics.
4. **Ramp:** expand in defined cohorts with explicit health thresholds and a pause/rollback decision at each stage.
5. **Completion:** verify enrollment coverage, account recovery procedures, audit events, support readiness, and monitoring ownership.

## Rollback principles

Pause rollout on authentication errors, MFA bypass/lockout, delivery backlog, unexpected database contention, or elevated 5xx rates. Revert application behavior using a compatible prior artifact only after confirming schema compatibility. Do not drop security columns or reverse irreversible credential transformations to roll back. Preserve evidence and use the approved account recovery process. A database restore is a disaster-recovery action, not the routine application rollback.

The rollout thresholds, cohort sizes, on-call contacts, and final rollback artifact must be set by the service owner before scheduling production release.

## Revalidation addendum — 2026-11-29

The MFA compatibility concern is now a confirmed bypass: the previous password-only backend created a session for an account with active MFA in the current schema. The proposed staged rollout above does not itself enforce replica admission or prevent an incompatible artifact from restarting. A technical deployment-generation gate and an explicit prohibition on unsafe rollback must be reviewed before rollout. Do not present this plan as an implemented protection. SEC-INT-003 remains High and release-blocking; see [PR8 blocker resolution](PR8_BLOCKER_RESOLUTION_REPORT.md).
