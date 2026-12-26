# Phase 3 · Round 16 review

## Current baseline

The maintainer accepted work through `13b80d9de`. [Round 15](tasks/round15.md#acceptance-review) implemented D506–D511 on `2baa5da4e`. Its evidence commit `2c941eb03` changed documentation only. J05/J06, 334 QQ replays, 537 console tests, 26 browser/API cases, 236 HTTP operations and 160 published assets belong to that earlier review.

[Round 16](tasks/round16.md#acceptance-review) ran the pre-change schedule once on `533d58bad` and the integrated schedule once on `7f5bcdcdb`. The final review commit changes documentation only. D512–D514 cover scope, writer ownership and the decision to keep current process and checkpoint policy. The next decision is D515.

- [Focused verification](tasks/round16.md#r158--integrated-checks) passed 663 cases plus the separate E and F cases. No skips. The 11 import contracts, D312, D311 and handbook checks passed.
- [Short comparisons](tasks/evidence/round16-performance.md) include original exits, the baseline evaluator correction, window peaks and caller times. Correctness and evidence passed. The runtime million-message peak was 315.033 ms including a 309.664 ms transaction exit. The 250 ms limit failed. Standalone passed at 127.329 ms. The fixed intake replay reduced connection opens from 92 to 2.
- [R153](tasks/round16.md#r153--diagnostic-results) reproduced long holds in memory with two Python loops. No actual project calculation or checkpoint was proven to cause the slow commit. Keep D405. Short follow-up requires evidence of scheduler delay or file I/O and checkpoint progress during the same slow exit.
- The benchmark uses the explicit runtime queue and pool. A full Inbox page uses transient readers. A small fixture also reads Timeline and borrows from the pool. The old baseline strict checker rejected the observed zero and was corrected without repeating any measured sample.

## Next observations

- The maintainer restarts the root `Aureus.exe` when ready. On a test home, observe that new messages arriving beyond the current batch stay unread, recalled messages disappear and actual QQ intake order is preserved. Check that logout still holds after activity and restart, and that ordinary shutdown drains pending updates.
- Keep Web inside Core's lifetime. Only the session flush producer waits on the background queue. Keep the 30 s throttle and surface persistence errors on drain. Ledger writes retain their own timeout and retries. Never retry a failed queued write through a second connection.
- The maintainer retains Phase 3 closure, distribution and release approval. Defer commercial distribution. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after acceptance under D89. No release workflow ran for this review.
- Confirm the deployed scheduler mode. Reload old tabs, then check memo conflict handling, cancellation of a reduced limit and the third failed Overview request. Qualify each [QQ bridge build](03-subsystems.md#qq-bridge-compatibility) with version, date, OS, login, reconnect and conversation coverage. The historical SnowLuma inventory is a reference.

## Evidence and pitfalls

- Keep the [R142 failure](tasks/round14.md#r142--final-review). Of 1,440 windows, 111 exceeded 250 ms, peaking at 880.606 ms. The original exits remain unavailable. Read-only review exited 0 and 1. [Minute 302](tasks/round14.md#r142--request-latency-across-endpoints) shows a slow read with holds inside budget. [D505](10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25) permits short checks only. Do not repeat the day run.
- [R150](tasks/round15.md#short-diagnostics) recorded a 379.002 ms standalone hold including a 301.286 ms exit. Keep the raw evidence at `D:/p3-results-2baa5da4e-r150`. R158 paths are listed in the measurement tables. Use a verified SQLite backup for memory probes if a synthetic home retains its WAL.
- Preserve migration 0032 and `findings.open_loop_id`. Check memo revisions before update or delete. At capacity D501 still replaces the oldest update. Configuration and database commits remain separate. If cleanup fails after saving, the new limit applies, all rows remain and another deletion needs fresh confirmation.
- Use synthetic homes and offline providers. See the [developer guide](11-dev-guide.md) for candidate isolation and release prerequisites. Keep the decision log in CRLF, roadmap within 420 lines and handoff within 120 lines.
