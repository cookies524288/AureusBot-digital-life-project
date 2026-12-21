# Phase 3 · Ordinary image sizing and private QQ quotes

Status: In progress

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

- [ ] Decode fake model inputs for default and configured sides, including genuine 4K fixtures. Check small and invalid images, caption persistence and original identity.
- [ ] Reproduce private chat with a simulated platform. Check fresh, split, distant and explicit replies, group control and actual outbound segments.
- [ ] Run focused offline tests, changed-file Ruff and Pyright, import contracts and documentation checks. Commit reviewed increments separately.

## Out of Scope

No live services, private data, persona edits, model reordering, changes to existing image files, history rewrites, push or restart.

## Open Design Questions

None.

## Acceptance Review

Pending.
