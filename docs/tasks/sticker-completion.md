# Phase 3 · Complete missing sticker fields

Status: Ready for Implementation
Design: D492

## Read First

Read [Phase 3](../08-roadmap.md) steps 3.4, 3.14 and 3.263, D471, D483, [the original task](qq-sticker-scenes.md) and [the handbook](../handbook/behavior.md#incoming-messages-and-delivery).

## Goal and Acceptance

Every eligible incomplete sticker must get a turn on the idle schedule, including emotion-only entries. Keep all existing information and manual send permissions.

## Change Summary and Interfaces

Replace EmojiRecognitionStore.iter_missing_emotion with iter_incomplete_recognition(limit, after="") for both EmojiMaintenance and LanguageCuration. Keep fill_missing_tags as the transaction owner. Reuse the parser and grouped_tags. The three missing fields are independent. Support partial valid suggestions in both workers. Keep report mode read-only and report only actual improvements. Do not synthesize descriptions from tags. Preserve existing handling of nonempty legacy descriptions on exact receipt.

## Configuration and Behavioral Details

Keep the existing switches, optional call budget, idle checks, cursor, cancellation, failure handling, three-hour interval, one-minute spacing and 30-item cap. Prioritize blank descriptions if compatible with cursor fairness, otherwise keep digest order. No immediate full-library pass. Count flat legacy tags as content only in the absence of grouped tags. Retain that content when adding emotions. Within one transaction recheck eligibility and preserve concurrent filled values, original bytes, sources, review, counts and registration. Invalidate only changed vector inputs. Empty suggestions and no improvement do not count as updates. Keep tags within existing storage limits.

## Tests and Substeps

Implement the store, both consumers and synthetic tests together. Review and commit as a runnable increment. Use manual clocks and fake organs.

## Self-Check

- [ ] Test all missing-field combinations, legacy tags, partial responses, no-op writes, edits, exclusions, vector inputs and registration.
- [ ] Test scheduling, cancellation, cursor progress, and curation report/apply behavior.
- [ ] Run targeted Ruff, formatting, Pyright, pytest and documentation checks.

## Known Pitfalls

Flat tags can mirror emotion tags on newer records. A real scene may arrive with no tags. An unsupported image must not block later entries.

## Out of Scope

No launcher restart, real calls, user data mutation, new scheduler, collection switch change, migration or QQ delivery changes.

## Open Design Questions

None.

## Acceptance Review

Pending.
