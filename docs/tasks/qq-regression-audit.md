# Phase 3 · QQ regression audit

Status: In progress · D363, D366, D428, D452, D480–D482

## Read First

See [3.6, 3.188, 3.232, 3.237 and 3.263](../08-roadmap.md), [handbook](../handbook/README.md), [media acceptance](qq-media-regressions.md) and [input and quote acceptance](qq-image-size-private-quotes.md).

## Goal and Acceptance

Distinguish old limitations from newly introduced losses. Start with a failing replay of each demonstrated gap, exercise the user-visible result, and keep the same checks in the normal test selection. Preserve D59 and the separation between direct pictures, forwarded content and stickers.

## Change Summary and Interfaces

1. Check a forward resolving between original selection, attachment lookup, archiving and final vision use. Share the existing validated source comparison across these stages. Accept the same direct picture through an authorized preview update. Reject edited sender text, changed identifiers, replaced attachments and withdrawal. Keep archive and visibility checks intact.
2. Check native and official JSON forward resource fields against the same bounded identifier grammar. Ensure aliases already recognized on native cards also reach explicit reads on JSON cards. Keep filenames separate, preserve the official app check and ignore untrusted extra fields.
3. Recheck background work, model payload sizes, animation and private/group delivery with synthetic inputs. Strengthen repeatable offline acceptance where existing integration coverage is excluded from daily checks.

## Out of Scope

No changes to product preferences, quote thresholds, cost policy, platform access, CI activation, private data, persona, live services, restarts or remote operations.

## Self-Check

- [ ] Demonstrate failures before repairs and verify negative controls.
- [ ] Run the affected daily and integration cases and static checks.

## Open Design Questions

None.

## Acceptance Review

Pending.
