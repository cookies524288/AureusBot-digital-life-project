# Phase 3 handoff

## Current baseline

- [3.270](08-roadmap.md#L351) passed maintainer acceptance on 2026-12-19. The root Windows x64 launcher hosts the shared console with the approved light and dark palettes, borderless startup caption and no OS dark-theme flash. Keep `scripts/webview2/` with the executable. The desktop profile is under the selected data root in `cache/webview2/`. Browser login and preferences are independent.
- Previous pending acceptance items (R1–R6, R16–R22) were accepted by the maintainer on 2026-12-20.
- [Round 2](memory-learning-tracker.md#integrated-review) passed D77 on 2026-12-20. R23–R31 cover ML02–ML25 and D445–D451. D444 closes ML01 by design. Later platform permission changes leave acquired memories intact. Runtime baseline `28f66949`, test follow-up `87bd0e88`, handbook `78b33d90`. The final selection passed 2,281 pytest and 399 Vitest cases.
- The latest console work groups monitor status (`/monitor`) and logs (`/monitor/logs`) under a persistent `MonitorPage` with `<Outlet />`, `entrancePath` in `Shell.tsx`, `useTabIndicator`, keyboard navigation and `ui-anim-tab-switch` on `StatusPanel` and `LogsPanel`. Only the subpage refreshes on tab changes.
- [3.269](08-roadmap.md#L352) passed maintainer-authorized automated acceptance at `e6ab6c70`. R7–R9 cover the 13 failures reproduced on `2c66bf44`, the separate compaction case and the asynchronous callback replay. R15 covers early and delayed completion of the preceding idle association. Preserve the per-speaker suffix, static judgment template and original activity snapshot. The maintainer accepted 3.257 and 3.259–3.268. 3.258 passed authorized automated acceptance.
- The [original repair ledger](core-audit-tracker.md#per-finding-ledger) covers 15 D77-approved findings in R1–R6. Keep D436 empathy source eligibility, confirmed receipt accounting, window release during unrelated work and accurate private self-observation.
- The [follow-up ledger](core-audit-tracker.md#follow-up-ledger) covers R7–R15 through `4aebd15b`. Preserve shared memory, the non-disclosure reminder and original task audit under D432. Both D433 clear commands retain audit originals. Revalidate selected evidence through draft adoption. An approved exchange can still read its result without creating an independent copy in tool activity.
- At `018f6904`, all **1,992** selected cases passed in one run across 135 files, including synthetic OneBot loopback and the fixed public bundle reference. No skips or exclusions. All 84 changed Python files passed Ruff and Pyright. The 11 import contracts, handbook export and document checks passed. See [reproduction and results](core-audit-tracker.md#integrated-follow-up-review). GitHub automatic checks were skipped by configuration.

## Round 3 planning

- [Static lifecycle audit](conversation-lifecycle-audit.md) on main at `b5ae91c3` identified CL01–CL27. [R32–R41](conversation-lifecycle-tracker.md) are authorized. Integrate reviewed changes serially on main.
- [R32](tasks/R32.md) records D452 for folded QQ forwards, a five-character first-message preview and explicit bounded reading with quote separators. Keep admission ordered and avoid waiting for resource resolution. Compare normal-turn latency and operation counts across all packets.
- [DQ16 and DQ17](conversation-lifecycle-questions.md) were approved as C. D453 protects verified owner admission and D454 budgets each full planning request. Preserve previous acceptance records below.

## Implementation and acceptance

- [R23–R31 observations](memory-learning-tracker.md#maintainer-observation) await the maintainer's normal restart. Migration 0027 preserves language maintenance across short sessions. The default `exact` policy merges verified duplicates. Each selected expression cluster supplies one random valid style. Without vectors only normalized situations are grouped. Console display remains permission-gated.
- Check the interim automatic profile state after correction, same-group relationship context, muted conversation silence and optional persona reflection background. The latter requires independent evidence. No real platform, personal data or real model was used during review.

- D437–D443 record the nine approved choices. [R16–R22](core-audit-tracker.md#decisions) passed D77 at `218265af`. All 2,589 cases passed across 139 selected files with 283 warnings and no skips. See [joint review and reproduction](core-audit-tracker.md#design-implementation-review). D440 narrows the historical argument display under D432. D443 preserves post-adoption delivery under D433.
- Record live acceptance independently of D77. After restarting the root `Aureus.exe`, check legitimate recall, interruptions and both clear commands using disposable material. Verify that a previous search, older page or completed delegated task cannot bring hidden text back into a new turn. A valid unrelated task should remain usable.
- R1–R6 still await in-product observation. Retain the QQ empathy, authority, fatigue, receipt, hormone, energy and wake-context checks. Observe window release after a failed chat during diary work, the next active conversation and the recorded task name. No live model or platform was used for review.
- Optional 3.269 observations include `prefix_tag`, `tools_tag` and `cached_tokens` across speakers, proactive replies, veto rewrites and the non-owner notice. No live hit rate was measured. Keep the separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251 and 3.252.

## Operational checks for the approved decisions

- Restart the root `Aureus.exe` only at the maintainer's discretion. With proactive contact off, browse and respond to a real incoming message. In a disposable authorized room verify the group silence limit, direct QQ tools, first receipt and a split delivery with proactive contact enabled. A failed send uses no sent allowance.
- Observe the mood and caution after restart. Pre-D439 histories cannot reconstruct which threshold was crossed last inside the hysteresis band. A diary can provide context only. Evidence support requires the judge even when immutable conflict checks are off.
- Keep the private audit. Check that later prompts omit quoted search and task text while current authorized tools can still read their results. Already adopted replies may still deliver quoted material after memory edits. Explicit clearing still cancels unsent parts.
- Check idle daytime consolidation, one hour between successful daytime batches across restart and normal night processing. Incoming messages take priority. Background work may use additional optional model calls.
- After a minute of uptime, observe reflection on new authorized experience during a fully idle beat. The defaults are a 24-hour lookback, four hours between attempts and three calls per day starting at 04:00. A started call consumes its allowance and material even on failure or interruption. Scans and preflight denials consume neither. Check that a fresh note appears in context and that withdrawn originals invalidate it. Diary timing is unchanged.

## Deferred work and pitfalls

- In 3.246, [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) on `b774ee16` passed the installation, recovery and strict report checks. The full run failed one Graph first-paint check at 1,311 ms against 1,000 ms. Keep Phase G browser timing and the Phase F 24-hour 250 ms write-hold tail [deferred](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned) until the other Phase 3 features are complete. Preserve the existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 authorizes manual Windows quality runs. D387 governs automatic checks. Use the local GitHub proxy on port 7897. Obtain fresh authorization for future pushes.
