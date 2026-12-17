# Supplemental Tasks and Historical Acceptance

## Incoming emoji and background recognition

Status: Complete (Phase 3.14 and 3.232, D399). The maintainer confirmed in-product acceptance.

### Goal and scope

Read D166–167, D178, D185, D366 and the handbook entries for incoming messages, vision and emoji. Previously the Planner waited for the emoji VLM on a miss and for an image uploaded as a file. Preserve immediate library lookup, remove both waits and give later turns useful results.

- For QQ-marked emoji with matching enabled, try a sendable digest first, then the existing unique-space similarity check. Use a hit immediately, saving its catalog reference without VLM, collection or indexing. Permit read-only matching for marked robots while excluding them from collection. Keep ordinary images and direct Planner image input separate.
- Hand off misses and image files to the managed background image path. Preserve independent collection and ordinary description settings, original validation, grouped-tag parsing, optional model gateway, separate trace, permission checks, cancellation and shutdown. Keep work bounded. With a single permit defer calls until reply thinking finishes and give the next reply priority. With multiple permits allow parallel work without taking the last permit for a second background image call.
- Keep successful collected emoji linked to the catalog. Otherwise retain successful recognition as a scoped VLM note on the source message only. Reuse verified notes in later context, never as raw digests. No placeholder writes or late writes after cancellation. No global cache or bulk history recognition.
- Out of scope are video frame queries, audio, document extraction, outbound emoji selection, QQ classification, model routing, new settings and UI changes.

### Self-Check

- [x] `test_inbox_media.py`, `test_emoji_match.py` and `test_qq_media.py` cover exact and vector hits, robot senders, disabled matching, unavailable models, invalid input and collection controls.
- [x] In `test_background_image_runtime.py`, both stalled emoji and image-file cases timed out before the fix. Both now deliver while the VLM is held open, record separate traces and reuse notes in a later turn. A single gateway permit goes to the next reply even if the cancelled recognizer returns tags. `test_image_description_worker.py` covers repeated emoji, queued work and removal of banned descriptions from context. Mock HTTP tests exercise mixed ordinary and animated images.
- [x] 200 focused offline tests passed across 19 files. The final 80-test worker and media recheck also passed. Ruff lint and formatting and Pyright passed on all 15 changed Python files. All 11 import contracts, backend guardrails, handbook export and document hygiene passed.

### Acceptance Review

Approved. The managed image worker shares the model gateway and checks the original before recognition and registration. Review caught a second VLM call for identical collected emoji queued before the first registration. The worker now repeats the exact lookup before registering a queued miss and uses the same error handling as the foreground lookup. Both the incoming batch and pending queue retain the latest `vision.background_description_limit` deferred items. A single permit, loss of access or a conversation change can cancel pending recognition. The current turn still waits for media retrieval and the optional similarity lookup.

## QQ Zone browsing and replies

Status: Complete (Phase 3, steps 3.161 and 3.208, D398). Maintainer confirmed in-product acceptance.

### Read first and acceptance

Read D300, D305–306, D345 and D390, the handbook sections for behavior and configuration, and the existing Qzone platform and idle replay tests. Let the Planner enter directly from the lobby and browse like a conversation. Reuse the existing QQ connection, focus memory, thought slot and Planner loop. Implement and verify three cooperating parts.

1. Access and navigation. Enable Qzone by default, with zero default browsing cooldown and -1 for unlimited daily browsing. Preserve explicit off, zero daily allowance, positive limits, normal energy and interruption gates. Admit a visit once for paging. Keep public write switches, gallery checks and write limits. Make browse available immediately on entry with page (1-based), limit and include_read for explicit history. Keep a way to go back, forward and exit. Keep configured limits effective without trapping the reader on page one. For SnowLuma feeds where only the first page is reliable, request a larger leading window of up to 50 items and show just the requested slice. Only displayed items get read markers. Report repeated provider pages. In legacy operation with the unified lobby and impulse arbiter both disabled, use the configured idle wake interval for automatic visits with no browse cooldown.
2. Platform and records. QzonePlatform.browse(limit, page=1, include_read=False) returns the page and original IDs. Persist viewed posts and individual messages, suppress seen items automatically, and show the complete available thread again for a fresh reply to the bot, including on its own posts and previously commented posts. Use the documented SnowLuma get_qzone_feeds, get_qzone_msg_detail and comment_qzone fields. Report incomplete/unsupported reads honestly. Only accept real visible sources and keep friend restrictions. A top-level response and each message reply have independent durable identities. A confirmed send or a clearly addressed existing reply authored by this account closes only its own target. When QQ separates the friends feed from the bot’s own posts, also check the account’s non-private posts for new comments. A read result never grants deletion rights. Preserve legacy commented_by_me, recheck under the write lock and record success only after confirmation. Expose async comment_context(feed_id, message_id=None) returning the thread as str or None for invalid/already answered targets. Send an optional opaque message_id through public_write. Expose platform.focus_memory (FocusMemory or None) for recording private read originals via record_rule_items.
3. Planner and Replier. The Planner chooses the post source or comment target and communicative intent. Use the configured Replier with persona, the source or full thread and normal review behavior to generate final text. Pass its refusal or platform result back through the Planner tool loop. Never publish Planner text directly. Preserve emergency stop, final permission checks, source and Gallery validation. Wire the configured focus memory and include selected messages in context.

### Self-check

- [x] `tests/heartbeat/test_qzone_pages.py`, `test_qzone_threads.py` and `test_qzone_platform_and_like.py` cover first view, paging, read history, own posts, privacy changes, rotation, direct replies, concurrent and failed comments, account changes and restart. Revision `0022_qzone_messages` preserves earlier originals and refuses lossy downgrades.
- [x] `test_qzone_idle_replay.py` exercises lobby entry, a long thread, page turns, selected context, rejection and revised intent, draft length, deadline, final send checks and delivery results. The final 23-file heartbeat and web group passed 384 tests, including chat review and interruption regressions.
- [x] Fresh-process migration, core runtime and channel tests passed 148 cases. The earlier run spanned a change to the migration and used a stale schema in memory. The two final groups cover 532 distinct tests. All changed Python files passed Pyright and formatting. Application and test Ruff checks passed. The handbook translation table retains the same 156 E501 findings as the prior revision with no changed offending lines. All 11 import rules, backend structure, handbook, OpenAPI and document checks passed.

### Out of scope

No live account, secret, data-root or persona edits. No automatic enabling of publishing or commenting, chat sends, external deployment or invented replies. SnowLuma can only surface what the connected version returns.

### Acceptance review

The initial review found that the lobby tool depended on the separate subagent switch. Long threads were reduced to a preview before the Planner saw the new reply. Both paths now have offline tests. The upgrade check reuses the previous timeline original for selected context. QQ evidence now closes the corresponding target even if its send receipt was lost. Fresh replies remain independent. Long pages stay accessible after history compaction. A rejected or oversized draft returns to the Planner. Only the final checked Replier draft reaches the public transport. The default entry path keeps separate public switches and uses the normal idle wake interval for legacy automatic checks. Accepted locally in `ac94a302` and `0cc6b7bc`. The maintainer confirmed the in-product checks passed. SnowLuma can still omit nested replies or older feed items.

## English system prompt opening

Status: Complete (offline acceptance, Phase 3, steps 3.6a and 3.6b, D91)

Replace only the default `system_opening` in `aureus/heartbeat/context.py`
with the supplied three English lines, ending with the declaration.
Keep the identity block on the next line and preserve custom templates.

### Self-Check

- [x] Verified the exact prefix and identity boundary in `tests/heartbeat/test_context.py`.
- [x] Compared previews with mock requests and verified saved edits in
  `tests/web/test_prompt_http_integration.py`.

### Acceptance Review

All 50 context, preview, prompt API and cache ordering tests passed.
The default matched the requested text exactly. Custom openings survived
restart. Ruff, formatting and Pyright passed.

## Typo correction delay

Status: Complete (maintainer accepted, Phase 3 supplement to 3.160, D397)

### Goal and Acceptance

Schedule each direct, quoted or recall correction once, using a uniform
random delay of 1–2.5 seconds from confirmed delivery. For deferred plans,
start after all segments are confirmed. Keep the original typo as the target.

### Scope and Configuration

Reuse the typo generator's random source, the heartbeat clock and the
existing queue in `aureus/heartbeat/heartbeat_delivery.py`. Preserve explicit
`chinese_typo.recall_delay_seconds` values including zero for recalls alone.
Clarify the existing setting in the console hint, example and handbook.

### Out of Scope

Changing typo generation, weights, the disabled default, delivery checks,
or the resend after a successful recall. No new settings or timers.

### Self-Check

- [x] All 16 tests in `tests/heartbeat/test_typo_generator.py` passed.
  The fake clock checked direct delivery at 1 second and deferred quotes
  at 2.5 seconds, including one millisecond before each deadline.
- [x] Duplicate and no-correction receipts added no extra sends. Default,
  zero and one-second recall delays preserved failed-recall history.
- [x] The 570 related offline tests passed. Pyright, formatting, handbook,
  OpenAPI and document hygiene passed. Ruff passed on runtime and tests.
  The translation table has 156 existing line-length findings, none added.

### Acceptance Review

Approved. The heartbeat schedules one deadline per correction and keeps
the original target. A synthetic heartbeat confirmed a successful recall
resends immediately and a lost route permission suppresses a pending send.

## Console scroll edge blur

Status: Complete (maintainer accepted, Phase 3 supplement to 3.186, D396)

### Goal and Acceptance

Soften content as it passes under the top of a scrolling page. Keep fixed
controls sharp, the first row clear at rest, and the original scroll geometry.

### Scope and Interfaces

The [shared ScrollEdge component](../handbook/frontend.md#components) wraps
the route viewport and independent scrolling bodies. Its direct child marks
whether content has scrolled above the viewport. A stationary, pointer-transparent
overlay uses the existing blur and a theme tint, fading to clear over 32 px.
A nested list only activates its own edge. Forced colors disable the overlay.

### Overview call details

Use the existing `ScrollEdge` around only `.ov-call-body` in
`frontend/aureus-console/src/routes/overview.tsx`. Keep the card heading
and latest-round label outside. Check independent scrolling and reset on
desktop and mobile, preserving the flow layout and existing scroll limits.

### Self-Check

- [x] Both new cases in `tests/web/test_console_layout.py` failed on the old
  bundle and passed at 390 and 1600 px with the change. They verify activation,
  reset, position, pointer access and stable content geometry in Settings and
  Overview. All 24 focused Chromium cases passed, including Inbox, Chat,
  Timeline, memory paging, graph interaction and Learning.
- [x] TypeScript, UI checks and all 363 frontend tests passed.
  `scripts/build_console.py` rebuilt the tracked console and `--verify-only`
  verified 182 release files. Ruff and Pyright passed on the test file.

### Out of Scope

No new pinned headers, scroll mechanics, settings or API changes. Navigation,
dialogs, popups, text inputs and draggable canvases keep their existing behavior.

### Acceptance Review

The overlay sits outside measured lists so it cannot add a row. Comparing
light and dark screenshots and measurements showed unchanged positions and
scroll ranges in Chat, Timeline, Overview and Settings. Review restored the
mobile Inbox list's explicit hidden state and raised the blur above Timeline
markers so they fade with the text. The final screenshots confirmed the fix.

The maintainer accepted the original blur. The Overview call details follow-up
passed the two activity flow cases in `tests/web/test_console_browser.py` and
both shared edge cases in `tests/web/test_console_layout.py`. At 390 and
1280 px, scrolling the nine-stage list softened its top edge without activating
the page blur. The heading position and list dimensions matched the baseline.
Returning to the first row removed the effect.

## Long-term memory page loading

Status: Complete (offline acceptance)

### Goal and Acceptance

Restore the shared text list on `/memory` and `/memory/text` (Phase 3, D372).
See the [frontend handbook](../handbook/frontend.md), `routes/memory/text.tsx`
and `routes/memory/text.css` under `frontend/aureus-console/src`.

### Scope

The empty list gained top padding in `2c79b77d`. The capacity observer counts
that padding as a one-row viewport while a query is pending. Keep the empty
list at zero height and preserve spacing on populated lists. Retain responsive
pagination, shared caching and the current API. Rebuild the tracked console.

### Self-Check

- [x] All four cases in `tests/web/test_console_memory_home.py` went from
  failing to passing at 390 and 1280 px. They cover one initial catalog read,
  cached navigation, paging, filtering, error recovery and reauthentication.
  The home and text candidate tests and graph tests passed all eight cases.
- [x] `scripts/build_console.py` passed type and UI checks and 363 frontend
  tests. `--verify-only` validated all 182 output files.

### Acceptance Review

With a synthetic 125 ms delay at 1280 px, the old home page alternated
between 6 and 440 px list heights and stayed hidden after 95 fetch attempts
in 1.25 seconds. With zero top padding on the empty list, both routes issued
one request, rendered four cards and became interactive. The populated list
kept its 6 px spacing. Only the text route stylesheet changed beyond generated
asset references and checksums.

## Planner addressee guidance

Status: Complete (maintainer accepted)

### Goal and Acceptance

Phase 3, steps 3.158 and 3.222 (D309, D358, D394). In
`aureus/heartbeat/context.py`, use “先判断对方是否在对你说话，再考虑是否回复以及说话的方式。”
in the default `plan_task`. Remove the demand to report that judgment in
`plan_format`. The model should be able to reply without classifying the speaker.

### Scope

Remove `addressed_to_me` from the reply tool declaration and plan construction,
argument normalization, Plan metadata, replyer input and fake calls. Ignore
the obsolete key on incoming reply calls only. Preserve D358, including
the schema hint for monologue and runtime acceptance of omitted monologue.
Keep correction and privacy tests using other invalid arguments. Preserve
other tools, target checks, user overrides and historical data.

### Self-Check

- [x] 189 tests passed across planner arguments, tools, retries and Plan parsing.
- [x] 263 tests passed across 13 files including prompt previews, captured
  model requests, simulated delivery and reply metadata. Another 82 passed
  for context, tool discovery, reply strategy and chat parity.
- [x] Handbook export check and document hygiene passed. Ruff checks and
  formatting passed for 24 Python files. Pyright passed for six runtime files.

### Acceptance Review

The default prompt asks the Planner to consider the addressee once. The
captured tool schema omits the property. A reply can proceed without it,
and an old value cannot enter Plan metadata or the replyer's instructions.
Other tools still reject that key. Invalid length and target arguments still
exercise validation, correction limits and protection of private input.

## Pending to-do retention

Status: Complete (maintainer accepted)

### Goal and Acceptance

Phase 3, step 3.241, D375, D376 and D395. Keep Monitor and Planner working
from the same bounded set of pending say/ask items in `OpenLoopStore`.
Read the [behavior handbook](../handbook/behavior.md#effective-activity)
and `aureus/agenda/open_loops.py`.

### Scope and Configuration

- Add `heartbeat.thought_todo_retention_days` (integer 1–365, default 3)
  and `heartbeat.thought_todo_max_pending` (integer 1–500, default 30).
  Use the existing Chinese heartbeat settings form with restart metadata,
  the example TOML, translated handbook export and runtime store wiring.
- Delete only open say/ask rows. Use elapsed time strictly greater than
  the configured days since creation OR position beyond the newest N
  across sessions and private items, ordered by creation time then ID.
  Refresh preserves creation time. Importance still controls display.
- Apply limits on normal active reads and authorized mutations, including
  the insertion that exceeds capacity. Recheck stale reads in the write
  transaction. Never mark retention as completion. Preserve disabled mode.
- Ordinary open loops retain their own capacity, decay and due rules.
  Their expiration rules must not shorten the configured to-do lifetime.

### Out of Scope

Agenda commitments, historical closed rows, timeline changes, UI redesign,
new jobs, migrations, live data access and application restarts.

### Self-Check

- [x] All 12 tests in `tests/agenda/test_open_loops.py` passed, including
  direct database checks for deletion, refresh, ties, cross-scope limits,
  disabled and unauthorized operations, history and ordinary loop isolation.
- [x] The fake-organ core test applied both custom limits. The configuration
  API rejected out-of-range and fractional values. The bundled settings
  form showed 3 and 30 and saved 5 and 18 at 375px and 1280px.
- [x] 210 focused heartbeat, web and handbook tests passed. All 20 frontend
  settings and Monitor tests passed.
- [x] Handbook, OpenAPI, document hygiene, Pyright and formatting passed.
  Ruff passed on runtime and test files. The handbook translation table
  has 172 pre-existing line-length findings, down from 173 with none added.

### Acceptance Review

Approved for offline use. A synthetic run with 31 simultaneous entries
confirmed that the oldest high-priority item disappears from the cached
Monitor view and Planner. Exactly 72 hours retained 30 entries. One
microsecond later both views were empty. The store rechecks stale rows
inside its transaction and leaves delivery, visibility and timeline
ownership unchanged. Review prompted an explicit split of retained and
excess entries to avoid relying on a helper's in-place sorting.

## One-round planning and judgment

Status: Maintainer accepted the one-round Planner integration in `67990287`.

Design: D400, Phase 3.15 item 21. Read D68, D110, D117, D345, D394, the behavior handbook, and the conversation and tool dispatch paths.

### Goal and acceptance

A direct chat decision and its optional emotional assessment share one Planner response. A reply still uses Replier. A silent decision needs only Planner. No extra call, model permit, tool slot, retry or duplicated conversation for judgment. Keep ordinary retrieval, navigation and reply review.

### Interfaces and behavior

- Enable the new field only for real incoming conversations when [judge] enabled and judge_allowed permit. Exclude callbacks, timed rechecks without new messages, lobby, initiative and subagents. No dedicated Judge binding is required. Use the same approved Planner context. Bound same-session history guidance with context_messages and respect state_context_enabled and roleplay. Do not add readings or history to Planner for judgment. Retire the separate timeout, accepting the old setting on load.
- Pass judgment guidance through build_plan_prompt as judgment_instruction (str, default empty). Share build_judgment_instruction(context_messages: int, state_context_enabled: bool, *, multiple_senders: bool = False) from heartbeat/context.py with prompt preview. Include actual record numbers when needed, including viewport mode. Use a compact immutable instruction. Preserve existing saved prompt compatibility without injecting old standalone JSON-only directions.
- Use with_judgment (bool, default False) on PlannerTool.definition and PlannerToolLoopConfig. The caller deducts fixed prompt and schema costs from the context budget before calling build_plan_prompt. Offer a judgment object alongside reply, stop, wait or robot_mark. Describe others and toward_me once in the prompt. Keep the schema compact. Strip the optional field before action validation and deduplication. Carry a validated Judgment or None in Plan.judgment. Ignore unrequested reports. Invalid or absent reports never invalidate a valid action or cause a retry. Keep the first accepted decision's report for combined reply plus wait/stop. Never expose it to Replier, the public conversation or tool history.
- Heartbeat owns adoption. Replace the independent Judge request and task lifecycle with completed suggestions. Keep source and round checks, private timeline provenance, invalidation, hormone, empathy, affinity and social ledger effects, and the original start-of-turn snapshot. Register once on the first accepted single-sender decision even if silent or Replier fails. For mixed senders use only the verified selected target on the successful final reply, including review changes. Never attribute a different sender's evidence to them. Keep missing or malformed assessment failures private and free of state effects. No valid decision means no assessment.
- Update Planner preview, model topology, configuration help, and the incoming-round diagram. Preserve historical events and separate checks for session notes, expression quality and persona changes.

### Self-check

- [x] `test_judging_flow.py` and `test_planner_tools.py` exercise direct reply and silence, a one-call budget, combined decisions, malformed and omitted reports, effective energy tier and off switch.
- [x] `test_inbox_reply_review.py` changes recipient after a veto and rejects evidence for the previous recipient. `test_hormones_flow.py`, `test_empathy_flow.py`, `test_affinity_flow.py` and QQ replay cover timing, private attribution and downstream behavior. Halt, cancellation and permission changes discard unadopted suggestions.
- [x] The combined offline run passed 1,404 tests in 64 files with 87 warnings, including model routing, simulated HTTP, configuration compatibility and preview checks. Console checks passed 364 tests, TypeScript and architecture rules. The rebuilt package verified all 182 assets.
- [x] All 11 import contracts, backend guardrails, handbook export, document hygiene and diff checks passed. Ruff formatting passed 41 Python files. Lint passed all 39 application and test files. Two translation tables retain pre-existing long lines. Pyright passed 40 files. Checking `planner_tools.py` alone stalled as at the prior baseline and was stopped without a result.

### Out of scope

Persona, provider settings, ordinary tool budgets and independent Judge checks remain unchanged. No live models or user data were used.

### Acceptance Review

Approved for local integration. The assessment shares a decision tool and is removed before action validation, history replay and duplicate detection. Invalid assessment data inside a valid tool call cannot request another planning step. The model still has to return syntactically valid tool arguments. Heartbeat retains ownership of state. A revised mixed-sender reply uses the final verified target. Supplied source IDs outside its scope cannot trigger effects.

The project token estimator compared Planner prompt text, its six tool parameter schemas and the former Judge prompt and persona on fabricated messages. With no history, input fell from 2,626 to 2,492 estimated tokens. With five history messages it fell from 2,935 to 2,647. Both comparisons exclude the unchanged Planner system context, transport overhead and output tokens. Real provider usage and elapsed time remain unmeasured. Retrieval and Replier vetoes may still require more planning.

The maintainer confirmed acceptance. Existing `judge_task` overrides remain stored and inactive.

## Shared natural recall count

D402 is a Phase 3 supplement to D401. Offline review passed. In-product acceptance is pending. See [decisions](../10-decisions.md) and [runtime configuration](../handbook/config.md).

Use one editable `memory.heuristic_max_results` integer (1–20, default 5) for the total number of automatically recalled memories and facts. Search and rank both together, then preserve fact-specific display and Planner-only handling. Either type may fill all slots. Keep profiles, permissions, explicit queries and character budgets unchanged. Retire the separate fact control. For old saved settings preserve the combined configured capacity up to 20 using the old defaults for omitted fields when the old fact key exists. Do not mutate user files on load.

### Self-Check

- [x] Configuration and console API tests verify one setting, default 5, bounds, legacy files, edit and restore.
- [x] Recall flow and integrity tests cover mixed and single-type results, either winner at limit 1, both retrieval paths, scope checks and Planner-only automatic facts.
- [x] Regenerated the configuration handbook and verified it with the handbook check and core documentation checks.

### Acceptance Review

Both paths use the existing mixed search before separating Planner-only facts. The live index identifies interest changes by event type. No database migration or change to explicit queries was required.

The changed test modules plus configuration metadata and heuristic recall passed 666 cases. The memory suite passed 193 cases with one optional external interoperability skip. Additional integration and API modules passed 148 cases. Excluding 21 repeated memory index cases, 986 distinct checks passed. Pyright passed the changed application and script files. The test scope retains two existing errors at `tests/web/test_prompt_http_integration.py:241` on a possible string result. Both reproduced with the previous test source. Ruff formatting passed and lint passed with E501 excluded for the existing translation tables. Tests used synthetic data and fake providers. Restart the root executable to verify the single control in the installed application.
