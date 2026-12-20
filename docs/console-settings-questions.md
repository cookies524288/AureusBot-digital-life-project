# Round 5 · Approved design decisions

[Audit](console-settings-audit.md) · [Tracker](console-settings-tracker.md) · [Decision records](10-decisions.md)

All ten decisions were approved on 2026-12-20. Original alternatives and recommendations document the discussion. The approved answers below take precedence.

The maintainer has already requested the [UX36 time zone dropdown](console-settings-audit.md#ux36). [R63](tasks/R63.md) owns that requirement. It has no additional question number.

| ID | Question | Lead | Status |
|---|---|---|---|
| [DQ24](#dq24) | How should users navigate settings? | [R57](tasks/R57.md) | Approved B · D461 |
| [DQ25](#dq25) | Should group moderation require separate authority? | [R54](tasks/R54.md) | Approved B · D462 |
| [DQ26](#dq26) | Which fields may ordinary reset change? | [R55](tasks/R55.md) | Approved B · D463 |
| [DQ27](#dq27) | Should deleting an owned Qzone post consume a publishing slot? | [R60](tasks/R60.md) | Approved B · D464 |
| [DQ28](#dq28) | How should sticker review and registration interact? | [R56](tasks/R56.md) | Approved A · D465 |
| [DQ29](#dq29) | May text repeat operate without sticker selection? | [R65](tasks/R65.md) | Approved B · D466 |
| [DQ30](#dq30) | How should long-term retrieval be offered? | [R66](tasks/R66.md) | Approved B · D467 |
| [DQ31](#dq31) | Should model error interception follow style cleanup? | [R65](tasks/R65.md) | Approved B · D468 |
| [DQ32](#dq32) | When should changes be persisted? | [R59](tasks/R59.md) | Approved C · D469 |
| [DQ33](#dq33) | How should model use be disclosed and confirmed? | [R67](tasks/R67.md) | Approved C · D470 |

## DQ24

**How should users navigate settings?** · Approved B · D461

[UX05](console-settings-audit.md#ux05) · [UX10](console-settings-audit.md#ux10) · [UX12](console-settings-audit.md#ux12) — [R57](tasks/R57.md) · [R58](tasks/R58.md)

Subsystem tabs mix 361 runtime fields with diagnostic facts. Users must know where the implementation lives.

- **Option A** — Keep existing sections with better headings.
- **Option B** — Use the proposed nine goal-oriented destinations, an advanced layer and a shared search index.

**Original recommendation** — The second approach shortens everyday paths while retaining a route to custom values. Keep old deep links, search aliases and one editor per key. Validate the mapping before treating the 80–110 target as achievable.

**DQ24 · B · D461** — Use nine destinations for basics, chat and replies, initiative, memory and learning, body and emotions, pictures and stickers, platforms and permissions, models and usage, and advanced settings. Keep one editor per field with old links, search aliases, custom values and accessible help. Reduce everyday choices without imposing the estimated 80–110 field target.

## DQ25

**Should group moderation require separate authority?** · Approved B · D462

[UX01](console-settings-audit.md#ux01) · [UX02](console-settings-audit.md#ux02) — [R54](tasks/R54.md) · [R55](tasks/R55.md)

D431 checks live roles. A broad enabled preference currently makes native chat and administrative tools available under the same gate.

- **Option A** — Retain the gate with an explicit list of capabilities.
- **Option B** — Separate moderation per group, default it off and require explicit authorization for existing groups.

**Original recommendation** — Prefer the second option. A role describes what the platform permits. A separate grant records the maintainer’s intent. Check both tool exposure and final execution, including after role loss and reset.

**DQ25 · B · D462** — Ordinary actions never grant moderation. Default all groups including existing groups to off. Explicit per-group levels allow mute and unmute, then also kick. Refusing re-entry requires a separate opt-in with kick. Recheck live roles and group grants during discovery and execution. Confirm owner authority explicitly and preserve D455 sources.

## DQ26

**Which fields may ordinary reset change?** · Approved B · D463

[UX02](console-settings-audit.md#ux02) · [UX09](console-settings-audit.md#ux09) · [UX13](console-settings-audit.md#ux13) · [UX17](console-settings-audit.md#ux17) · [UX28](console-settings-audit.md#ux28) — [R55](tasks/R55.md) · [R59](tasks/R59.md) · [R60](tasks/R60.md) · [R61](tasks/R61.md)

Default values can broaden public actions, clear a restricted list or remove a spending limit.

- **Option A** — Retain full reset with an exact diff and confirmation.
- **Option B** — Exclude protected permissions, publishing and limits from ordinary reset. Offer a separate reviewed operation for protected settings.

**Original recommendation** — Prefer the second option. Use one scope definition for preview and write, disclose discarded drafts, show local appearance separately and preserve password checks.

**DQ26 · B · D463** — A normal reset applies only to ordinary preferences in the selected scope. Preserve permissions, public actions, lists, credentials, quotas and retention protections. Separate local appearance. Remove site reset from QQ. Show actual changes, pending edits and activation before broad resets. Bind sensitive resets to the reviewed snapshot and password. Confirm retention reductions to prevent unintended pruning.

## DQ27

**Should deleting an owned Qzone post consume a publishing slot?** · Approved B · D464

[UX14](console-settings-audit.md#ux14) · [UX18](console-settings-audit.md#ux18) — [R60](tasks/R60.md)

The default allowance can be exhausted by a single successful post. Deleting it shares both allowance and cooldown.

- **Option A** — Retain shared pacing and explain the consequence before posting.
- **Option B** — Use independent deletion pacing and preserve confirmed ownership and platform checks.

**Original recommendation** — Prefer independent deletion so an authorized correction can still be made. Keep protection against repeated operations. Make the remaining allowances explicit.

**DQ27 · B · D464** — Share the posting permission with deletion. Only confirmed own posts qualify. Use a separate short deletion interval. Classify historical receipts by action. Post exhaustion and cooldown must leave authorized deletion reachable. A deletion never refunds or consumes a post. Disabling the shared permission stops both.

## DQ28

**How should sticker review and registration interact?** · Approved A · D465

[UX03](console-settings-audit.md#ux03) · [UX40](console-settings-audit.md#ux40) · [UX41](console-settings-audit.md#ux41) — [R56](tasks/R56.md)

Rejected, banned, unregistered and incomplete stickers have different capacity and eligibility semantics. Recognition is derived.

- **Option A** — Keep separate internal states with a clear eligibility readout and detailed actions.
- **Option B** — Use one everyday sending permission with automatic registration management and inspectable review history.

**Original recommendation** — Prefer the second option if prior review and capacity rules can be preserved. Never merge away manual edits. The UX03 tag-loss defect is independent of this choice.

**DQ28 · A · D465** — Keep review, registration and ban independent. Put 通过 and 封禁 directly beside previews for rapid manual decisions. Approval attempts eligible registration. A ban prevents use even after approval and releases the slot, preserving review, description and tags. Approval never unbans. Keep rejection distinct. Show eligibility and blockers including capacity. Restore without eviction. Derive recognition read-only. Align single and bulk behavior.

## DQ29

**May text repeat operate without sticker selection?** · Approved B · D466

[UX42](console-settings-audit.md#ux42) — [R65](tasks/R65.md)

The selector check precedes the text repeat branch. A group without image selection can lose a text-only behavior.

- **Option A** — Keep the dependency and name the combined behavior.
- **Option B** — Allow eligible text repeats independently of image selection, keeping images gated.

**Original recommendation** — Prefer independent text repetition. Preserve anti-repeat timing, native permissions and receipt-based accounting. Avoid enabling previously suppressed output on upgrade without a rule.

**DQ29 · B · D466** — Check planned repeats and QQ native +1 by content. Text repetition works independently of sticker selection. Images, faces and mixed content still require corresponding grants. Preserve native restrictions, timing and receipt accounting. Upgrades must not silently enable previously suppressed output.

## DQ30

**How should long-term retrieval be offered?** · Approved B · D467

[UX43](console-settings-audit.md#ux43) · [UX46](console-settings-audit.md#ux46) — [R66](tasks/R66.md)

Automatic retrieval, explicit cues, tool searches and separate profile summaries do not share a single switch.

- **Option A** — Keep switches with an effective-state explanation.
- **Option B** — Offer natural recall, explicit cue or tool only, and no reply-time memory search, plus a custom representation.

**Original recommendation** — Prefer modes with lossless custom round trips. Keep background indexing, profiles, shared memory and always-on working memory independent.

**DQ30 · B · D467** — Offer natural association, explicit cues or tools only, and no long-term retrieval during replies. Preserve unmatched combinations as custom. Explain independent profile context, including any conditions for its inclusion. Keep shared memory, working memory and background indexing. Verify each retrieval path rather than hiding controls.

## DQ31

**Should model error interception follow style cleanup?** · Approved B · D468

[UX27](console-settings-audit.md#ux27) — [R65](tasks/R65.md)

The existing style guard also gates error interception. Casual classification affects which cleanup rules run.

- **Option A** — Keep the coupled guard and explain its consequences.
- **Option B** — Group speaking rules and formatting in one editor and give upstream error interception its own policy.

**Original recommendation** — Prefer independent error interception so disabling stylistic edits need not change failure handling. Preserve session bindings, defaults and special Qzone behavior.

**DQ31 · B · D468** — Separate model error interception from style cleanup at both detection and final pre-delivery checks. Default on for new settings. Migrate the effective conjunction of old guard and block flags, preserving patterns, session bindings and Qzone semantics. Do not broaden the error rules.

## DQ32

**When should changes be persisted?** · Approved C · D469

[UX09](console-settings-audit.md#ux09) · [UX16](console-settings-audit.md#ux16) · [UX19](console-settings-audit.md#ux19) · [UX44](console-settings-audit.md#ux44) · [UX46](console-settings-audit.md#ux46) · [UX48](console-settings-audit.md#ux48) — [R59](tasks/R59.md) · [R55](tasks/R55.md) · [R66](tasks/R66.md) · [R67](tasks/R67.md)

Runtime edits use drafts, single restores write immediately and other pages mix local preferences, automatic saves and separate form submissions.

- **Option A** — Preserve the current timing with stronger receipts and warnings.
- **Option B** — Stage ordinary configuration edits and restores until Save. Label immediate actions, browser-local previews and irreversible operations separately.

- **Option C** — Automatically persist valid changes and allow undo for reversible edits.

**Original recommendation** — Prefer the second option. Keep independent note and settings drafts, avoid overwriting concurrent values and distinguish persistence from activation.

**DQ32 · C · D469** — Autosave all eligible settings including session notes and ordering. Submit valid toggles and choices immediately and coalesce text or number edits. Keep invalid or failed input recoverable. Prevent stale writes, isolate scopes, distinguish saved from active and offer undo for reversible changes. Sensitive grants, credential changes, broad resets and irreversible actions still require explicit confirmation. Saving must not initiate paid work.

## DQ33

**How should model use be disclosed and confirmed?** · Approved C · D470

[UX39](console-settings-audit.md#ux39) · [UX47](console-settings-audit.md#ux47) — [R67](tasks/R67.md) · [R66](tasks/R66.md)

Capability probes and extraction can issue several requests. Import approval comes later. Providers may be local or external.

- **Option A** — Always require an explicit confirmation for each invocation.
- **Option B** — Show planned work, destination and possible cost before first use or batch execution, with explicit actions for subsequent operations.

- **Option C** — Keep the cost notice visible and execute on click without additional billing prompts.

**Original recommendation** — Prefer the second option with visible disclosures on every relevant action. Confirm again when scope changes materially. Keep previews local and preserve existing gateway controls.

**DQ33 · C · D470** — Keep possible recipients, request scope and charges visible before execution. Clicking runs the operation without fee prompts even for first use, target changes, batches and retries. Preserve budget enforcement. Distinguish connectivity from inference and paid extraction from importing selected results. Show progress, allow pausing between segments and retry only failures.
