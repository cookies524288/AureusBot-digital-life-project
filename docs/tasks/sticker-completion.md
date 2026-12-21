# Phase 3 · Complete missing sticker fields

Status: Complete · Offline acceptance passed, live observation pending
Design: D492

## Read First

Read [Phase 3](../08-roadmap.md) steps 3.4, 3.14 and 3.263, D471, D483, [the original task](qq-sticker-scenes.md) and [the handbook](../handbook/behavior.md#incoming-messages-and-delivery).

## Goal and Acceptance

Every eligible incomplete sticker must get a turn on the idle schedule, including emotion-only entries. Keep all existing information and manual send permissions.

## Change Summary and Interfaces

Replace EmojiRecognitionStore.iter_missing_emotion with iter_incomplete_recognition(limit, after="") for both EmojiMaintenance and LanguageCuration. Keep the boolean fill_missing_tags wrapper. Delegate to complete_recognition(digest, tags, *, description, preview) returning the updated record or None for no improvement. Report-only curation previews the same transaction logic without writing. Reuse the parser and grouped_tags. The three missing fields are independent. Support partial valid suggestions in both workers. Keep report mode read-only and report only actual improvements. Do not synthesize descriptions from tags. Preserve D483 exact receipt behavior. Count only D483-proven generated label joins, exact old templates and verified import label lists as missing scenes in addition to blanks. Reuse the same strict predicate. Preserve the imported labels in the appropriate group and preserve authored prose. Adding a group must never disguise a known placeholder as a genuine scene. Keep a partial result eligible for a later pass without discarding existing labels.

## Configuration and Behavioral Details

Update the existing periodic review help to disclose vision quota, independent field completion and manual registration. Keep the existing switches, optional call budget, idle checks, cursor, cancellation, failure handling, three-hour interval, one-minute spacing and 30-item cap. Keep digest order across batches. No immediate full-library pass. Count flat legacy tags as content only in the absence of grouped tags. Retain that content when adding emotions. Within one transaction recheck eligibility and preserve concurrent filled values, original bytes, sources, review, counts and registration. Invalidate only changed vector inputs. Empty suggestions and no improvement do not count as updates. Keep tags within existing storage limits.

## Tests and Substeps

Implement the store, both consumers and synthetic tests together. Review and commit as a runnable increment. Use manual clocks and fake organs.

## Self-Check

- [x] test_maintenance_completes_each_missing_field_independently covers all eight combinations. test_emoji.py and test_emoji_migration_integrity.py cover legacy tags, partial suggestions, no-op writes, edits, exclusions, capacity, vectors, original metadata and registration.
- [x] test_emoji_label_maintenance.py covers scheduling, cancellation, progress and a second pass. test_language_curation.py checks applied and previewed scenes, partial replies and no-op totals.
- [x] The implementation selection passed 256 tests in nine files. Eight changed Python files passed Ruff, formatting and Pyright. Core documentation hygiene passed.

## Known Pitfalls

Flat tags can mirror emotion tags on newer records. A real scene may arrive with no tags. An unsupported image must not block later entries.

## Out of Scope

No launcher restart, real calls, user data mutation, new scheduler, collection switch change, migration or QQ delivery changes.

## Open Design Questions

Resolved during review. A generated label join can stop matching the old scene test when a missing axis is added. Preserve its missing-scene status under D483.

## Acceptance Review

D77 approved after two changes. First, adding a new tag group could obscure an older generated label join. Use the D483 predicate in the query and write path and wait for a genuine scene before changing that representation. Second, reports previously could show the old placeholder or a suggestion instead of the actual merged scene. Preview and apply now return the same projected fields. The scheduler stays bounded and does not affect the request path. Manual registration, immutable sources and unaffected vector inputs survive the update. No live recognition was run.
