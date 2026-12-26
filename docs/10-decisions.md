# 10 · Decision Log and Open Questions

> Record decisions and their rationale, as well as unresolved questions.
> When reversing an earlier decision, do not delete its entry; append a new one and mark it as “supersedes Dxx”.
> Decisions D1–D200 were archived without loss in [decisions-archive-d1-d200.md](decisions-archive-d1-d200.md), D201–D300 in [decisions-archive-d201-d300.md](decisions-archive-d201-d300.md), D301–D400 in [decisions-archive-d301-d400.md](decisions-archive-d301-d400.md), and D401–D500 in [decisions-archive-d401-d500.md](decisions-archive-d401-d500.md). Under D311, archive each additional volume when it reaches 100 active decisions.

## Quick Index and Standing Principles

| Topic | Key decisions | Location |
|---|---|---|
| Long-term image evidence and acquisition | D524, D525 | [3.278](tasks/3.278.md) · [Source inventory](tasks/evidence/3.278-maibot.md) |
| Image recall, dispatch, history and removal | D526–D528 | [Retrieval](tasks/3.278.md#c5--retrieval-and-ranking) · [Management](tasks/3.278.md#c7--lifetime-and-ownership) |
| Confirmed QQ media, shared rendering and source identity | D520, D521 | [3.277](tasks/3.277.md) · [Port map](tasks/evidence/3.277-maibot.md) |
| Cross-chat recognition and text model wait | D522, D523 | [Worker and dispatch](tasks/3.277.md#interfaces) |
| Planner restarts and message debounce | D519 | [Priority and batching](handbook/behavior.md#incoming-messages-and-delivery) |
| Long-term memory V2, source inventory and comparisons | D515, D518 | [3.276](tasks/3.276.md) · [Reference](tasks/evidence/3.276-maibot.md) |
| Independent fact formation, durable work and scheduling | D516 | [M2](tasks/3.276.md#m2) · [M3](tasks/3.276.md#m3) · [M4](tasks/3.276.md#m4) |
| Natural association and fitted Replyer facts | D517 | [M5](tasks/3.276.md#m5) · [M6](tasks/3.276.md#m6) |
| Memo revision, overflow and reviewed reductions | D506–D508 | [Round 15](tasks/round15.md#interfaces) |
| Scheduler readiness and live warnings | D509–D510 | [Runtime and console](tasks/round15.md#behavioral-details-and-edge-cases) |
| Supported QQ bridge builds | D511 | [Support evidence](tasks/round15.md#r149--evidence-for-qq-support) |
| Round 16 write latency and short checks | [D512](#d512--plan-short-checks-for-write-latency-2026-12-25), [D513](#d513--reuse-the-existing-writer-for-intake-and-session-activity-2026-12-25), [D514](#d514--keep-process-and-checkpoint-policy-unchanged-2026-12-25) | [Round 16](tasks/round16.md#goal-and-acceptance) |
| Phase 3 performance follow-up | [D505](#d505--limit-phase-3-to-the-current-day-run-2026-12-25) | [Round 14](tasks/round14.md#r142--second-day-run) |
| Public imports and class bindings | [D504](#d504--document-supported-imports-and-review-bound-functions-2026-12-23) | [Developer guide](11-dev-guide.md#22-dependencies-flow-in-one-direction) |
| Phase 3 governance | [D502](#d502--plan-phase-3-governance-before-implementation-2026-12-23), [D503](#d503--proceed-with-independent-governance-work-2026-12-23) | [Rounds 9–14](tasks/README.md#phase-3-governance) |
| Short-term thoughts and long-term memos | D501 | [Task](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/thoughts-and-memos.md) |
| Shared interaction context and full Planner inspection | [D500](decisions-archive-d401-d500.md#d500--unify-interaction-context-and-dispatch-inspection-2026-12-22) | [Architecture](02-architecture.md#shared-interaction-context) · [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md) |
| Four time scales of shared memory | D499 | [Architecture](02-architecture.md#memory-across-four-time-scales) · [3.274 design](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md) |
| Post-reply decision and delivery | D498 | [3.273](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.273.md) |
| Planner location and conversation switching | D497 | [3.272](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.272.md) |
| Round 8 backend completion | D495 | [Implementation plan](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md) |
| Round 7 backend structure and lobby delegation | D494 | [Repair and split plan](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/backend-structure-tracker.md) |
| Default console expression clusters | D493 | [Cluster console](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/expression-cluster-console.md) |
| Bounded completion of missing sticker fields | D492 | [Sticker maintenance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/sticker-completion.md) |
| Shared settings template for all platforms | D491 | [Console and QQ](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/platform-settings-layout.md) |
| QQ withdrawals and retained working memory | D490 | [Source checks](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-recall-working-memory.md) |
| Adaptive Planner windows and protected selections | D488, D489 | [Adaptive planning](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/adaptive-planner-context.md) |
| Monitor first read and timestamped working memory | D487 | [Monitor and Planner](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/monitor-planner-context.md) |
| Replyer visual evidence and byte-triggered compression | D485, D486 | [Replyer and image threshold](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-replyer-and-image-threshold.md) |
| Planner thumbnails for unresolved QQ stickers | D484 | [Sticker vision](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-planner-stickers.md) |
| Sticker scenes, migration and matching | D483 | [Incoming QQ stickers](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-sticker-scenes.md) |
| Ordinary image sizes and private QQ quotes | D481, D482 | [Model input and delivery](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-image-size-private-quotes.md) |
| QQ media, mixed routes and animation | D480 | [QQ media regressions](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-media-regressions.md) |
| Typo long-sentence skip and recall resend delay | D479 | [Typo generator](../aureus/heartbeat/typo_generator.py) · [Delivery](../aureus/heartbeat/heartbeat_delivery.py) |
| DQ38 · Early lobby review for real motives | D478 | [R77](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R77.md) |
| DQ37 · Explicit reminders under fatigue | D477 | [R71](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R71.md) |
| DQ36 · Direction of surprise | D476 | [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md) |
| DQ35 · Interest and available energy | D475 | [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md) |
| DQ34 · Gradual group participation | D474 | [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md) |
| Fixed UTC offset selection | D473 | [R63](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R63.md) |
| Compact model, persona and memory pages | D472 | [R67](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R67.md) · [R66](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R66.md) |
| Manual sticker registration and setting tooltips | D471 | [R56](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R56.md) · [R58](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R58.md) |
| DQ24 · Scenario navigation | D461 | [R57](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R57.md) |
| DQ25 · Explicit QQ moderation | D462 | [R54](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R54.md) |
| DQ26 · Protected resets | D463 | [R55](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R55.md) |
| DQ27 · Independent Qzone deletion pacing | D464 | [R60](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R60.md) |
| DQ28 · Fast manual sticker review | D465 | [R56](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R56.md) |
| DQ29 · Content-aware repetition | D466 | [R65](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R65.md) |
| DQ30 · Long-term retrieval modes | D467 | [R66](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R66.md) |
| DQ31 · Independent model error detection | D468 | [R65](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R65.md) |
| DQ32 · Automatic persistence and undo | D469 | [R59](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R59.md) |
| DQ33 · Inline cost disclosure | D470 | [R67](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R67.md) |
| DQ18 · Source-specific owner grants | D455 | [R42](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R42.md) |
| DQ19 · Always-on working memory | D456 | [R47](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R47.md) |
| DQ20 · Disable or permanently remove selected memories | D457 | [R48](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R48.md) |
| DQ21 · Retire memory.max_results | D458 | [R48](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R48.md) |
| DQ22 · Time-based sticker repeat suppression | D459 | [R49](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R49.md) |
| DQ23 · Separate private and group response windows | D460 | [R50](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R50.md) |
| DQ16 · Protect owner input during priority overflow | D453 | [R33](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R33.md) |
| DQ17 · Budget each complete planning request | D454 | [R41](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R41.md) |
| QQ merged forwards in bot context | D452, D496 | [R32](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R32.md) · [Nested reads](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.271.md) |
| DQ10 · Keep acquired memory available when producers stop | D445 | [R24](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R24.md) · [R25](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R25.md) |
| DQ11 · Keep muted experience eligible for reflection | D446 | [R31](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R31.md) |
| DQ12 · Automatically merge exact duplicates only | D447 | [R27](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R27.md) · [R28](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R28.md) |
| DQ13 · Withhold superseded automatic profiles | D448 | [R29](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R29.md) |
| DQ14 · Use group relationships as conversational context | D449 | [R30](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R30.md) |
| DQ15 · Use reflection as background for persona review | D450 | [R31](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R31.md) |
| Expression clusters · Recall one eligible variant per usage cluster | D451 | [R28](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R28.md) |
| Previously acquired memories and later permission changes | D444 | [Round 2 scope](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/memory-learning-audit.md#ml01) |
| DQ01 · Autonomous speech and M05 | D437 | [R16](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R16.md) |
| DQ03 · Independent persona evidence | D438 | [R17](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R17.md) |
| DQ04 · Mood continuity across switches and restart | D439 | [R18](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R18.md) |
| DQ06/DQ07 · Model-visible tool history | D440 | [R19](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R19.md) |
| DQ09 · Daytime memory consolidation | D441 | [R20](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R20.md) |
| DQ02 · Autonomous reflection | D442 | [R21](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R21.md) |
| DQ05/DQ08 · Confidence and reply adoption | D443 | [R22](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R22.md) |
| Empathy source eligibility and recovery | D436 | [R1](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R1.md) |
| Shared Windows desktop console | D435 | [3.270](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.270.md) |
| Prompt-cache prefix stability and provider cache markers | D434 | [3.269](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.269.md) |
| Maintainer chat commands and context clearing | D433 | [3.268](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.268.md) |
| Self-behavior timeline and no memory isolation | D432 | [3.267](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.267.md) |
| QQ group admin moderation tools | D431 | [3.266](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.266.md) |
| Rolling-summary capacity, shutdown grace and label | D429 | [3.264](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.264.md) |
| QQ native +1 repeat button tool | D430 | [3.265](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.265.md) |
| Call details card, cancelled calls and standalone reranking | D427 | [3.262](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.262.md) |
| Web responsiveness, SQLite pooling and read snapshots | D424–D426 | [3.259](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.259.md), [3.260](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.260.md), [3.261](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.261.md) |
| Long-term memory navigation, reading, filtering and panel motion | D422, D423 | [3.258](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.258.md) |
| Recovery, evidence, cancellation and console consistency | D418–D421 | [3.257](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.257.md) |
| QQ speaker names in messages and memory | D417 | [3.256](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.256.md) |
| Topic-based recall across group pages | D416 | [3.255](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.255.md) |
| Social evidence, group recall and learning eligibility | D415 | [3.255](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.255.md) |
| Person clues and rolling summary recovery | D414 | [3.254](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.254.md) |
| QQ Zone publishing, freshness and directed replies | D413 | [3.253](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.253.md) |
| Shared console materials and disclosure motion | D412 | [3.252](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.252.md) |
| Shared single-select picker and round switches | D411 | [3.251](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.251.md) |
| Learning scope, session opt-in and card hover | D410 | [3.250](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.250.md) |
| Communication and documentation languages | D409 supersedes D393 | [Project language](../AGENTS.md#project-language-d409) |
| Pixel paper details, route focus and pencil | D408 | [3.249](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.249.md) |
| Console layout, shared actions and viewport-sized emoji pages | D407 | [3.248](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.248.md) |
| Conversation affinity and autonomous chat selection | D406 | [3.247](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.247.md) |
| SQLite checkpoint scheduling experiment | D209, D387, D388, D405 | [3.246](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.246-governance.md#f-bounded-checkpoint-experiment-d405) |
| Inbox unread counts at large scale | D386, D404 | [3.246](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.246-governance.md) |
| Manual Windows quality workflow | D387, D403 | [Developer guide](11-dev-guide.md) |
| Shared natural recall count | D402 | [Phase 3 supplement](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#shared-natural-recall-count) |
| Memory and learning reliability | D401 | [Phase 3 supplement](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md) |
| Incoming-message planning and emotional judgment | D68, D110, D117, D400 | [D400](decisions-archive-d301-d400.md#d400--return-incoming-message-judgment-with-the-planner-action-2026-12-17) |
| Runtime concurrency and fault diagnosis | D374 | [D301–D400](decisions-archive-d301-d400.md) |
| Associative monologue and to-dos | D375, D376, D395 | [D301–D400](decisions-archive-d301-d400.md) |
| Sectioned loading for overview and monitor pages | D377 | [D301–D400](decisions-archive-d301-d400.md) |
| High-priority cross-session preemption and recovery | D378 | [D301–D400](decisions-archive-d301-d400.md) |
| Model retries and circuit-breaker counting | D379 | [D301–D400](decisions-archive-d301-d400.md) |
| Conversation fatigue | D380 | [D301–D400](decisions-archive-d301-d400.md) |
| Architecture governance and commercial-delivery evidence | D381, D383, D384, D385, D386, D387, D388, D389, D390, D391, D392 | [D301–D400](decisions-archive-d301-d400.md) |
| Segmented receipts, durability sampling, and release-data validity | D382 | [D301–D400](decisions-archive-d301-d400.md) |
| Idle activity and fatigue | D368 | [D301–D400](decisions-archive-d301-d400.md) |
| Core principles (independent process / no decoration / organs only advise / clock / data root) | D1, D5, D6, D26, D28, D31, D38 | [Archive D1–D200](decisions-archive-d1-d200.md) |
| Development and delivery workflow (design-implementation-review / no fallbacks / small serial merges / model responsibilities) | D75, D77, D78, D102–D104, D112 | [Archive D1–D200](decisions-archive-d1-d200.md) |
| Memory and learning (working-memory boundaries / reranker / hybrid retrieval / corpus curation / `focus` curated working memory / online-learning alignment) | D125, D218, D293, D294, D296, D336, D337, D345, D356, D359, D360, D372, D373 | Archives |
| Relationships, monologue, and expression (social ledger / inner monologue / session prompts / tone correction / profile recall and relationship semantics / typo frequency) | D295, D297–D299, D301–D304, D309, D320, D354, D357, D358, D394, D397 | [D201–D300](decisions-archive-d201-d300.md) and [D301–D400](decisions-archive-d301-d400.md) |
| Human-like behavior and active drives (expectation gaps / multiple targets / weariness / circadian rhythm / global boredom / flow coupling / minimal lobby wake-up closure) | D338, D341–D345 | [D301–D400](decisions-archive-d301-d400.md) |
| Planner subagents and non-blocking background dispatch (slim main planner / single-round concurrency and waiting / dependency switch) | D339 | [D301–D400](decisions-archive-d301-d400.md) |
| Planner simulated-platform frontend UI (pseudo-CLI paged viewport / cross-platform directory / native actions / monitor pseudo-CLI window / viewport synchronization and wake-up) | D340, D345, D355, D360 | [D301–D400](decisions-archive-d301-d400.md) |
| Platforms and QQ Qzone (Qzone channel / preauthorization / Gallery / emoji and animated-image sending / avatar-cache identity) | D300, D305, D306, D331, D363, D365, D367, D370, D371, D398 | [D201–D300](decisions-archive-d201-d300.md) and [D301–D400](decisions-archive-d301-d400.md) |
| Host, migrations, and concurrency (Alembic / WAL backups / host-worker / latch) | D246–D248, D272–D273 | [D201–D300](decisions-archive-d201-d300.md) |
| Plugin host and security boundaries (UI extension points / backend capabilities / summary binding) | D263–D268, D364 | [D201–D300](decisions-archive-d201-d300.md) and [D301–D400](decisions-archive-d301-d400.md) |
| Frontend system, theme packs, and layout geometry (warm pixel paper / motion / shared asset library / layout scale) | D288–D291, D307, D308, D310, D316, D318, D319, D321–D330, D332–D335, D396 | [D201–D300](decisions-archive-d201-d300.md) and [D301–D400](decisions-archive-d301-d400.md) |
| Developer handbook, documentation hygiene, backend governance, and API contracts | D311, D312, D317, D362, D369 | [D301–D400](decisions-archive-d301-d400.md) |
| Acceptance criteria, Phase 4 hands sandbox and Manual/Auto/Bypass, Phase 5 skill review | D313, D314, D315 | [D301–D400](decisions-archive-d301-d400.md) |
| Model management and circuit breakers (three-layer configuration / thought levels / per-model circuit breaker) | D30, D148, D346 | Archives |
| Reply-chain latency governance (deduplication index / ledger index / end-to-end timing / fast path / budgets / retrieval hot path) | D347–D353, D359, D361 | [D301–D400](decisions-archive-d301-d400.md) |
| Concurrent vision requests and background image descriptions | D178 and D185 (archived), D366, D399 | Archives |

---

## Open Questions

| ID | Question | When to decide |
|---|---|---|
| Q1 | Initial drafts of behavior style and expression style | Any time; fill in `config/identity.toml` |
| Q2 | Which provider models and API keys to use for each organ | Enter them during Phase 0, step 0.5, with `aureus keys set` (D36) |
| Q3 | D511 extends D3 to [individually verified bridge builds](03-subsystems.md#qq-bridge-compatibility). D93 covers the original test authorization. | Resolved |
| Q4 | How to securely access the web channel from a phone while away | LAN only in Phase 1; evaluate in Phase 3 |
| Q5 | Which machine should host the core long term: a laptop (has GPU, but sleeps when lid is closed) or an always-on mini PC (online 24/7, but no GPU)? | After Phase 2 |
| Q6 | Whether to enable the “user state” signal (privacy-sensitive) | After Phase 2 |
| Q7 | Whether its own computer should be a Hyper-V virtual machine or an old physical computer | Phase 4 |
| Q8 | Which agent to use for delegation and how to calculate costs | Phase 5 |
| Q9 | Where to store data backups (another drive, encrypted cloud storage, etc.) | Phase 1 |
| Q10 | Seed interests: what it is initially interested in (affects idle exploration) (decided in D79: user writes initial interests in identity.toml; it adds, removes, and edits them by rule based on chats with the user, recording each change) | Resolved |
| Q11 | Source of affinity `affinity` (decided in D66: initial value + interaction volume + interaction quality, maximum 100, harder to increase at high levels and harder to decrease at low levels); user manually creates animal profiles (D44) | Resolved |

---

## Active Decisions (D501 onward)

The latest decision is [D514](#d514--keep-process-and-checkpoint-policy-unchanged-2026-12-25). The next number is D515. The [D401–D500 volume](decisions-archive-d401-d500.md) contains the approved design and the earlier [D499 runtime baseline](decisions-archive-d401-d500.md#d499--organize-shared-memory-by-four-time-scales-2026-12-22).

### D501 · Separate Short-Term Autonomous Thoughts from Long-Term Manual Memos (2026-12-23)

D506–D508 refine item 2 below. Partially supersedes D343, D375, and D395. Split the two overlapping concepts previously stored in `open_loops`:

1. **Thoughts (`念头`, formerly "正在惦记的事")**: short-term, auto-generated only from exploration findings, nightly reflection, and idle associative thoughts. Idle associative thoughts call `record_thought` to create ordinary decaying thoughts with lower initial passion (`0.55` vs `0.70`) so they participate in idle impulse competition without flooding outreach. Associative pairs marked `internal_only` still record their free monologue but do not create a thought. Remove the manual `manage_open_loops` tool from both the main Planner and subagents.
2. **Memos (`备忘录`, formerly "待办事项")**: long-term, manually maintained work-in-progress items stored in a dedicated `memos` table (`MemoStore`). Idle associative thoughts never write memos. Remove the 3-day retention limit; when exceeding `heartbeat.memos_max_items` (default `20`, range `1–100`), evict the least recently updated rows (`updated_at ASC, id ASC`). Keep memos globally shared across lobby and conversations under D432 with a non-disclosure prompt reminder. Expose `manage_memos` (`list`, `add`, `update`, `delete`) as a core tool on the main Planner (lobby and conversations) and on subagents; reject prompt-injection phrases on bot writes.
3. **Database compatibility**: keep the underlying SQLite table name `open_loops`, `findings.open_loop_id`, and timeline metadata key `open_loop_id` intact so foreign keys and historical records remain valid. Migration `0032_memos` creates `memos` and `idx_memos_updated` and deletes legacy `open_loops` rows where `intent IS NOT NULL`.
4. **Configuration & UI**: rename `heartbeat.open_loops_{enabled,max_active,decay_hours}` to `heartbeat.thoughts_{enabled,max_active,decay_hours}` (with legacy config migration and reset mapping), add `heartbeat.memos_enabled`, rename `thought_todo_max_pending` to `memos_max_items`, and silently ignore retired `thought_todo_retention_days` / `thought_todo_max_pending` on load. Redesign the Monitor `备忘录` card with a header `新增` button, cleanly aligned per-row `edit` and `trash` ghost icon buttons, a secondary `<Dialog>` modal for create/edit, and `<ConfirmDialog>` for deletion. See [task document](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/thoughts-and-memos.md).

### D502 · Plan Phase 3 governance before implementation (2026-12-23)

The maintainer accepted the work through `13b80d9de` and requested a detailed governance plan before implementation. The review at `5fc5b6d6e` identified reproducible startup, transfer and concurrent editing failures, three D312 findings and discrepancies between documentation and runtime behavior. Record [Rounds 9–14](tasks/README.md#phase-3-governance) as R114–R143 so each finding has an owner, a reproduction or measurement and an acceptance check. Use one integrated Windows candidate for final evidence.

This decision covers planning. Scheduler reporting in strict checks, memo conflict compatibility and pruning, public import policy and new enforcement remain open in the relevant tasks. D501 governs memo retention pending a further decision. E1–E7 retain their separate schedule under D89.

### D503 · Proceed with independent governance work (2026-12-23)

The maintainer requested implementation, verification and publication of [R114–R143](tasks/README.md#phase-3-governance) on main. Where product behavior needs a choice, retain the current behavior, record options and their effects in the owning task and proceed with the other items. Report the affected checks as pending so the maintainer can decide later without holding up unrelated reliability and structural work.

### D504 · Document supported imports and review bound functions (2026-12-23)

[Round 12](tasks/round12.md) resolves two engineering choices under D503. A subsystem may consume package exports and documented public submodule symbols for the recorded purpose. The owner maintains the [handbook contract](handbook/backend.md#state-ownership-and-imports) and reviews changes to consumers and write paths. Requiring root-only imports would touch up to 731 statements in 299 files and load more code during package initialization. Preserve the two cognitive exports in `aureus.core`. They keep runtime assembly out of package initialization and both cold orders work.

Keep the eleven import contracts and D312 limits. Expose statically traceable class-body function bindings with origins for review. A blocking count would charge compatibility aliases as if they were new implementations. Review each change against actual consumers and responsibility before setting any further limit.

### D505 · Limit Phase 3 to the current day run (2026-12-25)

The maintainer chose the ongoing [day2 run](tasks/round14.md#r142--second-day-run) as the final 24-hour attempt for Phase 3. Both attempts already exposed writes above 250 ms, and repeating the full workload costs another day. Finish the current attempt and review its original evidence against D382 and D388. If interrupted, retain the incomplete result and stop there. Use short, focused checks for subsequent fixes. Report their duration separately and preserve the original performance verdict.

### D506 · Require memo revisions immediately (2026-12-25)

An old tab could silently replace or delete a newer edit. For [R144](tasks/round15.md#r144--a-revision-belongs-to-one-memo), require the observed integer revision from every writer, including tools. Increment on each edit even at the same clock tick. Reject stale operations, keep the draft and show the latest saved text before another explicit decision. Old clients must refresh.

### D507 · Preserve existing memo overflow (2026-12-25)

Opening Overview after a limit reduction could permanently erase entries. Refine D501 for [R145](tasks/round15.md#r145--capacity-at-startup-and-on-ordinary-operations). Reads and startup retain every row. While already over capacity, pause additions and allow edits and explicit deletes. At exactly the limit a new memo still replaces the least recently updated entry with ties broken by lowest ID.

### D508 · Review a lower memo limit before applying it (2026-12-25)

Show the exact removals for edits and resets, including an empty set. Revalidate the saved, effective and target limits, count and ordered IDs and revisions on confirmation. Cancel preserves both settings and records. Use explicit review for existing overflow as well. If file replacement succeeds but deletion fails, keep the saved limit, preserve all rows under D507 and report incomplete cleanup. [R146](tasks/round15.md#r146--review-cancellation-and-interruption) protects the user from deleting a different set after concurrent edits.

### D509 · Accept an intentionally disabled scheduler (2026-12-25)

A host may deliberately omit background work. [R147](tasks/round15.md#r147--scheduler-readiness-through-the-host) accepts explicit disabled status on an otherwise healthy host and records it. Verify enabled startup independently. Missing or failed components and strict-mode restarts still fail.

### D510 · Count completed live failures (2026-12-25)

Retry starts could hide an outage before the first successful Overview sample. [R148](tasks/round15.md#r148--overview-live-round-warning) displays the last error after three consecutive failed requests for the current trace, including timeouts. Keep it through retries and clear it on recovery or trace termination. Access revocation takes effect immediately.

### D511 · Qualify individual OneBot bridges (2026-12-25)

Extend D3 for the existing OneBot v11 forward WebSocket path. Publish compatibility by exact bridge build and deployment evidence under [R149](tasks/round15.md#r149--evidence-for-qq-support). Protocol tests alone cannot establish real login, reconnection or delivery on a specific build. Preserve D93 and D340, account verification and routing. The support list is documentary.

### D512 · Plan short checks for write latency (2026-12-25)

The maintainer requested a [Round 16 plan](tasks/round16.md) before changing code and limited acceptance to short checks. [R150](tasks/round15.md#million-message-results) exceeded the 250 ms hold limit on a standalone Inbox write. The running application also uses a persistent writer with a different timing scope. Compare both paths, measure caller delay and identify the work blocking the writer before choosing an optimization. Preserve the original thresholds, [D505](#d505--limit-phase-3-to-the-current-day-run-2026-12-25) and the historical failures. Compute isolation and checkpoint changes require supporting evidence. Production checkpoint policy remains unchanged under D405.

### D513 · Reuse the existing writer for intake and session activity (2026-12-25)

[Round 16](tasks/round16.md#r154--connection-reuse-review) found 90 extra direct connections in the 30-cycle intake replay. Use the existing foreground queue for read-through and heard records. Keep the empty check and re-evaluate eligibility in the transaction. Web borrows the Core queue at background priority only for its coalesced session UPDATE. Preserve D424's immediate HTTP response, D245's cancellation boundary and standalone use. The borrower drains accepted updates before Core shutdown and surfaces the first unreported failure. A rejected or failed submission cannot cause a second write. Retain D126's separate timeout and retries for accounting.

### D514 · Keep process and checkpoint policy unchanged (2026-12-25)

[Thread competition](tasks/round16.md#r153--diagnostic-results) reproduced long holds in memory. The [matched application work](tasks/round16.md#r156--compute-disposition) changed the maximum by less than a millisecond. There is no demonstrated pure compute owner to isolate. Prepare independent Inbox values outside the gate, retaining quote and snapshot checks inside. [Recovery and timing observations](tasks/round16.md#r157--checkpoint-disposition) did not connect long exits to checkpoint progress. Keep D405 and D505. Reconsider scheduling only with independent evidence from the same interval and a separate decision before production adoption.

### D515 · Adopt the MaiBot memory reference for 3.276 (2026-12-25)

The maintainer approved [long-term memory V2](tasks/3.276.md) after repeated questions exposed gaps in formation, association and delivery. Use [MaiBot 1.4.8 and its embedded A_Memorix 2.0.0](tasks/evidence/3.276-maibot.md) as the source and behavior reference. Port compatible functions, prompts and tests first. Verify existing ports before replacing them. Record adaptations and attribution. Keep one Aureus store, model gateway, identity directory, four time scales, evidence owners and write queue. D515–D518 describe the target as each increment ships. The planning commit changes no runtime behavior.

### D516 · Separate fact formation and resumable consolidation (2026-12-25)

A brief answer can disappear before a full summary is ready. An invalid window can repeatedly consume the opportunity to process newer evidence. [M2–M4](tasks/3.276.md#m2) separate confirmed-reply facts from conversation summaries. Resolve verified speakers and original references in code. Deduplicate independent supports, preserve historical corrections and commit only validated dependency groups. Track scanned work and contiguous completion separately. Supersedes D401 only for window settlement and retry handling, and D441 for daytime pacing. Keep one idle unit at a time, foreground priority, durable spacing, budget checks and the quiet hour for partial conversations. Limit repeated attempts and expose unresolved work. New originals can progress without activating historical recovery.

### D517 · Share verified automatic facts with the Replyer (2026-12-25)

[M5–M6](tasks/3.276.md#m5) use local topic and speaker association on ordinary statements. Accumulate impression inputs across turns without blocking replies. Automatic facts can otherwise stop at the Planner even when needed to avoid a repeated question. Supersedes D402 only for automatic fact exposure. Pass a bounded, target-relevant subset actually dispatched to the main Planner through the existing fit and evidence checks. Preserve the shared count, character limit, profile and tool budgets, D416, D432, D443 and D500. Reinforce each displayed source at most once per main turn. Keep the previous exposure rule selectable.

### D518 · Preserve provenance through upgrades and compare observable outcomes (2026-12-25)

[M7–M8](tasks/3.276.md#m7) distinguish dated conversational reports, current personal facts and confirmed actions. Preserve manual work, linked identities, withdrawal rules and permanent exclusions during incremental projection and recovery. Existing backlog can be large and processing it can incur costs. Require a scoped preview and explicit confirmation before historical work. Freeze synthetic comparisons before implementation and measure formation, retrieval, actual dispatch, repeated questions and costs separately. Unmeasured live outcomes remain open. Preserve D405, D505 and D514. Design approval does not authorize live calls or processing personal history.

### D519 · Debounce once per incoming turn (2026-12-26)

An arrival that interrupted the Planner could add a full active wait on every retry. Supersedes D142 only for the wait before a restart. After cancellation settles, merge eligible arrivals with the interrupted batch and resume at the first eligible heartbeat. Apply the same rule to scheduling and debounce timing. Keep the existing per-conversation interruption limit and all permission, freshness, priority and fatigue checks. A message that arrives after the limit stays queued for the next turn with ordinary debounce. A retained interrupt count alone cannot waive that wait.

### D520 · Preserve confirmed QQ media identity (2026-12-26)

The outgoing QQ archive loses the selected sticker even when its scene already exists. [3.277 A1–A2](tasks/3.277.md#interfaces) retains verified source identity atomically with a confirmed Inbox message. Use one permission-checked projection for live history, references, model inputs and console display. Reuse the [MaiBot 1.4.8 component and placeholder rules](tasks/evidence/3.277-maibot.md#port-map). Keep Timeline append-only, generated scenes separate from speech and D490 acquired memory intact. Never infer a missing historical identity or grant new file access.

### D521 · Distinguish identical images from visual similarity (2026-12-26)

Partially supersedes D428 for ordinary picture captions. Similar screenshots can contain opposite outcomes. [3.277 B1](tasks/3.277.md#b1--match-evidence) permits propagation only from verified exact originals with known caption provenance. Label similar results as optional transient references and keep direct recognition eligible. Legacy ambiguous descriptions stay local to the original. Preserve D428 visibility, D483 sticker scenes, D492 maintenance and existing learning evidence. Defer long-term image memory to separate design.

### D522 · Retain authorized recognition across navigation (2026-12-26)

Partially supersedes D185, D366, D399 and D480 only where changing chats cancels valid background work. [3.277 B2](tasks/3.277.md#b2--shared-recognition-and-independent-subscribers) coalesces compatible recognition by content and keeps separate bounded, independently verified subscribers. Navigation can otherwise waste inference and leave a placeholder indefinitely. Allow switching continuation off. Preserve foreground preemption with one permit, explicit cancellation, grant changes, original checks, optional budgets and shutdown drain.

### D523 · Bound text-only recognition waiting per turn (2026-12-26)

Partially supersedes the no-wait clauses of D185, D399, D480, D484 and D485 for actual text attempts only. [3.277 B3](tasks/3.277.md#b3--actual-model-attempt-and-time-budget) allows one wait for current unresolved media already being recognized independently. Default two seconds, zero disables waiting. Refresh the evidence before fitting and dispatch. Visual attempts, serial scheduling and Planner restarts never wait. Preserve D351 admission, D519 debounce, model order, existing deadlines and D517 fitted evidence. Waiting initiates no inference.

### D524 · Connect image occurrences to long-term memory (2026-12-26)

The maintainer approved [3.278](tasks/3.278.md) as the third image batch after 3.277. A file may recur with different speakers and meanings. Adopt the asset, occurrence, observation and link structure from [MaiBot 1.4.8 and embedded A_Memorix 2.0.0](tasks/evidence/3.278-maibot.md). Port compatible functions, queries and tests before writing replacements. Use existing Aureus ownership, archives, indexes, V2 supports, clocks, gateway and writer. Each occurrence keeps its own typed original binding and time. A confirmed send establishes an action. Only verified human evidence can establish a human assertion. This design introduces no runtime migration.

### D525 · Reconcile late image evidence locally first (2026-12-26)

A description can arrive on either side of publication. Use [bounded durable work](tasks/3.278.md#c3--durable-acquisition-and-compensation) with source-specific authority, revision checks, idempotent completion, per-window grouping and D516 scheduling. Prefer existing direct or verified exact observations. Keep legacy ambiguity local and similarity transient under D521. Local compensation is on by default. Additional paid reanalysis is off by default. D444–D445 keep acquired knowledge eligible independently of stopping its producer.

### D526 · Retrieve image history in both directions (2026-12-26)

Use [exact, compatible visual, text and reverse lookups](tasks/3.278.md#c5--retrieval-and-ranking). Exclude the current turn. Exact and text retrieval work without a visual embedding model. A related picture can suggest context only. Initial visual thresholds distinguish explicit, corroborated and high similarity. Preserve the existing B1 caption policy. Include confirmed self media and eligible forwards. Routine sticker repeats do not trigger unsolicited associations by default. Preserve D432 shared knowledge and D428 private media restrictions. Neither search nor the read-only tool grants access to an original or a send action.

### D527 · Fit image recall into the shared conversation budget (2026-12-26)

[Image recall and tools](tasks/3.278.md#c6--automatic-recall-tools-and-final-requests) run within existing time and context budgets. Extend D517's fitted-subset rule to automatic image references with a separate Replyer switch. Preserve the original fact gate, attribution, uncertainty, current source checks through adoption and once-per-turn reinforcement. A preview cannot prove delivery. Do not upload historical bytes, add model waits or repeat D519 debounce or D523 waiting. Compare both fitted requests against frozen positive and negative fixtures.

### D528 · Separate image history and removal from original ownership (2026-12-26)

[History processing](tasks/3.278.md#c8--history-packages-and-migration) requires a scoped image preview and independent confirmation for local reconstruction, vector work or reinterpretation. Upgrades, text job consent and producer toggles cannot start it. Validate imports and retain independent installation ownership. Cache eviction can leave a valid encounter without readable bytes. Preserve withdrawal, explicit clearing and D490. Extend D457's reversible and confirmed removal pattern only to [selected image-memory material](tasks/3.278.md#c7--lifetime-and-ownership). Keep original files, append-only history, other owners and independent facts under their own controls. No live processing or deletion is authorized by design approval.
