# Phase 3 · Replyer visual evidence and ordinary image compression

Status: In progress · [Roadmap](../08-roadmap.md) 3.14, 3.232, 3.263 · D481, D483–D486

## Problem and reference

D484 explicitly selected unresolved stickers for Planner only. MaiBot 1.4.8 includes both ImageComponent and EmojiComponent in chat/replyer/reply_prompt.py. Its builtin_tool/reply.py requires chat_anlyze and passes a recognition refresher. The generator chooses per-model visual capability and refreshes placeholders for a text attempt. Aureus already passes the reply tool's monologue to Replyer but does not explicitly request visible facts. The ordinary-image path also scales small encoded files solely because of pixel dimensions.

## Scope and acceptance

1. Allow a vision-capable Replyer to use the same permitted unresolved sticker thumbnails as Planner, including when only Replyer has vision. Preserve shared newest-first selection, limits, deduplication, visibility, exclusion checks, late permission and withdrawal gates. Keep ordinary reading concurrent with enrichment, and keep text planning independent of Replyer-only image reads. Use the existing decision path for selection, avoid duplicate download or conversion, and never wait for the background VLM. Replace D484's Replyer exclusions in real tests with positive and negative assertions. Check visual or text permutations, blocked VLM, mixed inputs, GIF and a final source invalidation.
2. Pass critical visible facts to a text Replyer through the existing validated reply handoff, including when monologue recording is off. Instruct the visual Planner to supply concise visible details tied to the message when the reply depends on the image. Preserve tool and legacy contracts. Recheck and include scoped or catalog scenes that completed between planning and reply where applicable. Do not trigger recognition, wait, copy arbitrary Planner output, use hidden reasoning, persist new observations, duplicate descriptions or cross visibility boundaries. Check actual Replyer input before and after a delayed caption with fake organs.
3. Add vision.image_compression_threshold_mb, editable with a restart, default 1.5, range 0–8, in the existing configuration interface. A megabyte follows this project's 1024 × 1024 convention. Trigger ordinary static image resizing when the original byte length strictly exceeds the configured threshold. Keep validated data and MIME unchanged at or below it even at 4K. Zero enables the former always-prepare policy. Keep image_max_side as the post-trigger resize target and avoid enlargement. Keep invalid-format, truncation, original byte and pixel safety checks active on both paths. Preserve D483/D484 sticker thumbnails and ordered GIF sheets. No changes to archived media, resends, outbound encoding or route order.
4. Share the policy across Planner, Replyer, ordinary background captions, pictures as files, image indexing, backfill and similar-image queries. Test the exact boundary and overrides, small high-resolution and large encoded images, malformed input, permissions after preparation, settings read/edit/reset and decoded requests. Update examples, settings hints, handbook translations and dated decisions. Use only generated fixtures, simulated clocks, fake organs and mock HTTP.

## Out of scope

No live model or platform requests, personal media, changes to installed configuration, home database changes, persona edits or application restart.

## Acceptance review

Pending.
