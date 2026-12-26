# Phase 3 · Round 16 planning

## Current baseline

The maintainer accepted work through `13b80d9de`. [Round 15](tasks/round15.md#acceptance-review) implemented D506–D511 on `2baa5da4e`. The evidence commit `2c941eb03` on main changed documentation only. Offline review covered J05/J06, 334 QQ replays, 537 console tests, 26 browser/API cases, 236 HTTP operations and 160 published assets.

[D512](10-decisions.md#d512--plan-short-checks-for-write-latency-2026-12-25) records the [Round 16 plan](tasks/round16.md) and the short-check scope. R151–R158 await implementation. The next decision is D513.

## Next work

- After the maintainer requests implementation, start with [R151 and R152](tasks/round16.md#interfaces). Preserve direct and queued timing definitions. Measure full gate occupancy and caller latency alongside them. Record the baseline before migrating a writer.
- [R153–R155](tasks/round16.md#behavioral-details-and-edge-cases) separate thread contention, connection churn and commit delay. Check Inbox and session activity first. Preserve atomic intake, D424 session revocation and drain, D126 accounting and D245 cancellation.
- R156 compute isolation depends on identifying a real workload. R157 keeps D405's production checkpoint policy. The exploratory memory comparison reproduced contention without disk I/O. Attribution to any particular runtime task remains open.
- Use [R158](tasks/round16.md#r158--short-performance-acceptance-only) for short, focused acceptance only. No daily or full suite, release workflow or endurance run. Preserve every original result and separate measurement exits from threshold findings.

## Remaining observations

- Defer commercial distribution. The maintainer owns release approval, distribution method and Phase 3 closure. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after acceptance under D89.
- The maintainer restarts the root `Aureus.exe` and reloads old tabs. Confirm the deployed host reports the configured scheduler mode. Observe a two-tab conflict, cancellation of a lower limit and the warning during three consecutive live failures using a test home.
- Qualify each [QQ bridge build](03-subsystems.md#qq-bridge-compatibility) with date, revision, OS, login and reconnect checks, private/group/temporary coverage and redacted evidence. The historical SnowLuma inventory is a reference.
- [R150](tasks/round15.md#short-diagnostics) had zero request or write failures. On the million-message fixture, the peak `inbox.add` hold was 379.002 ms including 301.286 ms at transaction exit. Conversation P95 was 471.245 ms and serial expression list size 24 P95 was 76.347 ms. Reports and direct process receipts are under `D:/p3-results-2baa5da4e-r150`. The daily suite ran concurrently on a separate disk.
- Keep the failed [R142 final result](tasks/round14.md#r142--final-review) at `D:/p3-results-dec5aadb1`. In 111 of 1,440 minutes a write held longer than 250 ms, peaking at 880.606 ms. Original exits are missing. The read-only checks returned 0 and 1. [D505](10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25) permits short follow-ups only. Correlate transaction exit, disk and scheduling. Include [minute 302](tasks/round14.md#r142--request-latency-across-endpoints) for read peaks with holds inside budget.

## Pitfalls

- Keep migration 0032 reproducible and preserve `findings.open_loop_id`. Require the reviewed revision on every update or delete. The store's active limit governs live capacity. At exactly full capacity D501 still replaces the oldest update.
- File and database commits are separate. If cleanup fails after saving, the new limit applies, all rows remain and another deletion requires fresh confirmation.
- Use synthetic homes and offline providers. Keep the decision log in CRLF, the roadmap within 420 lines and the handoff within 120 lines. See the [developer guide](11-dev-guide.md) for release prerequisites and candidate isolation.
