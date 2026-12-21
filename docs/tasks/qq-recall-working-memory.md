# Phase 3 repair · QQ withdrawals and working memory

Status: In Progress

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

- [ ] Simulated QQ and Web interruptions at Planner, Replyer and collection. Check one send for unrelated withdrawal and no send for a withdrawn target.
- [ ] Verify focus history, compaction, old summaries and restart. Retain negative cases for explicit cleanup, clear, access loss, new selection and public actions.
- [ ] Check action details, targeted Python checks, QQ replays, documentation and whitespace.

## Known Pitfalls and Out of Scope

The old global revision covers both cleanup and withdrawal. Its value is not an inbox message ID. Keep timeline and inbox IDs separate. Preserve D433, intentional edits and removals, pre-existing protection of private sources, and no real model calls. Do not modify the user's database or replay any live operation.

## Acceptance Review

Pending.
