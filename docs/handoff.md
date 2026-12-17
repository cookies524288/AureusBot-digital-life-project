# Phase 3 Handoff

## Memory and learning reliability

[D401](tasks/memory-learning-reliability.md) starts from the accepted D400 baseline. Implement P0 recall, consolidation and evidence integrity before P1 learning and image repairs, then P2 lookup performance and diagnostics. Use synthetic offline checks only. The maintainer authorized pushing the reviewed result to main.

## Planner judgment

[D400](tasks/supplemental.md#one-round-planning-and-judgment), Phase 3.15 item 21, passed maintainer acceptance. The focused run passed 1,404 backend and 364 console tests. Pyright stalled on `planner_tools.py` as on the earlier baseline. Live token usage and latency remain unmeasured.

Planner now returns emotional judgment with the action. The former Judge timeout and saved `judge_task` are inactive. Session-note, persona and expression checks still use Judge independently.

## Incoming images

[D399](tasks/supplemental.md#incoming-emoji-and-background-recognition) passed 200 focused offline tests and maintainer in-product acceptance. Registered QQ emoji matches bypass VLM recognition. Misses and images sent as files run in the background. With a single model permit, the next turn can cancel unfinished recognition. Collection remains opt-in.

## QQ Zone

[D398, Phase 3.161 / 3.208](tasks/supplemental.md#qq-zone-browsing-and-replies) passed 532 offline tests and maintainer in-product acceptance. Existing saved settings still apply. Public posting and commenting have separate opt-in switches.

Migration 0022 retains the prior read and reply state. SnowLuma's HTML feed supports a window of up to 50 posts. Checks for replies on older threads rotate during visits. Only replies supplied by QQ can appear. Keep further automated checks offline.

## English system prompt opening

[Phase 3 prompt management](tasks/supplemental.md#english-system-prompt-opening)
updates the default `system_opening`. After restarting the root `Aureus.exe`,
check the Planner and Replier previews. The English declaration should
appear on line three, followed by the existing identity block. Saved
custom openings continue to take precedence.

## Paused Windows Release Acceptance

[Governance task](tasks/3.246-governance.md) · [Roadmap](08-roadmap.md) · [Developer Handbook](handbook/README.md)

## Baseline and Pending Acceptance

- A–E passed offline; F and G are not cleared. D390 thought slot is merged. Local isolated candidate `b6bfdcac` passed 6211 tests with 4 skipped; this is not evidence for the latest commit.
- Windows quality run `49459558887` for `ba088831` passed both strict reports, but pytest had 18 and 16 failures respectively. The second job took 179 minutes 37 seconds and did not time out.
- Windows acceptance `49491339282` for `c1ee2441` failed only the full pytest suite: 6204 passed, 8 failed, 4 skipped. Workbench and six animation tests did not fail again. Failures remain in PDF, WAV, model selection, both key-page widths, organ page, theme package, and inbox tests.
- Windows acceptance `49504594860` for `008e1c5e`: 6223 passed, 7 failed, 4 skipped. Failures involved PDF, WAV, receipt draining, both key-page widths, material package, and inbox. The local 1500ms delayed-directory response for the material package did not reproduce; no extra wait was added.
- Run `49515396933` for `360d8732` was cancelled at the 3-hour limit without a strict report. Run `49520744467` for `356ad5d0` passed media prechecks; pytest had 6228 passed, 4 failed, 2 skipped. Failures: chat history arrived first, key-page first paint at both widths (1220.3 and 1290.8ms), and memory graph (1052.5ms). Check segmented timing and strict report.
- Strict report for `49520744467` on `356ad5d0` passed; pytest was 6228/4/2. For `bb79b12e`, strict gate summary in `49551533551` passed but pytest was 6232/4/2: key page first paint at 390/1280 was 2398/1454.5ms, people page at 390 was 1671.1ms, and the monitor-notice test failed its regex. Worker health was not verified.
- Run `49540005129` for `0516b51f` ended in failure: strict report passed, but pytest had 6229 passed, 3 failed, 2 skipped. Failures were key-page first paint at 390/1280 (1322.3/1155.9ms) and material-package delete confirmation timeout. Its key-page baseline did not include the cache-clear step and cannot represent the result after the `0191e19b` fix.
- Latest Windows run `49573092100` for `0191e19b` succeeded: pytest had 6237 passed, 2 skipped, and the strict release gate passed; neither key-page width failed again. The report still does not verify worker restart/live health, 3.141/3.142/3.145 focused tests, or the final unique console build.
- D392: 143 checks across five files passed. Offline package checks for `bb79b12e` passed for three forced-exit retries, hot-log recovery, and 128 contacts. Windows full run `49551533551` ended with four pytest failures; do not automatically overwrite a partially migrated database committed by an older version.
- License inventory covers all 106 extras. Byte counts and SHA-256 for four upstream license/notice originals across three packages were independently checked and recorded in `THIRD_PARTY.md`; comparison against the locked release package and its embedded components remains pending.

## Next Steps

1. Continue checking long-duration reliability and focused gaps; automatically skipped tests do not count as passes. The user has authorized pushing `main` and running full manual acceptance.
2. The 24-hour durability run `fd5ff5c9` completed: 1440/1440 windows, 86400.36 seconds, 8,818,697 requests, zero failed windows/non-2xx responses; process PID 46176 exited. `scripts/check_soak.py` integrity validation passed, but 74 windows exceeded 250ms write-held time (89 operation samples); peak `inbox.add` was 10,084.2ms (`body` 10,025.4ms), and `timeline.write` was 8,373.0ms (`transaction_exit` 8,156.0ms). The tool validates completeness only, not performance acceptance; the durability performance gate failed. Two same-scale 60-second synthetic comparisons: no background writers, 5161 requests and zero overruns (approval-write peak 75.4ms); default writers, 4711 requests and one `inbox.add` overrun at 401.9ms. These show only that the short runs did not explain the long tail; they do not establish causation. Full findings and report paths are in `tasks/3.246-governance.md`.
3. As decided by the user, pause further 3.246 governance after consolidating this round's evidence and work on the remaining Phase 3 features first. Reassess 72-hour/7-day durability and total release acceptance after all Phase 3 features are complete. The 24-hour write-performance result remains a failed baseline and must not be superseded by short tests. Remaining items include long-term fault drills, million-record capacity, dependency-license review, clean-machine online/offline install-upgrade-rollback, formal worker-health checks, maintainer hands-on acceptance, and a final full gate on a clean candidate.

## Safeguards

- Do not read secrets, `.env`, real `aureus_home/`, or private MaiBot data; do not call real models or deploy.
- Do not relax assertions or performance thresholds; do not substitute an isolated rerun for full release acceptance.
