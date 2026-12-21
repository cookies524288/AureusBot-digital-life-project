# Phase 3 · QQ media regressions

Status: D77 offline review passed · D480 · Awaiting maintainer observation

## Read First

[Roadmap](../08-roadmap.md) 3.14, 3.188, 3.232, 3.237 and 3.263. Preserve D331, D366, D399, D428 and [D452](R32.md). See [foreground image reads](round6-image-reads.md) and the [handbook](../handbook/README.md).

## Goal and Acceptance

Restore image delivery to vision-capable Planner requests, background descriptions of eligible originals, deliberate opening of folded QQ forwards and animated QQ delivery. Trace production callers and reproduce failures with synthetic media and platform responses. Distinguish request contents from a model's claims about them.

## Change Summary and Substeps

1. Follow OneBot ingestion through original lookup, current and historical Planner requests and background VLM scheduling. Fix demonstrated losses of ordinary images or descriptions. Verify selection, payload and completion, including the single-permit rule.
2. Preserve opaque QQ forward resource identifiers through native and JSON card parsing. Check actual lookup, persistence, tool availability, authorized read and quoted boundaries. Keep automatic vision away from forwarded attachments.
3. Preserve visible movement during D331 normalization, including repeated patterns that alias under fixed sampling. Check duration, limits, compliant GIF pass-through and the encoded OneBot payload. Verify the original bytes used by resend, asset and emoji paths.

## Interfaces, Configuration and Edge Cases

Keep existing settings, provider capabilities, nonblocking scheduling, consent, withdrawal, scope and source checks. Do not accept arbitrary file paths or network addresses. Leave unavailable media unavailable. Keep static images unchanged. No real services or private data.

## Findings and Implementation

- Ingestion (2bdc2ea9, dcceb270). SnowLuma can use the image basename as the cache key and report zero initial size when the download length is unknown. The parser and reader now share `image_file_id` for bounded names including Chinese screenshots. The stream validates the actual bytes, per-chunk sizes, indexes and completion, retaining the 8 MiB cap and all positive length checks.
- Direct vision (d5280f1a). A 3840 × 2160 screenshot exceeded the sticker pixel cap before resizing. Ordinary static images use their own 16 million pixel and 8 MiB limits. Matching uses inbox IDs and tolerates a resolved preview of the same forward alongside the original image. Route order remains unchanged. Mixed text and images retain markers after description retrieval.
- Background processing (abe1cae1). Using round numbers as a high-water mark skipped new inbox batches after higher numbered timeline notices. Merge the two bounded queues by submission order and retain original IDs for reporting. Ignore quoted attachments and recheck the stored original before processing.
- Folded cards (d336f443). The file-name check dropped slash-bearing Base64 resource IDs. Only the forward parser accepts these IDs and the platform aliases. Author attribution and manual read boundaries remain in force.
- Animation (fea958c9). Fixed sampling could select identical frames from every interval. Retain the interval duration and prefer a different frame when available. Measure WebP delays after decoding, reduce oversize results and reject single-frame conversions.

## Tests and Self-Check

- [x] `test_vision_flow.py`, `test_vision_selection.py`, `test_vision_messages.py` and `test_qq_media.py` cover decoded thumbnails, current and historical messages, request bodies and validated stream completion. Worker tests cover lower and equal IDs, idle and busy workers, cancellation, source changes and the single-permit schedule.
- [x] `test_opaque_forward_resource_reaches_planner_after_explicit_read` failed before the fix in group and private chats. The replay now shows one lookup and an attributed quote in Planner tool history. `test_qq_components.py` checks aliases and rejected paths.
- [x] Five animation checks reproduced failures before the fix. All 12 cases in `test_gif_normalize.py` passed. A 120-frame repeated pattern retained six seconds across 60 output frames. The encoded OneBot payload preserved a compliant GIF byte for byte. Separate fake-channel replays covered approved assets and resends.
- [x] 417 related checks passed together. The final vision flow and round trace selection passed 28 checks. Ruff, formatting and Pyright passed on 20 changed Python files. All 11 import contracts held. Handbook export and documentation hygiene passed.

## Out of Scope

New model calls outside configured routes, automatic expansion of cards, new UI, historical data repair, changes to user settings or persona, and external delivery.

## Acceptance Review

The additional joint replay in `test_ordinary_qq_screenshot_reaches_first_plan_and_background_description` passed. A Chinese-named 3840 × 2160 PNG with a question reached the first Planner call as a 512 × 288 thumbnail with the expected pixels. At D480 the fake VLM still received the byte-identical original. [D481](qq-image-size-private-quotes.md) corrected that omission and now checks that both requests use thumbnails, the caption is saved and the archive retains the original.

Reviewed direct source checks and requested narrower matching for resolved previews. Changed text, a different resource or a replaced attachment must fail the comparison. Rechecked text-first selection with mock HTTP and retained D59. Only the active vision route receives pixels. VLM remains asynchronous. Live observation requires a maintainer restart and fresh samples.
