# Round 4 · Frontend and backend consistency audit

[Repair tracker](frontend-backend-consistency-tracker.md) · [Six approved decisions](frontend-backend-consistency-questions.md) · [Phase 3](08-roadmap.md#L350) · [Handoff](handoff.md)

**Baseline** `main` at `8814e399c485f9c79c90b58b5733eca4dd2c074e`, following R32–R41. This report preserves the audit at that revision. D455–D460 and the task packets supersede the original proposals and acceptance below. Follow the tracker for subsequent changes.

## Executive summary

A successful save can disagree with the next startup, and a displayed switch can disagree with the path that actually performs an action. The most consequential examples involve owner recognition, account conflicts after persistence and configuration combinations that a running process accepts but a new process rejects. Other gaps affect background learning, public drafts, model availability and the ability to diagnose a delivered reply.

Prioritize [FC01](#fc01), [FC02](#fc02), [FC03](#fc03), [FC04](#fc04), [FC05](#fc05), [FC06](#fc06), [FC07](#fc07), [FC09](#fc09), [FC10](#fc10), [FC32](#fc32). Until the scope of reset-all is corrected, avoid using it on a real data root with file-only overrides. Removing a manual profile entry alone is insufficient evidence that owner recognition has ended.

| Priority | Findings | Interpretation |
|---|---:|---|
| P0 | 2 | Owner authority or identity consistency threatening startup |
| P1 | 14 | Major activation, data preservation, control or delivery discrepancy |
| P2 | 18 | Partial or conditional failure, parameter mismatch or incorrect status |
| P3 | 4 | Lower-frequency presentation and documentation issue |
| Total | 38 | 12 repair packets, 6 design questions affecting 8 findings |

The original summary listed 2 / 12 / 19 / 5. This edition counts the original individual grades. All 38 identifiers, item priorities and R42–R53 assignments are unchanged.

## Scope

Three parallel read-only reviews covered runtime consumers, console state and specialized settings. The primary review traced the general form, save, restoration and bootstrap paths and cross-checked the findings. Evidence comes from source, declarations and design records. No application, tests, user data, live network or model calls were used for the audit. The checks below describe future acceptance.

| [Runtime reference](handbook/config.md) inventory | Count |
|---|---:|
| Normally editable | 329 |
| Editable without default restoration, `exploration.search_endpoint` | 1 |
| Visible read-only | 34 |
| Hidden outside the read-only group | 79 |
| Hidden and read-only | 3 |
| Distinct runtime paths including two top-level keys | 446 |
| Boolean subset | 141, including 115 editable |
| Additional nullable boolean within the 446 | 1, `heartbeat.advance_biomodel` |
| Nested rule fields counted separately | 9 |

All 446 paths received a reference search. Repeated names, switch combinations and suspicious consumers received deeper inspection. A reference alone does not establish behavioral coverage. Separate reviews included providers, models, organs, identity, credential references, plugins, session eligibility, appearance, learning, monitoring, live events and restart handling. See the [handbook](handbook/README.md), [runtime declarations](../aureus/common/config.py#L134-L194) and [Web editing rules](../aureus/web/config_files.py#L56-L107).

**Evidence labels.** Static identifies a code path or missing consumer. Timing requires the stated event order, interruption or backlog. Contract identifies disagreement among implementation, UI and documentation. All findings are static assessments. No actual user incident, leakage or failure rate is inferred. Recheck paths against the implementation revision because local line links follow the checkout.

## Finding index

| ID | Priority | Finding | Evidence | Task | Policy |
|---|---|---|---|---|---|
| [FC01](#fc01) | P0 | Owner recognition survives removal of a manual account | Static | [R42](tasks/R42.md) | [DQ18](frontend-backend-consistency-questions.md#dq18) |
| [FC02](#fc02) | P0 | A contact conflict can leave an unbootable identity | Static | [R42](tasks/R42.md) | [DQ18](frontend-backend-consistency-questions.md#dq18) |
| [FC03](#fc03) | P1 | Separate validators admit a pair of files that fails at startup | Static | [R43](tasks/R43.md) | — |
| [FC04](#fc04) | P1 | QQ reconnect can reuse a superseded credential | Static | [R43](tasks/R43.md) | — |
| [FC05](#fc05) | P1 | A stale discovery list can start a disabled plugin | Timing | [R44](tasks/R44.md) | — |
| [FC06](#fc06) | P1 | Reset-all can erase file-only overrides | Static | [R45](tasks/R45.md) | — |
| [FC07](#fc07) | P1 | Qzone drafts can still read working memory with the main switch off | Static | [R47](tasks/R47.md) | [DQ19](frontend-backend-consistency-questions.md#dq19) |
| [FC08](#fc08) | P2 | The removal switch describes a permission but gates history | Contract | [R48](tasks/R48.md) | [DQ20](frontend-backend-consistency-questions.md#dq20) |
| [FC09](#fc09) | P1 | Local learning can starve with both memory switches off | Static | [R47](tasks/R47.md) | [DQ19](frontend-backend-consistency-questions.md#dq19) |
| [FC10](#fc10) | P1 | Five editable rule fields are rejected on save | Static | [R45](tasks/R45.md) | — |
| [FC11](#fc11) | P1 | Rule bindings can survive a reset and invalidate the remaining file | Static | [R45](tasks/R45.md) | — |
| [FC12](#fc12) | P1 | Single-field reset can send an empty password | Static | [R46](tasks/R46.md) | — |
| [FC13](#fc13) | P2 | Legacy debounce settings can reappear after reset | Static | [R45](tasks/R45.md) | — |
| [FC14](#fc14) | P2 | Clearing an optional input can restore its previous value | Static | [R46](tasks/R46.md) | — |
| [FC15](#fc15) | P2 | A sticky global restart flag misstates activation | Static | [R46](tasks/R46.md) | — |
| [FC16](#fc16) | P1 | A stale organ drawer can overwrite a newer model binding | Timing | [R52](tasks/R52.md) | — |
| [FC17](#fc17) | P2 | Lock-only persona edits miss cross-window notifications | Timing | [R52](tasks/R52.md) | — |
| [FC18](#fc18) | P2 | The memory result cap has no identified live reader | Static | [R48](tasks/R48.md) | [DQ21](frontend-backend-consistency-questions.md#dq21) |
| [FC19](#fc19) | P1 | Inbound sticker matching depends on outgoing selection | Static | [R49](tasks/R49.md) | — |
| [FC20](#fc20) | P2 | Sticker cooldown changes weights rather than enforcing the advertised minimum | Contract | [R49](tasks/R49.md) | [DQ22](frontend-backend-consistency-questions.md#dq22) |
| [FC21](#fc21) | P2 | The response window excludes group contacts | Contract | [R50](tasks/R50.md) | [DQ23](frontend-backend-consistency-questions.md#dq23) |
| [FC22](#fc22) | P2 | Index scheduling can exceed the advertised batch and spacing | Static | [R49](tasks/R49.md) | — |
| [FC23](#fc23) | P1 | A bound organ may have no usable route | Static | [R51](tasks/R51.md) | — |
| [FC24](#fc24) | P2 | Editors offer parameters ignored by non-chat adapters | Static | [R51](tasks/R51.md) | — |
| [FC25](#fc25) | P2 | The Planner tool directory omits conditional tools | Static | [R51](tasks/R51.md) | — |
| [FC26](#fc26) | P2 | The memory reranking indicator uses the wrong capability | Static | [R51](tasks/R51.md) | — |
| [FC27](#fc27) | P2 | Sticker coverage can report completion for a partial persistent index | Static | [R51](tasks/R51.md) | — |
| [FC28](#fc28) | P1 | The incremental update switch changes only part of synchronization | Static | [R52](tasks/R52.md) | — |
| [FC29](#fc29) | P2 | QQ and Qzone panels can retain an outdated snapshot | Timing | [R52](tasks/R52.md) | — |
| [FC30](#fc30) | P2 | Resync can leave typing stuck after a lost round event | Timing | [R52](tasks/R52.md) | — |
| [FC31](#fc31) | P2 | A large timeline backlog can stop short of the newest record | Timing | [R52](tasks/R52.md) | — |
| [FC32](#fc32) | P1 | A segment receipt can incorrectly finalize the entire reply | Static | [R53](tasks/R53.md) | — |
| [FC33](#fc33) | P2 | The pseudo CLI can show an unsent request or a mismatched timestamp | Timing | [R53](tasks/R53.md) | — |
| [FC34](#fc34) | P3 | Maintenance pause can leave a cancelled task labeled current | Static | [R53](tasks/R53.md) | — |
| [FC35](#fc35) | P2 | Crash recovery is invisible on the Web home page | Static | [R53](tasks/R53.md) | — |
| [FC36](#fc36) | P3 | Prompt groups can lag a model reassignment | Timing | [R52](tasks/R52.md) | — |
| [FC37](#fc37) | P3 | Shared appearance and pronoun changes can be missed | Timing | [R52](tasks/R52.md) | — |
| [FC38](#fc38) | P3 | Generated scope guidance contradicts QQ routing | Contract | [R50](tasks/R50.md) | — |

---

**Persistence, activation and startup**

## FC01

### Owner recognition survives removal of a manual account

P0 · Static · [R42](tasks/R42.md) · Approved [DQ18](frontend-backend-consistency-questions.md#dq18)

Deleting B from a profile containing A and B replaces the file list. Both live editing and startup call `ensure_user`, which only inserts and verifies accounts. QQ still resolves B through the directory and can grant verified private trust, owner priority and contact routing. A separate challenge link may also exist.

**Code evidence** — [routes/persona/persona-editors.tsx 73-76](../frontend/aureus-console/src/routes/persona/persona-editors.tsx#L73-L76) · [routes/persona/persona-data.ts 52-66](../frontend/aureus-console/src/routes/persona/persona-data.ts#L52-L66) · [identity/editor.py 156-159](../aureus/identity/editor.py#L156-L159) · [heartbeat/heartbeat_controls.py 52-57](../aureus/heartbeat/heartbeat_controls.py#L52-L57) · [people/directory.py 157-191](../aureus/people/directory.py#L157-L191) · [people/directory.py 395-425](../aureus/people/directory.py#L395-L425) · [core/runtime.py 180-186](../aureus/core/runtime.py#L180-L186) · [core/runtime.py 638-640](../aureus/core/runtime.py#L638-L640) · [channels/qq.py 292-303](../aureus/channels/qq.py#L292-L303) · [heartbeat/inbox_contact.py 28-39](../aureus/heartbeat/inbox_contact.py#L28-L39)

**Proposed direction.** Trace grants by source under DQ18. Align the profile and effective authority while preserving history and internal channels.

**Acceptance.** Remove manual-only B and check immediate and cold-start owner resolution, private trust and target selection. Repeat with a separate verified grant. Preserve A, terminal, Web, ordinary history and group restrictions.

## FC02

### A contact conflict can leave an unbootable identity

P0 · Static · [R42](tasks/R42.md) · Approved [DQ18](frontend-backend-consistency-questions.md#dq18)

The editor writes the file and synchronizes version history before the directory rejects an account already owned by a contact. The live assignment then fails. The handler omits `PeopleError` and startup converts the same conflict into `ConfigError`.

**Code evidence** — [identity/editor.py 101-117](../aureus/identity/editor.py#L101-L117) · [heartbeat/heartbeat_controls.py 51-58](../aureus/heartbeat/heartbeat_controls.py#L51-L58) · [people/directory.py 176-191](../aureus/people/directory.py#L176-L191) · [web/settings_api.py 172-196](../aureus/web/settings_api.py#L172-L196) · [core/runtime.py 180-186](../aureus/core/runtime.py#L180-L186)

**Proposed direction.** Check ownership before committing and close the race with a concurrent directory change. Keep file, versions, directory and live identity consistent on failure.

**Acceptance.** Submit a contact-owned account, then interleave a competing claim. Both failures must be explicit, with unchanged file, versions, directory and runtime. Reopen the synthetic data root successfully. Verify a valid edit still succeeds once.

## FC03

### Separate validators admit a pair of files that fails at startup

P1 · Static · [R43](tasks/R43.md)

A 30-second thought deadline passes field validation but conflicts with a provider whose effective first chunk timeout is 30 seconds. Model reload checks the running deadline, overlooking a saved pending value. An unknown nonempty `planner_subagent_organ` also fails startup even when dispatch is off.

**Code evidence** — [common/config_heartbeat.py 741-747](../aureus/common/config_heartbeat.py#L741-L747) · [common/config_heartbeat_planning.py 322-333](../aureus/common/config_heartbeat_planning.py#L322-L333) · [organs/model_config.py 34-36](../aureus/organs/model_config.py#L34-L36) · [organs/model_config.py 171-175](../aureus/organs/model_config.py#L171-L175) · [core/model_runtime.py 101-110](../aureus/core/model_runtime.py#L101-L110) · [core/runtime.py 216-232](../aureus/core/runtime.py#L216-L232) · [web/config_api.py 355-391](../aureus/web/config_api.py#L355-L391) · [web/config_api.py 488-545](../aureus/web/config_api.py#L488-L545) · [web/config_files.py 544-549](../aureus/web/config_files.py#L544-L549) · [web/config_files.py 600-607](../aureus/web/config_files.py#L600-L607)

**Proposed direction.** Reuse the actual startup constraints for candidate file pairs on runtime save, model save and restoration. Validate hot application against running constraints as well.

**Acceptance.** Exercise both write orders, equality, a larger deadline, zero, inherited provider timeout, missing and blank organ names, disabled dispatch and both reset paths. Reject conflicts before persisting or applying. A valid pair must reconstruct successfully.

## FC04

### QQ reconnect can reuse a superseded credential

P1 · Static · [R43](tasks/R43.md)

When QQ resolves a named vault entry, startup hands a value to the transport. Updating the shared resolver leaves that value unchanged on reconnect. Removing the sole source can leave the session alive but prevent the next startup.

**Code evidence** — [core/runtime.py 627-660](../aureus/core/runtime.py#L627-L660) · [channels/qq.py 112-117](../aureus/channels/qq.py#L112-L117) · [channels/onebot_transport.py 121-125](../aureus/channels/onebot_transport.py#L121-L125) · [channels/onebot_transport.py 149-151](../aureus/channels/onebot_transport.py#L149-L151) · [organs/api_keys.py 104-115](../aureus/organs/api_keys.py#L104-L115) · [web/config_files.py 390-398](../aureus/web/config_files.py#L390-L398) · [web/config_api.py 552-567](../aureus/web/config_api.py#L552-L567) · [routes/keys/index.tsx 58-66](../frontend/aureus-console/src/routes/keys/index.tsx#L58-L66)

**Proposed direction.** Identify the actual consumer and resolution precedence. Report reconnect or restart requirements accurately and guard removal of a required sole source. Preserve model reload semantics.

**Acceptance.** With fabricated references and a fake transport, change the effective entry, reconnect and reconstruct. Verify the advertised activation point and protect a sole reference. An unrelated or shadowed entry must not trigger a spurious QQ restart. Never expose values.

## FC05

### A stale discovery list can start a disabled plugin

P1 · Timing · [R44](tasks/R44.md)

The startup thread discovers enabled packages before starting each backend. The Web UI can disable a plugin in that gap. The state file changes, but `disable` returns when no record exists. `_start_spec` may then start the old entry while the console reports disabled.

**Code evidence** — [cli/worker.py 383-405](../aureus/cli/worker.py#L383-L405) · [plugins/host.py 158-168](../aureus/plugins/host.py#L158-L168) · [plugins/host.py 210-217](../aureus/plugins/host.py#L210-L217) · [plugins/host.py 258-314](../aureus/plugins/host.py#L258-L314) · [plugins/host.py 372-413](../aureus/plugins/host.py#L372-L413) · [web/plugin_ui.py 277-289](../aureus/web/plugin_ui.py#L277-L289) · [web/plugin_ui.py 435-442](../aureus/web/plugin_ui.py#L435-L442)

**Proposed direction.** Serialize the activation decision with disable and recheck the current package identity, authorization and state at activation.

**Acceptance.** Pause after discovery, disable, resume and observe zero backend starts and no scheduled callbacks. Repeat for removal and package replacement. A subsequent valid enable starts exactly once and ordinary disable stops it.

## FC06

### Reset-all can erase file-only overrides

P1 · Static · [R45](tasks/R45.md)

The UI filters hidden metadata. The restore list uses schema defaults and separate exclusion lists. Of 79 hidden rows outside the read-only subset, five match `HIDDEN_CONFIG`. Up to 74 paths need protection, including the D454 input ceiling, notes, delegation, compaction, knowledge vectors, curation and growth evidence. Only existing overrides can be lost.

**Code evidence** — [common/config_meta.py 62](../aureus/common/config_meta.py#L62) · [common/config_heartbeat_planning.py 345-367](../aureus/common/config_heartbeat_planning.py#L345-L367) · [common/config_memory.py 251-264](../aureus/common/config_memory.py#L251-L264) · [web/config_files.py 56-107](../aureus/web/config_files.py#L56-L107) · [web/config_files.py 151-164](../aureus/web/config_files.py#L151-L164) · [web/config_files.py 561-607](../aureus/web/config_files.py#L561-L607) · [routes/config/config-data.ts 54-70](../frontend/aureus-console/src/routes/config/config-data.ts#L54-L70) · [routes/config/settings.tsx 590-603](../frontend/aureus-console/src/routes/config/settings.tsx#L590-L603)

**Proposed direction.** Derive visibility, ordinary write access and reset eligibility from the same rules. Preserve the dedicated appearance route and the protected and no-default exclusions.

**Acceptance.** Build a fixture from the hidden declarations. Exercise ordinary writes and single and global restores. Verify every file-only override survives, especially `heartbeat.planner_input_limit_tokens`, and confirm editable controls reset and cold-load correctly.

---

**Switches and feature interactions**

## FC07

### Qzone drafts can still read working memory with the main switch off

P1 · Static · [R47](tasks/R47.md) · Approved [DQ19](frontend-backend-consistency-questions.md#dq19)

With `working_memory_enabled=false` and curated memory on, chat and lobby check both switches. Qzone attaches the curated store using only the second switch. Public composition can pass summaries, selected messages and activity to the Replier while the exclusion revision is absent. Selection and recording can also continue. No disclosure was observed.

**Code evidence** — [common/config_heartbeat.py 692-699](../aureus/common/config_heartbeat.py#L692-L699) · [heartbeat/conversation_context.py 157-167](../aureus/heartbeat/conversation_context.py#L157-L167) · [heartbeat/conversation_context.py 595-601](../aureus/heartbeat/conversation_context.py#L595-L601) · [heartbeat/navigation_context.py 21-34](../aureus/heartbeat/navigation_context.py#L21-L34) · [heartbeat/heartbeat_channels.py 327-332](../aureus/heartbeat/heartbeat_channels.py#L327-L332) · [heartbeat/heartbeat_idle_tasks.py 431-473](../aureus/heartbeat/heartbeat_idle_tasks.py#L431-L473) · [heartbeat/conversation_delivery.py 489-530](../aureus/heartbeat/conversation_delivery.py#L489-L530) · [heartbeat/heartbeat_rounds.py 521-531](../aureus/heartbeat/heartbeat_rounds.py#L521-L531) · [heartbeat/heartbeat_navigation.py 589-621](../aureus/heartbeat/heartbeat_navigation.py#L589-L621)

**Proposed direction.** Use one policy for all readers and apply DQ19 to background selection and writes. Keep source checks for every admitted draft and retain old originals.

**Acceptance.** Cross the two switches in chat, lobby, posts, comments and replies. Inspect captured Replier input, focus calls and writes. With the main switch off, no working material reaches public drafts. With it on, exclude withdrawn evidence before adoption.

## FC08

### The removal switch describes a permission but gates history

P2 · Contract · [R48](tasks/R48.md) · Approved [DQ20](frontend-backend-consistency-questions.md#dq20)

The form promises to control removal and restoration. The batch endpoint updates removal flags regardless of `memory.removal_operations_enabled`. The flag controls operation recording and history reads, matching the example file. A user can therefore remove material without a new operation entry.

**Code evidence** — [common/config_memory.py 151-159](../aureus/common/config_memory.py#L151-L159) · [config/aureus.example.toml 670](../config/aureus.example.toml#L670) · [memory/index_store.py 631-649](../aureus/memory/index_store.py#L631-L649) · [memory/resources.py 303-325](../aureus/memory/resources.py#L303-L325) · [web/resource_api.py 845-866](../aureus/web/resource_api.py#L845-L866) · [web/memory_inspection_api.py 60-78](../aureus/web/memory_inspection_api.py#L60-L78) · [routes/memory/text-editor.tsx 160-189](../frontend/aureus-console/src/routes/memory/text-editor.tsx#L160-L189)

**Proposed direction.** Resolve DQ20 before changing semantics. Align the UI, example, handbook and both API surfaces. Preserve reversible edits and existing audit originals.

**Acceptance.** For each approved switch state, compare the editor, direct batch request, resulting recall eligibility, operation list and restoration after reopen. Protected and frozen records stay protected. Prior records survive toggling.

## FC09

### Local learning can starve with both memory switches off

P1 · Static · [R47](tasks/R47.md) · Approved [DQ19](frontend-backend-consistency-questions.md#dq19)

Without curated memory, Web and terminal intake save a start marker and defer learning until a summary finishes. With ordinary memory off there is no checkpoint or summary. The UI can still report learning enabled. QQ intake and recall of already learned material can mask the failure.

**Code evidence** — [heartbeat/heartbeat_inbox.py 499-502](../aureus/heartbeat/heartbeat_inbox.py#L499-L502) · [heartbeat/heartbeat_learning.py 54-85](../aureus/heartbeat/heartbeat_learning.py#L54-L85) · [heartbeat/heartbeat_outcomes.py 297-300](../aureus/heartbeat/heartbeat_outcomes.py#L297-L300) · [attention/working_memory.py 161-177](../aureus/attention/working_memory.py#L161-L177) · [attention/working_memory.py 287-291](../aureus/attention/working_memory.py#L287-L291) · [web/server.py 679-714](../aureus/web/server.py#L679-L714) · [routes/learning/learning-scope.tsx 68-80](../frontend/aureus-console/src/routes/learning/learning-scope.tsx#L68-L80)

**Proposed direction.** Keep authorized new samples independent of compaction availability under DQ19 and D415. Preserve scope checks, deduplication and the initial learning boundary.

**Acceptance.** In all four switch combinations, admit enough fresh authorized Web, terminal and QQ inputs for expression and jargon work. Inspect queues and fake learner input. Check disabled sources, duplicates, old history and the learning badge.

## FC10

### Five editable rule fields are rejected on save

P1 · Static · [R45](tasks/R45.md)

The form parses arrays and maps. The server accepts scalar values and two special arrays only. Valid `style_guard.policy_error_patterns`, `style_guard.rules`, `speech_rules.groups`, `speech_rules.bindings` and `chinese_typo.blacklist` can fail an entire mixed save.

**Code evidence** — [routes/config/config-data.ts 122-147](../frontend/aureus-console/src/routes/config/config-data.ts#L122-L147) · [routes/config/settings.tsx 51-54](../frontend/aureus-console/src/routes/config/settings.tsx#L51-L54) · [web/config_api.py 144-157](../aureus/web/config_api.py#L144-L157) · [web/config_api.py 488-504](../aureus/web/config_api.py#L488-L504) · [common/config_speech.py 34-81](../aureus/common/config_speech.py#L34-L81) · [common/config_speech.py 102-133](../aureus/common/config_speech.py#L102-L133)

**Proposed direction.** Validate the declared shapes and nested items while retaining the QQ and Qzone list exceptions and rejecting unrelated structured writes.

**Acceptance.** Create, edit, clear, read back and cold-load each of the five. Exercise actual rule selection, formatting, error recognition and word protection. A malformed nested entry or unknown group leaves the entire mixed submission unchanged.

---

**Defaults, drafts and write feedback**

## FC11

### Rule bindings can survive a reset and invalidate the remaining file

P1 · Static · [R45](tasks/R45.md)

`speech_rules.bindings` uses a dictionary factory. The form and server require an explicit schema default. Resetting groups while bindings remain can leave dangling group references and make validation reject reset-all.

**Code evidence** — [common/config_speech.py 102-133](../aureus/common/config_speech.py#L102-L133) · [web/config_files.py 151-164](../aureus/web/config_files.py#L151-L164) · [web/config_files.py 561-607](../aureus/web/config_files.py#L561-L607) · [routes/config/config-data.ts 62-70](../frontend/aureus-console/src/routes/config/config-data.ts#L62-L70)

**Proposed direction.** Handle factory defaults consistently and consider the group, active name and binding relationships when validating a reset.

**Acceptance.** Start with a custom group, active selection and bindings. Global reset must yield empty valid defaults after reload. A single reset must preserve unrelated settings and either succeed or explain a dependency without partial writes.

## FC12

### Single-field reset can send an empty password

P1 · Static · [R46](tasks/R46.md)

The global form renders a password input only for modified protected fields. Reset confirmation can run without a draft and submit an absent password for `safety` or `web`. Failed checks consume login attempts.

**Code evidence** — [routes/config/settings.tsx 155-159](../frontend/aureus-console/src/routes/config/settings.tsx#L155-L159) · [routes/config/settings.tsx 221-235](../frontend/aureus-console/src/routes/config/settings.tsx#L221-L235) · [routes/config/settings.tsx 465-469](../frontend/aureus-console/src/routes/config/settings.tsx#L465-L469) · [routes/config/settings.tsx 606-620](../frontend/aureus-console/src/routes/config/settings.tsx#L606-L620) · [web/config_api.py 165-176](../aureus/web/config_api.py#L165-L176) · [web/config_api.py 511-523](../aureus/web/config_api.py#L511-L523) · [web/auth.py 185-200](../aureus/web/auth.py#L185-L200)

**Proposed direction.** Collect confirmation within the protected reset action. Keep credentials transient and preserve the existing confirmation policy.

**Acceptance.** With no draft, reset a protected field in each section. Empty input and cancellation must send nothing. Verify wrong and correct confirmation, clearing of transient input, an unrelated draft and an unprotected reset.

## FC13

### Legacy debounce settings can reappear after reset

P2 · Static · [R45](tasks/R45.md)

The compatibility reader maps `inbox_debounce_enabled=false` to both debounce off and steering off, and `inbox_debounce_max_restarts` to the interrupt cap. Removing new overrides can expose these old values again. The retired-key table covers other migrations.

**Code evidence** — [common/config_heartbeat.py 768-789](../aureus/common/config_heartbeat.py#L768-L789) · [web/config_files.py 104-107](../aureus/web/config_files.py#L104-L107) · [web/config_files.py 517-549](../aureus/web/config_files.py#L517-L549) · [web/config_files.py 567-607](../aureus/web/config_files.py#L567-L607)

**Proposed direction.** Normalize these legacy effects during edits and resets. Preserve the unedited sibling when one old key supplies two settings.

**Acceptance.** Load old-only, mixed and explicit-new files. Edit and reset each successor alone, then reset all. Compare returned values, effective file and reconstructed heartbeat, including an explicit interrupt count of zero.

## FC14

### Clearing an optional input can restore its previous value

P2 · Static · [R46](tasks/R46.md)

Blank strings generally fall back to `field.original` and populated numeric inputs reject blank. This obstructs clearing a custom subagent organ, retiring a search endpoint with provider `none`, or returning timezone and optional limits to inherited behavior.

**Code evidence** — [routes/config/config-data.ts 122-161](../frontend/aureus-console/src/routes/config/config-data.ts#L122-L161) · [routes/config/settings.tsx 167-179](../frontend/aureus-console/src/routes/config/settings.tsx#L167-L179) · [common/config_heartbeat_planning.py 322-332](../aureus/common/config_heartbeat_planning.py#L322-L332) · [common/config_social.py 425-445](../aureus/common/config_social.py#L425-L445) · [common/config_operation.py 79-99](../aureus/common/config_operation.py#L79-L99) · [web/config_files.py 101](../aureus/web/config_files.py#L101)

**Proposed direction.** Distinguish unchanged input, literal empty strings and removing an override. Respect validation and the explicit no-default rule for the search endpoint.

**Acceptance.** Clear the organ and check Planner inheritance, clear the endpoint with search disabled and reject it when required. Restore system timezone and an optional numeric limit. Verify unchanged input is a no-op and required values stay protected.

## FC15

### A sticky global restart flag misstates activation

P2 · Static · [R46](tasks/R46.md)

A runtime save sets a process-wide flag. Reverting to the running value does not recompute it. A subsequent successful hot model, organ or credential change can inherit the unrelated restart notice. The settings response primarily describes the saved file.

**Code evidence** — [web/config_files.py 302-308](../aureus/web/config_files.py#L302-L308) · [web/config_files.py 444-466](../aureus/web/config_files.py#L444-L466) · [web/config_files.py 545-549](../aureus/web/config_files.py#L545-L549) · [web/config_files.py 602-607](../aureus/web/config_files.py#L602-L607) · [web/config_api.py 374-395](../aureus/web/config_api.py#L374-L395) · [routes/config/settings.tsx 206-218](../frontend/aureus-console/src/routes/config/settings.tsx#L206-L218) · [routes/organs/index.tsx 130-132](../frontend/aureus-console/src/routes/organs/index.tsx#L130-L132) · [routes/keys/index.tsx 96](../frontend/aureus-console/src/routes/keys/index.tsx#L96) · [routes/memory/recall-tuning.tsx 216](../frontend/aureus-console/src/routes/memory/recall-tuning.tsx#L216)

**Proposed direction.** Report the effective result of the last operation separately from outstanding restart differences. Reuse R43 activation information and the running versus saved distinction in recall tuning.

**Acceptance.** Save A→B→A without restarting. The pending notice clears only when no other differences remain. Save a hot model edit with another pending setting, reopen the page and cold-load. Distinguish saved, applied, pending and no-op outcomes.

## FC16

### A stale organ drawer can overwrite a newer model binding

P1 · Timing · [R52](tasks/R52.md)

A opens an organ bound to X. B binds Y and the outer query in A refreshes. A changes temperature in the old drawer. The preflight now compares against refreshed data, then replaces the entire organ with the stale value containing X. The write lock alone cannot detect the mismatch.

**Code evidence** — [routes/organs/index.tsx 24-32](../frontend/aureus-console/src/routes/organs/index.tsx#L24-L32) · [routes/organs/index.tsx 48-68](../frontend/aureus-console/src/routes/organs/index.tsx#L48-L68) · [routes/models/models-data.ts 52-81](../frontend/aureus-console/src/routes/models/models-data.ts#L52-L81) · [routes/models/models-data.ts 143-149](../frontend/aureus-console/src/routes/models/models-data.ts#L143-L149) · [lib/live-query.ts 19-25](../frontend/aureus-console/src/lib/live-query.ts#L19-L25) · [web/config_api.py 355-391](../aureus/web/config_api.py#L355-L391)

**Proposed direction.** Compare against the actual editor baseline. Merge only independent changed fields or reject a conflict, including changes between preflight and commit.

**Acceptance.** Use two clients and a delayed write. Preserve Y and the temperature or return a visible conflict. Check same-field collision, another organ, stale session, failed readback and a valid sequential edit.

## FC17

### Lock-only persona edits miss cross-window notifications

P2 · Timing · [R52](tasks/R52.md)

Lock updates change the live identity without a new text layer version. Normal save notifies only for changed layers, whereas restoring a lock always notifies. A second window can continue showing old locks and later submit them together.

**Code evidence** — [identity/editor.py 59-66](../aureus/identity/editor.py#L59-L66) · [identity/history.py 235-255](../aureus/identity/history.py#L235-L255) · [heartbeat/heartbeat_controls.py 52-59](../aureus/heartbeat/heartbeat_controls.py#L52-L59) · [web/settings_api.py 184-196](../aureus/web/settings_api.py#L184-L196) · [web/settings_api.py 214-225](../aureus/web/settings_api.py#L214-L225) · [routes/persona/index.tsx 51-68](../frontend/aureus-console/src/routes/persona/index.tsx#L51-L68) · [routes/persona/index.tsx 112-142](../frontend/aureus-console/src/routes/persona/index.tsx#L112-L142) · [lib/query.ts 42-45](../frontend/aureus-console/src/lib/query.ts#L42-L45)

**Proposed direction.** Publish actual lock changes independently of text history and refresh without overwriting unrelated local drafts.

**Acceptance.** Change each lock alone in A, observe B, then save a separate lock from B. Verify the earlier lock survives, drafts remain, reset propagates and no invented persona version is recorded.

---

**Runtime parameters and background work**

## FC18

### The memory result cap has no identified live reader

P2 · Static · [R48](tasks/R48.md) · Approved [DQ21](frontend-backend-consistency-questions.md#dq21)

`memory.max_results` defaults to six. Automatic recall uses `heuristic_max_results`, brief profiles have their own cap, `query_memory` uses an explicit or default limit and fusion receives its caller limit. The other `.max_results` consumer belongs to exploration. Multi-round characters have a separate budget.

**Code evidence** — [common/config_memory.py 160-209](../aureus/common/config_memory.py#L160-L209) · [heartbeat/conversation_recall.py 426](../aureus/heartbeat/conversation_recall.py#L426) · [heartbeat/conversation_recall.py 567](../aureus/heartbeat/conversation_recall.py#L567) · [heartbeat/conversation_recall.py 690-708](../aureus/heartbeat/conversation_recall.py#L690-L708) · [heartbeat/conversation_planning.py 742](../aureus/heartbeat/conversation_planning.py#L742) · [heartbeat/exploration_runner.py 312](../aureus/heartbeat/exploration_runner.py#L312) · [config/aureus.example.toml 671-674](../config/aureus.example.toml#L671-L674)

**Proposed direction.** Resolve DQ21 before retiring the control or defining a real consumer. Preserve independent D118 limits and the exploration field.

**Acceptance.** Compare otherwise identical fixtures at 1 and 20. Demonstrate the approved compatibility or consumer behavior in the form, file and actual retrieval. Exercise automatic recall, explicit and omitted query limits, fusion, profile counts and exploration separately.

## FC19

### Inbound sticker matching depends on outgoing selection

P1 · Static · [R49](tasks/R49.md)

The incoming matcher is independently constructed. The only image backfill path needs an outgoing selector and image similarity enabled. With a fresh registered library, permitted automatic indexing and one image space, an incoming near match can still find no vectors. An old cache or exact file can mask this.

**Code evidence** — [common/config_heartbeat.py 325-345](../aureus/common/config_heartbeat.py#L325-L345) · [heartbeat/conversation.py 158-175](../aureus/heartbeat/conversation.py#L158-L175) · [heartbeat/heartbeat_indexing.py 122-134](../aureus/heartbeat/heartbeat_indexing.py#L122-L134) · [heartbeat/heartbeat_indexing.py 154-168](../aureus/heartbeat/heartbeat_indexing.py#L154-L168) · [heartbeat/emoji_selection.py 221-229](../aureus/heartbeat/emoji_selection.py#L221-L229) · [heartbeat/emoji_match.py 60-89](../aureus/heartbeat/emoji_match.py#L60-L89)

**Proposed direction.** Let authorized incoming matching use the shared image build path independently of outgoing choices. Respect automatic indexing, route availability and existing limits.

**Acceptance.** Use a fresh library, one image space and a near match. Toggle both outgoing switches independently. Confirm incoming reuse without enabling sends, then check inbound off, indexing off, missing or ambiguous space, exact hits and a preexisting cache.

## FC20

### Sticker cooldown changes weights rather than enforcing the advertised minimum

P2 · Contract · [R49](tasks/R49.md) · Approved [DQ22](frontend-backend-consistency-questions.md#dq22)

The form promises a minimum interval, default 180 seconds. Recent use reduces a candidate weight but leaves it positive. A single eligible image can win again. Follow-up and duel receipts enforce separate intervals.

**Code evidence** — [common/config_heartbeat.py 366-375](../aureus/common/config_heartbeat.py#L366-L375) · [heartbeat/emoji_selection.py 566-601](../aureus/heartbeat/emoji_selection.py#L566-L601) · [heartbeat/main_loop.py 570-576](../aureus/heartbeat/main_loop.py#L570-L576) · [heartbeat/heartbeat_social.py 166-178](../aureus/heartbeat/heartbeat_social.py#L166-L178) · [config/aureus.example.toml 197-198](../config/aureus.example.toml#L197-L198)

**Proposed direction.** Apply DQ22 consistently to the selector, settings copy and example. Preserve independent delivery limits and legacy shared cooldown migration.

**Acceptance.** Use a fake clock and deterministic selection for a single candidate and several candidates before, at and after the interval and at zero. Check actual selection and independent follow-up and duel receipt limits.

## FC21

### The response window excludes group contacts

P2 · Contract · [R50](tasks/R50.md) · Approved [DQ23](frontend-backend-consistency-questions.md#dq23)

`initiative.answer_window_hours` appears general. `_answer_window` hardcodes six hours for groups. With a one-hour setting, a two-hour group answer can still count as success and affect feedback. This is distinct from the interval before a new outreach.

**Code evidence** — [common/config_social.py 55-64](../aureus/common/config_social.py#L55-L64) · [heartbeat/initiative_runner.py 384-395](../aureus/heartbeat/initiative_runner.py#L384-L395) · [heartbeat/initiative_runner.py 430-439](../aureus/heartbeat/initiative_runner.py#L430-L439) · [heartbeat/initiative_runner.py 480-493](../aureus/heartbeat/initiative_runner.py#L480-L493) · [heartbeat/initiative_runner.py 535-536](../aureus/heartbeat/initiative_runner.py#L535-L536) · [config/aureus.example.toml 623-626](../config/aureus.example.toml#L623-L626)

**Proposed direction.** Apply DQ23 to ordinary and recovered outcomes. Explain the effective scope and preserve D437 delivery and silence limits.

**Acceptance.** Use the same target history before, at and after the applicable boundary in group and private cases. Include one-hour and six-hour examples, delayed observation and restart. Assert a single outcome and feedback update per confirmed contact.

## FC22

### Index scheduling can exceed the advertised batch and spacing

P2 · Static · [R49](tasks/R49.md)

The final productive batch of one kind can continue directly to another when `more` is false. The same emoji cycle can separately use a full `batch_size` for text and image vectors, for example 32 plus 32.

**Code evidence** — [common/config_memory.py 82-101](../aureus/common/config_memory.py#L82-L101) · [heartbeat/heartbeat_indexing.py 154-168](../aureus/heartbeat/heartbeat_indexing.py#L154-L168) · [heartbeat/heartbeat_indexing.py 189-218](../aureus/heartbeat/heartbeat_indexing.py#L189-L218) · [heartbeat/emoji_selection.py 174-197](../aureus/heartbeat/emoji_selection.py#L174-L197) · [heartbeat/emoji_selection.py 221-240](../aureus/heartbeat/emoji_selection.py#L221-L240)

**Proposed direction.** Make the work unit match the advertised limit and apply spacing across productive boundaries. Keep scheduling outside chat and preserve cancellation and progress.

**Acceptance.** With fake builders, count targets and timestamps across a final batch followed by another kind, simultaneous tag and image backlogs, empty work, zero interval and cancellation. Verify bounded progress without holding up an incoming turn.

---

**Models, organs, tools and indexes**

## FC23

### A bound organ may have no usable route

P1 · Static · [R51](tasks/R51.md)

The console checks names and list length. The dispatcher filters disabled models and incompatible capabilities. A VLM can lose its only vision-capable route. An Anthropic text embedding binding can enter the picker and availability set yet yield no embedding space and reject input.

**Code evidence** — [routes/organs/index.tsx 105-115](../frontend/aureus-console/src/routes/organs/index.tsx#L105-L115) · [routes/organs/organ-data.ts 25-44](../frontend/aureus-console/src/routes/organs/organ-data.ts#L25-L44) · [organs/model_config.py 429-466](../aureus/organs/model_config.py#L429-L466) · [core/model_runtime.py 134-146](../aureus/core/model_runtime.py#L134-L146) · [organs/llm_organ.py 125-138](../aureus/organs/llm_organ.py#L125-L138) · [organs/embedding_organ.py 137-146](../aureus/organs/embedding_organ.py#L137-L146) · [organs/embedding_organ.py 192-205](../aureus/organs/embedding_organ.py#L192-L205)

**Proposed direction.** Use the same local capability rules in the picker, warnings, status and actual route assembly. Distinguish retained bindings from usable routes without network probing.

**Acceptance.** Cover missing, disabled-only, mixed and incompatible routes, loss of vision and unsupported text embedding. Compare the UI with prepared routes and space selection after hot reload and restart. Retain disabled bindings under D134.

## FC24

### Editors offer parameters ignored by non-chat adapters

P2 · Static · [R51](tasks/R51.md)

Generic editors can persist temperature, output tokens and some reasoning or search controls on embedding, reranking or transcription routes. The corresponding requests consume different parameters. Responses protocol alone can expose search for an unsuitable model kind.

**Code evidence** — [routes/models/model-editor.tsx 138-143](../frontend/aureus-console/src/routes/models/model-editor.tsx#L138-L143) · [routes/models/model-editor.tsx 220-226](../frontend/aureus-console/src/routes/models/model-editor.tsx#L220-L226) · [routes/organs/index.tsx 180-197](../frontend/aureus-console/src/routes/organs/index.tsx#L180-L197) · [organs/model_config.py 276-290](../aureus/organs/model_config.py#L276-L290) · [organs/model_config.py 338-344](../aureus/organs/model_config.py#L338-L344) · [organs/embedding_organ.py 281-329](../aureus/organs/embedding_organ.py#L281-L329) · [organs/reranker_organ.py 167-187](../aureus/organs/reranker_organ.py#L167-L187) · [organs/llm_organ.py 384-387](../aureus/organs/llm_organ.py#L384-L387) · [organs/llm_organ.py 434-443](../aureus/organs/llm_organ.py#L434-L443)

**Proposed direction.** Select controls by model kind, protocol and organ. Mark unsupported legacy values inactive and retain them across unrelated edits.

**Acceptance.** Inspect rendered controls and captured fake requests for chat, embedding, reranking and transcription. Exercise protocol and type switches, inherited settings and round-trip preservation. Unsupported fields must not masquerade as active.

## FC25

### The Planner tool directory omits conditional tools

P2 · Static · [R51](tasks/R51.md)

The inspection options omit `chat_operations` and `session_notes`. Live turns populate them for authorized sources and can delegate `chat_lookup` and `manage_session_notes`. A direct-only comparison misses the delegated pool.

**Code evidence** — [heartbeat/heartbeat_channels.py 145-166](../aureus/heartbeat/heartbeat_channels.py#L145-L166) · [heartbeat/conversation_planning.py 475-487](../aureus/heartbeat/conversation_planning.py#L475-L487) · [heartbeat/conversation_planning.py 547-553](../aureus/heartbeat/conversation_planning.py#L547-L553) · [heartbeat/planner_tool_catalog.py 349-360](../aureus/heartbeat/planner_tool_catalog.py#L349-L360) · [heartbeat/planner_tool_catalog.py 718-730](../aureus/heartbeat/planner_tool_catalog.py#L718-L730) · [heartbeat/planner_tool_catalog.py 796-804](../aureus/heartbeat/planner_tool_catalog.py#L796-L804) · [heartbeat/subagent.py 36-51](../aureus/heartbeat/subagent.py#L36-L51) · [routes/organs/organ-details.tsx 86-117](../frontend/aureus-console/src/routes/organs/organ-details.tsx#L86-L117)

**Proposed direction.** Share the eligibility logic and indicate conditional and delegated availability without reading private conversations. Preserve merged-forward access under D452.

**Acceptance.** Compare directory entries with actual fake Planner and delegated definitions across enabled and disabled notes, permitted lookups, delegation on and off and denied scope. Keep `read_merged_forward` discoverable under the existing conditions.

## FC26

### The memory reranking indicator uses the wrong capability

P2 · Static · [R51](tasks/R51.md)

The indicator combines enabled recall and text spaces. Actual reranking requires the semantic path, a reranker and `memory.rerank_enabled`. Knowledge vectors also have a persistent build path. The old on-demand label conflates these features.

**Code evidence** — [core/runtime.py 745-749](../aureus/core/runtime.py#L745-L749) · [core/embedding_progress.py 72-86](../aureus/core/embedding_progress.py#L72-L86) · [heartbeat/heartbeat_channels.py 98-111](../aureus/heartbeat/heartbeat_channels.py#L98-L111) · [heartbeat/conversation_recall.py 690-708](../aureus/heartbeat/conversation_recall.py#L690-L708) · [heartbeat/conversation_recall.py 784-797](../aureus/heartbeat/conversation_recall.py#L784-L797) · [heartbeat/heartbeat_indexing.py 131-134](../aureus/heartbeat/heartbeat_indexing.py#L131-L134) · [routes/organs/organ-details.tsx 11-14](../frontend/aureus-console/src/routes/organs/organ-details.tsx#L11-L14)

**Proposed direction.** Report knowledge index coverage, semantic retrieval and reranker eligibility separately, using the applied model generation.

**Acceptance.** Vary text space, reranker binding, rerank flag, knowledge indexing and recall independently. Compare the display to the actual call path and persisted coverage. Discard counts from a replaced space.

## FC27

### Sticker coverage can report completion for a partial persistent index

P2 · Static · [R51](tasks/R51.md)

The organ view calls the index an in-memory cache. It caps eligible rows by candidate count and counts either axis as present. The learning page reads persisted emotion, content and image coverage separately. A 50/50 sample can conceal gaps in a library of 500. Visual selection can coexist with vector ranking. QQ disconnection or disablement alone does not describe historical indexing.

**Code evidence** — [routes/organs/organ-details.tsx 11-50](../frontend/aureus-console/src/routes/organs/organ-details.tsx#L11-L50) · [core/runtime.py 488-496](../aureus/core/runtime.py#L488-L496) · [core/runtime.py 745-749](../aureus/core/runtime.py#L745-L749) · [core/embedding_progress.py 89-126](../aureus/core/embedding_progress.py#L89-L126) · [core/embedding_progress.py 165-173](../aureus/core/embedding_progress.py#L165-L173) · [heartbeat/emoji_selection.py 119-141](../aureus/heartbeat/emoji_selection.py#L119-L141) · [heartbeat/emoji_selection.py 148-171](../aureus/heartbeat/emoji_selection.py#L148-L171) · [heartbeat/emoji_selection.py 174-214](../aureus/heartbeat/emoji_selection.py#L174-L214) · [memory/emoji_vector_store.py 163](../aureus/memory/emoji_vector_store.py#L163)

**Proposed direction.** Use common coverage definitions and label the sendable sample separately from each applicable axis and route. Coordinate with R49.

**Acceptance.** Include more rows than the selection cap, missing axes, ineligible rows, visual fallback, a model swap and a historical library with QQ off. The two pages must agree on like-for-like coverage and preserve it on reopen.

---

**Live state and delivery**

## FC28

### The incremental update switch changes only part of synchronization

P1 · Static · [R52](tasks/R52.md)

The backend still publishes timeline notifications when some chat and QQ receipt notifications are suppressed. `/api/status` reports `incremental_updates`, but the frontend drops it and uses cursor reads for cached chat and timeline pages. A second tab can miss new private user input until another refresh.

**Code evidence** — [common/config_platform.py 85-93](../aureus/common/config_platform.py#L85-L93) · [web/server.py 266-304](../aureus/web/server.py#L266-L304) · [web/server.py 501-502](../aureus/web/server.py#L501-L502) · [lib/auth.ts 83-104](../frontend/aureus-console/src/lib/auth.ts#L83-L104) · [lib/live-query.ts 35-44](../frontend/aureus-console/src/lib/live-query.ts#L35-L44) · [routes/chat/chat-state.ts 151-156](../frontend/aureus-console/src/routes/chat/chat-state.ts#L151-L156) · [routes/chat/use-chat-history.ts 21-26](../frontend/aureus-console/src/routes/chat/use-chat-history.ts#L21-L26) · [routes/timeline-query.ts 10-21](../frontend/aureus-console/src/routes/timeline-query.ts#L10-L21) · [docs/decisions-archive-d1-d200.md 1317](../docs/decisions-archive-d1-d200.md#L1317)

**Proposed direction.** Honor the active D148 mode on both sides. Preserve delivery notifications and catch-up in both modes, including the QQ timeline path.

**Acceptance.** Restart a synthetic app in each mode. With two tabs, send a Web user message and produce a QQ receipt. Inspect actual fetch cursors and visible history before and after reconnect. Ensure exactly-once display, correct mode and no stale access.

## FC29

### QQ and Qzone panels can retain an outdated snapshot

P2 · Timing · [R52](tasks/R52.md)

The visible panels have no independent refresh after initial reads. Query freshness does not schedule a fetch. Focus refresh is off, QQ reconnect need not reconnect Web, and Qzone is outside the resync key set. Old errors, connection state and actions may remain.

**Code evidence** — [routes/config/settings.tsx 81-84](../frontend/aureus-console/src/routes/config/settings.tsx#L81-L84) · [routes/config/settings.tsx 548-554](../frontend/aureus-console/src/routes/config/settings.tsx#L548-L554) · [routes/inbox/InboxCatalog.tsx 32-33](../frontend/aureus-console/src/routes/inbox/InboxCatalog.tsx#L32-L33) · [routes/inbox/InboxCatalog.tsx 160-169](../frontend/aureus-console/src/routes/inbox/InboxCatalog.tsx#L160-L169) · [routes/inbox/qzone-status.tsx 22-36](../frontend/aureus-console/src/routes/inbox/qzone-status.tsx#L22-L36) · [lib/query.ts 42-45](../frontend/aureus-console/src/lib/query.ts#L42-L45) · [lib/live-query.ts 35-44](../frontend/aureus-console/src/lib/live-query.ts#L35-L44) · [web/server.py 387-415](../aureus/web/server.py#L387-L415) · [channels/onebot_transport.py 193-207](../aureus/channels/onebot_transport.py#L193-L207) · [heartbeat/qzone_platform.py 793-820](../aureus/heartbeat/qzone_platform.py#L793-L820)

**Proposed direction.** Refresh affected active views on relevant transitions and resync. Bound any visible-only sampling and distinguish unavailable data from disconnected state.

**Acceptance.** Keep Web connected, cycle QQ, clear a transport error and publish a synthetic Qzone action. Verify both panels converge without navigation, including resync, read failure, hide and resume.

## FC30

### Resync can leave typing stuck after a lost round event

P2 · Timing · [R52](tasks/R52.md)

Under queue pressure the server requests resync without closing the socket. A dropped end event can leave the live typing override true. Resync refreshes history or activity but the override still wins. A silent round may produce no later correction.

**Code evidence** — [web/chat_socket.py 55-76](../aureus/web/chat_socket.py#L55-L76) · [web/chat_socket.py 224-246](../aureus/web/chat_socket.py#L224-L246) · [heartbeat/heartbeat_observation.py 546-558](../aureus/heartbeat/heartbeat_observation.py#L546-L558) · [routes/chat/chat-state.ts 114-119](../frontend/aureus-console/src/routes/chat/chat-state.ts#L114-L119) · [routes/chat/chat-state.ts 151-156](../frontend/aureus-console/src/routes/chat/chat-state.ts#L151-L156) · [routes/chat/use-chat-typing.ts 44](../frontend/aureus-console/src/routes/chat/use-chat-typing.ts#L44) · [routes/inbox/inbox-activity.tsx 33-64](../frontend/aureus-console/src/routes/inbox/inbox-activity.tsx#L33-L64) · [routes/inbox/inbox-activity-refresh.ts 11-13](../frontend/aureus-console/src/routes/inbox/inbox-activity-refresh.ts#L11-L13)

**Proposed direction.** Invalidate stale overrides on resync and reconcile the current scoped typing state. A newer event must win over a late read.

**Acceptance.** Drop the start and end frames separately without disconnecting. Cover silent completion, an intervening newer event, conversation switch and revoked access on Web and QQ. Verify typing converges and obsolete reads are ignored.

## FC31

### A large timeline backlog can stop short of the newest record

P2 · Timing · [R52](tasks/R52.md)

Catch-up stops after 20 pages of 100. A response can still have `has_more=true`. With 2,001 matching records and no further event the final record can remain missing. Older-page controls do not finish newer catch-up.

**Code evidence** — [web/timeline_api.py 232-246](../aureus/web/timeline_api.py#L232-L246) · [routes/timeline-data.ts 113-131](../frontend/aureus-console/src/routes/timeline-data.ts#L113-L131) · [routes/timeline-query.ts 8-24](../frontend/aureus-console/src/routes/timeline-query.ts#L8-L24) · [routes/timeline.tsx 173-201](../frontend/aureus-console/src/routes/timeline.tsx#L173-L201)

**Proposed direction.** Continue in bounded batches or clearly expose pending synchronization with a usable continuation. Preserve cursor progress checks and cancellation.

**Acceptance.** Compare 2,000 and 2,001 matching rows with no later event, then concurrent writes, a stuck cursor, filter changes and access revocation. Reach the last authorized row without duplicates or unbounded loops.

## FC32

### A segment receipt can incorrectly finalize the entire reply

P1 · Static · [R53](tasks/R53.md)

Each segment carries its own outcome. The overview treats any delivery as terminal and any failure as whole-round non-delivery. Two successes followed by a failure can appear wholly undelivered. The inbox reuses this view.

**Code evidence** — [heartbeat/reply_records.py 38-58](../aureus/heartbeat/reply_records.py#L38-L58) · [heartbeat/reply_records.py 156-192](../aureus/heartbeat/reply_records.py#L156-L192) · [heartbeat/reply_records.py 239-255](../aureus/heartbeat/reply_records.py#L239-L255) · [web/timeline_api.py 301-319](../aureus/web/timeline_api.py#L301-L319) · [routes/overview.tsx 189-192](../frontend/aureus-console/src/routes/overview.tsx#L189-L192) · [routes/overview.tsx 241-263](../frontend/aureus-console/src/routes/overview.tsx#L241-L263) · [routes/inbox/inbox-activity.tsx 74-76](../frontend/aureus-console/src/routes/inbox/inbox-activity.tsx#L74-L76)

**Proposed direction.** Aggregate by reply identity and segment number. Distinguish pending, in progress, complete, partial, failed, cancelled and insufficient evidence. Preserve the underlying receipts.

**Acceptance.** Render the first confirmation while two parts remain pending, then two of three delivered and a failure. Check complete, all failed, cancelled, duplicate, reordered, truncated and multiple-reply histories in both views.

## FC33

### The pseudo CLI can show an unsent request or a mismatched timestamp

P2 · Timing · [R53](tasks/R53.md)

The monitor labels the projection as the last actual input. Context is recorded before dispatch can be denied. Navigation can reuse old text with a new title and refresh time. The recall path already distinguishes a request with no attempt.

**Code evidence** — [routes/monitor/pseudo-cli-panel.tsx 48-63](../frontend/aureus-console/src/routes/monitor/pseudo-cli-panel.tsx#L48-L63) · [heartbeat/conversation_planning.py 327-334](../aureus/heartbeat/conversation_planning.py#L327-L334) · [heartbeat/conversation_planning.py 817-826](../aureus/heartbeat/conversation_planning.py#L817-L826) · [heartbeat/heartbeat_navigation.py 555-577](../aureus/heartbeat/heartbeat_navigation.py#L555-L577) · [heartbeat/navigation_refresh.py 97-106](../aureus/heartbeat/navigation_refresh.py#L97-L106) · [safety/gateway.py 178-199](../aureus/safety/gateway.py#L178-L199) · [heartbeat/conversation_recall.py 186-203](../aureus/heartbeat/conversation_recall.py#L186-L203)

**Proposed direction.** Keep current viewport and last dispatched request distinct, with matching source, time and status. Preserve redaction, permissions and clearing. Do not claim provider receipt without evidence.

**Acceptance.** Dispatch A, navigate and reject or cancel B before dispatch. Check A retains its origin and timestamp. Then dispatch B and verify replacement, a sent failure, page refresh, clear and revocation. No private prompt or persona text may reappear.

## FC34

### Maintenance pause can leave a cancelled task labeled current

P3 · Static · [R53](tasks/R53.md)

The power maintenance endpoint cancels work. Paused beats return before replacing the last cognitive snapshot. The monitor still renders its task while the overview can label the state as powered off. Process shutdown is a separate operation.

**Code evidence** — [web/server.py 868-884](../aureus/web/server.py#L868-L884) · [heartbeat/heartbeat_controls.py 128-175](../aureus/heartbeat/heartbeat_controls.py#L128-L175) · [heartbeat/main_loop.py 762-770](../aureus/heartbeat/main_loop.py#L762-L770) · [heartbeat/main_loop.py 797-801](../aureus/heartbeat/main_loop.py#L797-L801) · [web/timeline_api.py 413-417](../aureus/web/timeline_api.py#L413-L417) · [routes/monitor/monitor-view.tsx 71-76](../frontend/aureus-console/src/routes/monitor/monitor-view.tsx#L71-L76) · [routes/overview.tsx 298-320](../frontend/aureus-console/src/routes/overview.tsx#L298-L320) · [Shell.tsx 237-244](../frontend/aureus-console/src/Shell.tsx#L237-L244)

**Proposed direction.** Use consistent maintenance wording. Hide a cancelled task or label it as historical while preserving shutdown and emergency-stop distinctions.

**Acceptance.** Pause via the maintenance API during active work and read both pages before a new beat. Confirm no cancelled task is labeled active. Resume and distinguish normal idle, emergency stop and actual shutdown.

## FC35

### Crash recovery is invisible on the Web home page

P2 · Static · [R53](tasks/R53.md)

D205 requires a dismissible recovery summary. The server already returns `last_crash` and accepts `/api/crash/ack`. The current session projection and overview omit the summary and confirmation action.

**Code evidence** — [docs/decisions-archive-d201-d300.md 24-26](../docs/decisions-archive-d201-d300.md#L24-L26) · [web/assemble.py 157](../aureus/web/assemble.py#L157) · [web/server.py 515-533](../aureus/web/server.py#L515-L533) · [lib/auth.ts 90-104](../frontend/aureus-console/src/lib/auth.ts#L90-L104) · [routes/overview.tsx 304-313](../frontend/aureus-console/src/routes/overview.tsx#L304-L313)

**Proposed direction.** Render the existing sanitized status after authenticated recovery. Clear the notice only after a successful acknowledgement.

**Acceptance.** Supply a fabricated summary, simulate failed and successful acknowledgement and reload. Normal startup has no banner. Verify authorized presentation without raw logs or private values and keep launcher supervision unchanged.

---

**Cross-page state and reference material**

## FC36

### Prompt groups can lag a model reassignment

P3 · Timing · [R52](tasks/R52.md)

The prompt catalog groups by the effective organ mapping. Model updates refresh models and organs but omit the prompt catalog. A mounted page can retain the old grouping beyond the freshness period.

**Code evidence** — [web/prompt_api.py 62-71](../aureus/web/prompt_api.py#L62-L71) · [web/prompt_api.py 88-95](../aureus/web/prompt_api.py#L88-L95) · [organs/topology.py 64-103](../aureus/organs/topology.py#L64-L103) · [web/config_api.py 391](../aureus/web/config_api.py#L391) · [lib/live-query.ts 19-25](../frontend/aureus-console/src/lib/live-query.ts#L19-L25) · [routes/prompts/index.tsx 16-54](../frontend/aureus-console/src/routes/prompts/index.tsx#L16-L54)

**Proposed direction.** Refresh dependent prompt groupings on applied route changes without discarding prompt edits.

**Acceptance.** Keep the prompt page open while changing focus availability in another tab. Verify the `fast_model` fallback and restoration, then check an unrelated draft survives.

## FC37

### Shared appearance and pronoun changes can be missed

P3 · Timing · [R52](tasks/R52.md)

A disconnected client can miss a theme event. Generic resync omits the separate pack key and active stylesheet application. A different client can retain the old bot pronoun because login and local persona readback update it separately.

**Code evidence** — [web/theme_pack_api.py 128-129](../aureus/web/theme_pack_api.py#L128-L129) · [web/theme_pack_api.py 169-172](../aureus/web/theme_pack_api.py#L169-L172) · [Shell.tsx 59-71](../frontend/aureus-console/src/Shell.tsx#L59-L71) · [lib/theme-pack.ts 155-185](../frontend/aureus-console/src/lib/theme-pack.ts#L155-L185) · [lib/live-query.ts 41-43](../frontend/aureus-console/src/lib/live-query.ts#L41-L43) · [lib/auth.ts 90-104](../frontend/aureus-console/src/lib/auth.ts#L90-L104) · [routes/persona/index.tsx 64-68](../frontend/aureus-console/src/routes/persona/index.tsx#L64-L68) · [routes/config/AppearancePanel.tsx 17-26](../frontend/aureus-console/src/routes/config/AppearancePanel.tsx#L17-L26)

**Proposed direction.** Reconcile shared pack and pronoun state on relevant events and recovery. Leave per-browser font and theme preferences independent.

**Acceptance.** Disconnect A, switch the pack and update the pronoun in B, then reconnect A. Verify actual stylesheet, icons, chat and timeline wording. Repeat with A connected, a late response and a failed pack read.

## FC38

### Generated scope guidance contradicts QQ routing

P3 · Contract · [R50](tasks/R50.md)

The English handbook says an omitted `qq.allowed_group_id` allows only bound private messages. The declaration and route predicate impose no group restriction in that case. With a configured group, matching group context and ordinary owner direct messages pass that filter. Other gates still apply. Removal and cooldown wording also need alignment with their owners.

**Code evidence** — [common/config_platform.py 302-313](../aureus/common/config_platform.py#L302-L313) · [channels/qq_native.py 13-29](../aureus/channels/qq_native.py#L13-L29) · [config/aureus.example.toml 409](../config/aureus.example.toml#L409) · [docs/handbook/config.md 386](../docs/handbook/config.md#L386) · [scripts/handbook_config_translations.py 425-430](../scripts/handbook_config_translations.py#L425-L430)

**Proposed direction.** Correct the translation source and regenerate the reference during implementation. Keep the routing predicate unchanged. Coordinate FC08 and FC20 wording with R48 and R49.

**Acceptance.** Compare omitted and configured scope, ordinary private owner and non-owner routes, group and temporary-group cases and other restrictions. Verify the example, Chinese hint, generated English text and approved related descriptions agree.

## Reviewed behavior retained

- Ordinary runtime edits generally wait for restart. Models and organs support hot replacement. Keeping disabled bindings follows D134. D98 permits authenticated provider editing without the older extra confirmation rule in the applicable flow.
- Compatibility handling for `heartbeat.advance_biomodel`, `heartbeat.planning_enabled` and `heartbeat.qq_emoji_semantic_refresh_seconds` is deliberate. No request to restore these legacy controls is implied.
- Stored QQ history may outlive channel enablement. Browser and desktop font preferences remain local. The deferred rollout of background read models is outside this audit.
- Preserve shared memory and the non-disclosure reminder (D432), explicit clear behavior (D433), earlier acquired material (D444), natural decay of existing mood effects (DQ04) and adopted replies after subsequent memory edits (DQ08). Keep D452 folded forwards, D453 owner planning opportunities and D454 request bounds.

## Repair principles

1. Derive field visibility, editability, reset scope, active dependencies and activation timing from common declarations and owning services. Preserve restrictions on protected fields.
2. Distinguish a running value, a saved value and the result of the last operation. For example, a capacity of 50 running and 80 saved is pending. A successfully replaced model is active even if a different setting is pending.
3. Prefer evidence from the actual consumer, including the selected route, eligible sample, persisted index space, dispatch attempt, individual receipt and verified connection. Mark incomplete or stale evidence explicitly.
4. Keep validation on save or startup, route derivation on model load, and display work on relevant events or visible views. No additional chat model call, synchronous full scan or blocking heartbeat operation. See [joint acceptance](frontend-backend-consistency-tracker.md#joint-acceptance).

## Decision register

- [DQ18](frontend-backend-consistency-questions.md#dq18) · Owner grants and removal · FC01 and FC02 · Approved
- [DQ19](frontend-backend-consistency-questions.md#dq19) · Working memory when the main switch is off · FC07 and FC09 · Approved
- [DQ20](frontend-backend-consistency-questions.md#dq20) · Meaning of the reversible removal switch · FC08 · Approved
- [DQ21](frontend-backend-consistency-questions.md#dq21) · Fate of memory.max_results · FC18 · Approved
- [DQ22](frontend-backend-consistency-questions.md#dq22) · Hard interval or repeat suppression for stickers · FC20 · Approved
- [DQ23](frontend-backend-consistency-questions.md#dq23) · Group and private response windows · FC21 · Approved

Only the affected behavior awaits the maintainer. The [tracker](frontend-backend-consistency-tracker.md) records independent work, shared files, review and integration separately.
