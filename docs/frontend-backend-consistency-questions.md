# Round 4 · Approved design decisions

[Audit](frontend-backend-consistency-audit.md) · [Repair tracker](frontend-backend-consistency-tracker.md) · [Decision log](10-decisions.md)

Approved on 2026-12-20. D455–D460 supersede the initial proposals at 8814e399. The next round prioritizes simplifying console settings and tooltips. Verify that a first-time user can predict the effect, scope, timing and reversibility without knowing internal mechanisms. Keep irreversible consequences visible without hover.

| Question | Task | Findings | Status |
|---|---|---|---|
| [DQ18](#dq18) · Source-specific owner grants | [R42](tasks/R42.md) | [FC01](frontend-backend-consistency-audit.md#fc01), [FC02](frontend-backend-consistency-audit.md#fc02) | Approved D455 |
| [DQ19](#dq19) · Always-on working memory | [R47](tasks/R47.md) | [FC07](frontend-backend-consistency-audit.md#fc07), [FC09](frontend-backend-consistency-audit.md#fc09) | Approved D456 |
| [DQ20](#dq20) · Disable or permanently remove selected memories | [R48](tasks/R48.md) | [FC08](frontend-backend-consistency-audit.md#fc08) | Approved D457 |
| [DQ21](#dq21) · Retire memory.max_results | [R48](tasks/R48.md) | [FC18](frontend-backend-consistency-audit.md#fc18) | Approved D458 |
| [DQ22](#dq22) · Time-based sticker repeat suppression | [R49](tasks/R49.md) | [FC20](frontend-backend-consistency-audit.md#fc20) | Approved D459 |
| [DQ23](#dq23) · Separate private and group response windows | [R50](tasks/R50.md) | [FC21](frontend-backend-consistency-audit.md#fc21) | Approved D460 |

## DQ18

### Source-specific owner grants

Approved · D455 · [R42](tasks/R42.md)

A manual edit must neither leave stale trust nor revoke separate verification. Track profile, verified and internal grants independently. Revoke a removed source immediately and at startup. Show effective sources, support explicit complete external revocation and let the owner review uncertain legacy links without granting unproven privileges. Preserve contacts, history and internal access. Validate competing ownership before persistence, including concurrent edits. No partial file, directory, version or live changes.

## DQ19

### Always-on working memory

Approved · D456 · [R47](tasks/R47.md)

The two switches produced inconsistent public drafts and stalled local learning. Retire only heartbeat.working_memory_enabled and heartbeat.focus_working_memory_enabled. Accept all legacy values as obsolete, disclose changed behavior, and always run ordinary and curated working memory. Enforce current exclusion revisions before adoption across chat, lobby and Qzone. Preserve learning and source permissions, historical material, capacity settings, and all independent long-term memory controls.

## DQ20

### Disable or permanently remove selected memories

Approved · D457 · [R48](tasks/R48.md)

This supersedes D99 only for selected text memories. Keep language learning and bundle management separate. Replace the ambiguous removal switch with explicit disable, restore and permanent removal actions. Disable retains content without recall. Upgrade old reversible removals to disabled without data loss. Require a distinct, confirmed destructive intent, including batch counts and plain tooltips. Legacy reversible requests must never delete. Delete selected memory content, edits and retrieval copies irreversibly, retaining only necessary exclusion identifiers to prevent the same source rebuilding it. Preserve append-only chat, timeline and audit originals, protected entries and independent unselected records. Recheck stale work. A new independent source remains eligible.

## DQ21

### Retire memory.max_results

Approved · D458 · [R48](tasks/R48.md)

No active retrieval path uses this limit. Remove it from the schema, console and examples. Load old files compatibly without changing automatic, explicit, profile, character or exploration limits.

## DQ22

### Time-based sticker repeat suppression

Approved · D459 · [R49](tasks/R49.md)

A single suitable image may still win. Describe the existing per-image cross-session weight reduction accurately. Count only successful sends. Zero disables the timed factor only. Retain recent-use diversity, independent follow-up and duel limits and legacy compatibility.

## DQ23

### Separate private and group response windows

Approved · D460 · [R50](tasks/R50.md)

Different conversation rhythms need separate tuning. Keep initiative.answer_window_hours for private contacts and add initiative.group_answer_window_hours with the same bounds. Both default to six hours. Preserve private overrides and prior six-hour group behavior. Persist the effective window at send time for new contacts. Recover using original send time and first eligible incoming message, strictly before expiry. Use the prior private setting or group six hours for legacy pending records lacking a snapshot. Never resettle completed contacts. Preserve response eligibility and D437 cooldowns.
