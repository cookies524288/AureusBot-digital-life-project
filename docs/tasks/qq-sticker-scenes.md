# Phase 3 · Incoming QQ sticker descriptions

Status: Offline checks passed · D163, D178, D399, D428, D471, D483 · Live observation pending

[D492](sticker-completion.md) supersedes the emotion-only maintenance criterion below. The exact receipt path still performs no library scan.

## Read First

[Roadmap](../08-roadmap.md) 3.14, 3.232, 3.263 and the [handbook](../handbook/behavior.md#incoming-messages-and-delivery). Follow the recognition prompt, inbox worker, catalog, maintenance, cached notes and actual Planner and Replyer requests.

## Goal and Acceptance

Recognized stickers must provide visible scene details independently of grouped tags. Keep the same request for static images or ordered GIF sheets. Reuse descriptions on later turns without blocking the first reply. Leave registration under manual control.

## Change Summary and Interfaces

1. In heartbeat/emoji_recognition.py request a short factual `description` plus both tag arrays. Parse into `EmojiRecognition(description: str, tags: EmojiTags)` via `parse_emoji_recognition`. Keep valid legacy grouped and flat replies. Validate a supplied description as nonblank text within the existing description limit. Preserve the existing tag validation, reject extra fields and invalid results. Use one parser for automatic, maintenance and curation callers. Keep existing report and apply semantics. Verify prompt preview and both image formats.
2. In memory/emoji.py let register_recognition accept a keyword-only description with an empty default for legacy callers. Save a supplied description separately from tags. Preserve existing eligibility, concurrent edit checks and vector invalidation. Do not add a schema or change permission to send.
3. In heartbeat/inbox_media.py preserve the scene for new recognition, both as a catalog reference and as a scoped note without collection. Reuse real descriptions on existing hits, including collection paths. Keep the established label and useful tag semantics. Never attribute a similar sticker's scene to the incoming original as a new stored recognition. Verify the actual prompts, reuse, permission checks, robot exclusion and the no-collection path with fake organs.
4. On receipt of an exact old sticker with tags only, queue a single optional scene enrichment in the existing worker. Keep immediate tag access and the catalog reference. Recheck the message, digest and current catalog eligibility before dispatch and before saving. Skip known scenes, similar matches, robot senders, banned, rejected or removed items. Deduplicate queued work, leave manual edits untouched and never schedule a library scan. The maintainer authorized enriching existing catalog items independently of collection, which controls new assets.
5. Use EmojiStore.needs_scene(digest) and fill_missing_scene(digest, description) for eligible old exact hits. Only accept blank descriptions with tags, exact legacy generated tag joins, or unchanged, demonstrably tag-only MaiBot imports. Preserve original tags, source records, counters and registration. Verify with synthetic imports, duplicate hits, disabled models, late edits, cancellation and withdrawal.
6. Expose the existing staged publisher as an explicit `aureus migrate-maibot publish-emoji` action after publish-memory. Use the same instance, target and timezone checks. Accept an optional explicit read-only `--emoji-index` for MaiBot 1.4.8's separate emoji_tags table. Never discover files automatically. Match a staged emoji image_hash to its verified archived SHA-256 original and exact published source. Validate grouped tags, report counts only and ignore vectors. Fill a wholly empty tag set once, including on repeat publication, without overwriting edits, duplicating counts or granting send rights through labels. Test through the real CLI using fabricated databases, including mismatches, unavailable media, invalid input and repeat publication.
7. For ordinary images selected for direct vision, the foreground deliberately skips similarity queries. Before a background VLM request, reuse an existing permitted exact caption through InboxImageIndex, including when embedding is disabled. Do not spend an embedding call on this lookup. Retain source, permission and withdrawal checks. Test an archived duplicate under a different message ID through the worker and a forbidden or withdrawn source. Preserve placement, routing and foreground latency.
8. When collection and matching are both enabled, restore a missing sticker original on a visible, non-robot, exact catalog hit using the same validated bytes and content-addressed writer as collection. Exclude similar hits, excluded rows, collisions and corrupt existing files. Keep registration, provenance, use and collection counts unchanged. Maintain media type and sendability checks, including the missing-file cache. Keep the intact path cheap. Never reconstruct a missing source from unverified labels or associate a record that has no trusted digest.

9. The recognition prompt permits both arrays to be empty if there is no evidence for a tag. Preserve a valid scene in that case in the initial and scoped receipt and old sticker paths. Reject all-empty results, invalid shapes and blank descriptions. Keep tag-only maintenance eligibility separate. Where maintenance already fills missing emotion labels, retain returned content labels if both legacy and grouped content are empty.

## Source comparison

| Stage | MaiBot 1.4.8 public source | Aureus |
|---|---|---|
| Acquisition | chat/message_receive/image_receive_compressor.py may compress or discard oversized inputs before hashing. chat/image_system/image_manager.py and emoji_system/emoji_manager.py reuse hashes and restore missing files. | Retain original bytes for identity and delivery. Bound the model copy independently. |
| Ordinary recognition | chat/image_system/image_manager.py checks processed status and reuses descriptions by SHA-256. It can schedule recognition in the background. | Check the saved attachment note and visible exact caption before background recognition. Keep direct vision independent of the caption. Saved originals and resized model inputs have different purposes. |
| Sticker recognition and storage | emoji_system/emoji_manager.py joins normalized emotions with commas in Images.description. emoji_system/semantic_match.py separately caches emotion_tags and content_tags in emoji_tags by image_hash. Neither guarantees a scene. | Persist a scene separately from tags and retain the original imported row. Recover compatible grouped tags through explicit staged publication. |
| Retrieval | chat/message_receive/message.py uses available descriptions or placeholders. maisaka/visual/chat_history_refresher.py tracks delayed image recognition. | Resolve current permitted catalog references on demand, use scoped captions when collection is off and check both Planner and Replyer input. |
| Historical evidence | maisaka/memory/image_injector.py requests exact and similar image history with the current reference excluded. | Live inbox lookup uses permitted exact matches and optional similarity search. Imported ordinary image descriptions, observations and original references remain in memory history. An unscoped imported description is insufficient evidence of permission to reuse a private caption in a group. |

## Out of Scope

The D483 scope excluded direct sticker vision. [D484](qq-planner-stickers.md) subsequently enables bounded thumbnails on a miss. No live calls, real data inspection, bulk processing, persona edits, UI redesign or deployment.

## Self-Check

- [x] Reproduce the tag-only behavior on synthetic stickers and verify the distinct scene survives through final requests.
- [x] Verify GIFs, legacy results, preservation of manual catalog content, bans, rejection, withdrawal and registration controls.
- [x] Exercise staged publication with synthetic ordinary pictures and registered and unregistered stickers, with and without the optional separate index.
- [x] Recheck exact caption reuse under direct vision with embedding on and off, excluded sources and different originals.

## Open Design Questions

The maintainer approved on-demand enrichment on a subsequent receipt. No bulk work or live model calls during development.

## Acceptance Review

The earlier parser only accepted labels. Both collected and uncollected receipts lost the scene. On an old exact match no recognition work was scheduled. The first fix still dropped valid scenes with empty label arrays in three worker paths. The parser and all three worker cases failed before the final change and now pass. The tests inspect the actual second-turn Planner and Replyer requests after recognition completes. The static and animated HTTP fixtures check the prompt and submitted image. Storage tests cover preservation of original bytes and manual edits.

Before c52ceced the CLI rejected the publication command. All 18 publication tests now pass, including four complete staged publication, inbox, worker, repeat receipt and republication cases. No operator data was used. Recognition of old MaiBot labels is conservative. Require the same source description, a short comma-separated list of two to five distinct Chinese labels, and no explicit indication of unprocessed data. Ambiguous prose and single labels are left untouched. Existing prepared labels keep their original axes.

Before 07c0b6ac a repeated ordinary picture selected for direct vision caused two background requests. The same replay now records one, including with embeddings disabled. With permission withdrawn or the picture changed, lookup misses. On the earlier store implementation, missing sticker originals stayed unavailable and maintenance discarded new content labels even when there were no prior labels. The restored file must be identical to the catalog digest. Excluded items keep their previous receipt counting behavior without restoring bytes.

All 724 deterministic tests in the combined 54-file selection passed after correcting the three receipt-count failures. The complete QQ integration run passed 305 tests. The 42 changed Python files passed Ruff checks, formatting and Pyright. All 11 import contracts passed. Existing repository-wide structure and lint findings remain outside these changes.
