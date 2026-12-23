# Phase 3 · Shared interaction context

## Current baseline

The maintainer accepted all prior tasks at a53e46304, including work through [3.274](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md), [rounds 1–8](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md) and the [5.1 CLI inventory](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/5.1.md). Historical task statuses describe the review at the time. See the [milestones](08-roadmap.md) and [task archive index](tasks/README.md).

The runtime baseline is D499 with schema 0031. Use the [four memory time scales](02-architecture.md#memory-across-four-time-scales), [developer handbook](handbook/README.md) and [QQ regression cases](../AGENTS.md#qq-regression-checks) for current behavior.

The maintainer approved [D500](decisions-archive-d401-d500.md#d500--unify-interaction-context-and-dispatch-inspection-2026-12-22). [3.275](tasks/3.275.md) is ready for implementation. This change covers design documentation only. No 3.275 code, deployment, D77 review or real-model observations are complete.

## Next steps

- Start with 3.275a and preserve the D499 baseline using synthetic fixtures. Follow [A1–A6 and T1–T8](tasks/3.275.md#tests). Keep the two QQ labels, distinct legal target sets and exactly one current page after navigation.
- Use the [architecture](02-architecture.md#shared-interaction-context) and [handbook](handbook/behavior.md#shared-interaction-context) to trace common assembly, source identity, fitted exposure, Qzone publication and dispatch capture. The current code still redacts the monitor and treats some Qzone and lobby memory reads differently.
- The D401–D500 volume is complete. New decisions start at D501. The roadmap has 419 of 420 lines. No previous task awaits maintainer observation.

## Release evidence and pitfalls

- Retain the [earlier measurements and deferred work](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned). At 3.246 one concurrent trial exceeded the 250 ms write hold and the 24-hour trial also recorded an overrun. A Windows Graph first paint took 1,311 ms against 1,000 ms. These measurements belong to older revisions.
- Use the [developer guide](11-dev-guide.md) for a clean candidate, windowed soak, worker health and Windows installation and recovery evidence. Preserve the original trial under 'E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809'. D387 and D403 govern continuous integration. Launcher restarts belong to the maintainer.
