# 3.138 Monitor Page Contract

- `/monitor` is status; `/monitor/logs` is logs. The intended production wiring maps legacy bookmarks `/#monitor` and `/#monitor/logs` to these routes respectively. Status and logs load mutually exclusively on demand; do not prefetch the other view.
- **Status:** reuse `thinking/current_task/energy_level/energy_tier/state_text` from `/api/overview`; show “unlimited” for empty energy and `0%` for zero. The three timeline groups use `hours=72&limit=10&types=hormone_triggered,judgment`, `hours=24&limit=12`, and `hours=720&limit=6&types=persona_changed,identity_changed`. Keep newest first; allow body/metadata expansion; mark both private visibility types “user only.” No chart or spending API exists; do not fabricate data.
- **Logs:** read only `/api/monitor/issues`; `hours` is 1/24/168, `level` is empty/warn/error, and `source` is empty/model/channel/background/startup. Keep server order, reuse cards by key, and do not close expanded details during polling. Show title, level, source, count, first/last time, impact, recommendation, category/module/function; do not show samples or raw exceptions.
- Poll in the background every 10 seconds while each view is visible; do not poll after leaving the route or hiding the document. Show a 3-second wait for first load without cache and explicit refresh; do not show a wait for background cache refresh. Retain log filters and fetched content in memory; the shell clears them on logout.
- On ordinary failure, show the real reason and retain existing content. Let the authentication layer handle 401; on 403 clear only the relevant monitor cache without globally logging out. Old filters and late results from a page already left must not overwrite the current view.
- The candidate must pass focused frontend tests and an isolated Chromium contract using a loopback synthetic service before review. Production entry, full-shell bookmarks/auth redirects, and performance require later serial wiring acceptance.

## Candidate Verification

- `npm test -- src/routes/monitor`: 7 tests; `tsc --noEmit`: passed.
- `test_console_monitor_candidate.py`: 3 tests (390/1280px logs and mobile status), real same-origin API, temporary DB, isolated Chrome. Only the 10-second timer is replaced to drive visibility/page-leave polling; API responses are not replaced. Error states are controlled by synthetic-service middleware.
- `test_monitor_issues.py`, `test_log_digest.py`: 5 tests; the 8 tests above took 9.50 seconds total. Focused Python Ruff, formatting, and Pyright passed.
- Legacy-shell browser tests were not run; no production route was switched, and this does not claim full-shell refresh/navigation performance is met.

## Production-Wiring Verification (2026-11-30)

- Fixed baseline: release `93ac2a7c` plus monitor candidate `82186c8a`; candidate commit in this tree: `bfae779f`. Wiring commit `81d1c4d9` added only known-page registration, on-demand routing, main navigation and overview shortcut, legacy bookmarks, and authentication destinations; other unmigrated routes continue through `/legacy#corresponding-page`. This record does not claim a release.
- `test_console_monitor.py` uses the actual release build, real same-origin API, temporary database and synthetic logs, and isolated Chromium. It covers main navigation and overview shortcut, legacy logs bookmark, log filtering/empty state, 403 cache clearing without logout, and accurate 401 login redirects for status and logs. It asserts the monitor module is independently built and refreshes the logs bookmark directly to the logs view.
- Both viewport metrics were measured from the same final build. First paint starts at new-document load and ends when the title, primary data, and refresh button are usable. After warming overview, status, and logs, execute 20 overview→status→logs transitions with the fixed D313 cache clock: assert zero additional GETs within TTL, then measure real-time p95 for entering status/logs. Advance cache clock past 10-second TTL, re-enter status/logs, assert status summary and its three timeline requests refresh once, and current log-filter request refreshes once; following transitions reuse the refreshed cache. The candidate contract separately drives 10-second background polling, visibility, and page-leave behavior.

| Width | Status first paint | Legacy logs-bookmark first paint | Status cache p95 (20 runs) | Logs cache p95 (20 runs) | Extra GETs |
| --- | --- | --- | --- | --- | --- |
| 390px | 45.8ms | 38.5ms | 25.3ms | 25.5ms | 0 |
| 1280px | 37.2ms | 74.5ms | 25.2ms | 26.2ms | 0 |

- `npm test`: 17 files, 80 tests passed; `npm run build`: TypeScript and 202-module build passed.
- `python -m pytest -qs --tb=short tests/web/test_console_monitor.py tests/web/test_console_monitor_candidate.py tests/web/test_console_assets.py tests/web/test_console_browser.py tests/web/test_monitor_issues.py tests/web/test_log_digest.py`: final combined run, 31 passed in 45.19 seconds. Includes existing new-shell login/forced-password-change/logout/launcher-receipt/unmigrated-bookmark contracts and four overview-timeline groups; no legacy-shell browser tests.
- Ruff, formatting, and targeted Pyright passed for five changed Python files. Reviewed dark-log screenshots at 390/1280px; no horizontal overflow.
- Before re-verification, an existing Chrome debug-port file was briefly locked; the isolated rerun passed. A cache warm-up wait that depended on dynamic content was corrected to use actual DOM and the combined run passed. Build still reports existing runtime resolution for `/assets/ark-pixel.woff2`; candidate build has existing `use client` dependency hints; pytest has an existing async-fixture deprecation warning.
- No production instance was touched, not pushed. The public test listener-port helper was not copied into this baseline; the later main-session integration checkout, which already includes it, must reference it and rebuild before serial acceptance.

## Joint Baseline Recheck with People and Profiles

- Based on `0c57c003` with monitor wiring integrated; preserve `/people`, `/memory/profiles`, and fallback for unmigrated routes. The monitor synthetic service reuses the existing loopback-port helper. In Chrome, both overview private-message and monitor cards open the correct new page after actual click; unmigrated persona card remains `/legacy#persona`.
- At 390px, status/logs first paint: 47.6/36.1ms; 20-run cache p95: 25.1/25.1ms. At 1280px, first paint: 38.0/38.0ms; cache p95: 18.2/25.1ms. Both had zero extra GETs and accurate 401 redirects for status and logs.
- Offline install of 119 packages, 84 frontend tests, TypeScript, and 211-module build passed. Combined run for monitor's two contracts, static entry, shell, port, private messages, people, profiles, and log APIs: 55 passed (114.25 seconds). Ruff/format/Pyright passed for five changed Python files. No legacy shell was run, no production instance was touched, and nothing was pushed.
