# Phase 3 repair · Shared platform settings

Status: Complete. Offline acceptance passed. Maintainer observation pending.

Design: D491

## Read First

Read D461, D463, D469, D472 and D491, the Phase 3 console acceptance in roadmap 08, the frontend handbook and the inbox contract. Inspect `routes/config/settings.tsx`, `settings.css`, `qq-fields.ts`, `settings-controls.tsx`, `qzone-settings.tsx`, `routes/inbox/qq-settings` and the UI icon registry.

## Goal and Acceptance

The console and every platform use one settings template. QQ must have the same header actions, search and section navigation, scrollable detail card, compact aligned rows, help and feedback at desktop and phone widths. Scrolling must never place a control underneath a save bar.

## Change Summary and Interfaces

Keep the two route entries. RuntimeSettings owns the header, feedback and editing state. Supply SettingsLayout with sections, search results, callbacks, change counts, notices, actions and selected content. Use existing UI controls and registered icons for matching actions, including folder, discard, save, return, field reset and list edits. Keep clear accessible Chinese names, visible wording where the consequence matters and current theme support. Avoid separate platform layout CSS.

## Configuration

No API, setting, data or permission changes.

## Behavioral Details and Edge Cases

- Use the existing QQ groups as sections with connection first. Omit empty sections. Connection always has status and account verification. Present one selected section. Preserve read-only diagnostics and QQ Zone topic summaries and limits. Keep the shared field row in all groups, including wide windows.
- Search, legacy links and field links select the correct group, reveal advanced fields and focus the target. Preserve keyboard navigation, return to platform, per-section change counts and scope-specific drafts across section changes. Keep status sampling independent of the selected QQ group.
- Use the same top actions and password handling. Keep site maintenance and global editors out of QQ, including when the selected group is named advanced. Preserve automatic persistence, validation, protected confirmation, discard, restore, undo and error feedback.

## Tests and Substeps

1. Update React tests and the existing browser workflows in tests/web for section selection and shared controls. Exercise search, account linking, saved values, protected edits and isolation. Check QQ Zone geometry, scroll reachability and absence of overlap at phone and desktop widths using synthetic data.
2. Review the source and tests, rebuild the tracked console and verify the package. Record local acceptance and leave the launcher restart to the maintainer.

## Self-Check

- [x] `npm run check` passed TypeScript, UI guardrails and 496 tests in 91 files. The synthetic troubleshooting test confirms that a populated platform section cannot expose global maintenance.
- [x] Source browser checks covered gestures, heading, organ links, action styles and validation. All 26 packaged browser cases passed across the initial run and the corrected keyboard rerun. The inventory test traversed nine global and four QQ sections and matched every visible configuration key once. At 375 and 1560 px the final QQ Zone input passed hit testing after scrolling. At 375 and 1280 px the shared column widths, saved values, scoped drafts and account confirmation passed.
- [x] `scripts/build_console.py --check` matched 154 files. Ruff, formatting and Pyright passed for the five changed browser test files. Handbook export, core documentation hygiene and whitespace checks passed.

## Known Pitfalls

The former QQ sticky footer covered the field list during scrolling. The former wide two-column grid made list controls stretch while neighboring rows stayed empty. Check an expanded advanced section and the last field in a scrolled panel.

## Out of Scope

Other platform implementations, new artwork, routing or backend changes, live services and user data.

## Open Design Questions

None.

## Acceptance Review

Initial browser review found that the current schema supplies no fields to the fifth declared QQ group, troubleshooting. Opening it displayed an empty card. The revised layout shows four populated sections and retains existing schema assignments. A synthetic case exercises the reserved section. Errors in other sections now link to the invalid input and preserve its draft.

The old keyboard test focused an offscreen row immediately after a deep link. The resulting scroll closed the help popover before Space could dismiss it. The corrected test uses the linked row, checks the exact technical key and sends a real Space key event. Field help still dismisses on scroll.

D77 approved source `221bcdf40` and console `500a18c0b`. Both entries use one SettingsLayout, one field renderer and the existing draft and confirmation paths. Reviewed desktop and phone screenshots in both themes. No backend or user data changes. Verify the shared layout after the maintainer restarts the root launcher.
