# Account Lifecycle & Security — Performance Report

**Date:** 2026-11-29 · **Environment:** isolated local validation stack · **Classification:** limited characterization

## Method

Locust 2.47.0 exercised synthetic password logins against the isolated API and database. Runs used one virtual user for 15 seconds, then five users over five accounts and five users on one shared account, each for 15 seconds. A resource-sampled five-user run was also performed. Argon2 configuration was read from the application defaults. No production data or service was used.

## Measurements

| Run | Samples | Mean | Median | p95 | p99 | Max | Throughput | Failures |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 user | 6 | 74 ms | 76 ms | 86 ms | 86 ms | 86 ms | 0.48/s | 0 |
| 5 users, 5 accounts | 26 | 74 ms | 72 ms | 110 ms | 110 ms | 114 ms | 1.78/s | 0 |
| 5 users, same account | 27 | 82 ms | 70 ms | 120 ms | 190 ms | 193 ms | 1.92/s | 0 |
| 5 users, sampled | 28 | 74 ms | 69 ms | 99 ms | 200 ms | 201 ms | 1.95/s | 0 |

During the sampled run, summed working set for API, worker, Beat, and Next.js processes peaked at 298.5 MiB; sampled cumulative CPU delta was 4.41 CPU-seconds over about 16 seconds. This excludes complete host accounting. Docker snapshot memory after the run was PostgreSQL 49.74 MiB, Redis 6.04 MiB, and Mailpit 26.16 MiB; these were not peak measurements. Host had an Intel i5-12400F, 12 logical processors, 15.8 GiB RAM, and 4 GiB free before measurement.

Argon2 defaults: time cost 3, memory cost 65,536 KiB, parallelism 4. Five simultaneous verifications could therefore consume about 320 MiB of Argon2 working memory in aggregate; this is a configuration-based estimate, not a measured peak.

The isolated PostgreSQL database reported zero deadlocks and zero lock waits at the final snapshot. The short runs do not establish long-run contention behavior.

## Interpretation and limits

Sample counts are too small for representative tail latency. The results do not establish a throughput target, capacity, SLA, or production sizing. No prolonged 25/50-user run, mixed profile/document workload, SMTP delay contention, or separate hash-versus-verify profile was performed. The 5-user same-account run is a small concurrency check only.

## Next measurements

Run staged 1/5/25/50-user profiles with warm-up and at least 10 minutes per profile; include mixed login, profile, and document operations, delayed SMTP, DB pool saturation, worker concurrency, and lock/deadlock collection. Record host/container CPU and memory peaks, error rates, and p50/p95/p99 against an agreed SLO before capacity approval.

## Revalidation addendum — 2026-11-29

The PostgreSQL outage fix was characterized separately: one refused connection returned 503 in 2.035 s; an in-flight request during isolated database shutdown returned 503 in 0.49 s. A 16-request same-account lock run returned controlled 503 responses in 2.22–6.22 s, with no deadlock observed in the final snapshot. This does not establish a global latency bound under saturation. No new Locust capacity run, peak Argon2 measurement, delayed SMTP contention matrix, or production SLO comparison was performed. See [PR8 final validation](PR8_FINAL_VALIDATION_REPORT.md).
