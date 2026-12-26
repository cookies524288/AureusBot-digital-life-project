# Phase 3 · Long-term memory V2

## Current baseline

The maintainer accepted reply segmentation at `0e4873114`. [3.276](tasks/3.276.md) implements [D515–D518](10-decisions.md#d515--adopt-the-maibot-memory-reference-for-3276-2026-12-25). [M1](tasks/evidence/3.276-replay.md) froze 40 scored questions and 12 controls at `19e019fcf`. The original implementation scored 26/40 in both passes. Rerun its diagnostic only at that revision. The next decision is D519.

## Next work

1. [M7](tasks/3.276.md#m7-review) through `4a9cebc0e` adds dated reports and profile evidence checks. Final T7 integration passed 387 checks. The earlier concurrent T9 draft exceeded the writer threshold. Continue with [M8](tasks/3.276.md#m8). Use the [43-file inventory](tasks/evidence/3.276-maibot.md) for source and license attribution.
2. Follow the [M1–M8 sequence](tasks/3.276.md#substeps). Delegate implementation under D112. Review and integrate runnable increments serially. The maintainer authorized default acceptance and pushes to main through the local GitHub proxy on port 7897. Use targeted checks only, including the applicable QQ matrix for delivery changes.
3. Record T1–T9 receipts in [Acceptance Review](tasks/3.276.md#acceptance-review) and revise affected handbook entries with the corresponding implementation. Keep planned settings separate from the current runtime reference. Update the roadmap and this handoff as work lands.

## Evidence and pitfalls

- A failed chat window, missing statement cues and Planner-only automatic facts are separate failure modes. Trace actual written evidence, ranking and both fitted requests. D516 now governs daytime spacing and failed windows. D517 limits automatic facts to a relevant subset of the main Planner's actual input. Turn off `replyer_automatic_facts_enabled` to restore D402 exposure. Keep D432, D443, D444–D445, D448, D457, D490 and D499–D500.
- Keep personal records local and use synthetic tests with offline providers. Do not run real models, launch another instance, initiate a historical import or process the backlog. Historical recovery needs a scoped preview and explicit confirmation. The [quality gates](tasks/3.276.md#comparison-gates) distinguish offline evidence from live observations.
- Preserve the existing writer, D513–D514, migration 0032 and `findings.open_loop_id`, and the 0033 memo revisions. Web stays inside Core's lifetime. A queued write may already be committed after cancellation. Never repeat it through a second connection. Check memo revisions before updates or deletion. Retain remaining records after failed cleanup and obtain a fresh confirmation for any later deletion.
- Preserve [R142](tasks/round14.md#r142--final-review), [R150](tasks/round15.md#short-diagnostics) and [R158](tasks/round16.md#r158--d77-verdict). On `7f5bcdcdb` the runtime peak reached 315.033 ms against the 250 ms limit. [Measurements](tasks/evidence/round16-performance.md) did not establish a checkpoint or production CPU cause. Keep D405 and D505. Use short diagnostics only.

## Remaining observations

Phase 3 closure, E1–E7, individual [QQ bridge qualification](03-subsystems.md#qq-bridge-compatibility), deployed scheduler confirmation, commercial distribution and release remain separate. Preserve [Round 15](tasks/round15.md#acceptance-review) and [Round 16](tasks/round16.md#acceptance-review) observation points for memo conflicts, capacity cancellation, Overview failures, new unread messages, withdrawal order, logout and shutdown drain. Build the console package after the final source change. On restart check the conversation window settings and the work panel.
