# Account Lifecycle & Security — Backup and Recovery

**Date:** 2026-11-29 · **Classification:** partial isolated restore validation

## Exercise performed

Created a custom-format `pg_dump` of synthetic database `vaganexo_security_validation` only, then restored it to the separate isolated database `vaganexo_security_restore_test` on the validation PostgreSQL service. The dump was 77,600 bytes; SHA-256 was `92E626164C0B2129F578E0DAC6AB6EFEA7FE268046CC809108A758841C4DAB10`. Dump duration was 0.3 seconds and restore duration 0.27 seconds. The restored database was verified as the intended database/user/port, Alembic head `c6d7e8f9a0b1`, with 8 users, 3 outbox rows, and 60 auth sessions.

The dump was stored outside the repository in a temporary directory. The restored database and validation volumes are isolated and contain only synthetic data.

## What this validates

It confirms a small logical PostgreSQL dump can be restored to another database on the same isolated PostgreSQL instance and that the schema revision and selected row counts match. The measured durations describe only this 77 KB synthetic test artifact; they are not a production RTO or RPO.

## Gaps before production recovery approval

- No private document/file storage backup or restore was exercised.
- The dataset had no MFA credential or recovery-code records.
- Encryption/signing key backup, rotation, coexistence, and decryptability were not tested.
- No post-restore session, token, challenge, or replay invalidation behavior was validated.
- No independent host/region restore, point-in-time recovery, corruption scenario, or production-scale duration was measured.
- RPO and production RTO remain undefined.

## Operational procedure

1. Confirm destination identity, ownership, encryption, available capacity, and the approved recovery point before restore.
2. Preserve the original backup; verify its recorded checksum before use.
3. Restore into a new isolated destination and verify database identity and migration head.
4. Verify table counts, referential integrity, application health, encrypted-data access, and key availability without exposing secret material.
5. Validate session/token/challenge invalidation and external file references.
6. Record elapsed restore time and data-loss window; obtain application and security review before directing traffic.

Do not restore over the live `vaganexo` database as part of this validation procedure.

## Revalidation addendum — 2026-11-29

No new full backup/restore was completed in this follow-up. The historic same-service 77.6 KB database restore remains the only restore evidence. The E2E/SMTP tests created synthetic MFA and outbox records in the isolated validation database, but this run did not restore those records, private files, or encryption keyrings into a new destination. Post-restore session/token/challenge/replay invalidation, independent host/region recovery, and key coexistence remain unverified. Keep RPO/RTO undefined and do not use the historic duration as a production objective. See [PR8 final validation](PR8_FINAL_VALIDATION_REPORT.md).
