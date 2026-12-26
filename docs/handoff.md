# Phase 3 · QQ media and long-term image memory

## Next implementation

[3.277](tasks/3.277.md) is in progress under [D520–D523](10-decisions.md#d520--preserve-confirmed-qq-media-identity-2026-12-26). A1 landed at `86b4bf4bc` with migration 0040. Follow the [review register](tasks/3.277.md#acceptance-review) for later increments. The next decision is D529.

1. Use the [MaiBot 1.4.8 inventory](tasks/evidence/3.277-maibot.md) and the [A1 replay](tasks/evidence/3.277-replay.md#a1) for the remaining 3.277 work. Follow D112 and review A1–A2 before starting B1–B4. Track T1–T8 in the task. Add source notices and THIRD_PARTY.md entries when porting.
2. Preserve actual sent identity, original visibility, the independent sticker scene, both tag groups, GIF motion and model order. Do not propagate ambiguous legacy captions. Preserve foreground priority, D519 and the single turn deadline. Never guess old deliveries or run a private backfill.
3. Use focused offline checks, QQ integration, handbook and console checks for the affected increments. Keep historical processing disabled on upgrade.

## Approved follow-up

[3.278](tasks/3.278.md) covers long-term image memory under [D524–D528](10-decisions.md#d524--connect-image-occurrences-to-long-term-memory-2026-12-26). Design only. Verify [P1–P13](tasks/evidence/3.278-maibot.md), then freeze the C1 comparison after 3.277 passes integrated offline review. Follow C2–C9 in order. Confirm the next free schema revision at that point. Preserve D432 shared knowledge, D428 media restrictions, D517 fitted handoff and confirmed A1 identity. No model call, original download, history run or removal follows from approval. Use T1–T12 for implementation evidence.

## Current baseline

[3.276](tasks/3.276.md) implements [D515–D518](10-decisions.md#d515--adopt-the-maibot-memory-reference-for-3276-2026-12-25) through `ddb31ed64`. M1–M8 have completed [offline review](tasks/3.276.md#acceptance-review). The shipped console at `01fff0a78` passed the independent rebuild and browser checks.

The [frozen comparison](tasks/evidence/3.276-replay.md#candidate-comparison) has 40 questions and 12 controls. M1 retrieved 26/40 with no automatic facts selected for the Replyer. With stored evidence or original inputs, direct or ready prefetch, both final requests now carry the expected source at rank one for 40/40. No control failed. Group and private fixtures each reopen the runtime twice, correct the answer and process an older statement late. Run the old diagnostic only at `19e019fcf`. Run T9 alone with `PYTHONHASHSEED=0` on the candidate.

[D519](10-decisions.md#d519--debounce-once-per-incoming-turn-2026-12-26) keeps the initial message debounce and skips it on Planner restarts. Check that a burst can interrupt up to the configured limit and the next independent turn still waits.

## Pending acceptance

1. The maintainer restarts the root `Aureus.exe`. Agents must not launch a second instance. Migrations 0034–0039 preserve the Inbox and Timeline boundaries independently. Existing homes should have no automatically started historical job. Verify the conversation window settings, explicit overrides and progress panel.
2. Inspect a short answer after confirmed delivery and a later ordinary topical mention. Follow the evidence in the memory detail. Check the current person, observation time and correction separately from processing time. Compare the actual Planner and Replyer source IDs in Monitor. A preview cannot prove delivery. Verify that profile changes retain manual edits.
3. In memory flow, inspect the work panel and read-only history preview. A stale selection requires a fresh preview. Starting historical processing requires explicit confirmation and may cost money. An interrupted job returns paused and requires explicit resume. No real home was migrated, no backlog processed and no provider contacted by this change.
4. Observe custom extraction templates against the shared JSON column headers. Keep actual token costs, full MaiBot host parity and the repeated-question rate unmeasured until a separately authorized comparison. The 5% target requires at least 40 eligible real replies and a recorded cohort.

## Evidence and pitfalls

- The [source inventory](tasks/evidence/3.276-maibot.md) and [port register](../THIRD_PARTY.md) identify the component adaptations. Follow D112 for implementation. Use synthetic offline providers and targeted checks, including the QQ matrix for delivery changes. Access GitHub through the local proxy on port 7897.
- D516 governs daytime spacing and bounded attempts. D517 limits automatic facts to a relevant subset actually sent to the main Planner. Disable `replyer_automatic_facts_enabled` to restore D402 exposure. Keep D432, D443, D444–D445, D448, D457, D490 and D499–D500.
- To contain a defect, pause the affected job or producer and retain all later evidence. A downgrade can be refused when data would be lost. Verify a pre-upgrade backup in a separate, stopped home. Never overwrite a running or newer home. Maintain D513–D514, migration 0032 and `findings.open_loop_id`, and the 0033 memo revisions. Web stays inside Core's lifetime. A queued write may have committed after cancellation. Never repeat it through a second connection. Preserve revision checks and fresh confirmation for cleanup.
- Retain [R142](tasks/round14.md#r142--final-review), [R150](tasks/round15.md#short-diagnostics) and [R158](tasks/round16.md#r158--d77-verdict). The [earlier peak](tasks/evidence/round16-performance.md) was 315.033 ms on `7f5bcdcdb`. A concurrent T9 draft reached 450.7 ms against the 250 ms threshold. Isolated final T9 peaks were 10.344 and 11.456 ms across 300 samples per pass. No checkpoint or production CPU cause was established. Keep D405 and D505. Use short diagnostics only.

## Remaining observations

Phase 3 closure, E1–E7, individual [QQ bridge qualification](03-subsystems.md#qq-bridge-compatibility), deployed scheduler confirmation, commercial distribution and release remain separate. Preserve [Round 15](tasks/round15.md#acceptance-review) and [Round 16](tasks/round16.md#acceptance-review) observation points for memo conflicts, capacity cancellation, Overview failures, new unread messages, withdrawal order, logout and shutdown drain.
