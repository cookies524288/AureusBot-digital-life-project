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

## Round 5 · Console settings clarity

- [Static audit](console-settings-audit.md) on `2c10bac7d` covers UX01–UX50. The [tracker](console-settings-tracker.md) assigns R54–R68 and 15 joint checks. No implementation or application tests in this pass. The item labels total 4 P0, 28 P1 and 18 P2.
- D461–D470 approved for [DQ24–DQ33](console-settings-questions.md). Implement R54–R68 and record D77 independently. [R63](tasks/R63.md#ux36) includes the separately requested time zone dropdown, with no manual zone identifier required.
- Prioritize QQ authority, site resets, sticker tag loss and owner confirmation. Keep dangerous consequences visible, support touch and keyboard help, preserve advanced values and avoid additional chat latency.

## Round 4 frontend and backend consistency

- [Round 4](frontend-backend-consistency-tracker.md#integrated-review) passed D77 on 2026-12-20. R42–R53 cover FC01–FC38 and J01–J12 from [the audit](frontend-backend-consistency-audit.md) at `8814e399`. Integrated revision `c4bdc92d6`, console `73bc51184`. Across grouped runs and reruns, all 2,319 selected pytest cases and 436 Vitest cases passed. The independent package comparison matched all 147 files.
- [D455–D460](frontend-backend-consistency-questions.md) cover source-specific owner grants, always-on working memory, disable/restore versus permanent removal, the retired generic result cap, sticker weighting and separate initiative windows. Migration 0028 preserves verified sources and flags uncertain external links. Migration 0029 preserves legacy reversible text entries as disabled. Keep the full old-client list independent of the narrower recovery filter. Preserve chats, timeline and source exclusions.
- [Observation after restart](frontend-backend-consistency-tracker.md#maintainer-observation) is pending. Use disposable examples. No launcher, personal data, remote model or live platform was used. Keep D426's 450 ms reveal deadline distinct from the three-second busy indicator.
- [Timing](frontend-backend-consistency-tracker.md#timing-comparison) found no added organ calls or increased SQL read counts. Group intake p95 varied and repeated group reads remain costly. The repository structural check still reports 20 pre-existing overruns, down from 22. Do not relax limits.

## Round 3 conversation lifecycle

- [Audit](conversation-lifecycle-audit.md) baseline b5ae91c3. R32–R41 passed D77, including the R36 re-review. At ccaf6ccc all 1,692 selected offline cases passed. The console passed 399 cases. [Tracker](conversation-lifecycle-tracker.md#integrated-review) records task decisions, findings, merged revisions, joint checks and timing. See the [handbook](handbook/README.md) for updated contracts.
- [DQ16 and DQ17](conversation-lifecycle-questions.md) approved as C. D453 preserves a planning opportunity for authorized fresh owner input across bounded batches, without requiring speech. D454 targets 12,000 estimated tokens for the whole request. Optional file-only heartbeat.planner_input_limit_tokens is a net input ceiling across routes after output reservation. The default is unset.
- [Observation after restart](conversation-lifecycle-tracker.md#maintainer-observation) is pending. Check D452 folded QQ forwards and manual quoted pages, Web handoff after final QQ confirmation, review after scrolling, and clear during a task or Web handoff. Preserve private audit originals without leaking stale results. No launcher restart, real model or live account was used.
- Synthetic group receipt processing still reads page references repeatedly on the baseline and candidate. See the [paired measurements](conversation-lifecycle-tracker.md#paired-comparison) before considering a separate optimization.

## Implementation and acceptance

- [R23–R31 observations](memory-learning-tracker.md#maintainer-observation) await the maintainer's normal restart. Migration 0027 preserves language maintenance across short sessions. The default `exact` policy merges verified duplicates. Each selected expression cluster supplies one random valid style. Without vectors only normalized situations are grouped. Console display remains permission-gated.
- Check the interim automatic profile state after correction, same-group relationship context, muted conversation silence and optional persona reflection background. The latter requires independent evidence. No real platform, personal data or real model was used during review.

- D437–D443 record the nine approved choices. [R16–R22](core-audit-tracker.md#decisions) passed D77 at `218265af`. All 2,589 cases passed across 139 selected files with 283 warnings and no skips. See [joint review and reproduction](core-audit-tracker.md#design-implementation-review). D440 narrows the historical argument display under D432. D443 preserves post-adoption delivery under D433.
- Record live acceptance independently of D77. After restarting the root `Aureus.exe`, check legitimate recall, interruptions and both clear commands using disposable material. Verify that a previous search, older page or completed delegated task cannot bring hidden text back into a new turn. A valid unrelated task should remain usable.
- For any later recheck of R1–R6, retain the QQ empathy, authority, fatigue, receipt, hormone, energy and wake-context checks. Observe window release after a failed chat during diary work, the next active conversation and the recorded task name. No live model or platform was used for review.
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
