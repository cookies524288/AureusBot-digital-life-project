# Round 6 · Foreground image reads found during integration

Status: Ready for Implementation

Design: D428 · [Joint acceptance](../cross-system-tracker.md#shared-checks)

## Goal and Acceptance

Keep the foreground free of ordinary attachment reads when the background image index has no possible caption candidate. The same four [background image controls](../../tests/heartbeat/test_background_image_runtime.py) fail on both 0726579de and 4b62b9503. A real foreground read precedes either a second background read or no eligible background work. This regression surfaced during the overlap check, separate from J20 gateway timing.

## Change Summary

Check candidate existence at the index owner before fetching attachment bytes. Reuse the existing retrieval path and registration in heartbeat_channels. Do not block the event loop. Avoid new database work on text-only turns and repeated scans per attachment.

## Interfaces and configuration

Keep the current switches and query contract. No new user setting. Preserve exact matching with vector recall disabled, permissions, withdrawal and D428 visibility.

## Tests and self-check

- [ ] Reproduce all four original failures without changing their expectations.
- [ ] Exercise the empty index, existing caption, disabled vectors and private-to-group boundary. Recheck foreground priority with one permit.
- [ ] Record focused and static checks and handbook impact.

## Out of Scope

Changing caption policy, collecting new images, scheduling priorities, disabling background jobs, schema changes or weakening assertions.

## Acceptance Review

Pending.
