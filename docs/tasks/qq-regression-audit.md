# Phase 3 · QQ regression audit

Status: Focused offline review passed · D363, D366, D428, D452, D480–D482 · Live observation pending

## Read First

See [3.6, 3.188, 3.232, 3.237 and 3.263](../08-roadmap.md), [handbook](../handbook/README.md), [media acceptance](qq-media-regressions.md) and [input and quote acceptance](qq-image-size-private-quotes.md).

## Goal and Acceptance

Distinguish old limitations from newly introduced losses. Start with a failing replay of each demonstrated gap, exercise the user-visible result, and keep the same checks in the normal test selection. Preserve D59 and the separation between direct pictures, forwarded content and stickers.

## Historical evidence

| Symptom | History and missed boundary |
|---|---|
| Planner loses an ordinary picture | f5911217a allowed nickname changes. 2a3bf99d5 added asynchronous forward resolution. The stored preview and attributed attachments can now change while a direct picture is being read. D480 handled resolution before selection but some later checks still compared the entire message. |
| Background work disappears | 06b58e5be ordered work by round ID. After 101b40650 an incoming message could use an inbox ID while a notice used the timeline ID. A smaller number could therefore identify a later job. D480 changed scheduling to submission order. |
| Forward cannot be opened | dcbe24db9 exercised simple tickets such as `card-8`. D480 separated slash-bearing resources from filenames. The JSON extractor still discarded aliases before the shared parser could see them. |
| Nested card or unsuccessful lookup appears complete | [D496](3.271.md) covers a selected child path, empty node lists and unsupported-only responses. Check the next Planner exchange and recorded status together. A completed tool call alone did not prove that a quoted page was obtained. |
| GIF becomes static | 45fed2f60 checked a four-color 150-frame example. Sampling every other frame from two alternating colors reproduces a single phase. Repeating a single identical frame in the receipt fixture also lets the encoder collapse the input before the sender sees it. |
| Model gets full-size pixels | 3aa08f7b1 checked decoded Planner dimensions but required original bytes for the background VLM. D481 replaced that incorrect expectation. File recognition added in 91f277e3d also had a separate admission path. |
| Private chat quotes an adjacent message | D156 included elapsed time, and f13c04383 checked it again before sending. D482 changed that policy for private QQ. A caller omitting the route would still use the old behavior. |

## Change Summary and Interfaces

1. Check a forward resolving between original selection, attachment lookup, archiving and final vision use. Share the existing validated source comparison across these stages and both text-only paths (cached and recalled captions). Accept the same direct picture through an authorized preview update. Reject edited sender text, changed identifiers, replaced attachments and withdrawal. Keep archive and visibility checks intact.
2. Check native and official JSON forward resource fields against the same bounded identifier grammar. Ensure aliases already recognized on native cards also reach explicit reads on JSON cards. Keep filenames separate, preserve the official app check and ignore untrusted extra fields.
3. Check that disabling ordinary background descriptions prevents model calls for the same ordinary picture sent as a file. Keep file inspection, document extraction, separate sticker recognition, direct vision and indexing intact. Check a mixed queue so disabled work cannot evict eligible entries.
4. Require the conversation keyword in the internal quote policy (explicit None for unscoped calls). Exercise planning and first-text delivery with delayed private and group replies in the deterministic suite. Prove the checks catch the pre-D482 call sites. Keep the OneBot integration checks separate under D174. Check the older CLI routing, account-link, learning and deployment replays for obsolete private quote expectations. Require exactly one text segment on adjacent private replies, while keeping the specified group target and all routing and attribution checks.
5. Recheck model payload sizes, animation and private/group delivery with synthetic inputs. Decode outgoing QQ data for resends and assets using the historical alternating GIF case. Replace the single-frame emoji receipt fixture with a genuinely animated compliant GIF. Preserve the existing receipt and static media controls.
6. Check the daily suite's obsolete private QQ unread assertion in tests/web/test_inbox_api.py against [R77 J16](R77.md). Confirm the user-facing preview still shows the latest archived notice and the attention query returns the latest unread incoming ID. Use the fixture's actual IDs to distinguish them. Keep runtime and preview assertions intact.

## Out of Scope

No changes to product preferences, quote thresholds, cost policy, platform access, CI activation, private data, persona, live services, restarts or remote operations.

## Self-Check

- [x] Demonstrate failures before repairs and verify negative controls.
- [x] The final 38-file selection with the daily marker filter passed 515 tests. The separate `uv run --no-sync python -m pytest -q -m qq_integration` run passed all 305 tests. The selections are disjoint.
- [x] Ruff lint, formatting and Pyright passed on all 20 changed Python files. All 11 import contracts held. OpenAPI and handbook exports matched.

## Open Design Questions

None.

## Acceptance Review

| Boundary and correction | Evidence |
|---|---|
| Image identity (70f9782f) | The final selection file run against the six affected modules from 0425bd4b1 failed 11 of 53 cases. Seven lost a valid image or caption, four accepted a changed source. All 53 passed with one source comparison and a shared typed snapshot check. Wider coverage passed 164 tests. |
| Forward resource parsing (9f68bdbe) | Three JSON alias cases and two explicit reads failed on the earlier implementation. The 42-case selection passed with negative controls for paths, other applications and embedded content. |
| Description settings (30a7268d) | The disabled file case obtained a VLM note on the old implementation. Check the actual request count, absent note and independent sticker and document behavior. The file now consults the same configuration before occupying a bounded queue slot. |
| Private quote policy (b206aa9d) | The planning and first-send cases failed on the three original modules from 93c1e1c53. Both group controls passed. All 30 deterministic quote cases passed with the required route argument. The wider run exposed obsolete private quote assertions in CLI scenarios using a five-minute offset. |
| Animation (c68a7e97) | Using the GIF normalizer from ff3dc2136, both new send paths returned one frame. The current paths delivered both colors and the full 12 seconds of the synthetic animation. The receipt control checks an animated input and byte identity. |

The shared source and configuration owners handle the repeatable input decisions. Static checking now flags omitted quote routes. Media codecs, asynchronous timing and external envelope formats require behavioral tests because valid types alone cannot guarantee the result.

The joint run initially passed 672 of 674 tests. Both failures expected an automatic private quote. The same stale expectation also failed independently in the test-group and deployment scope replays. Commit 4360f189 requires plain private text, including after restart, and keeps exact group quote targets. All 22 tests in those three files passed before the full QQ replay.

The final focused daily selection passed 515 tests. All 305 QQ integration tests passed separately. The earlier repository-wide daily check was not green. It reported structure and lint findings outside the patch and two failures in console preflight and inbox previews. These broader checks are tracked separately from the QQ acceptance results.

R77 J16 (f7956c5e8) selects the latest unread incoming original. The December 13 test still expected the later archived notice. The Web preview correctly kept the notice. Using actual fixture IDs for both views preserved that distinction and all 19 inbox API tests passed. Console preflight explicitly checks the state of the candidate checkout and was rerun separately.
