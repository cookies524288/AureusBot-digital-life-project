# Phase 3 · Round 15 acceptance

## Current baseline

The maintainer accepted work through `13b80d9de`. [Rounds 9–14](tasks/README.md#phase-3-governance) concluded on `f42a15603` with the original [Windows acceptance](tasks/round14.md#r141--fourth-windows-results) of candidate `dec5aadb1`. The maintainer selected [D506–D511](10-decisions.md#active-decisions-d501-onward). The next decision is D512.

[Round 15](tasks/round15.md#acceptance-review) completed implementation and offline verification on `2baa5da4e34d9e05a44900be4a4007e7472aeb7c`. The subsequent evidence update changes documentation only. The [joint review](tasks/round15.md#integrated-checks) includes J05 and J06, the deterministic suite, 334 QQ replays, 537 console tests, 26 browser/API cases, 236 HTTP operations and 160 published assets.

| Work | Verified result |
|---|---|
| R144–R146 | Migration `0033_memo_revisions` preserves existing rows and IDs. Stale edits and deletes fail. Drafts survive refresh and conflict. Existing overflow pauses additions. Reductions, resets and explicit cleanup require a fresh removal review. |
| R147 | The host and release probe accept a healthy, deliberately disabled scheduler. Enabled startup passed separately. Strict mode still requires zero restarts. |
| R148 | Overview reports the third consecutive settled live failure, keeps the warning during a retry and clears it on success or trace end. |
| R149 | [OneBot compatibility](03-subsystems.md#qq-bridge-compatibility) has simulated protocol evidence. Exact bridge builds await deployment evidence. |
| R150 | [Two-window write timing](tasks/round15.md#two-window-timing) passed. The [million-message comparison](tasks/round15.md#million-message-results) still failed the 250 ms hold limit. |

## Remaining observations

- Defer commercial distribution. The maintainer owns release approval, distribution method and Phase 3 closure. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after acceptance under D89.
- The maintainer restarts the root `Aureus.exe` and reloads old tabs. Confirm the deployed host reports the configured scheduler mode. Observe a two-tab conflict, cancellation of a lower limit and the warning during three consecutive live failures using a test home.
- Qualify each [QQ bridge build](03-subsystems.md#qq-bridge-compatibility) with date, revision, OS, login and reconnect checks, private/group/temporary coverage and redacted evidence. The historical SnowLuma inventory is a reference.
- [R150](tasks/round15.md#short-diagnostics) had zero request or write failures. On the million-message fixture, the peak `inbox.add` hold was 379.002 ms including 301.286 ms at transaction exit. Conversation P95 was 471.245 ms and serial expression list size 24 P95 was 76.347 ms. Reports and direct process receipts are under `D:/p3-results-2baa5da4e-r150`. The daily suite ran concurrently on a separate disk.
- Keep the failed [R142 final result](tasks/round14.md#r142--final-review) at `D:/p3-results-dec5aadb1`. In 111 of 1,440 minutes a write held longer than 250 ms, peaking at 880.606 ms. Original exits are missing. The read-only checks returned 0 and 1. [D505](10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25) permits short follow-ups only. Trace transaction exit, disk and scheduling together. Include [minute 302](tasks/round14.md#r142--request-latency-across-endpoints) for read peaks with holds inside budget.

## Pitfalls

- Keep migration 0032 reproducible and preserve `findings.open_loop_id`. Require the reviewed revision on every update or delete. The store's active limit governs live capacity. At exactly full capacity D501 still replaces the oldest update.
- File and database commits are separate. If cleanup fails after saving, the new limit applies, all rows remain and another deletion requires fresh confirmation.
- Use synthetic homes and offline providers. Keep the decision log in CRLF, the roadmap within 420 lines and the handoff within 120 lines. See the [developer guide](11-dev-guide.md) for release prerequisites and candidate isolation.
