# 3.138 Persona-Page Candidate Contract

- Persona is a dedicated page, not an alias for runtime settings. New-shell main navigation, the overview shortcut card, and `/#persona` all open `/persona`; migrated settings/image routes, remaining unmigrated routes, and `/legacy` remain available.
- `GET /api/settings` is the page's sole read. Mutable Persona, Behavioral Style, and Expressive Style are edited separately; locking prevents autonomous growth only, not user edits or rollback. Show the latest three versions in server order, oldest to newest; distinguish preview from full text; allow rollback to an empty version; expanding full text is read-only. After confirmation, call `POST /api/settings/rollback`; preserve history and let the server append a version under current rules.
- After confirming body save, `PUT /api/settings` includes only the target layer. After confirming lock save, send all three explicit booleans. Single-item restore-to-default retains its existing no-second-confirmation behavior; `POST /api/settings/locks/restore-default` includes only the target layer and does not save other unsubmitted switches.
- In the profile section, edit name, nickname, gender, birthday, user's preferred form of address, platform accounts, and invariant persona. Submit after entering the current password and confirming. Do not write back unchanged legacy gender; support full-width/half-width commas in nicknames; split each account line at the first colon. Submit the password only for the confirmed write; never cache or log it. Clear the password after submission (re-enter if needed), but retain non-password drafts. Treat writes as successful only after server receipt and reread; never present a draft as a saved result. Distinguish readback failure from write failure; do not resend automatically.
- Background reads must not overwrite drafts. Save/rollback clears only the confirmed draft, not edits in other sections. A read-denial 403 must not show old server data; a password-error 403 does not log out and retains non-password drafts. Public authentication handles 401 and clears the session; drafts do not cross sessions. Show failure reasons; do not resend automatically.

## Open Design or Wiring Acceptance

- Text saves keep the D63 overwrite policy. Lock edits send the displayed baseline as `expected_locks` so untouched fields keep concurrent changes. Effective lock changes notify other clients without creating text history. Within the session, readback synchronizes `bot_pronoun` without changing session or clearing other-page caches. After switching sessions, late save receipts must not update old drafts, show old success notices, or trigger extra reads.

## Synthetic Acceptance

- `npx --no-install tsc --noEmit` and `npm test` passed: 19 files, 88 cases, including 4 persona-specific cases.
- `python -m pytest -qx --tb=short tests/web/test_console_persona_candidate.py tests/web/test_settings_api.py tests/web/test_settings.py`: 66 passed (17.28 seconds). Three use isolated Chromium, temporary identity files/version store, and real FastAPI to verify body, same preview/full text, confirmation cancel/rollback, lock/unlock/restore default, password denial, reread without resend after receipt, revocation, and session switch; synthetic HTTP middleware controls only failure branches.
- Manually reviewed dark-theme screenshots at 390px/1280px; browser asserts no horizontal overflow. Focused Python Ruff, formatting, and Pyright passed; legacy-shell browser tests were not run and production entry was not switched.

## Joint Build Acceptance (Baseline `96414569`)

- Offline `npm ci`, 97 `npm test` cases, and `npm run build` passed. Real temporary settings API, static entry, and Chromium contracts totaled 82 cases; cover legacy bookmark, real overview-card click, accurate 401 relogin, immediate timeline form-of-address update after gender change, and late real save receipt across sessions not overwriting new drafts or triggering rereads.
- At 390px, persona first paint was 44.4ms and cached p95 19.6ms; at 1280px, first paint 62.8ms and cached p95 19.1ms. Twenty overview→persona switches at each size triggered no additional settings reads; overview does not prefetch settings.

## Final Joint Acceptance (Baseline `9b92f290`)

- Keep configuration, images, platforms, monitor, people, and profiles routes. Offline install, 98 unit tests, TypeScript, and Vite build passed; 7 new-shell API/screen test files had 53 passes (131.94 seconds); Python changes passed Ruff/format/Pyright.
- On mobile navigation, only add line wrapping while keeping labels unwrapped, avoiding vertical text after adding Persona. After rebuilding, 20 focused screen cases passed (persona, auth/logout, settings, image and QQ-settings entry points); screenshots at both release sizes passed review.
- Final first paint / cached p95: 390px 49.5ms / 18.3ms; 1280px 64.5ms / 19.5ms. Twenty page switches at each size had no additional settings GET. Contracts for post-save form-of-address synchronization and late cross-session receipts passed on the final artifact.
- All API and browser services used temporary synthetic identity files and databases. No real persona was read, no legacy shell script or production instance was used, and nothing was pushed.
