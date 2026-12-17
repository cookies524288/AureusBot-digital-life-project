# Phase 3 Handoff

## Current baseline

- [D401 memory and learning reliability](tasks/memory-learning-reliability.md) follows D400. The repair covers automatic recall, profile and jargon revalidation, nighttime consolidation, mixed learning sources, archived image search, caption reuse and rebuilding stale image vectors. The existing overview and Monitor show aggregate outcomes in Chinese. See the task for timings, regression coverage and limitations.
- On `e84efc87`, the final offline runs passed 4,003 backend and integration cases, 89 Chromium cases and 365 console tests. One external interoperability fixture was unavailable. The temporary upgrade, wheel, source archive and static checks passed. The translation dictionary retains 153 earlier line-length warnings. See the [test record](tasks/memory-learning-reliability.md#integrated-offline-verification).
- [D400 Planner judgment](tasks/supplemental.md#one-round-planning-and-judgment), [D399 incoming images](tasks/supplemental.md#incoming-emoji-and-background-recognition) and [D398 QQ Zone](tasks/supplemental.md#qq-zone-browsing-and-replies) passed maintainer acceptance. The Planner includes emotional judgment with the action. Session notes, persona and expression checks still use Judge separately. Registered QQ emojis bypass image recognition. Misses and image files run in the background. QQ Zone posting and commenting remain separate opt-ins.

## Pending acceptance and next steps

1. The maintainer should restart the root `Aureus.exe` to try D401. Confirm that a busy conversation retains eligible memories, a small quiet conversation progresses during an eligible nighttime check, and an unsupported definition disappears from subsequent requests. Check Overview under additional status or open Monitor for the reason when a step waits.
2. Confirm that saved pictures appear before indexing. Search by a saved caption, then check similarity after a compatible index is ready. Confirm the saved description appears once per attachment. In an opted-in conversation, verify that expression and jargon counts advance independently when each has ten valid originals.
3. Keep [the default system opening](tasks/supplemental.md#english-system-prompt-opening) on the observation list. The English declaration should appear on line three of Planner and Replier previews, before the identity block. Saved custom openings take precedence. Live model quality, cost and latency remain unmeasured.
4. Continue remaining [Phase 3 features](08-roadmap.md) before resuming release acceptance. Use the [Developer Handbook](handbook/README.md) for subsystem entry points.

## Pitfalls

- The natural recall limit is the smaller of 900 characters and `memory.max_recall_chars`. [D402](tasks/supplemental.md#shared-natural-recall-count) gives memories and facts one automatic recall count, default 5. Confirm one control after restart and check a mixed conversation. Learning still requires per-session consent. The one-hour quiet rule applies to short batches during nighttime idle checks. Model availability, energy, optional budgets and permissions still apply.
- Migration `0023_jargon_support` preserves older decisions. If legacy evidence becomes uncertain, a new supported judgment is required. Downgrade refuses to discard populated decision support. Never overwrite a partially migrated data root with a guessed baseline.
- Use synthetic data and fake organs only. Do not open real user data, private MaiBot data or secrets. Do not launch or restart the installed application. Keep Windows checks isolated from the running instance.
- The scoped Pyright run that included `planner_tools.py` completed successfully after about 37 minutes. Allow time for that file. These focused checks do not establish release acceptance.

## Paused Windows release acceptance

- [3.246 governance](tasks/3.246-governance.md) remains paused by maintainer decision. A–E passed offline. F and G remain open. Windows run `49573092100` on `0191e19b` passed the strict gate with 6,237 pytest passes and two skips. That evidence applies only to that revision. Worker restart and health, 3.141/3.142/3.145 checks and a final unique console build remain open.
- The 24-hour `fd5ff5c9` soak completed 1,440 windows and 8,818,697 requests without failed windows or non-2xx responses. The write-performance gate failed. There were 89 samples across 74 windows over 250 ms, including peaks of 10,084.2 ms for `inbox.add` and 8,373.0 ms for `timeline.write`. The integrity check and two 60-second comparisons cannot clear that failure. Retain the full evidence and report paths in the governance task.
- After Phase 3, reassess 72-hour and seven-day durability, fault drills, million-record capacity, dependency licenses, clean-machine upgrade and rollback, worker health, maintainer acceptance and the final full gate. The inventory covers all 106 extras. Compare notices and embedded components against the locked release package before accepting.
