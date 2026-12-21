# Phase 3 · QQ media regressions

Status: In progress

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

## Tests and Self-Check

- [ ] Exercise ordinary image input and background VLM behavior with fake organs.
- [ ] Open resource-backed cards with valid opaque IDs and reject invalid input.
- [ ] Decode synthesized outbound animations and verify distinct frames.
- [ ] Run focused tests, changed-file static checks and core document hygiene.

## Out of Scope

New model calls outside configured routes, automatic expansion of cards, new UI, historical data repair, changes to user settings or persona, and external delivery.

## Acceptance Review

Pending offline review and maintainer observation.
