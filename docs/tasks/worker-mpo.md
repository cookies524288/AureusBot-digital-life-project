# Phase 3 repair · Keep image backfill running across MPO files

Status: Complete · Offline review passed, pending desktop observation

## Read First

[Phase 3, 3.5 and 3.232](../08-roadmap.md), [D480–D481 and D486](../decisions-archive-d401-d500.md#d480--preserve-model-preferences-and-media-visibility-in-qq-chat-2026-12-21), [image preparation](../handbook/behavior.md#incoming-messages-and-delivery), and [backfill](../../aureus/heartbeat/inbox_images.py).

## Goal and Acceptance

Rebuild derived image indexes through an unsupported multi-picture attachment. The same batch must index a subsequent valid picture, with only the unsupported item entering the existing retry path.

## Change Summary

Fix the shared static format check in [emoji_recognition.py](../../aureus/heartbeat/emoji_recognition.py). Exercise the worker's batch entry point in [test_image_reindex.py](../../tests/heartbeat/test_image_reindex.py).

## Interfaces and Configuration

Use the existing `verify_static_image` contract. Raise `ValueError` for unsupported decoded formats before pixel decoding. Keep the existing accepted MIME types and budgets.

## Behavioral Details and Edge Cases

Pillow can report MPO from its JPEG decoder even with an explicit format list. Validate the returned format using the static format map. Ordinary images and stickers share this check. Backfill handles invalid inputs per attachment and continues within its scan budget.

## Tests and Substeps

1. Generate a small two-frame MPO in memory using Pillow. Reproduce the failure through `InboxImageIndex.backfill_batch` with an MPO followed by a valid PNG, using the existing fake embedding route.
2. Fix the shared validation. Assert the retry belongs to the MPO and the PNG alone reaches the embedding route and has a stored vector.

## Self-Check

- [x] `test_backfill_skips_mpo_and_indexes_next_picture` reproduced `KeyError: 'MPO'` before repair and passed afterward.
- [x] All 286 tests in 11 modules passed across indexing, image preparation, vision, captioning, handoff and worker errors. Ruff, formatting and Pyright passed for both Python files.

## Known Pitfalls

The JPEG signature alone cannot establish the decoded format. Use a real encoded fixture.

## Out of Scope

MPO conversion, worker supervision, retry policy and changes to stored originals.

## Open Design Questions

None.

## Acceptance Review

The shared format check now rejects a decoder subtype outside the static allowlist through the existing validation error. With a one-write budget the regression records a single retry for the MPO, sends only the PNG to the fake embedding route and verifies its stored vector. Separate probes confirmed both ordinary and sticker preparation reject the two-frame sample. Desktop observation belongs to the maintainer.
