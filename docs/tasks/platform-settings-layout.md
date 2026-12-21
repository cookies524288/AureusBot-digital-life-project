# Phase 3 repair · Shared platform settings

Status: Ready for Implementation

Design: D491

## Read First

Read D461, D463, D469, D472 and D491, the Phase 3 console acceptance in roadmap 08, the frontend handbook and the inbox contract. Inspect `routes/config/settings.tsx`, `settings.css`, `qq-fields.ts`, `settings-controls.tsx`, `qzone-settings.tsx`, `routes/inbox/qq-settings` and the UI icon registry.

## Goal and Acceptance

The console and every platform use one settings template. QQ must have the same header actions, search and section navigation, scrollable detail card, compact aligned rows, help and feedback at desktop and phone widths. Scrolling must never place a control underneath a save bar.

## Change Summary and Interfaces

Keep the two route entries. Use a single shared React layout in RuntimeSettings for both. Supply the title, scoped actions, sections and selected content. Use existing UI controls and registered icons for matching actions, including folder, discard, save, return, field reset and list edits. Keep clear accessible Chinese names, visible wording where the consequence matters and current theme support. Avoid separate platform layout CSS.

## Configuration

No API, setting, data or permission changes.

## Behavioral Details and Edge Cases

- Use the five existing QQ groups as sections with connection first. Present one selected section. Preserve status, account verification, read-only diagnostics and QQ Zone topic summaries and limits. Keep the shared field row in all groups, including wide windows.
- Search, legacy links and field links select the correct group, reveal advanced fields and focus the target. Preserve keyboard navigation, return to platform, per-section change counts and scope-specific drafts across section changes. Keep status sampling independent of the selected QQ group.
- Use the same top actions and password handling. Keep site maintenance and global editors out of QQ, including when the selected group is named advanced. Preserve automatic persistence, validation, protected confirmation, discard, restore, undo and error feedback.

## Tests and Substeps

1. Update React tests and the existing browser workflows in tests/web for section selection and shared controls. Exercise search, account linking, saved values, protected edits and isolation. Check QQ Zone geometry, scroll reachability and absence of overlap at phone and desktop widths using synthetic data.
2. Review the source and tests, rebuild the tracked console and verify the package. Record local acceptance and leave the launcher restart to the maintainer.

## Self-Check

- [ ] TypeScript, UI checks and frontend tests pass.
- [ ] Browser checks cover both layouts, controls, navigation and persistence.
- [ ] The bundled console matches source. Documentation and whitespace checks pass.

## Known Pitfalls

The former QQ sticky footer covered the field list during scrolling. The former wide two-column grid made list controls stretch while neighboring rows stayed empty. Check an expanded advanced section and the last field in a scrolled panel.

## Out of Scope

Other platform implementations, new artwork, routing or backend changes, live services and user data.

## Open Design Questions

None.

## Acceptance Review

Pending.
