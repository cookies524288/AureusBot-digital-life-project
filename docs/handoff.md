# Phase 3 · Shared interaction context

## Current baseline

The maintainer accepted all prior tasks at a53e46304, including work through [3.274](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md), [rounds 1–8](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md) and the [5.1 CLI inventory](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/5.1.md). Historical task statuses describe the review at the time. See the [milestones](08-roadmap.md) and [task archive index](tasks/README.md).

The current implementation is [3.275](tasks/3.275.md) under [D500](decisions-archive-d401-d500.md#d500--unify-interaction-context-and-dispatch-inspection-2026-12-22). Schema 0031 and existing user settings are unchanged. See [four memory time scales](02-architecture.md#memory-across-four-time-scales), [assembly and page transitions](handbook/behavior.md#shared-interaction-context) and [QQ regressions](../AGENTS.md#qq-regression-checks).

Ordinary chat, lobby, initiative and Qzone share a memory renderer and one current page. Selection and live action checks remain with their owners. The [authenticated monitor](handbook/frontend.md#memory-and-learning) can show private content and media from the last attempted Planner request. Its live page and on-demand memory views have independent lifetimes.

## Pending maintainer observation

The main session approved 3.275 through `9642f7f98` after [D77 offline review](tasks/3.275.md#acceptance-review). The 81-file regression passed 1,923 cases before the final Replyer history fix. The focused reruns, 333 synthetic QQ replays, 516 console tests and eight monitor browser cases passed. One earlier automatic recall search-count assertion failed once and passed on repeat with unchanged assertions. No release or live trial was run.

- After a maintainer restart of the root `Aureus.exe`, inspect a chat before and after scrolling. Check the single current page, off-page target, conditional reduction notice and independent QQ action candidates. Check a Qzone thread after returning to another chat for attribution and unconfirmed delivery.
- Compare the latest Planner request, copied text, image positions, live page and memory in the monitor. Treat copies as private. [Offline tests and measurements](tasks/3.275.md#acceptance-review) use fabricated sources and simulated calls. Provider behavior and actual costs remain unmeasured.
- Earlier `tool_v1` activity can record selection as success. Only a verified receipt establishes delivery. Keep legacy summaries intact. The next decision is D501. The roadmap has 419 of 420 lines.

## Release evidence and pitfalls

- Retain the [earlier measurements and deferred work](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned). At 3.246 one concurrent trial exceeded the 250 ms write hold and the 24-hour trial also recorded an overrun. A Windows Graph first paint took 1,311 ms against 1,000 ms. These measurements belong to older revisions.
- Use the [developer guide](11-dev-guide.md) for a clean candidate, windowed soak, worker health and Windows installation and recovery evidence. Preserve the original trial under 'E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809'. D387 and D403 govern continuous integration. Launcher restarts belong to the maintainer.
