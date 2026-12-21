# Phase 3 · Ordinary image sizing and private QQ quotes

Status: D77 offline review passed · D481–D482 · Awaiting maintainer observation

## Read First

See [roadmap](../08-roadmap.md) 3.6, 3.72, 3.100, 3.232 and D480, D143, D156, D185, D366, [QQ media tests](qq-media-regressions.md) and the [handbook](../handbook/behavior.md). Preserve D59 ordering.

## Goal and Acceptance

1. Enforce the existing vision.image_max_side setting before sending oversized ordinary chat pictures to a model. Direct Planner and Replyer requests already share prepared images. The D480 replay confirmed that the background VLM still received the full 3840 × 2160 PNG. Check independent model inputs including ordinary picture indexing and similarity queries.
2. Reproduce unwanted private QQ reply segments. Follow target selection, automatic and explicit quote modes, elapsed time, outbox delivery and OneBot serialization. Ordinary replies to recent private messages should arrive without a reply segment. Preserve intentional quoting, group behavior, target attribution and separate manual or correction actions.

## Change Summary and Interfaces

Reuse image preparation off the event loop. Verify the configured side on both deferred and ordinary worker paths, even without direct vision. Preserve aspect ratio, smaller pictures, original identity, local storage, resend, request permissions and original visibility. Keep GIF and sticker handling separate. Reject malformed or unsafe media before sending it. No new settings or model calls.

## Private quote correction

D156 and D360 use elapsed time at planning and again at delivery. A slow reply can cross 120 seconds while still adjacent to the original. The authorized aggregate check confirmed age as the trigger on every measurable automatic private quote. For ordinary QQ private chat, disable elapsed time as a sufficient reason at both checks. Keep the configured message distance, out-of-window handling, explicit modes, original attribution and group timing. Reuse the same route-aware decision at both points. Keep the global age setting for groups and clarify the settings help. Test both an already old original and a slow reply that crosses the threshold, plus one intervening message, the configured distance boundary, explicit modes, owner and group controls.

## Substeps and Self-Check

- [x] The QQ screenshot replay in `test_native_chat_actions.py` failed on full-size VLM bytes before 64edf9d9. Both requests now decode to 512 × 288 and the original and caption remain available. `test_background_image_runtime.py` covers 432 × 768 portrait output for both image and file inputs with direct vision disabled. `test_image_reindex.py` checks 93c1e1c5 against indexing, backfill, exact and similar retrieval, invalid images and revoked access.
- [x] Four private cases failed before 87282fd4. `test_qq_private_quotes.py` checks split OneBot frames, owner routing, an old original, a delay during generation, distance, attribution, explicit choices and group timing. `test_quote_distance.py` covers configured thresholds, missing targets and another platform.
- [x] 495 tests across 26 files passed in the joint run. Ruff lint and Pyright passed for 21 changed Python files. Formatting passed for 20 full files and the changed range in `heartbeat_delivery.py`. Two unrelated formatting differences remain in its typo handling. All 11 import contracts, documentation hygiene, handbook export and whitespace checks passed.

## Out of Scope

No live services, message content, persona edits, model reordering, changes to existing image files, history rewrites, push or restart. The maintainer authorized a read-only aggregate check of private reply diagnostics.

## Open Design Questions

None.

## Acceptance Review

Approved offline. The shared image preparation runs outside the heartbeat thread. Invalidated inputs cannot reach the model through a delayed resize. Existing originals, route order and the asynchronous worker remain intact. Both quote checks now apply the same private rule. Only the display decision changes. The maintainer can check a fresh 4K image and a delayed private reply after restarting the root launcher.
