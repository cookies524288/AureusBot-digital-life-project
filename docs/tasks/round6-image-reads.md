# Round 6 · Foreground image reads found during integration

Status: Ready for independent D77 review

Design: D428 · [Joint acceptance](../cross-system-tracker.md#shared-checks)

## Goal and Acceptance

Keep the foreground free of ordinary attachment reads when the background image index has no possible caption candidate. The same four [background image controls](../../tests/heartbeat/test_background_image_runtime.py) fail on both 0726579de and 4b62b9503. A real foreground read precedes either a second background read or no eligible background work. This regression surfaced during the overlap check, separate from J20 gateway timing.

## Change Summary

Check candidate existence at the index owner before fetching attachment bytes. Reuse the existing retrieval path and registration in heartbeat_channels. Do not block the event loop. Avoid new database work on text-only turns and repeated scans per attachment.

## Interfaces and configuration

Keep the current switches and query contract. No new user setting. Preserve exact matching with vector recall disabled, permissions, withdrawal and D428 visibility.

## Tests and self-check

- [x] On the integrated baseline, `python -m pytest tests/heartbeat/test_background_image_runtime.py -k "slow-vlm or only-index or no-image-work or image_embedding-next-message or unknown-emoji or image-file" -q --tb=short` reproduced four failures and two passing controls. A temporary in-memory reader probe located each extra read in `InboxMedia.recall_earlier_images` before planning. Both source tables were empty. All 14 original tests passed unchanged after the fix, including the single-permit cases.
- [x] Ten new cases cover empty or missing archives, same-batch self exclusion, disabled vectors, no vector space, vector-only sources, private-to-group isolation, denied routes and recall. Text and direct vision run no candidate query. Two ordinary images share one off-loop probe. Empty indexes and disabled vector-only sources caused zero reads. Exact matches remained available with zero embedding calls. The vector-only positive control made two calls for two images.
- [x] `python -m pytest tests/heartbeat/test_image_caption_preflight.py tests/heartbeat/test_background_image_runtime.py tests/heartbeat/test_background_image_trace.py tests/heartbeat/test_vision_and_emoji_context.py tests/heartbeat/test_inbox_media.py tests/heartbeat/test_inbox_media_archive.py tests/heartbeat/test_image_description_worker.py tests/heartbeat/test_image_reindex.py tests/heartbeat/test_image_note_context.py -q --tb=short --disable-warnings --show-capture=no` passed 107 tests. Ruff format, Ruff check and Pyright passed on the four changed Python files. SQLite `EXPLAIN QUERY PLAN` confirmed both MIN and MAX use covering-index searches on each table.

Handbook impact · `InboxImageIndex.caption_source_edges` returns only the endpoint IDs for potential sources. An empty set skips the whole batch. A singleton excludes only its own message. Other rows can still turn out to be ineligible or uncaptioned. The existing exact and vector queries remain authoritative for visibility, permissions and the actual caption. No setting, schema or caption policy changed.

## Out of Scope

Changing caption policy, collecting new images, scheduling priorities, disabling background jobs, schema changes or weakening assertions.

## Acceptance Review

D77 passed for 3bc6615d at d25768fd3. Reviewed SQLite endpoint eligibility, same-batch singleton, absence of archive tables, vector-disabled exact recall, direct vision, and the private and withdrawn controls. The foreground probe runs off-loop at most once per relevant batch. No original assertion was relaxed.
