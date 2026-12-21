# Phase 3 · Incoming QQ sticker descriptions

Status: In progress · D163, D178, D399, D428, D471

## Read First

[Roadmap](../08-roadmap.md) 3.14, 3.232, 3.263 and the [handbook](../handbook/behavior.md#incoming-messages-and-delivery). Follow the recognition prompt, inbox worker, catalog, maintenance, cached notes and actual Planner and Replyer requests.

## Goal and Acceptance

Recognized stickers must provide visible scene details independently of grouped tags. Keep the same request for static images or ordered GIF sheets. Reuse descriptions on later turns without blocking the first reply. Leave registration under manual control.

## Change Summary and Interfaces

1. In heartbeat/emoji_recognition.py request a short factual `description` plus both tag arrays. Parse into `EmojiRecognition(description: str, tags: EmojiTags)` via `parse_emoji_recognition`. Keep valid legacy grouped and flat replies. Validate a supplied description as nonblank text within the existing description limit. Preserve the existing tag validation, reject extra fields and invalid results. Use one parser for automatic, maintenance and curation callers. Keep existing report and apply semantics. Verify prompt preview and both image formats.
2. In memory/emoji.py let register_recognition accept a keyword-only description with an empty default for legacy callers. Save a supplied description separately from tags. Preserve existing eligibility, concurrent edit checks and vector invalidation. Do not add a schema or change permission to send.
3. In heartbeat/inbox_media.py preserve the scene for new recognition, both as a catalog reference and as a scoped note without collection. Reuse real descriptions on existing hits, including collection paths. Keep the established label and useful tag semantics. Never attribute a similar sticker's scene to the incoming original as a new stored recognition. Verify the actual prompts, reuse, permission checks, robot exclusion and the no-collection path with fake organs.

## Out of Scope

No raw stickers in direct vision, live calls, real data inspection, bulk processing, persona edits, UI redesign or deployment.

## Self-Check

- [ ] Reproduce the tag-only behavior on synthetic stickers and verify the distinct scene survives through final requests.
- [ ] Verify GIFs, legacy results, preservation of manual catalog content, bans, rejection, withdrawal and registration controls.

## Open Design Questions

Whether a later exact match lacking a scene may schedule an extra recognition is pending maintainer input.

## Acceptance Review

Pending.
