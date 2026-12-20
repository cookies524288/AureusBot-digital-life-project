# Round 5 · Console settings repair tracker

[Audit](console-settings-audit.md) · [Questions](console-settings-questions.md) · [Phase 3](08-roadmap.md#L350) · [Handoff](handoff.md)

Baseline `2c10bac7d`. **15/15 tasks integrated, 50/50 findings accepted, 10/10 policy questions resolved and 15/15 joint scenarios verified.** Severity totals follow the item labels, 4 P0, 28 P1 and 18 P2. See the [D77 review](#integrated-review) and separate [live checks](#maintainer-observation).

**Confirmed addition** — [UX36](console-settings-audit.md#ux36) belongs to [R63](tasks/R63.md#ux36). Select a time zone from a dropdown without typing a standard identifier. Keep host time, valid existing zones and calendar rules. Track this under J10, separate from the ten policy choices.

## Task register

Each finding has one accountable packet. Use the packet link for the full evidence and acceptance checklist. Record the assignee, implementation revision, serial integration revision, D77 outcome and live observation separately. An assigned packet or a policy answer alone never closes a finding.

| Task | Scope | P0 / P1 / P2 | Questions | Owner | Status | Implementation / integration | D77 | Live |
|---|---|---|---|---|---|---|---|---|
| [R54](tasks/R54.md) | QQ moderation and owner grants | 2 / 0 / 0 | [DQ25](console-settings-questions.md#dq25) | qq5 | Integrated | `514c1c024` / `937b4940c` | Approved | Pending |
| [R55](tasks/R55.md) | Reset scope and data retention | 1 / 1 / 1 | [DQ25](console-settings-questions.md#dq25), [DQ26](console-settings-questions.md#dq26), [DQ32](console-settings-questions.md#dq32) | settings5 | Integrated | `514c1c024` / `937b4940c` | Approved | Pending |
| [R56](tasks/R56.md) | Sticker integrity and recoverable learning records | 1 / 2 / 0 | [DQ28](console-settings-questions.md#dq28) | learn5 | Integrated | `cac71110f` / `937b4940c` | Approved | Pending |
| [R57](tasks/R57.md) | Settings navigation and discovery | 0 / 1 / 2 | [DQ24](console-settings-questions.md#dq24) | settings5 | Integrated | `c097e473c` / `937b4940c` | Approved | Pending |
| [R58](tasks/R58.md) | Shared help, value editors and prerequisites | 0 / 4 / 0 | [DQ24](console-settings-questions.md#dq24) | learn5 | Integrated | `c097e473c` / `937b4940c` | Approved | Pending |
| [R59](tasks/R59.md) | Drafts, activation and session editing | 0 / 2 / 1 | [DQ26](console-settings-questions.md#dq26), [DQ32](console-settings-questions.md#dq32) | settings5 | Integrated | `946634d7f`, `c097e473c` / `937b4940c` | Approved | Pending |
| [R60](tasks/R60.md) | Qzone permissions, pacing and status | 0 / 2 / 1 | [DQ26](console-settings-questions.md#dq26), [DQ27](console-settings-questions.md#dq27) | qq5 | Integrated | `129877ea6`, `c097e473c` / `937b4940c` | Approved | Pending |
| [R61](tasks/R61.md) | Session permissions, usage limits and Web protection | 0 / 2 / 1 | [DQ26](console-settings-questions.md#dq26) | settings5 | Integrated | `2d5b10c69` / `937b4940c` | Approved | Pending |
| [R62](tasks/R62.md) | Reply timing, attention, review and tool limits | 0 / 2 / 4 | — | qq5 | Integrated | `c097e473c` / `937b4940c` | Approved | Pending |
| [R63](tasks/R63.md) | Proactive behavior, exploration, agenda and time zones | 0 / 3 / 1 | — | learn5 | Integrated | `946634d7f`, `c097e473c` / `937b4940c` | Approved | Pending |
| [R64](tasks/R64.md) | Body, mood and usage context | 0 / 1 / 2 | — | qq5 | Integrated | `2d5b10c69` / `937b4940c` | Approved | Pending |
| [R65](tasks/R65.md) | Speaking rules, typo controls and sticker interactions | 0 / 2 / 1 | [DQ29](console-settings-questions.md#dq29), [DQ31](console-settings-questions.md#dq31) | qq5 | Integrated | `7cf20df7f`, `c097e473c` / `937b4940c` | Approved | Pending |
| [R66](tasks/R66.md) | Memory, learning, people and daily review | 0 / 5 / 1 | [DQ30](console-settings-questions.md#dq30), [DQ32](console-settings-questions.md#dq32), [DQ33](console-settings-questions.md#dq33) | learn5 | Integrated | `d36ae6184` / `937b4940c` | Approved | Pending |
| [R67](tasks/R67.md) | Model assignments, credentials and call disclosures | 0 / 1 / 1 | [DQ32](console-settings-questions.md#dq32), [DQ33](console-settings-questions.md#dq33) | settings5 | Integrated | `d36ae6184` / `937b4940c` | Approved | Pending |
| [R68](tasks/R68.md) | Prompt templates, plugins and integrated review | 0 / 0 / 2 | — | qq5 | Integrated | `5e24b4e51` / `937b4940c` | Approved | Pending |

## Coordination

Primary revisions appear in the register. The shared follow-up in `2d5b10c69` covers R54, R56 and R60. See `d36ae6184` for additional R59, R61, R62 and R64 checks and fixes. The integration column points to the package built after all source changes.

- Implement D461–D470 as approved on 2026-12-20. Preserve the separate time zone requirement.
- Prioritize UX01–UX04. UX03 data preservation can be separated from the longer sticker state redesign. Coordinate R54 and R55 before changing any permission reset behavior.
- R57 owns destinations, R58 shared controls and R59 persistence. Agree on their shared field, focus and draft contracts before editors integrate. Serialize changes to shared settings files.
- R60–R67 own domain behavior. R63 provides time and budget boundary cases for R60, R64 and R66. R66 and R67 share the DQ33 outcome. R68 can review templates and plugins separately, then coordinates integrated checks.
- Move from Planned to In Progress, Ready for Review, Changes Requested if needed, and Integrated after D77 approval and serial merge. Record the reason for any blocked part. Update packet evidence, finding rows and summary counts together. Keep live observation distinct.

## Finding ledger

| Finding | Priority | Scope | Task and acceptance | Joint check | Status | Evidence / revision |
|---|---|---|---|---|---|---|
| [UX01](console-settings-audit.md#ux01) | P0 | QQ chat actions also expose moderation | [R54](tasks/R54.md#ux01) | [J01](#j01) | Accepted | [Review](tasks/R54.md#acceptance-review) |
| [UX02](console-settings-audit.md#ux02) | P0 | A global reset can broaden permissions and remove limits | [R55](tasks/R55.md#ux02) | [J02](#j02) | Accepted | [Review](tasks/R55.md#acceptance-review) |
| [UX03](console-settings-audit.md#ux03) | P0 | Selecting pending recognition can erase sticker tags | [R56](tasks/R56.md#ux03) | [J03](#j03) | Accepted | [Review](tasks/R56.md#acceptance-review) |
| [UX04](console-settings-audit.md#ux04) | P0 | QQ verification grants owner authority | [R54](tasks/R54.md#ux04) | [J01](#j01) | Accepted | [Review](tasks/R54.md#acceptance-review) |
| [UX05](console-settings-audit.md#ux05) | P1 | Internal subsystem names dominate navigation | [R57](tasks/R57.md#ux05) | [J04](#j04) | Accepted | [Review](tasks/R57.md#acceptance-review) |
| [UX06](console-settings-audit.md#ux06) | P1 | Help is hidden behind interactive labels | [R58](tasks/R58.md#ux06) | [J05](#j05) | Accepted | [Review](tasks/R58.md#acceptance-review) |
| [UX07](console-settings-audit.md#ux07) | P1 | Configured and effective availability diverge | [R58](tasks/R58.md#ux07) | [J05](#j05) | Accepted | [Review](tasks/R58.md#acceptance-review) |
| [UX08](console-settings-audit.md#ux08) | P1 | Routine settings require JSON | [R58](tasks/R58.md#ux08) | [J05](#j05) | Accepted | [Review](tasks/R58.md#acceptance-review) |
| [UX09](console-settings-audit.md#ux09) | P1 | Restore, autosave and draft semantics conflict | [R59](tasks/R59.md#ux09) | [J06](#j06) | Accepted | [Review](tasks/R59.md#acceptance-review) |
| [UX10](console-settings-audit.md#ux10) | P2 | Settings search excludes other editors | [R57](tasks/R57.md#ux10) | [J04](#j04) | Accepted | [Review](tasks/R57.md#acceptance-review) |
| [UX11](console-settings-audit.md#ux11) | P1 | Zero, blank and negative values encode conflicting meanings | [R58](tasks/R58.md#ux11) | [J05](#j05) | Accepted | [Review](tasks/R58.md#acceptance-review) |
| [UX12](console-settings-audit.md#ux12) | P2 | Read-only internals crowd editable controls | [R57](tasks/R57.md#ux12) | [J04](#j04) | Accepted | [Review](tasks/R57.md#acceptance-review) |
| [UX13](console-settings-audit.md#ux13) | P1 | The Qzone friend filter does not set the audience | [R60](tasks/R60.md#ux13) | [J07](#j07) | Accepted | [Review](tasks/R60.md#acceptance-review) |
| [UX14](console-settings-audit.md#ux14) | P1 | Publishing can consume the allowance for deletion | [R60](tasks/R60.md#ux14) | [J07](#j07) | Accepted | [Review](tasks/R60.md#acceptance-review) |
| [UX15](console-settings-audit.md#ux15) | P1 | Muting a conversation does not erase experience | [R61](tasks/R61.md#ux15) | [J08](#j08) | Accepted | [Review](tasks/R61.md#acceptance-review) |
| [UX16](console-settings-audit.md#ux16) | P1 | Session receipts can outlive the saved draft | [R59](tasks/R59.md#ux16) | [J06](#j06) | Accepted | [Review](tasks/R59.md#acceptance-review) |
| [UX17](console-settings-audit.md#ux17) | P1 | Minute limits apply separately to each organ | [R61](tasks/R61.md#ux17) | [J08](#j08) | Accepted | [Review](tasks/R61.md#acceptance-review) |
| [UX18](console-settings-audit.md#ux18) | P2 | Qzone permission labels resemble live readiness | [R60](tasks/R60.md#ux18) | [J07](#j07) | Accepted | [Review](tasks/R60.md#acceptance-review) |
| [UX19](console-settings-audit.md#ux19) | P2 | Pinned instructions and editable notes lack role labels | [R59](tasks/R59.md#ux19) | [J06](#j06) | Accepted | [Review](tasks/R59.md#acceptance-review) |
| [UX20](console-settings-audit.md#ux20) | P2 | Retention previews hide the outcome behind technical terms | [R55](tasks/R55.md#ux20) | [J02](#j02) | Accepted | [Review](tasks/R55.md#acceptance-review) |
| [UX21](console-settings-audit.md#ux21) | P2 | Login and diagnostic controls obscure units and scope | [R61](tasks/R61.md#ux21) | [J08](#j08) | Accepted | [Review](tasks/R61.md#acceptance-review) |
| [UX22](console-settings-audit.md#ux22) | P1 | Fast response defaults to streaming without interruption | [R62](tasks/R62.md#ux22) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX23](console-settings-audit.md#ux23) | P1 | Proactive contact hides the owner case | [R63](tasks/R63.md#ux23) | [J10](#j10) | Accepted | [Review](tasks/R63.md#acceptance-review) |
| [UX24](console-settings-audit.md#ux24) | P1 | Energy reservation can have no finite budget | [R64](tasks/R64.md#ux24) | [J11](#j11) | Accepted | [Review](tasks/R64.md#acceptance-review) |
| [UX25](console-settings-audit.md#ux25) | P1 | Autonomous exploration can be configured but unavailable | [R63](tasks/R63.md#ux25) | [J10](#j10) | Accepted | [Review](tasks/R63.md#acceptance-review) |
| [UX26](console-settings-audit.md#ux26) | P1 | The unread selection limit also advances read state | [R62](tasks/R62.md#ux26) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX27](console-settings-audit.md#ux27) | P1 | Speech rules mix formatting with failure handling | [R65](tasks/R65.md#ux27) | [J12](#j12) | Accepted | [Review](tasks/R65.md#acceptance-review) |
| [UX28](console-settings-audit.md#ux28) | P1 | Lower retention values can permanently prune data | [R55](tasks/R55.md#ux28) | [J02](#j02) | Accepted | [Review](tasks/R55.md#acceptance-review) |
| [UX29](console-settings-audit.md#ux29) | P1 | Agenda limits have different consequences | [R63](tasks/R63.md#ux29) | [J10](#j10) | Accepted | [Review](tasks/R63.md#acceptance-review) |
| [UX30](console-settings-audit.md#ux30) | P2 | Mention alerts and scheduling are separate | [R62](tasks/R62.md#ux30) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX31](console-settings-audit.md#ux31) | P2 | Review controls permit an unreachable escalation | [R62](tasks/R62.md#ux31) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX32](console-settings-audit.md#ux32) | P2 | Several independent delays appear to control speed | [R62](tasks/R62.md#ux32) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX33](console-settings-audit.md#ux33) | P2 | Fifteen typo controls obscure character-level behavior | [R65](tasks/R65.md#ux33) | [J12](#j12) | Accepted | [Review](tasks/R65.md#acceptance-review) |
| [UX34](console-settings-audit.md#ux34) | P2 | Feedback statistics also affect mood | [R64](tasks/R64.md#ux34) | [J11](#j11) | Accepted | [Review](tasks/R64.md#acceptance-review) |
| [UX35](console-settings-audit.md#ux35) | P2 | Emotional prerequisites are scattered | [R64](tasks/R64.md#ux35) | [J11](#j11) | Accepted | [Review](tasks/R64.md#acceptance-review) |
| [UX36](console-settings-audit.md#ux36) | P2 | Time zone, night hours and budget rollover are hard to set | [R63](tasks/R63.md#ux36) | [J10](#j10) | Accepted | [Review](tasks/R63.md#acceptance-review) |
| [UX37](console-settings-audit.md#ux37) | P2 | Planner internals require understanding the tool loop | [R62](tasks/R62.md#ux37) | [J09](#j09) | Accepted | [Review](tasks/R62.md#acceptance-review) |
| [UX38](console-settings-audit.md#ux38) | P1 | Learning source resembles a usage restriction | [R66](tasks/R66.md#ux38) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX39](console-settings-audit.md#ux39) | P1 | Text extraction calls a model before import confirmation | [R66](tasks/R66.md#ux39) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX40](console-settings-audit.md#ux40) | P1 | Recoverable removals are labeled like permanent deletion | [R56](tasks/R56.md#ux40) | [J03](#j03) | Accepted | [Review](tasks/R56.md#acceptance-review) |
| [UX41](console-settings-audit.md#ux41) | P1 | Approval and registration do not guarantee sendability | [R56](tasks/R56.md#ux41) | [J03](#j03) | Accepted | [Review](tasks/R56.md#acceptance-review) |
| [UX42](console-settings-audit.md#ux42) | P1 | Sticker selection also gates planned text repeats | [R65](tasks/R65.md#ux42) | [J12](#j12) | Accepted | [Review](tasks/R65.md#acceptance-review) |
| [UX43](console-settings-audit.md#ux43) | P1 | Memory retrieval switches have overlapping effects | [R66](tasks/R66.md#ux43) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX44](console-settings-audit.md#ux44) | P1 | Diary start time also gates persona growth | [R66](tasks/R66.md#ux44) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX45](console-settings-audit.md#ux45) | P1 | Robot marking removes special attention | [R66](tasks/R66.md#ux45) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX46](console-settings-audit.md#ux46) | P2 | Related learning and memory options are scattered | [R66](tasks/R66.md#ux46) | [J13](#j13) | Accepted | [Review](tasks/R66.md#acceptance-review) |
| [UX47](console-settings-audit.md#ux47) | P1 | A model speed test can issue multiple billable requests | [R67](tasks/R67.md#ux47) | [J14](#j14) | Accepted | [Review](tasks/R67.md#acceptance-review) |
| [UX48](console-settings-audit.md#ux48) | P2 | Model availability and parameter precedence are unclear | [R67](tasks/R67.md#ux48) | [J14](#j14) | Accepted | [Review](tasks/R67.md#acceptance-review) |
| [UX49](console-settings-audit.md#ux49) | P2 | Prompt templates look like other instructions | [R68](tasks/R68.md#ux49) | [J15](#j15) | Accepted | [Review](tasks/R68.md#acceptance-review) |
| [UX50](console-settings-audit.md#ux50) | P2 | Plugin lifecycle and dictionary settings overlap | [R68](tasks/R68.md#ux50) | [J15](#j15) | Accepted | [Review](tasks/R68.md#acceptance-review) |

### UX46 subchecks

All seven belong to [R66](tasks/R66.md#ux46). Count UX46 once, after all seven have evidence.

| Subcheck | Scope | Status | Evidence |
|---|---|---|---|
| UX46a | Session learning | Verified | `test_learning_workbench_wire.py`, `test_learning_progress.py` and `test_session_settings_api.py` verify scoped cancellation and stale-update rejection. |
| UX46b | Maintenance | Verified | `test_language_maintenance.py` and `test_language_curation.py` cover disabled scheduling, report without writes and manual-entry protection. |
| UX46c | Expression selection | Verified | `test_expression_rerank_flow.py` verifies threshold filtering, an empty result and fallback after a failed rerank. |
| UX46d | Expression cluster display | Verified | `test_expression_usage.py` and `test_learning_attribution.py` verify single-variant selection and display grant revocation without losing shared retrieval. |
| UX46e | Index batches | Verified | `test_index_building.py` and `test_config_api.py` verify on-demand indexing with auto-build off and custom batch sizes after reload. |
| UX46f | Vision | Verified | `test_vision_flow.py`, `test_vision_selection.py`, `test_models_api.py` and `memory-settings.test.ts` distinguish zero attachments from missing active vision support. |
| UX46g | Profiles | Verified | `test_console_memory_profiles.py`, `test_console_people_profiles.py` and `test_people_history_runtime.py` cover preview, cancellation, application, undo and reply use after restart. |

## Decision register

| ID | Question | Affected packets, lead first | Status | Decision record |
|---|---|---|---|---|
| [DQ24](console-settings-questions.md#dq24) | How should users navigate settings? | [R57](tasks/R57.md), [R58](tasks/R58.md) | Approved B | D461 |
| [DQ25](console-settings-questions.md#dq25) | Should group moderation require separate authority? | [R54](tasks/R54.md), [R55](tasks/R55.md) | Approved B | D462 |
| [DQ26](console-settings-questions.md#dq26) | Which fields may ordinary reset change? | [R55](tasks/R55.md), [R59](tasks/R59.md), [R60](tasks/R60.md), [R61](tasks/R61.md) | Approved B | D463 |
| [DQ27](console-settings-questions.md#dq27) | Should deleting an owned Qzone post consume a publishing slot? | [R60](tasks/R60.md) | Approved B | D464 |
| [DQ28](console-settings-questions.md#dq28) | How should sticker review and registration interact? | [R56](tasks/R56.md) | Approved A | D465 |
| [DQ29](console-settings-questions.md#dq29) | May text repeat operate without sticker selection? | [R65](tasks/R65.md) | Approved B | D466 |
| [DQ30](console-settings-questions.md#dq30) | How should long-term retrieval be offered? | [R66](tasks/R66.md) | Approved B | D467 |
| [DQ31](console-settings-questions.md#dq31) | Should model error interception follow style cleanup? | [R65](tasks/R65.md) | Approved B | D468 |
| [DQ32](console-settings-questions.md#dq32) | When should changes be persisted? | [R59](tasks/R59.md), [R55](tasks/R55.md), [R66](tasks/R66.md), [R67](tasks/R67.md) | Approved C | D469 |
| [DQ33](console-settings-questions.md#dq33) | How should model use be disclosed and confirmed? | [R67](tasks/R67.md), [R66](tasks/R66.md) | Approved C | D470 |

## Shared checks

- [x] Inventory every visible field and its authorized destination. Verify old links and aliases, local Chinese labels and help text. Document any approved retirement.
- [x] Check keyboard, touch, pointer, screen reader descriptions, long labels, both themes and narrow screens. Reading help must not change a value. Keep authority, cost and irreversible effects visible.
- [x] Exercise invalid combinations, disabled dependencies, custom presets, old data, denied access, unknown runtime status, stale writes, cancellations, concurrent drafts and reset previews.
- [x] Compare draft, saved, running, reloaded and restarted fixture states. Distinguish device-local, server-wide and session settings. Preserve prior D432, D444, D446 and D455–D460 behavior unless a decision explicitly amends it.
- [x] Use synthetic data and offline fakes. No real model, personal data, live QQ, unapproved external requests or running launcher. Compare calls, reads and response timing on equivalent paths. No per-field polling or added chat model calls for ordinary settings help.
- [x] Record focused UI and owning-subsystem evidence, generated contract checks when applicable, integrated console verification and D77 feedback. Keep real-user observations separate from automated review.

## Joint checks

These J numbers are local to Round 5. Record the fixture, expected and observed behavior, revision and reviewer under the relevant heading.

### J01

[R54](tasks/R54.md) · QQ moderation and owner grants

Authorize one group, revoke its live role, then remove one of two owner grant sources. Both the tool list and the delivery path must match the resulting authority.

Verified · [R54](tasks/R54.md#acceptance-review) · Migration 0030 starts all groups off. Inspected discovery, role checks, scoped snapshots and the last dispatch guard. The native replay denies execution on role loss and omits the tools after revocation. Session tests cover a stale grant, a second group and reopen. Link tests bind confirmation to its preview and retain independent D455 sources. The main session reran 170 migration, owner and busy-group cases and 182 combined grant, action, timeline and reset cases. Both selections passed. The ordinary disabled path skips live administrator lookup. An enabled group checks the current platform role. A kick alone cannot set the re-entry rejection flag.

### J02

[R55](tasks/R55.md) · Reset scope and data retention

Preview a restricted site with two dirty forms and a lower storage target. Cancel once, then change the baseline and verify stale confirmation cannot widen the operation.

Verified · [R55](tasks/R55.md#acceptance-review) · Reviewed the actual reset filter and the snapshot check inside the file edit. Returned for protection of vision and profile context and strict validation of retention values. The J02 API cases preserve friend restrictions, disabled posting, budgets, privacy choices, unrelated overrides and retention across reload. Changed scope, stale state or a bad password cannot write. The preview component covers two dirty editors. The implementer passed 186 backend cases and 14 focused UI tests. The main combined 182-case run passed after correction.

### J03

[R56](tasks/R56.md) · Sticker integrity and recoverable learning records

Round-trip a manually tagged sticker through approval, loss of eligibility, removal and recovery with a full catalog. Keep eligibility and content independently verifiable.

Verified · [R56](tasks/R56.md#acceptance-review) · The manual ban and full catalog case reopens an unreviewed ban, checks separate approval, rejection and occupancy, rejects implicit unban and preserves both manual tags through restore. The QQ send test rechecks an asset after preparation. Reviewed partial patches and all three recovery requests. The main five-file selection passed 70 cases. Returned an incorrect availability label after media failure. The revised component uses existing media errors and passed 14 focused UI tests. The preview card and batch menu keep separate approval and ban actions. A ban releases the registration slot without changing the review or tags. Approval cannot release the ban.

### J04

[R57](tasks/R57.md) · Settings navigation and discovery

Search legacy terms and natural Chinese aliases from a narrow viewport, follow an advanced result, return to the original section and verify values and unsaved work.

Verified · [R57](tasks/R57.md#acceptance-review) · Verified the destination filter, alias resolution and independent QQ editor. The intermediate field census after simplification was 103 ordinary, 225 advanced and 34 read-only. The legacy style error key maps to its replacement and planned text repeat adds one key. Main browser selection passed 36 cases including advanced search, settings and QQ routes. The final census confirms that distribution. `test_runtime_inventory_search_and_legacy_links` visits all nine tabs and the QQ editor, checks each field exactly once, resolves the old guard flag and reports an unknown destination. A separate 375 px touch run followed `memory.heuristic_fact_max_results` to the advanced `memory.heuristic_max_results` field. Returning to basics preserved an invalid value of 49 and its error.

### J05

[R58](tasks/R58.md) · Shared help, value editors and prerequisites

Read help for a disabled switch without editing. Create an invalid draft, change its parent, and recover without losing a previous custom value. Compare front-end and server validation.

Verified · [R58](tasks/R58.md#acceptance-review) · Reviewed the independent help action, prerequisite reasons, per-field discard and structured parsers. The first two widths attempted focus before the entry transition allowed interaction. The corrected tests wait for real keyboard focus, then verify Escape, focus return, both themes and zero writes at 375 and 1280 px. Both passed in the main temporary build. Additional Chromium touch input at 375 × 820 opened and closed help in both themes, returned focus, preserved the disabled control and left the file byte-identical. No horizontal overflow or write occurred.

### J06

[R59](tasks/R59.md) · Drafts, activation and session editing

With a slow save in one section, edit a sibling section and navigate away. Compare persisted values, draft counts, receipt ownership and reload state.

Verified · [R59](tasks/R59.md#acceptance-review) · Reviewed per-editor drafts, coalescing, original-value guards, independent note and settings receipts, history and undo. Returned the early flush of an unrelated numeric input and updated old draft-based browser expectations. J06 exercises a delayed write, edits during the request, failure and recovery. Main 36-case browser selection and 465 UI cases passed. A note created by autosave continues on the returned row. The final review found an outstanding 500 ms write while the discard or restore dialog was open. The shared editor now suspends the timer. The browser waits past the deadline, cancels and recovers the original input. Failed notes remain protected on navigation.

### J07

[R60](tasks/R60.md) · Qzone permissions, pacing and status

Simulate a restricted feed, a disabled service and a successful post at the daily limit. Compare the status explanation and the permitted next action with the ledger.

Verified · [R60](tasks/R60.md#acceptance-review) · Reviewed the independent 60-second deletion interval and the incremental account receipt view. Returned the blocked lobby route with browsing disabled. The revised navigation and idle replay tests enter with deletion alone, verify only eligible tools and remove the entry after success. J07 covers quotas, cooldown, restart and rollover. The main six-file run including session settings passed 165 cases. Qzone status passed three component cases. The grouped editor shipped with the shared settings surface. Read and write authority are independent. Deletion requires a confirmed post on that account and cannot refund or spend a posting slot. Both use the same clock and confirmed receipts.

### J08

[R61](tasks/R61.md) · Session permissions, usage limits and Web protection

Mute an eligible QQ session without changing learning permission. Exhaust one fake organ bucket while another remains available and verify the UI never presents it as global exhaustion.

Verified · [R61](tasks/R61.md#acceptance-review) · Checked the QQ-specific silence explanation, link to learning, per-organ limits, separate test budget, per-source login rule and zero-value descriptions. The implementer passed 549 focused cases and three browser checks. J08 also used the main usage, authorization and initiative selection. Existing monthly and concurrency gates remain effective when the runaway guard is off. `test_config.py` also checks the protection thresholds. Zero and unlimited retain their distinct parameter-specific meanings.

### J09

[R62](tasks/R62.md) · Reply timing, attention, review and tool limits

Trace consecutive arrivals across debouncing, an in-flight plan, review, split delivery and priority overflow. Confirm unchanged call counts and delivery timing for equivalent settings.

Verified · [R62](tasks/R62.md#acceptance-review) · Checked the ordinary, streaming and interruptible projections, retained custom count, use of the veto window, escalation limits and local timing illustration. The timing reference starts when the first result is ready. J09 uses busy-group, priority, review, outbox and planning fixtures. The implementer passed 160 focused cases. The main 288-case combined run covered attention, delivery, timing, usage, initiative and mood. `test_planning_flow.py` exercises the veto window at 29.999, 30 and 30.001 seconds and the final escalation boundary. No extra veto is accepted on the last round.

### J10

[R63](tasks/R63.md) · Proactive behavior, exploration, agenda and time zones

Use a remote-browser fixture with a different zone from the host. Select a named city, save, reread, restart the fixture, verify budget rollover, restore host mode and compare distinct private and group windows.

Verified · [R63](tasks/R63.md#acceptance-review) · Reviewed host time zone enumeration, existing zone retention, empty selection, restart semantics and calendar boundaries. A remote browser set to New York selected Shanghai by keyboard without typing a zone. The initial synthetic key sequence was corrected to operate the actual dropdown. Reload and host restore passed with both help widths. Initiative, eligibility, exploration and agenda checks passed in the 274-case implementer run. The time zone list comes from the host. The browser never needs a hand-entered IANA name. The UI distinguishes restart from a saved choice.

### J11

[R64](tasks/R64.md) · Body, mood and usage context

Vary allowance, feedback and hormone settings independently using a fake clock. Verify reserve messaging and mood recovery across a boundary and simulated restart.

Verified · [R64](tasks/R64.md#acceptance-review) · Inspected the three nullable energy fields copied from the current reading, the pending-value overlay and the distinction between unlimited, zero and missing data. J11 covers energy regulation, feedback, empathic eligibility, coupling and mood decay. The implementer passed 251 focused cases and nine UI checks. The main 214-case selection included live overview projection and mood. Follow-up `test_config_api.py` checks that the live roleplay flag comes from runtime even when the file differs, with a denied write. `body-settings.test.tsx` covers the corresponding inactive state.

### J12

[R65](tasks/R65.md) · Speaking rules, typo controls and sticker interactions

Compare casual and bound contexts with cleanup disabled, an upstream error and a repeatable group text while sticker selection is disabled. Confirm each outcome follows its own approved gate.

Verified · [R65](tasks/R65.md#acceptance-review) · Reviewed both error checks, mixed-content rejection, different planned and native repetition paths and handling of legacy parents on save and reset. J12 covers blocked error text with cleanup disabled and short text with image selection disabled. The main eight-file run passed 607 of 608 initially. The missing heartbeat example for the new key was added, old style and QQ examples were corrected and the failing default check passed on rerun. The UI shipped with the shared controls. The integrated settings panel keeps the legacy search alias. The new error gate and text repeat setting have explicit configuration examples.

### J13

[R66](tasks/R66.md) · Memory, learning, people and daily review

Trace a synthetic attributed candidate from preview to import, cluster display and subsequent use. Check muted learning, a disabled diary with growth enabled and an affected special contact. Record UX46a–g independently.

Verified · [R66](tasks/R66.md#acceptance-review) · Checked the paired retrieval and cleanup fields, partial overrides, activity signals, scope checks and lock conflicts. `test_speaker_profile_recall.py` compares actual index reads for ordinary messages, personal cues, mixed senders and disabled lookup. `test_learning_attribution.py` imports approved expression and jargon candidates with and without a source, rejects duplicates and exercises a display grant and revocation while shared recall remains usable. Two initial fixture failures were corrected to use an identified speaker and an approved entry. The main 593-case rerun passed. The implementer passed 427 consumer tests plus the overlapping UX46 selection and 18 final browser cases including lock recovery and learning undo. See the seven rows in the tracker for scope-specific evidence.

### J14

[R67](tasks/R67.md) · Model assignments, credentials and call disclosures

Compare address reachability, a denied probe and multi-capability fake responses. Disable the last usable route and verify downstream labels, key status and recovery without changing other assignments.

Verified · [R67](tasks/R67.md#acceptance-review) · Reviewed the saved target comparison, non-billable display of capability names, usage gate and charge disclosure. `test_models_api.py` and `test_model_reranker_api.py` cover saved and changed targets, full and single-step requests and failed checks. `test_console_models_candidate.py` covers route loss, a reachability-only result, independent key receipts, duplicate suppression, pausing and retry. Returned a stale key list after cancelling a provider edit. The corrected two-width flow keeps the new key available and releases the cancelled reference. The implementer passed 257 backend tests, 17 model browser cases and three final receipt cases. The main 593-case selection passed.

### J15

[R68](tasks/R68.md) · Prompt templates, plugins and integrated review

Compare synthetic preview, real request history labels, closing an extension, disabling a plugin, changed package trust and local-only lookup. Record each joint check separately and return defects to their owners.

Verified · [R68](tasks/R68.md#acceptance-review) · Reviewed prompt scene sources, conditional context and separation from monitor history. `test_console_prompts.py` and `test_prompt_api.py` cover synthetic preview, accessible labels, Escape and restore cancellation. `test_console_plugin_snapshot_browser.py` closes and reopens a still-enabled package, then changes its contents and verifies that a new confirmation is required. `test_chat_capabilities.py` and the catalog replay cover QQ owner and upstream requirements without a model call. The implementer passed 23 template cases, six plugin and CLI cases, 77 capability and package cases, four command replays and 54 focused UI cases. The main build passed 484 UI cases.

## Integrated review

**D77 approved for 15 tasks, 50 findings and 15 joint checks.** The final selections passed 1,320 pytest cases and 484 Vitest cases. Live observation is pending.

The main session reviewed and integrated R54–R68 on 2026-12-20. The design baseline is `97e31f056`, the final source revision is `5e24b4e51` and the verified console package is `937b4940c`. Use the integrated version for deployment. Two early snapshots, `129877ea6` and `946634d7f`, include the caller for the planned repeat image option before its matching definition in `7cf20df7f`. Do not use those two snapshots as standalone releases.

### Scope and evidence

- The field inventory at `2c10bac7d` had 361 entries. The final inventory has 362, with 103 ordinary, 225 advanced and 34 read-only. The former style error field has a replacement and a search alias. A distinct text repeat key accounts for the additional field. Presets retain the underlying values and the console locates each visible field once across the nine destinations and QQ editor.
- Joint scenarios above combine focused component, browser and consumer checks. They use synthetic fixtures, temporary homes, fake clocks, scripted organs and local or mocked transports. No launcher restart, production account, personal data, remote inference or paid operation was involved.
- The main review returned stale reset previews, eligibility and missing-media labels, the deletion-only lobby route, activation wording and timers, credential receipts, and obsolete fixture assumptions for correction. Changes and rechecks are recorded in each packet. The ten policy answers and the time zone addition have no remaining design dependency.

### Reproduction

- From the repository root use the development Python environment with UTF-8 enabled. Collect the changed `tests/**/test_*.py` paths from `git diff --name-only 2c10bac7d 937b4940c -- tests`. Run the 33 paths without `test_console` or `browser` using `python -m pytest -q`. The final selection passed 1,183 tests in 421.08 seconds, including the two corrected R66 fixtures.
- `uv run --offline python scripts/build_console.py` and the independent `--check` each passed TypeScript, UI checks and 484 Vitest tests across 91 files. The clean rebuild matched all 154 release files. The manifest is tracked with them.
- Set `AUREUS_CONSOLE_BUNDLE`, `AUREUS_SETTINGS_TEST_BUNDLE` and `AUREUS_PLUGIN_TEST_CONSOLE` to the absolute `aureus/web/static/console` directory. Run `python -m pytest -p tests.web.settings_console_target -q` on the remaining 15 paths and nine adjacent files in `tests/web` with the following names. All 137 cases passed in 404.38 seconds, including the plugin checks.
  - `test_console_behavior_audit.py`, `test_console_button_depth.py`, `test_console_layout.py`, `test_console_memory_home.py`, `test_console_navigation_motion.py`, `test_console_theme_packs_browser.py`, `test_live_console_events.py`, `test_console_learning_emoji.py`, `test_console_learning_expression.py`.
- Focused counts in the packet reviews overlap these checks. The separate narrow touch exercise used trusted Chromium events on the released UI with a disposable server. The keyboard and screen reader checks inspect focus and accessible descriptions. Hardware and assistive-device observation remain with the maintainer.
- Ruff checks, formatting and Pyright passed for the 97 changed Python files. All 11 import contracts held. Run `scripts/export_openapi.py --check`, `scripts/export_handbook.py --check` and `scripts/check_docs_hygiene.py` with the same Python environment. All passed. New document file links resolve and D461–D470 retain CRLF.
- The repository-wide `scripts/check_backend_guardrails.py` still fails. Scanning the archived baseline and final source against the same thresholds produced 21 violations with identical keys. Four overlong files grew. `channels/qq.py` grew by 2 lines, `heartbeat/heartbeat_navigation.py` by 3, `heartbeat/conversation_planning.py` by 11 and `heartbeat/planner_tool_catalog.py` by 15. This comparison supersedes the previous handoff count of 20 for the current baseline. No threshold was relaxed. The full repository suite was outside the focused verification.

### Timing comparison

The busy-group replay in `tests/heartbeat/test_busy_group_debounce.py` submits 100 synthetic messages. The measured flow includes setup, a warm-up conversation, the burst, delivery and shutdown. An initial run under concurrent browser load was noisy. The main session interleaved baseline A (`2c10bac7d`) with candidate B (working source during integration after `2d5b10c69`) in ABBA BAAB order. Each process ran one discarded warm-up and four recorded runs with fresh data.

| Variant | Runs | Median ms | Maximum ms | SELECT or WITH per run | Planning / reply calls per run |
|---|---:|---:|---:|---:|---|
| Baseline | 16 | 1147.4 | 2210.8 | 434 | 2 / 2 |
| Candidate | 16 | 1072.3 | 1558.9 | 434 | 2 / 2 |

This replay shows no additional reads or organ calls on its ordinary path. It cannot predict live latency or establish a speedup. Authorized QQ groups can incur a current role lookup. Default-off groups skip it.

## Maintainer follow-up

[Decisions D471–D473](10-decisions.md#d471--manual-sticker-registration-and-setting-tooltips-2026-12-20) supersede the original presentation and time-zone choices above. The acceptance baseline is `2626e1955`.

- R56 (`b105385f6`) separates incoming semantics from outgoing eligibility. Repeated receipt and reload leave a newly recognized sticker unregistered. An exact note can supply meaning before registration. A similar match or old note still requires registration. The counted toolbar selector, manual checkmark and ban cross use separate actions. A blocked registration never clears the ban or overwrites a prior review.
- R66 (`f2e87f905`) drops the two auxiliary memory panels without mounting their data requests. R67 and R66 (`51f68250d`) restore compact model and persona views. R68 (`ff52ef74d`) removes instructions above the prompt editor and shortens repeated guidance in platform, learning, profile, organ and plugin views. Model names expand diagnostics. Active probe progress, cost warnings and owner confirmations remain available.
- R58 and R63 (`d79a55f8`) restore setting-name tooltips, align controls and list 40 fixed UTC offsets in numeric order. Restoring defaults returns to host time. Existing regional zones retain their own seasonal rules until changed. Both keyboard and touch can inspect help without writing configuration.
- The main session ran 780 distinct backend tests in three selections (198, 42 and 540). The browser runs passed 114 cases across 23 files. The old reset fixture selected a removed empty option. The correction exercises fixed-offset selection and a separate reset while a different field still has a draft. All 34 changed Python files passed Ruff, formatting and Pyright. All 11 import contracts held. OpenAPI, handbook and documentation checks passed. No personal content or external service was used.
- D77 approved at `ec45767f` with package `ea5c8137b`. The narrow sticker label was clipped on the first pass. After shortening it, a 375 px browser displayed the full status. Eight affected browser cases passed again. The final independent build passed 484 Vitest cases, type and UI checks and matched all 154 release files. The host served both runtime asset URLs referenced by Vite. Live observation remains separate.

## Maintainer observation

Live observation remains pending. Restart the root `Aureus.exe` once and use disposable examples.

- Search an old field name, inspect disabled help, change a harmless value, undo and reopen. Check that an invalid draft survives navigation. Select a fixed UTC offset, or restore the host default. Existing named zones retain their original rules.
- Inspect group management with default-off grants and the reset preview. Cancel without granting access. Review a sample sticker and check that approval cannot clear a ban or remove manual tags.
- Check the retrieval mode, active models and expected charges without starting a paid operation. Compare saved and active indicators after restart. Report any labels that still require knowledge of the underlying flags.
