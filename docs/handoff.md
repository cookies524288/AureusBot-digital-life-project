# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), [3.262](tasks/3.262.md) (D427), [3.263](tasks/3.263.md) (`f5911217`, D428), [3.264](tasks/3.264.md) (`32f316bc`, D429), [3.265](tasks/3.265.md) (`7dea2a10`, D430), and [3.266](tasks/3.266.md) (`e34c6be3`, D431).

[3.267](tasks/3.267.md) (D432) is implemented locally on `main` and awaiting maintainer acceptance:
- Repurposed the bot-facing self-behavior timeline (`working_memory_activity_log`) to keep the latest 10 (`focus_activity_retain = 10`) chronological tool calls (tool name + key arguments + status + one-line result, untruncated), interleaved inner monologues, and actions—excluding legacy `state` entries.
- Removed cross-session monologue isolation (`target_scope` filtering in `GlobalMonologueBuffer` and fallback queries), added the non-disclosure prompt reminder, documented the standing rule in `AGENTS.md` and `docs/10-decisions.md`, and added a privacy risk notice in `README.md`.
- Updated `GET /api/timeline` to exclude `cognitive_state`, `hormone_triggered`, `boredom_triggered`, and `boredom_relieved` by default (still queryable via explicit `types=`), added `EVENT_TOOL_CALLED` (`tool_called`), expanded monitor snapshots to `max(50, focus_activity_retain)`, and synchronized `/timeline` labels and the `工具与独白` filter.

## Pending observations

- [3.267](tasks/3.267.md) (D432): restart root `Aureus.exe` and verify:
  1. Bot context (`自我轨迹`) shows at most 10 chronological entries combining tool calls (with arguments and untruncated one-line results), inner monologues, and actions, with no `state` entries and with the non-disclosure reminder.
  2. Frontend `/timeline` hides `cognitive_state`, `hormone_triggered`, `boredom_triggered`, and `boredom_relieved` by default, displays `工具调用` and `内心独白` with full pagination, and offers the `工具与独白` filter.
  3. Cross-session monologues remain shared with the non-disclosure reminder rather than isolated.
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
