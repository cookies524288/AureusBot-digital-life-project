# Phase 3 · Planner vision for unresolved QQ stickers

Status: In progress · 3.14, 3.232, 3.263 · D185, D366, D428, D480–D484

## Goal and evidence

MaiBot 1.4.8 hydrates EmojiComponent in src/maisaka/reasoning_engine.py, builds visual context with limit_emoji_size in chat_loop_service.py, and prefers an available image even over component text in context/messages.py. visual/emoji_image_cache.py limits the long side to 256 pixels. visual/message_limiter.py applies the recent image budget. Aureus excluded every sticker in vision_selection.py per D185, so even a miss left the first Planner request with only a marker or labels. The maintainer wants a direct visual input on missing meaning. Treat a known label-only entry as missing a scene.

## Scope and acceptance

1. Preserve the existing ordinary selection task parallel to enrichment. Reuse the incoming bytes already read for matching during this turn. After the immediate lookup, a visual Planner can receive a thumbnail for each eligible unresolved QQ sticker. Cover a new sticker, absent or delayed VLM, collection off, disabled matching, and verified tag-only legacy entries. Do not depend on the background queue or wait for its results. Keep catalog and scoped scenes as text. Honor similar matches with a usable scene. Use structured position and source checks, never inspect user-authored message text to decide.
2. Include eligible unresolved originals in the existing read history window so a follow-up can refer to the same sticker. Use the established visibility, message and sender checks, final revalidation, de-duplication, latest-first ordering and shared request limit. Exclude forwarded and unavailable originals. Keep ordinary images independently selected for Replyer. Never attach sticker bytes to Replyer or text-only routes. Preserve D59 and D483. No new model call, schema, setting or cross-turn media cache.
3. Reuse validated bounded sticker decoding, ordered GIF sheets and a maximum 256-pixel long side with no upscaling. Preserve original media and identify the sticker and message number. Keep direct vision off and zero limits effective. Keep unrelated ordinary input preparation, embedding and caption generation unchanged.
4. Test final Planner and Replyer requests, cached hits and tag-only misses, prior unresolved stickers, unavailable and withdrawn sources, permission changes, GIFs, mixed ordinary and sticker budgets, disabled vision and routing. Demonstrate failure against the earlier implementation. Use only fabricated inputs and fake organs. Update existing configuration help where the shared budget now includes unresolved stickers.

## Out of scope

No blanket inclusion of already described stickers, route reordering, extra paid requests, private installations, live connections or restarts.

## Acceptance review

Pending.
