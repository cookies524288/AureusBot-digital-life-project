# Round 5 · Console settings and usability audit

[Repair tracker](console-settings-tracker.md) · [Approved decisions](console-settings-questions.md) · [Phase 3](08-roadmap.md#L350) · [Handoff](handoff.md)

## Scope

Static review of local main at `2c10bac7d`. The review followed labels, metadata, defaults, validation, saved values and consumers across the console. Three parallel reviews covered behavior, learning and platform controls. The main review checked shared components, models, prompts, plugins and interactions across pages. No application, tests, external service, personal profile, private record or real model was used. Scenarios below describe proposed acceptance work. Touch behavior and user comprehension require later observation.

The main issue is how much internal knowledge a user needs to predict an outcome. Prioritize authority, data loss, public actions and cost. Separate UI consolidation from behavioral changes. Retain the D432 shared-memory design and the [Round 4 contracts](frontend-backend-consistency-questions.md) until explicitly superseded.

**50 findings across 15 tasks** — 4 P0, 28 P1 and 18 P2. The original summary reported 4, 23 and 23. This register counts the original item labels without changing an ID or severity. P0 covers major unintended actions, P1 covers incorrect expectations, loss of function or unexpected cost, and P2 covers simplification and clarity. The seven UX46 subchecks belong to one finding.

**Confirmed follow-up** — [UX36](#ux36) in [R63](tasks/R63.md) includes a time zone dropdown. Selecting a location must never require typing an IANA identifier. This is a maintainer requirement separate from [DQ24–DQ33](console-settings-questions.md). D461–D470 now supersede the original recommendations below.

## Inventory

The [configuration reference](handbook/config.md), [metadata](../aureus/common/config_meta.py), [service filters](../aureus/web/config_files.py#L86), [form selection](../frontend/aureus-console/src/routes/config/config-data.ts#L54) and [section list](../frontend/aureus-console/src/routes/config/fields.ts) define the count. Count fields once by display tab. Exclude nested rule members, retired aliases and controls outside this schema such as providers, grants, profiles, plugins and appearance.

| Population | Count |
|---|---:|
| Runtime fields | 443 |
| Hidden, including hidden read-only entries | 82 |
| Visible in the two settings surfaces | 361 |
| Editable, including the endpoint without default restore | 327 |
| Visible read-only | 34 |
| Editable numeric / Boolean | 196 / 112 |
| Fields declaring a direct Boolean dependency | 12 |
| Display sections including QQ | 30 |

| Display area | Visible fields | Main issue |
|---|---:|---|
| Heartbeat and replies | 78 | No internal grouping |
| Body | 35 | Thresholds mixed with everyday behavior |
| QQ and Qzone | 32 | Permissions, actions and deployment |
| Stickers and group play | 27 | Multiple selection and sending paths |
| Hormones | 21 | 16 read-only constants |
| Memory | 17 | Retrieval modes and indexing |
| Proactive contact | 15 | Audiences, pacing and replies |
| Chinese typos | 15 | Internal corrections and weights |
| People | 13 | Per-event adjustments |
| Exploration | 10 | Missing prerequisites |
| Language learning | 10 | Model and maintenance policies |
| Other 19 sections | 88 | Includes common, timing and diagnostics |

## Proposed navigation

The nine destinations and approximately 80–110 everyday controls are design targets for DQ24. That would reduce the initial visible count by roughly 70–78 percent. Verify the mapping before setting a target. No reduction in available functionality or advanced overrides is implied.

| Destination | Everyday choices |
|---|---|
| Basics | Appearance, fonts, time and sleep, data retention |
| Chat and replies | Consecutive arrivals, delivery pace, speech rules, style and typos |
| Autonomous behavior | Contact audiences, attention, exploration, reminders and commitments |
| Memory and learning | Recall, language, people, reflection, diary and persona growth |
| Body and emotion | Energy, fatigue, stress, boredom, empathy and expression |
| Images and stickers | Vision, collection, sending and group play |
| Platforms and permissions | Owners, QQ connection, interaction, moderation, Qzone and Web access |
| Models and usage | Function assignments, providers, keys, limits and protections |
| Advanced | Internal parameters, templates, background work, diagnostics and maintenance |

### What to remove, combine or move

- Remove the editable recognition state, obsolete organ-selection claims, duplicate site reset on QQ and raw session-key entry from normal workflows. Keep technical paths and read-only facts available through details. Where only one provider exists, preserve the explicit ability to leave it unused.
- Combine waiting and interruption guidance, segment pacing, style and short replies, emotional prerequisites, energy and budget context, exploration and sharing, daily review timing, contact audiences, retrieval modes, maintenance strategies and sticker eligibility. Provide a single destination for model setup and preserve specialized editors.
- Move polling, shutdown waits, tool budgets, review escalation, timing coefficients, emotion weights, per-event affinity, samples, recall candidate counts, ranking scores, index batches, image limits, correction weights, background scoring, diagnostic queues and protocol extras to advanced controls. Preserve independent off switches where behavior differs.
- Keep separate permissions for sensitive actions. Never collapse source-specific grants, private and group response windows, upload versus viewing rights, local history versus derived memory, or model declarations versus actual availability.
- Keep the existing strengths of [text memory removal](../frontend/aureus-console/src/routes/memory/text.tsx#L187) and [query tuning](../frontend/aureus-console/src/routes/memory/recall-tuning.tsx#L164). Both explain the affected scope near the action.

## Help and interaction standard

Use a plain Chinese behavior name, one visible sentence about impact and an independent help control for prerequisites, exceptions and examples. Cost, authority, irreversible changes and public posting always remain visible. Explain what changes when increasing a number or switching off. Show scope, effective timing, units and recovery. Avoid repeating the title as the hint. The following Chinese strings are proposed UI copy.

| Topic | Visible copy | Additional help |
|---|---|---|
| Consecutive messages | 等待连续来信。对方连发几条消息时，稍等片刻再一起回复。 | 等得越久，越容易听完对方的话，回复也会稍慢。被点名时会缩短等待。群聊和私聊共用此设置。 |
| Forgetting | 记忆淡忘速度。越久没想起的记忆，越不容易被主动想起。 | 淡忘不会直接删除记忆。启用强化后，经常想起的内容可以保留更久。 |
| Reflection | 空闲时回顾自己的经历。反思可能调用模型。 | 白天和晚上都可以进行。没有新经历时不会重复反思，仍受每日次数和最短间隔限制。 |
| Expression clusters | 按表达方式簇召回。相似用法放在一起，每个相关簇随机选一种说法。 | 关闭后仍可按单条使用已学表达。展示授权只影响簇详情。 |
| Hormones | 短期情绪反应。近期经历可能影响说话语气和行为。 | 关闭后停止产生新的激素影响，已经形成的心情变化会逐渐消退。 |
| Learning | 从此聊天学习表达方式和黑话。关闭后停止学习新内容。 | 已经学到的表达仍可用于回复。要停止使用某条表达，请到学习页面停用它。 |
| Model probe | 测试模型能力。会发送测试请求，可能产生费用。 | 根据已声明的能力，可能分别测试文字、图片、工具调用和多个思考等级。 |
| Time zone | 时区。可选择城市或跟随运行 Aureus 的电脑。 | 决定本地时间和额度换日时间。换日时间与夜间作息分别设置。 |

## Findings

Each source range refers to the baseline. Confirm current callers before implementation. The acceptance scenarios describe expected outcomes subject to the linked decisions in each task. Where policy changes, update the conditional scenarios before implementation.

## Authority and data risks

### UX01

**P0 · QQ chat actions also expose moderation** · [R54](tasks/R54.md)

The default description mentions faces, reactions, pokes and recall. In an authorized group an admin-capable account can also expose mute, unmute and kick, including rejecting re-entry. Native tools also cover original images, profile likes and opening private chats. Execution checks live roles under D431. The UI omits this authority.

**Proposed change** — List all capabilities. Propose a separate per-group moderation grant, off by default, with explicit migration under DQ25.

**Source trail** — [common/config_platform.py 353-362](../aureus/common/config_platform.py#L353) · [core/runtime.py 728](../aureus/core/runtime.py#L728) · [heartbeat/conversation_planning.py 502-558](../aureus/heartbeat/conversation_planning.py#L502) · [heartbeat/planner_tool_catalog.py 885-898](../aureus/heartbeat/planner_tool_catalog.py#L885) · [heartbeat/qq_native_tools.py 142-167](../aureus/heartbeat/qq_native_tools.py#L142) · [channels/qq.py 1013-1057](../aureus/channels/qq.py#L1013)

**Acceptance** — Compare an ordinary account, an admin in two groups, and loss of admin status mid-action. Under the proposed policy ordinary interaction alone exposes and executes no moderation. Only the granted group qualifies and role loss still denies execution.

### UX02

**P0 · A global reset can broaden permissions and remove limits** · [R55](tasks/R55.md)

Both settings surfaces offer a password-confirmed site reset. The dialog lists categories but omits the actual diff. Clearing overrides can restore unlimited monthly tokens, QQ actions, Qzone posting and commenting, and an unrestricted friend filter where platform prerequisites hold. It also clears drafts and resets this browser’s font.

**Proposed change** — Remove the global reset shortcut from QQ. Separate local appearance, section resets and site maintenance. Preview changed values and discarded drafts. Decide protected defaults under DQ26.

**Source trail** — [routes/config/settings.tsx 237-257,411,424-427,595-607](../frontend/aureus-console/src/routes/config/settings.tsx#L237) · [web/config_files.py 202-207,733-747](../aureus/web/config_files.py#L202) · [common/config_operation.py 22-27](../aureus/common/config_operation.py#L22) · [common/config_platform.py 143-178,234-239,353-362](../aureus/common/config_platform.py#L143)

**Acceptance** — Start with a capped budget, restricted friends, posting off and both editors dirty. Preview names each change and its timing. Cancel, stale preview or wrong password changes nothing. Confirm applies only the reviewed scope, preserving credentials and bindings.

### UX03

**P0 · Selecting pending recognition can erase sticker tags** · [R56](tasks/R56.md)

Changing an existing sticker to unknown sends an empty emotion string and removes registration. The API parses an empty tag list. A retained description makes the next read report known again, concealing the loss.

**Proposed change** — Make recognition a derived readout. Separate explicit edits, sending eligibility and any deliberate re-recognition. Warn before replacing manual work.

**Source trail** — [routes/learning/emoji/emoji-view.tsx 236-240](../frontend/aureus-console/src/routes/learning/emoji/emoji-view.tsx#L236) · [routes/learning/emoji/emoji-data.ts 218-226](../frontend/aureus-console/src/routes/learning/emoji/emoji-data.ts#L218) · [web/learning_workbench_api.py 907-926](../aureus/web/learning_workbench_api.py#L907) · [web/learning_workbench_service.py 546-553](../aureus/web/learning_workbench_service.py#L546)

**Acceptance** — Load a described, registered sticker with two tags. Change eligibility, review and registration independently, then reread. Untouched tags and description survive single and bulk actions. Explicit edits still persist and a failed write leaves the editor recoverable.

### UX04

**P0 · QQ verification grants owner authority** · [R54](tasks/R54.md)

The final button says “confirmed sent”. Successful verification creates a verified owner grant. Eligible imported contact history can be reassigned, while legacy re-verification preserves its historical attribution. People implies verification is the sole route despite manual grants.

**Proposed change** — Use a shared owner account destination from QQ, People and Persona. Name the grant in the action and show the account, applicable transfer and revocation route before confirmation.

**Source trail** — [routes/config/settings.tsx 567-577](../frontend/aureus-console/src/routes/config/settings.tsx#L567) · [routes/people/people-view.tsx 123-128](../frontend/aureus-console/src/routes/people/people-view.tsx#L123) · [routes/persona/persona-editors.tsx 54-75,102-105](../frontend/aureus-console/src/routes/persona/persona-editors.tsx#L54) · [people/account_link.py 79-96](../aureus/people/account_link.py#L79) · [people/account_ownership.py 281-318](../aureus/people/account_ownership.py#L281)

**Acceptance** — Cover a new account, an imported contact, a legacy link and concurrent manual and verified grants. Explain each effect before writing. Cancellation or changed ownership grants nothing. Removing one source preserves the other under D455.

## Shared settings

### UX05

**P1 · Internal subsystem names dominate navigation** · [R57](tasks/R57.md)

The console groups controls by subsystem. Heartbeat and replies has 78 fields and Body has 35 with no internal group metadata. Changing one behavior can require multiple sections.

**Proposed change** — Organize around user goals, keeping one authoritative editor per setting. See the proposed nine destinations and DQ24.

**Source trail** — [routes/config/fields.ts 1-39](../frontend/aureus-console/src/routes/config/fields.ts#L1) · [routes/config/config-data.ts 54-104](../frontend/aureus-console/src/routes/config/config-data.ts#L54) · [routes/config/settings.tsx 442-462,526-529](../frontend/aureus-console/src/routes/config/settings.tsx#L442)

**Acceptance** — Map every baseline field to its destination, advanced area, diagnostic view or justified retirement. A maintainer can locate response speed, proactive contact and sticker frequency without knowing subsystem names. Opening the new layout writes nothing.

### UX06

**P1 · Help is hidden behind interactive labels** · [R58](tasks/R58.md)

Descriptions exist but CSS hides inline hints. Hover and focus target labels linked to controls. On touch an attempt to read help may toggle a switch. The review window hint supplies only the unit.

**Proposed change** — Use a separate accessible help trigger. Keep consequences visible and put conditions, examples and exceptions in plain Chinese help.

**Source trail** — [routes/config/settings.tsx 29-45,327-387](../frontend/aureus-console/src/routes/config/settings.tsx#L29) · [routes/config/settings.css 145-155,229-235](../frontend/aureus-console/src/routes/config/settings.css#L145) · [ui/Switch.tsx 8-13](../frontend/aureus-console/src/ui/Switch.tsx#L8) · [common/config_heartbeat.py 554-562](../aureus/common/config_heartbeat.py#L554)

**Acceptance** — Pointer, keyboard and touch can open and dismiss help without changing a value, creating a draft or submitting a form. Disabled controls retain an accessible explanation. Verify focus return, narrow layouts and long text in both themes.

### UX07

**P1 · Configured and effective availability diverge** · [R58](tasks/R58.md)

Only 12 visible fields declare a direct Boolean dependency. Missing models, empty allowances and multiple prerequisites require richer explanations. An invalid child draft can still block Save after its parent disables the control.

**Proposed change** — Expose configured, pending restart, active and unavailable states with a reason and a route to the prerequisite. Preserve dormant values. Give a direct way to resolve blocked drafts.

**Source trail** — [common/config_meta.py 11-60](../aureus/common/config_meta.py#L11) · [routes/config/config-data.ts 54-84](../frontend/aureus-console/src/routes/config/config-data.ts#L54) · [routes/config/settings.tsx 154-178,303-324](../frontend/aureus-console/src/routes/config/settings.tsx#L154) · [common/config_heartbeat_planning.py 21-68](../aureus/common/config_heartbeat_planning.py#L21)

**Acceptance** — Exercise disabled parent, pending activation, missing model and unknown status. Enter an invalid child then turn off the parent. No hidden error traps the user or silently writes a substitute. Re-enabling restores valid custom settings.

### UX08

**P1 · Routine settings require JSON** · [R58](tasks/R58.md)

Six editable structures use a raw text area. They cover policy error patterns, replacement rules, session bindings, speech groups, protected characters and Qzone friend accounts. Native reaction IDs already use a separate parser.

**Proposed change** — Provide list, rule and conversation controls, with raw formats confined to advanced use. R60 and R65 own domain-specific validation and copy.

**Source trail** — [routes/config/settings.tsx 47-55](../frontend/aureus-console/src/routes/config/settings.tsx#L47) · [routes/config/config-data.ts 123-153](../frontend/aureus-console/src/routes/config/config-data.ts#L123) · [web/config_files.py 139-150](../aureus/web/config_files.py#L139) · [common/config_speech.py 38-139](../aureus/common/config_speech.py#L38) · [common/config_platform.py 234-239](../aureus/common/config_platform.py#L234)

**Acceptance** — Create, edit, reorder where meaningful and remove entries without JSON. Existing escaped patterns, disabled rules, session IDs, special scopes and string account IDs round-trip. Reject invalid entries next to the affected row.

### UX09

**P1 · Restore, autosave and draft semantics conflict** · [R59](tasks/R59.md)

Runtime edits accumulate until Save. Single-field restore writes immediately and cannot be undone by Discard. Font and density persist locally, theme packs use the service, organ changes and learning toggles submit immediately.

**Proposed change** — Define an explicit save model under DQ32. Distinguish local previews, persisted actions and restart requirements. Propose staging ordinary restores with edits.

**Source trail** — [routes/config/settings.tsx 161-257](../frontend/aureus-console/src/routes/config/settings.tsx#L161) · [routes/config/AppearancePanel.tsx 39-84](../frontend/aureus-console/src/routes/config/AppearancePanel.tsx#L39) · [lib/density.ts 32-48](../frontend/aureus-console/src/lib/density.ts#L32) · [lib/theme-pack.ts 23-24](../frontend/aureus-console/src/lib/theme-pack.ts#L23) · [routes/organs/index.tsx 53-66,122,170-197](../frontend/aureus-console/src/routes/organs/index.tsx#L53) · [routes/learning/learning-scope.tsx 50-59](../frontend/aureus-console/src/routes/learning/learning-scope.tsx#L50)

**Acceptance** — Edit two fields, reset one, discard and reopen. Persist only explicitly authorized changes. Compare settings, appearance, organ order and learning controls. Verify pending values survive reload and activation receipts remain accurate after restart.

### UX10

**P2 · Settings search excludes other editors** · [R57](tasks/R57.md)

The full form filters out QQ and Qzone. The inbox advertises right click or long press for platform settings. Search matches field text and keys but misses many user phrases, aliases and dedicated pages.

**Proposed change** — Index authorized destinations and old names locally. Link directly to the actual editor and expose a visible platform settings button. Distinguish unknown links from moved settings.

**Source trail** — [routes/config/config-data.ts 54-61,106-122](../frontend/aureus-console/src/routes/config/config-data.ts#L54) · [routes/config/settings.tsx 126-153,419](../frontend/aureus-console/src/routes/config/settings.tsx#L126) · [routes/inbox/InboxCatalog.tsx 131-162](../frontend/aureus-console/src/routes/inbox/InboxCatalog.tsx#L131)

**Acceptance** — Search for posting a status, poking, sticker reactions, owner accounts and time zones using Chinese terms and legacy keys. Each opens the right section and focused control, including collapsed advanced results. No access is gained via search.

### UX11

**P1 · Zero, blank and negative values encode conflicting meanings** · [R58](tasks/R58.md)

Zero can remove a queue limit, stop attachments or disable residence. Zero idle wait means no wait. Qzone browsing uses zero for forbidden and minus one for unlimited. Blank monthly allowance is unlimited. Generic bounds miss the forbidden interval between zero and 30 seconds for two time controls.

**Proposed change** — Offer named modes and explicit units, show percentages and friendly durations, and surface constraints before submission. Keep exact stored units and distinguish zero from null.

**Source trail** — [routes/config/config-data.ts 124-170](../frontend/aureus-console/src/routes/config/config-data.ts#L124) · [common/config_heartbeat.py 787-800](../aureus/common/config_heartbeat.py#L787) · [common/config_platform.py 102-135,211-233](../aureus/common/config_platform.py#L102) · [common/config_operation.py 20-27](../aureus/common/config_operation.py#L20) · [common/config_memory.py 21-36](../aureus/common/config_memory.py#L21)

**Acceptance** — Verify all special values, nonintegral durations and conversions without rounding away custom values. Residence and idle wait accept 0 and 30 through 3600, reject 1 through 29, and explain their different zero modes. The server remains authoritative.

### UX12

**P2 · Read-only internals crowd editable controls** · [R57](tasks/R57.md)

Among 34 read-only entries are 16 hormone constants, six cortisol fields and a mood parameter. Summaries mention retired social needs or selectable diary and exploration organs despite fixed routing.

**Proposed change** — Move constants, version and deployment facts to searchable diagnostics, retain source and edit-location guidance, and remove obsolete claims.

**Source trail** — [routes/config/fields.ts 2-27](../frontend/aureus-console/src/routes/config/fields.ts#L2) · [common/config_body.py 192-210,253-494](../aureus/common/config_body.py#L192) · [common/config_memory.py 448-464](../aureus/common/config_memory.py#L448) · [common/config_social.py 369-399](../aureus/common/config_social.py#L369) · [web/config_files.py 86-113](../aureus/web/config_files.py#L86)

**Acceptance** — All 34 remain accounted for. Technical values retain provenance and no editing or restore affordance. Summaries match current fixed organ behavior. Verify that removing a field from the normal view never alters its stored value.

## Platforms and protection

### UX13

**P1 · The Qzone friend filter does not set the audience** · [R60](tasks/R60.md)

An empty array admits all otherwise eligible friends. The filter affects feed selection and interactions. Publishing does not use it to choose who can read the post.

**Proposed change** — Offer unrestricted or specified friends with an account list. Keep the audience limitation visible beside both the list and post permission.

**Source trail** — [common/config_platform.py 234-239](../aureus/common/config_platform.py#L234) · [heartbeat/qzone_platform.py 408-429,585-602,742-757](../aureus/heartbeat/qzone_platform.py#L408) · [heartbeat/qzone_threads.py 357-384](../aureus/heartbeat/qzone_threads.py#L357) · [routes/config/settings.tsx 51-54](../frontend/aureus-console/src/routes/config/settings.tsx#L51)

**Acceptance** — Import empty and populated lists. Removing the last specified friend cannot silently broaden access. Test excluded feeds, interactions and the bot’s own posts. Never imply a restricted audience for new posts.

### UX14

**P1 · Publishing can consume the allowance for deletion** · [R60](tasks/R60.md)

Qzone groups posts with deletes, comments with replies, and likes with unlikes. Defaults allow one successful post or deletion per budget day and a six-hour minimum interval. A successful post can leave no deletion allowance.

**Proposed change** — Show one row per action with permission, daily allowance and minimum interval. Under DQ27 consider independent deletion pacing for confirmed own posts.

**Source trail** — [common/config_platform.py 143-233](../aureus/common/config_platform.py#L143) · [heartbeat/qzone_platform.py 110-145,165-194,353-356](../aureus/heartbeat/qzone_platform.py#L110)

**Acceptance** — Use a fake clock and ledger to cover one successful post, subsequent deletion, failures, rollover and pending cooldown. Enforce the chosen rule at both check and execution. Unconfirmed or third-party posts remain ineligible.

### UX15

**P1 · Muting a conversation does not erase experience** · [R61](tasks/R61.md)

Disabling automatic replies excludes the session from normal responses and proactive contact. Eligible incoming QQ messages can still be recorded, marked heard and considered for reflection under D446. Learning permission is separate.

**Proposed change** — Explain recording, reflection and separate language learning beside the switch, with platform-specific copy. Link to the shared learning control.

**Source trail** — [routes/inbox/session-settings.tsx 105-116](../frontend/aureus-console/src/routes/inbox/session-settings.tsx#L105) · [heartbeat/heartbeat_channels.py 325-336,430-452](../aureus/heartbeat/heartbeat_channels.py#L325) · [heartbeat/heartbeat_learning.py 318-347](../aureus/heartbeat/heartbeat_learning.py#L318)

**Acceptance** — Compare muted and active QQ sessions with learning on and off. A muted session stays silent while eligible experiences retain their existing meaning. Learned records and historical permissions remain intact.

### UX16

**P1 · Session receipts can outlive the saved draft** · [R59](tasks/R59.md)

Settings and notes have separate drafts and writes. Further edits may leave a success receipt visible. Closing the dialog can discard an unsaved section after saving its sibling.

**Proposed change** — Track dirty state and acknowledgments per section. Invalidate stale success on edit and guard dismissal, including navigation and Escape.

**Source trail** — [routes/inbox/session-settings.tsx 26-40,58-84,95-145](../frontend/aureus-console/src/routes/inbox/session-settings.tsx#L26) · [routes/inbox/InboxCatalog.tsx 198-208](../frontend/aureus-console/src/routes/inbox/InboxCatalog.tsx#L198) · [routes/chat/index.tsx 76-77](../frontend/aureus-console/src/routes/chat/index.tsx#L76)

**Acceptance** — Save settings, edit again, change a note, save only one section and close. Check stale receipts, both drafts and discard confirmation. Simulate slow success, failure and switching conversations. A late result cannot replace a newer draft.

### UX17

**P1 · Minute limits apply separately to each organ** · [R61](tasks/R61.md)

Ordinary call counts use the organ ID. Model tests have their own bucket and are exempt from consecutive failure pauses. Disabling the guard deactivates its frequency and failure rules. The monthly token gate and concurrent admissions are distinct. Already admitted calls can still settle.

**Proposed change** — Group usage and protection by scope. Show per-organ frequency, separate probes, pause length, concurrency and global monthly tokens. Explain the difference between tokens and estimated cost.

**Source trail** — [common/config_operation.py 22-67](../aureus/common/config_operation.py#L22) · [safety/runaway_guard.py 56-112](../aureus/safety/runaway_guard.py#L56) · [safety/gateway.py 250-269,296-309](../aureus/safety/gateway.py#L250)

**Acceptance** — Simulate two organs, model tests, repeated failures, guard off and a budget exhausted while calls are in flight. Never label a per-organ count as a site total or promise a strict monetary cap.

### UX18

**P2 · Qzone permission labels resemble live readiness** · [R60](tasks/R60.md)

A disabled service can coexist with an enabled posting preference. The reported browse cooldown is a configured interval, not a countdown.

**Proposed change** — Display configured permission separately from current availability. Use known reasons such as disconnected, forbidden or exhausted. Display remaining time only when supported by runtime evidence.

**Source trail** — [routes/inbox/qzone-status.tsx 35-40](../frontend/aureus-console/src/routes/inbox/qzone-status.tsx#L35) · [web/server.py 395-413](../aureus/web/server.py#L395) · [heartbeat/qzone_platform.py 110-145,815-822](../aureus/heartbeat/qzone_platform.py#L110)

**Acceptance** — Cover disabled, disconnected, quota zero, active cooldown, stale and unavailable status. Show no invented countdown or positive readiness from a saved switch alone.

### UX19

**P2 · Pinned instructions and editable notes lack role labels** · [R59](tasks/R59.md)

Manual rules and session notes enter context separately. The lock limits automatic maintenance, while the maintainer can still edit and existing notes can still be read.

**Proposed change** — Name fixed requirements and editable notes separately. Prefer a positive permission for automatic updates with an explicit mapping to the existing lock.

**Source trail** — [routes/inbox/session-settings.tsx 111-158](../frontend/aureus-console/src/routes/inbox/session-settings.tsx#L111) · [heartbeat/session_notes.py 209-239](../aureus/heartbeat/session_notes.py#L209)

**Acceptance** — Round-trip both lock states, manual edits, restore and prompt assembly. Locking keeps old notes readable and fixed instructions protected. Changing a label never reverses legacy values.

### UX20

**P2 · Retention previews hide the outcome behind technical terms** · [R55](tasks/R55.md)

The preview already identifies an account, password gate and retained data. Watermarks and index terminology obscure local deletion, removal from search and hiding timeline-only items.

**Proposed change** — Lead with counts of permanently removed local originals, hidden entries and preserved material. Put technical identifiers in details and clarify QQ server and shared media behavior.

**Source trail** — [routes/inbox/inbox-retention.tsx 76-91](../frontend/aureus-console/src/routes/inbox/inbox-retention.tsx#L76) · [heartbeat/history_retention.py 300-319](../aureus/heartbeat/history_retention.py#L300)

**Acceptance** — Compare hide-only and mixed proposals. Match counts to the reviewed snapshot. A stale proposal cannot delete newly arrived records. No claim that server messages, timeline or unrelated memories disappear.

### UX21

**P2 · Login and diagnostic controls obscure units and scope** · [R61](tasks/R61.md)

Login failures are counted by source IP and a success clears the count. Web queue zero removes the limit, while zero for loop logging disables that diagnostic.

**Proposed change** — Present a single login rule with interval, failures and lock duration. Move event refresh, queue size and loop logging to diagnostics. Name the two zero behaviors.

**Source trail** — [common/config_platform.py 60-135](../aureus/common/config_platform.py#L60) · [web/auth.py 123-159](../aureus/web/auth.py#L123) · [heartbeat/heartbeat_channels.py 302-309](../aureus/heartbeat/heartbeat_channels.py#L302)

**Acceptance** — Exercise two source addresses, reset on success and lock expiry. Reject invalid positive queue sizes below 10 and positive logging intervals below 0.1 seconds. Preserve read-only deployment fields.

## Behavior and emotion

### UX22

**P1 · Fast response defaults to streaming without interruption** · [R62](tasks/R62.md)

Planner streaming is enabled by default while the restart allowance is zero. Streaming can work even when new arrivals cannot restart planning. A reply is never guaranteed.

**Proposed change** — Represent ordinary planning, streaming without restart and interruptible planning as distinct modes. Expose a positive restart count only for the last mode.

**Source trail** — [common/config_heartbeat_planning.py 276-296](../aureus/common/config_heartbeat_planning.py#L276) · [heartbeat/conversation_planning.py 732](../aureus/heartbeat/conversation_planning.py#L732) · [heartbeat/heartbeat_inbox.py 301-317](../aureus/heartbeat/heartbeat_inbox.py#L301)

**Acceptance** — Existing true plus zero maps to streaming without interruption. Test disabled steering with a retained custom count, eligible arrivals, exhaustion and a deliberate no-reply outcome. Do not add model calls to unchanged modes.

### UX23

**P1 · Proactive contact hides the owner case** · [R63](tasks/R63.md)

Turning off both friends and groups still permits eligible owner contact when the master control is on. Shared pacing, private unanswered backoff and group silence rules differ.

**Proposed change** — Show owner, other friends and groups as distinct destinations with their actual prerequisites. Group global pacing, private response rules and group rules separately.

**Source trail** — [common/config_social.py 20-139](../aureus/common/config_social.py#L20) · [heartbeat/heartbeat_idle_tasks.py 173-219](../aureus/heartbeat/heartbeat_idle_tasks.py#L173) · [heartbeat/initiative_runner.py 156-160](../aureus/heartbeat/initiative_runner.py#L156) · [heartbeat/proactive_coordinator.py 262-286](../aureus/heartbeat/proactive_coordinator.py#L262) · [heartbeat/initiative.py 35-47,70-84](../aureus/heartbeat/initiative.py#L35)

**Acceptance** — With both optional audiences disabled show only eligible owner contact. Turning the master off suppresses proactive speech. Confirm first receipt accounting, separate D460 windows, group silence and private backoff across restart.

### UX24

**P1 · Energy reservation can have no finite budget** · [R64](tasks/R64.md)

Energy regulation defaults on with a 15 percent reserve. The monthly token allowance defaults to unlimited. With no finite allocation, a daily reserve has no finite quantity to distribute. Turning regulation off leaves the monthly gate intact.

**Proposed change** — Link the energy card to usage limits. Show unlimited, finite and disabled states with the actual reserve. Move tier thresholds into advanced controls.

**Source trail** — [common/config_operation.py 22-27](../aureus/common/config_operation.py#L22) · [common/config_body.py 21-46](../aureus/common/config_body.py#L21) · [body/body.py 138-166](../aureus/body/body.py#L138) · [safety/gateway.py 250-269](../aureus/safety/gateway.py#L250)

**Acceptance** — Compare no allowance, finite allowance, regulation disabled and depleted monthly budget. Never display a guaranteed token reserve under unlimited usage. A change to energy regulation cannot bypass the global gate.

### UX25

**P1 · Autonomous exploration can be configured but unavailable** · [R63](tasks/R63.md)

Interest management is required. Search can still be unset and the fixed summarizer unavailable. A model’s native web search option belongs to a separate path.

**Proposed change** — Group interest tracking, idle searches and sharing discoveries. Show missing search configuration and summarizer readiness, external access implications and direct links. Remove the stale organ picker promise.

**Source trail** — [routes/config/fields.ts 20-21](../frontend/aureus-console/src/routes/config/fields.ts#L20) · [common/config.py 197-199](../aureus/common/config.py#L197) · [common/config_social.py 374-440](../aureus/common/config_social.py#L374) · [core/runtime.py 570-601](../aureus/core/runtime.py#L570) · [heartbeat/exploration.py 74-84](../aureus/heartbeat/exploration.py#L74) · [organs/http_transport.py 495-499](../aureus/organs/http_transport.py#L495)

**Acceptance** — Exercise interests only, provider none, missing endpoint, missing summarizer and eligible exploration. No external call occurs merely by opening settings. Enabling model-native search cannot turn an unavailable explorer green.

### UX26

**P1 · The unread selection limit also advances read state** · [R62](tasks/R62.md)

An admitted snapshot can mark older ordinary messages read even if only the latest batch was selected. D453 protects owner overflow. This limit is independent of displayed page size and working memory.

**Proposed change** — Name it the maximum unread messages processed per visit. Explain the fate of older ordinary messages and how to find them.

**Source trail** — [common/config_heartbeat_planning.py 198-207](../aureus/common/config_heartbeat_planning.py#L198) · [heartbeat/inbox_attention.py 462-494,532-536](../aureus/heartbeat/inbox_attention.py#L462) · [heartbeat/inbox_store.py 661-690](../aureus/heartbeat/inbox_store.py#L661)

**Acceptance** — Compare ordinary overflow, owner overflow, arrivals after the snapshot and failed admission. No premature read progress. Preserve subsequent owner planning opportunities and historical lookup.

### UX27

**P1 · Speech rules mix formatting with failure handling** · [R65](tasks/R65.md)

The casual flag affects formatting and customer-service phrase removal. Invalid session keys may silently use the global group. Disabling the style guard also affects upstream error interception.

**Proposed change** — Group conversational requirements and outgoing cleanup in one editor. Preview effective group for a chosen session and show binding impacts before rename or removal. Decide error interception separately under DQ31.

**Source trail** — [common/config_speech.py 38-139](../aureus/common/config_speech.py#L38) · [heartbeat/speech_rules.py 16-25](../aureus/heartbeat/speech_rules.py#L16) · [heartbeat/conversation_delivery.py 316-351,500-546](../aureus/heartbeat/conversation_delivery.py#L316) · [heartbeat/style_guard.py 60-103](../aureus/heartbeat/style_guard.py#L60)

**Acceptance** — Test default, bound, missing and Qzone groups. Keep disabled and escaped rules intact. Verify casual formatting and model error handling for each approved combination, including malformed patterns and legacy guard-off configurations.

### UX28

**P1 · Lower retention values can permanently prune data** · [R55](tasks/R55.md)

Old or excess associative tasks can be deleted, while ordinary open loops can be set aside. Normal startup may prune body samples even when sampling is off. Snapshot pruning removes old ZIPs but preserves the newest even above target.

**Proposed change** — Warn before lowering a retention target or resetting it. Distinguish data types, timing and minimum retention. Describe snapshot size as a cleanup target.

**Source trail** — [common/config_heartbeat_planning.py 21-68](../aureus/common/config_heartbeat_planning.py#L21) · [agenda/open_loops.py 220-271](../aureus/agenda/open_loops.py#L220) · [core/runtime.py 317-318,343-354](../aureus/core/runtime.py#L317) · [core/snapshots.py 44-76](../aureus/core/snapshots.py#L44)

**Acceptance** — Use synthetic pending tasks, samples and snapshots. Compare ordinary edits, reductions, reset and cancellation. Confirm ordinary open loops retain their own semantics, sampling off does not imply no pruning and the newest ZIP survives.

### UX29

**P1 · Agenda limits have different consequences** · [R63](tasks/R63.md)

A full per-person list can prevent a new commitment from being recorded. A date too far in the future can lose its deadline while retaining the commitment. Reminders, rechecks and associative tasks have separate triggers.

**Proposed change** — Group commitments, reminders and unfinished items under one destination. Explain what is saved or dropped beside each limit and avoid implying guaranteed speech.

**Source trail** — [common/config_social.py 328-351](../aureus/common/config_social.py#L328) · [agenda/store.py 63-80,190-197](../aureus/agenda/store.py#L63) · [heartbeat/agenda_hooks.py 104-116](../aureus/heartbeat/agenda_hooks.py#L104) · [common/config_heartbeat.py 434-460](../aureus/common/config_heartbeat.py#L434)

**Acceptance** — Compare full capacity, a distant deadline, an ordinary reminder and an idle task. Show the distinction before editing and preserve separate caps and delivery prerequisites.

### UX30

**P2 · Mention alerts and scheduling are separate** · [R62](tasks/R62.md)

The priority reading switch controls hints from other conversations while resident. Background preemption and switching after a reply use separate controls.

**Proposed change** — Name each stage explicitly. Identify mentions and special contacts without implying owner authority.

**Source trail** — [heartbeat/inbox_attention.py 211-235,258-297](../aureus/heartbeat/inbox_attention.py#L211) · [heartbeat/heartbeat_rounds.py 173-215,569-582](../aureus/heartbeat/heartbeat_rounds.py#L173) · [heartbeat/heartbeat_channels.py 471-481](../aureus/heartbeat/heartbeat_channels.py#L471)

**Acceptance** — Disable cross-chat hints and verify priority queueing can still operate. Compare a busy background task with an active delivery. A special contact never acquires owner privileges.

### UX31

**P2 · Review controls permit an unreachable escalation** · [R62](tasks/R62.md)

The review window starts after the first reply result. A veto can trigger more planning and reply work or silence. An escalation count above the veto limit cannot be reached.

**Proposed change** — Expose a maximum number of reconsiderations. Put timing and escalation in advanced settings, explain additional calls and flag ineffective combinations.

**Source trail** — [common/config_heartbeat.py 554-562](../aureus/common/config_heartbeat.py#L554) · [heartbeat/conversation.py 663-701](../aureus/heartbeat/conversation.py#L663)

**Acceptance** — Use fake time just inside and outside the window, a final veto and escalation at or above the cap. Distinguish review time from the whole-turn deadline. Preserve intentional custom limits without silent normalization.

### UX32

**P2 · Several independent delays appear to control speed** · [R62](tasks/R62.md)

Debounce waits for more input. Fatigue may add waiting. Typing delay applies to later segments. New messages may hurry delivery. Speed multipliers, character classes and random bounds interact.

**Proposed change** — Separate waiting for consecutive messages from pacing split replies. Offer a local illustrative range using the actual settings. Disclose extra fatigue waits.

**Source trail** — [common/config_heartbeat_planning.py 262-275](../aureus/common/config_heartbeat_planning.py#L262) · [heartbeat/heartbeat_rounds.py 410-434](../aureus/heartbeat/heartbeat_rounds.py#L410) · [heartbeat/reply_outbox.py 188-214](../aureus/heartbeat/reply_outbox.py#L188) · [heartbeat/heartbeat_channels.py 453-456](../aureus/heartbeat/heartbeat_channels.py#L453)

**Acceptance** — Compare one message, consecutive arrivals, mixed characters, high fatigue, split off and hurry-on-arrival. Estimates use no remote model and clearly exclude model latency.

### UX33

**P2 · Fifteen typo controls obscure character-level behavior** · [R65](tasks/R65.md)

Protected words split into individual characters. The correction length applies to the follow-up correction fragment. Channel eligibility affects available weights and all-zero choices can leave the typo in place.

**Proposed change** — Keep enablement, frequency, correction method and protected characters visible. Move detailed weights to advanced and mention private recall-and-resend explicitly.

**Source trail** — [common/config_speech.py 146-231](../aureus/common/config_speech.py#L146) · [heartbeat/typo_generator.py 59,191,211-259](../aureus/heartbeat/typo_generator.py#L59)

**Acceptance** — Use a long message with one error, a multi-character protected entry, all eligible weights zero and a private channel without recall. The UI describes the actual result without promising correction.

### UX34

**P2 · Feedback statistics also affect mood** · [R64](tasks/R64.md)

Disabling feedback removes an outcome input to mood. Caution can reduce optional proactive and exploration allowances. Small samples affect confidence estimates indirectly.

**Proposed change** — Name the control for recording outcomes used by confidence and mood. Explain inactive increments and move sample tuning into advanced settings.

**Source trail** — [core/runtime.py 355-360](../aureus/core/runtime.py#L355) · [heartbeat/heartbeat_judgments.py 228-272](../aureus/heartbeat/heartbeat_judgments.py#L228) · [feedback/store.py 383-406](../aureus/feedback/store.py#L383) · [mood/mood.py 81-95](../aureus/mood/mood.py#L81) · [heartbeat/initiative.py 45-47](../aureus/heartbeat/initiative.py#L45) · [heartbeat/exploration.py 54-56](../aureus/heartbeat/exploration.py#L54)

**Acceptance** — Compare feedback absent, sparse and enabled. Confirm indirect effects without promising a direct change to reply probability. Caution reduces only the existing eligible allowances.

### UX35

**P2 · Emotional prerequisites are scattered** · [R64](tasks/R64.md)

Incoming empathy requires eligible evidence and multiple enabled mechanisms. Turning hormones off stops new effects while previous mood influence decays. Recovery from caution requires crossing its threshold.

**Proposed change** — Show judgment, empathy, short reactions, lasting mood and expression as a sequence with effective state. Keep the existing independent controls and explain persistence.

**Source trail** — [heartbeat/conversation.py 363-378](../aureus/heartbeat/conversation.py#L363) · [heartbeat/conversation_feedback.py 253-285,322-336](../aureus/heartbeat/conversation_feedback.py#L253) · [heartbeat/heartbeat_lifecycle.py 245-255](../aureus/heartbeat/heartbeat_lifecycle.py#L245) · [mood/state.py 135-138](../aureus/mood/state.py#L135)

**Acceptance** — Check each missing prerequisite, previous influence after disabling and a mood exactly at the recovery boundary. Preserve evidence restrictions, natural decay and manual override semantics.

### UX36

**P2 · Time zone, night hours and budget rollover are hard to set** · [R63](tasks/R63.md)

The generic string input expects a valid IANA zone name. Unset follows the Aureus host. The budget calendar uses local day and month boundaries. Night pacing takes the larger interval and sleep does not control rollover.

**Proposed change** — Confirmed addition. Replace free text with a time zone dropdown, with friendly Chinese labels and an option to follow the Aureus host. Keep valid named zones and unset semantics. Group time, night schedule and budget rollover without combining their effects.

**Source trail** — [routes/config/settings.tsx 47-59](../frontend/aureus-console/src/routes/config/settings.tsx#L47) · [routes/config/config-data.ts 54-74,124-170](../frontend/aureus-console/src/routes/config/config-data.ts#L54) · [common/config_operation.py 79-99](../aureus/common/config_operation.py#L79) · [common/budget_calendar.py 23-34,61-111](../aureus/common/budget_calendar.py#L23) · [body/signals.py 162-170](../aureus/body/signals.py#L162) · [heartbeat/heartbeat_rounds.py 436-441](../aureus/heartbeat/heartbeat_rounds.py#L436) · [heartbeat/heartbeat_learning.py 243,280](../aureus/heartbeat/heartbeat_learning.py#L243)

**Acceptance** — Select Shanghai without typing a code, save Asia/Shanghai, reload and verify after restart. Restore host time as null. Preserve custom zones and daylight-saving rules. Test remote browser versus host, midnight, monthly rollover, sleep off and a shorter night interval.

### UX37

**P2 · Planner internals require understanding the tool loop** · [R62](tasks/R62.md)

Rounds, per-response calls, total calls, duplicates and cumulative tool time limit different parts of planning. Background delegation also depends on the selected organ.

**Proposed change** — Move detailed budgets out of daily settings. Name background execution and completion notification by behavior. Offer applicable organs from registered choices where possible.

**Source trail** — [common/config_heartbeat_planning.py 311-345,367-418](../aureus/common/config_heartbeat_planning.py#L311) · [core/model_runtime.py 55-69](../aureus/core/model_runtime.py#L55)

**Acceptance** — Preserve a nonstandard combination of all limits. Distinguish zero tool time budget from the turn deadline, and unavailable from disabled delegation. No new calls or delays enter planning.

## Learning, memory and people

### UX38

**P1 · Learning source resembles a usage restriction** · [R66](tasks/R66.md)

The import screen offers a specified chat versus global. Sources support attribution, management and deduplication. Eligible expressions and jargon can enter shared retrieval under D432.

**Proposed change** — Use optional source attribution and explicitly explain shared use before import. Preserve permission checks, provenance and duplicate handling.

**Source trail** — [routes/learning/overview/text-learning-panel.tsx 14-30](../frontend/aureus-console/src/routes/learning/overview/text-learning-panel.tsx#L14) · [routes/learning/expression/expression-dialogs.tsx 17-19,114](../frontend/aureus-console/src/routes/learning/expression/expression-dialogs.tsx#L17) · [routes/learning/jargon/jargon-dialogs.tsx 27-34,79](../frontend/aureus-console/src/routes/learning/jargon/jargon-dialogs.tsx#L27) · [memory/language.py 810-821,861-898](../aureus/memory/language.py#L810) · [memory/language_workbench_store.py 414-430](../aureus/memory/language_workbench_store.py#L414)

**Acceptance** — Import both kinds with and without attribution. Confirm distinct source metadata and duplicate handling, shared eligible retrieval and unchanged disclosure restrictions. No new session isolation.

### UX39

**P1 · Text extraction calls a model before import confirmation** · [R66](tasks/R66.md)

Starting learning splits text and runs summarizer requests. Switching between the two hidden panels leaves the original task mounted. Approval to import candidates comes later.

**Proposed change** — Separate a local segment preview, a clearly identified model action and a candidate import. Show route, possible external transmission, estimated work, active progress and pause across tabs. Follow DQ33.

**Source trail** — [routes/learning/overview/index.tsx 60-71](../frontend/aureus-console/src/routes/learning/overview/index.tsx#L60) · [routes/learning/overview/use-text-learning.ts 38-57](../frontend/aureus-console/src/routes/learning/overview/use-text-learning.ts#L38) · [routes/learning/overview/text-learning-panel.tsx 64-69,98-103](../frontend/aureus-console/src/routes/learning/overview/text-learning-panel.tsx#L64) · [web/text_learning.py 101-122,178-213](../aureus/web/text_learning.py#L101)

**Acceptance** — Mock all calls. Preview and cancellation before extraction send no text to a model. Switching tabs does not duplicate or obscure work. Pause after the current segment, retry failed segments only and write selected candidates only on import.

### UX40

**P1 · Recoverable removals are labeled like permanent deletion** · [R56](tasks/R56.md)

Expressions, jargon and stickers use inconsistent delete and remove verbs for recoverable actions. Jargon points to a maintenance destination the audit could not locate. Text memory has a genuinely permanent operation.

**Proposed change** — Use disable, move to recycle bin and permanently remove only where supported. Provide reachable recovery for all three learning assets, including older entries. Preserve D457 text memory behavior.

**Source trail** — [routes/learning/expression/index.tsx 36-38,125-126](../frontend/aureus-console/src/routes/learning/expression/index.tsx#L36) · [routes/learning/jargon/jargon-dialogs.tsx 117-118](../frontend/aureus-console/src/routes/learning/jargon/jargon-dialogs.tsx#L117) · [routes/learning/emoji/index.tsx 72-90](../frontend/aureus-console/src/routes/learning/emoji/index.tsx#L72) · [routes/memory/text.tsx 187-193](../frontend/aureus-console/src/routes/memory/text.tsx#L187) · [web/learning_workbench_api.py 254-259,696-712](../aureus/web/learning_workbench_api.py#L254)

**Acceptance** — Move and restore each supported asset from the console. Check tags, prior enablement, capacity restrictions and old records. Permanent text removal stays irreversible and retains original chat, timeline, audit and source exclusions.

### UX41

**P1 · Approval and registration do not guarantee sendability** · [R56](tasks/R56.md)

Rejection can retain a registration slot. Banning releases it. Approved items may still lack a description or available capacity. Bulk and single actions use different terminology.

**Proposed change** — Lead with usable or unavailable and the precise reason. Keep review, eligibility and registration details inspectable. Resolve capacity and merging policy through DQ28.

**Source trail** — [routes/learning/emoji/emoji-view.tsx 164-223](../frontend/aureus-console/src/routes/learning/emoji/emoji-view.tsx#L164) · [routes/learning/emoji/index.tsx 72-90](../frontend/aureus-console/src/routes/learning/emoji/index.tsx#L72) · [memory/emoji.py 438-455,480-522](../aureus/memory/emoji.py#L438) · [memory/emoji_store.py 69-72](../aureus/memory/emoji_store.py#L69)

**Acceptance** — Compare approved but incomplete, capacity full, rejected but registered, banned, restored and disabled automatic registration. Single and bulk operations agree. Explicitly verify slot accounting after each change.

### UX42

**P1 · Sticker selection also gates planned text repeats** · [R65](tasks/R65.md)

A missing sticker selector exits before the planned repeat branch can produce text. Follow-up stickers and random duels also depend on selection. Native message reactions and collection are separate paths.

**Proposed change** — Separate collection, sending, follow-ups, duels, text repetition and native reactions by user intent. Under DQ29 decouple plain text from image selection. Clarify per-chat cooldown and same-image weighting.

**Source trail** — [common/config_heartbeat.py 33-48,86-145,176-230](../aureus/common/config_heartbeat.py#L33) · [heartbeat/conversation.py 170-175](../aureus/heartbeat/conversation.py#L170) · [heartbeat/conversation_delivery.py 228-271,404-405](../aureus/heartbeat/conversation_delivery.py#L228) · [heartbeat/heartbeat_social.py 133-168,245-278](../aureus/heartbeat/heartbeat_social.py#L133) · [heartbeat/qq_social.py 19-31](../aureus/heartbeat/qq_social.py#L19)

**Acceptance** — Use text, face and image repeats with selector present and absent. No image may bypass a disabled sending path. Check native prerequisites, empty allowlist, eligible probabilities, successful receipts and unchanged D459 weighting.

### UX43

**P1 · Memory retrieval switches have overlapping effects** · [R66](tasks/R66.md)

Explicit recollection cues can still trigger a search with routine automatic recall off. Disabling reply memory search can leave separate profile summaries available. Disabling memory indexing can prevent index construction.

**Proposed change** — Consider natural recall, explicit cues or tool requests only, and no reply-time long-term search under DQ30. Separate profiles, background indexing, graph choices and feedback. Preserve working memory.

**Source trail** — [common/config_memory.py 122-165](../aureus/common/config_memory.py#L122) · [core/runtime.py 434-456](../aureus/core/runtime.py#L434) · [heartbeat/conversation_recall.py 289-295,418-463,563-570](../aureus/heartbeat/conversation_recall.py#L289) · [heartbeat/conversation_round.py 386-407](../aureus/heartbeat/conversation_round.py#L386) · [heartbeat/conversation_planning.py 205](../aureus/heartbeat/conversation_planning.py#L205)

**Acceptance** — Check routine input, explicit cues, mixed speakers, tool requests, disabled index and independent profile summaries. Preserve custom combinations across restart and keep D456 working memory active.

### UX44

**P1 · Diary start time also gates persona growth** · [R66](tasks/R66.md)

Growth checks the diary hour even when the diary is disabled. When enabled a diary attempt must precede growth. Layer locks restrict autonomous edits. Restoring lock defaults uses a different write path from saving locks.

**Proposed change** — Expose a shared earliest daily review time and separate diary and growth controls. Explain owner editing rights and apply the DQ32 restore policy.

**Source trail** — [common/config_memory.py 453-458,481](../aureus/common/config_memory.py#L453) · [heartbeat/persona_growth.py 111-118,303-317](../aureus/heartbeat/persona_growth.py#L111) · [routes/persona/persona-editors.tsx 42-50](../frontend/aureus-console/src/routes/persona/persona-editors.tsx#L42) · [routes/persona/index.tsx 106-110,140-143](../frontend/aureus-console/src/routes/persona/index.tsx#L106)

**Acceptance** — With growth alone the hour remains reachable. Verify before and after the hour, diary attempt required when enabled, locked and editable layers, independent evidence and manual editing using synthetic persona fixtures only.

### UX45

**P1 · Robot marking removes special attention** · [R66](tasks/R66.md)

Marking a person as a robot can also remove special attention and affect proactive eligibility. Verification is a maintainer lock against automated unmarking rather than an identity detection request.

**Proposed change** — Describe the mark and lock separately. Show the loss of special attention before applying and explain how to restore it manually.

**Source trail** — [routes/people/people-view.tsx 139-146](../frontend/aureus-console/src/routes/people/people-view.tsx#L139) · [attention/people.py 84-133](../aureus/attention/people.py#L84) · [people/directory.py 526-530](../aureus/people/directory.py#L526) · [heartbeat/proactive_candidates.py 81](../aureus/heartbeat/proactive_candidates.py#L81)

**Acceptance** — Exercise a specially followed contact, a verified mark, an automated attempt to unmark and a protected owner. Cancellation preserves attention. Unmarking never claims attention was automatically restored.

### UX46

**P2 · Related learning and memory options are scattered** · [R66](tasks/R66.md)

Several editors write the same learning flag. Cluster display grants differ from reply eligibility. Candidate selection can use another model without a reranker. Background indexing, direct images and profile edits each have independent paths.

**Proposed change** — Use one editor per concept. Show effective state and extra calls. Keep the seven workstreams below individually reviewable, including user overrides.

**Source trail** — [routes/learning/learning-scope.tsx 50-82](../frontend/aureus-console/src/routes/learning/learning-scope.tsx#L50) · [web/server.py 689-724](../aureus/web/server.py#L689) · [common/config_memory.py 21-97,197-198,298-412](../aureus/common/config_memory.py#L21) · [heartbeat/expression_recall.py 186-191,254-279](../aureus/heartbeat/expression_recall.py#L186) · [heartbeat/language_curation.py 617-652](../aureus/heartbeat/language_curation.py#L617) · [routes/memory/profile-editor.tsx 66-175](../frontend/aureus-console/src/routes/memory/profile-editor.tsx#L66)

**Acceptance** — Pass all seven UX46 checks listed below with legacy data, denied sources, unavailable models, cancellation and reread. None may silently enable learning, broaden display permission or discard user overrides.

- **UX46a · Session learning** — Use one named permission for both expressions and jargon across three screens. Distinguish global retrieval from permission and effective eligibility. Stop new learning without erasing acquired records. [routes/inbox/session-settings.tsx 105-116](../frontend/aureus-console/src/routes/inbox/session-settings.tsx#L105) · [routes/learning/learning-scope.tsx 50-82](../frontend/aureus-console/src/routes/learning/learning-scope.tsx#L50) · [heartbeat/heartbeat_learning.py 318-347](../aureus/heartbeat/heartbeat_learning.py#L318)
- **UX46b · Maintenance** — Offer off, suggestions, exact duplicates and extended review. Explain what can be disabled or merged. Preserve file-only constraints and validate the actual work performed for each mode. [common/config_memory.py 316-365](../aureus/common/config_memory.py#L316) · [heartbeat/language_curation.py 617-652](../aureus/heartbeat/language_curation.py#L617)
- **UX46c · Expression selection** — Show when ranking, thresholds and the optional final model matter. Exercise unavailable reranking and the fast-model path even when secondary selection is off. [heartbeat/expression_recall.py 186-191,254-279,579-586](../aureus/heartbeat/expression_recall.py#L186)
- **UX46d · Expression cluster display** — Distinguish display consent, reply eligibility and sampling one random eligible expression per relevant cluster. Revoking display alone leaves use unchanged. [routes/learning/expression/expression-dialogs.tsx 128-142](../frontend/aureus-console/src/routes/learning/expression/expression-dialogs.tsx#L128) · [common/config_memory.py 296-314](../aureus/common/config_memory.py#L296)
- **UX46e · Index batches** — Label background vector work separately from long-term incremental writes. Keep both custom sizes. Turning off automatic building retains on-demand work. [common/config_memory.py 73-97,197-198](../aureus/common/config_memory.py#L73) · [heartbeat/heartbeat_indexing.py 130-179,242](../aureus/heartbeat/heartbeat_indexing.py#L130)
- **UX46f · Vision** — Represent zero attachments as inactive while preserving legacy values. Separate sending ordinary images to capable models from captions and indexing. Show the missing capability when appropriate. [common/config_memory.py 21-61](../aureus/common/config_memory.py#L21) · [heartbeat/conversation_context.py 338-347,641-649](../aureus/heartbeat/conversation_context.py#L338) · [heartbeat/vision_selection.py 97](../aureus/heartbeat/vision_selection.py#L97)
- **UX46g · Profiles** — Consolidate alias editing and preview while distinguishing automatic summaries from historical corrections. Confirm cancellation, undo and whether local edits can be used in replies. [routes/people/people-view.tsx 101-122](../frontend/aureus-console/src/routes/people/people-view.tsx#L101) · [routes/memory/profile-editor.tsx 66-100,141-175](../frontend/aureus-console/src/routes/memory/profile-editor.tsx#L66) · [common/config_social.py 228-264](../aureus/common/config_social.py#L228) · [heartbeat/conversation_context.py 258-279](../aureus/heartbeat/conversation_context.py#L258)

## Models and extensions

### UX47

**P1 · A model speed test can issue multiple billable requests** · [R67](tasks/R67.md)

Provider reachability uses an unauthenticated HEAD request. Any HTTP response demonstrates reachability only. A model probe can separately invoke text, vision, tools and each declared reasoning level.

**Proposed change** — Name the checks by purpose, show planned capabilities, estimated requests and potential charges before model use. Consider basic versus complete checks under DQ33.

**Source trail** — [routes/models/index.tsx 150-173](../frontend/aureus-console/src/routes/models/index.tsx#L150) · [routes/models/probes.tsx 40-68](../frontend/aureus-console/src/routes/models/probes.tsx#L40) · [organs/model_catalog.py 32-49](../aureus/organs/model_catalog.py#L32) · [organs/model_probe.py 145-181](../aureus/organs/model_probe.py#L145) · [web/config_api.py 287-350](../aureus/web/config_api.py#L287)

**Acceptance** — With mocked transports, a 401 proves reachability only. Preview and cancellation send no model request. Compare a language model with optional capabilities and a single-purpose model. Report sent, unsent and failed checks without promising an exact bill.

### UX48

**P2 · Model availability and parameter precedence are unclear** · [R67](tasks/R67.md)

Enabled models can be unbound. Removal may leave missing organ references. Disabled bindings are skipped. Organ controls override model defaults, and editing route order submits immediately. Inline key creation persists independently of the provider dialog.

**Proposed change** — Offer linked function and model views. Show affected functions and remaining routes before disable or delete. Show resolved parameter sources, saved versus running state, and the independent key receipt without exposing values.

**Source trail** — [routes/models/model-editor.tsx 165-249](../frontend/aureus-console/src/routes/models/model-editor.tsx#L165) · [routes/models/models-data.ts 128-151](../frontend/aureus-console/src/routes/models/models-data.ts#L128) · [routes/models/provider-editor.tsx 47-109](../frontend/aureus-console/src/routes/models/provider-editor.tsx#L47) · [routes/organs/index.tsx 105-118,144-200](../frontend/aureus-console/src/routes/organs/index.tsx#L105) · [organs/model_config.py 398-430,501-522](../aureus/organs/model_config.py#L398)

**Acceptance** — Cover an unbound model, missing route, final usable route, ordered alternatives, inherited versus explicit defaults, inline key creation followed by cancel, and model-dependent vision. No silent reassignment, real credentials or remote call.

### UX49

**P2 · Prompt templates look like other instructions** · [R68](tasks/R68.md)

Navigation mixes prompt management with persona, speaking rules, pinned instructions and notes. The synthetic no-model preview explanation is hidden in the visual layout.

**Proposed change** — Use an advanced template destination with a visible scope and preview notice. Describe data provenance only after checking each scene. Keep fixed fragments and restore consequences explicit.

**Source trail** — [Shell.tsx 43-47](../frontend/aureus-console/src/Shell.tsx#L43) · [routes/prompts/index.tsx 154-175](../frontend/aureus-console/src/routes/prompts/index.tsx#L154) · [routes/prompts/prompt-preview.tsx 62-65](../frontend/aureus-console/src/routes/prompts/prompt-preview.tsx#L62) · [web/prompt_api.py 1-29,55-101](../aureus/web/prompt_api.py#L1)

**Acceptance** — Differentiate the five editing destinations. Compare editable, fixed and customized fragments. Preview exposes its source visibly and accessibly with zero model calls. Cancel restore leaves the draft intact.

### UX50

**P2 · Plugin lifecycle and dictionary settings overlap** · [R68](tasks/R68.md)

Installation, trust, enablement and opening an extension are distinct. Market permissions expose identifiers. General meme lookup, the downloaded catalog, the QQ command and online updates have different gates.

**Proposed change** — Lead with the current state and eligible next action. Describe permissions and package changes in everyday Chinese. Keep technical details available. Explain local lookup, catalog use and background downloads together.

**Source trail** — [routes/plugins/index.tsx 58-78,105-128,155-166](../frontend/aureus-console/src/routes/plugins/index.tsx#L58) · [routes/plugins/marketplace.tsx 155-168,235-268](../frontend/aureus-console/src/routes/plugins/marketplace.tsx#L155) · [routes/plugins/meme-catalog.tsx 42-53](../frontend/aureus-console/src/routes/plugins/meme-catalog.tsx#L42) · [heartbeat/chat_plugins.py 197-227](../aureus/heartbeat/chat_plugins.py#L197) · [memory/meme_catalog.py 93-115](../aureus/memory/meme_catalog.py#L93)

**Acceptance** — Compare installed but closed, disabled, changed package, incompatible version and untrusted packages. Closing a view does not revoke trust. Test local entries, catalog off, command gating and automatic updates with all network activity mocked.

## Integrated acceptance

Use the [shared checks and cross-page scenarios](console-settings-tracker.md#shared-checks) for all packets. The review needs evidence for discoverability, plain Chinese copy, saved versus running state, effective prerequisites, reversible actions, privacy and cost, accessibility, migration and latency. No production calls, timing measurements or usability observations have been made in this documentation pass.
