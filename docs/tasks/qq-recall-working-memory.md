# Phase 3 repair · QQ withdrawals and working memory

Status: Maintainer acceptance passed. D77 and 2,425 offline checks passed at `36069323`.

Design: D490, D433, D443, D456. Read [handoff](../handoff.md), [handbook](../handbook/README.md), [Phase 3](../08-roadmap.md), [R47](R47.md), [adaptive planning](adaptive-planner-context.md) and [QQ regressions](qq-regression-audit.md).

## Goal and Acceptance

In Phase 3 conversations, a QQ withdrawal in another chat must not interrupt ongoing planning, generation or delivery. Keep previously selected originals and rolling summaries across QQ withdrawal, compaction and restart. A withdrawn incoming target must never receive a reply. Keep current chat and explicit history reads live. Do not repeat calls or actions.

## Change Summary and Interfaces

1. Separate the working-memory revision from live chat exclusions. Keep the existing global and per-conversation history APIs for live sources. Use the last actual cleanup for the memory cursor and its synchronous delivery check. Preserve saved summary revisions from before the change when no cleanup superseded them. Recheck cleanup even after reopening. Keep the full exclusion guard for public Qzone actions.
2. Use the stored focus keys to project previously selected QQ originals, including delivered timeline records. Do not let a late selection acquire a withdrawn original. Restrict this read to the memory path. Keep authorship, original identity, visibility and route checks. No new copy of a message body. Keep live pages, quote targets, vision, empathy, evidence for learning and ordinary history reads strict.
3. Keep the live conversation stamp and target checks independently of remembered material. Report real source failures with short fixed reasons on existing actions. Do not fabricate a query_memory rejection or a model failure. Do not include source text or identifiers.

## Configuration

No new settings, dependencies or HTTP changes.

## Tests and Self-Check

- [x] Synthetic OneBot and Web cases in `tests/channels/test_chat_sources_replay.py` and `tests/heartbeat/test_rolling_summary_recovery.py` cover Planner, Replyer and collection. Cross-chat withdrawal permits one send. Withdrawal of the incoming QQ target permits none. Neither repeats the call.
- [x] `tests/test_timeline_slimming_and_focus_memory.py` and the recovery tests cover late selection, confirmed delivery before archiving, cleanup, D433 clear, restart, prior summary versions and two generations of public draft exclusions.
- [x] Verified action details with and without an explicit query and after access loss. The 84-file selection passed 1,792 tests. Ten additional heartbeat files passed 320 tests. `uv run --no-sync python -m pytest -q -m qq_integration` passed 313 simulated cases. Ruff and Pyright passed for 27 changed Python files. Import-linter kept all 11 contracts. Core document hygiene, handbook export verification and whitespace checks passed.

## Known Pitfalls and Out of Scope

The old global revision covers both cleanup and withdrawal. Its value is not an inbox message ID. Keep timeline and inbox IDs separate. Preserve D433, intentional edits and removals, pre-existing protection of private sources, and no real model calls. Do not modify the user's database or replay any live operation.

The live history check still covers the current conversation. A change to that window can invalidate a draft independently of shared memory. Existing discarded selections cannot be reconstructed. Older D433 checkpoints lack the QQ IDs needed to distinguish an archived row later marked withdrawn before upgrade. New clears record these IDs without copying message text.

## Acceptance Review

The previous global exclusion cursor advanced even for an unseen QQ withdrawal. A nonempty working-memory envelope could attach that cursor to an otherwise unrelated turn. The old rejection path then recorded a memory query even when none had run.

Review required a separate public read through later summary compaction, a transactional check at selection, and protection for both confirmed sends racing inbox archiving and D433 clears followed by withdrawal. The implementation keeps the original selection keys and the live target checks. It adds no retries or duplicate message bodies.

Removing the synthetic query exposed source failures with no completed reply action. The revised outcome carries a fixed reason to a single `planning_interrupted` event. The tests check both the event and tool history, including omitted private text after access loss. An older reaction test now checks the retained message by its exact delivery ID and checks the live page separately.
