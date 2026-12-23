# 10 · Decision Log and Open Questions

> Record decisions and their rationale, as well as unresolved questions.
> When reversing an earlier decision, do not delete its entry; append a new one and mark it as “supersedes Dxx”.
> Decisions D1–D200 were archived without loss in [decisions-archive-d1-d200.md](decisions-archive-d1-d200.md), D201–D300 in [decisions-archive-d201-d300.md](decisions-archive-d201-d300.md), and D301–D400 in [decisions-archive-d301-d400.md](decisions-archive-d301-d400.md). Under D311, archive each additional volume when it reaches 100 active decisions.

## Quick Index and Standing Principles

| Topic | Key decisions | Location |
|---|---|---|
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
| Q3 | QQ official bot integration details: developer authentication and whether message callbacks require a public address | Phase 3 |
| Q4 | How to securely access the web channel from a phone while away | LAN only in Phase 1; evaluate in Phase 3 |
| Q5 | Which machine should host the core long term: a laptop (has GPU, but sleeps when lid is closed) or an always-on mini PC (online 24/7, but no GPU)? | After Phase 2 |
| Q6 | Whether to enable the “user state” signal (privacy-sensitive) | After Phase 2 |
| Q7 | Whether its own computer should be a Hyper-V virtual machine or an old physical computer | Phase 4 |
| Q8 | Which agent to use for delegation and how to calculate costs | Phase 5 |
| Q9 | Where to store data backups (another drive, encrypted cloud storage, etc.) | Phase 1 |
| Q10 | Seed interests: what it is initially interested in (affects idle exploration) (decided in D79: user writes initial interests in identity.toml; it adds, removes, and edits them by rule based on chats with the user, recording each change) | Resolved |
| Q11 | Source of affinity `affinity` (decided in D66: initial value + interaction volume + interaction quality, maximum 100, harder to increase at high levels and harder to decrease at low levels); user manually creates animal profiles (D44) | Resolved |

---

## Active Decisions (D401 onward)

### D401 · Keep memory retrieval and learning usable as conversations grow (2026-12-17)

The maintainer requested repairs after synthetic replays showed that working memory consumed the entire automatic recall allowance, a failed summary delayed other conversations, and withdrawn or incorrectly resolved evidence affected learning. Give natural recall its own existing budget and verify the current contents of long profile hits before reuse. Treat the consolidation batch as a maximum and admit a partial window after one quiet hour during eligible nighttime checks. Apply the retry interval to the affected scope. An exact existing fact requires no second copy. Preserve strict evidence checks and all prior originals. Use current evidence for learning and curation. Migration 0023 records the source keys behind each new jargon judgment so a replacement example can restore support without discarding history. List archived pictures independently of embedding coverage, use verified descriptions as context and rebuild stale image vectors. Limit expensive verification to relevant candidates and explain outcomes through existing state and console surfaces. Keep the explicit switches and quota defaults in D176 and D337. See [scope and acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md).

### D402 · Share the natural recall count across memories and facts (2026-12-17)

At the maintainer’s request, one limit controls the amount of material retrieved automatically. This supersedes D118, D176 and D401 only for the separate counts and their defaults. Rank memories and facts together and keep up to `memory.heuristic_max_results` entries per round, default 5. Facts remain restricted to the Planner during automatic recall. Profiles, explicit queries and character limits keep their existing rules. Preserve existing configured capacity when loading the old keys, capped at 20. See [verification](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#shared-natural-recall-count).

### D403 · Standing approval for manual Windows quality checks (2026-12-17)

The maintainer authorizes agents to dispatch and rerun the [Windows quality workflow](../.github/workflows/quality.yml) whenever needed without asking for approval. This lets agents verify a candidate or a repair on an independent Windows runner. D387 continues to govern enabling automatic push, pull request and scheduled runs. Manual checks leave the repository variable unchanged and grant no release or deployment authority.

### D404 · Index visible incoming messages for unread counts (2026-12-17)

The 3.246 million-message replay missed the 500 ms target for the conversation list. Almost all query time went to counting unread messages. Extend D386 with a partial index on conversation ID for incoming messages visible to the user. SQLite orders equal keys by row ID, so the unread cursor can restrict the scan to a compact range. Select this index explicitly for that count because the optimizer otherwise chooses the wider covering index. The trade-off is one index build during migration and additional storage and maintenance on incoming writes. Keep the existing indexes for other queries and preserve visibility, avatars, ordering and precise counts without cached state.

### D405 · Test bounded SQLite checkpoint scheduling before any adoption (2026-12-18)

The maintainer approved a controlled synthetic comparison after the current endurance run. The write-ahead log grew to 4.10 GB in under eight hours, and some long commits overlapped high disk latency. Compare the same workload with and without scheduled checkpoints. Preserve WAL, synchronous NORMAL, automatic checkpoints, the 250 ms limit, timing boundaries, and request and failure checks. Do not change production policy unless the comparison shows a repeatable benefit without compromising durability, responsiveness, recovery or shutdown. This decision authorizes the experiment and conditional adoption. It does not declare the write tail resolved.

On 2026-12-18 the [four controlled trials](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.246-governance.md#acceptance-review-of-d405-on-48be1434) returned busy on all 35 scheduled truncations. The 50 ms lock-wait policy did not demonstrate the required reduction in log size. Retain the existing production policy.

### D406 · Prefer familiar conversations when starting a chat (2026-12-18)

The maintainer wants Aureus to prefer chats it has interacted with and show the value in the QQ title bar. Derive conversation affinity from recent exchanges on the exact inbox route, so group volume alone earns nothing and no new store or model call is needed. Apply the existing visibility rules for each reader. Prefer higher scores among otherwise comparable destinations. Preserve priority, permission checks, interruption limits and the Planner’s choice to stay silent. Personal affinity still controls relationships and eligibility. The independent heartbeat switch disables the preference. See [3.247](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.247.md).

### D407 · Prioritize console content and use shared actions (2026-12-18)

The maintainer chose viewport-sized emoji pages with pagination and actions outside the image. This supersedes the overlay placement in D322. Keep uniform emoji and people cards within a layout, open full text on activation and reuse the console icon registry and scrollbars. Prioritize QQ and also cover private chat. Keep proposals discoverable without blocking conversation reading and isolate independent drafts. See [3.248](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.248.md).

### D408 · Preserve pixel paper and tune route focus (2026-12-18)

The maintainer chose the original pixel paper and both palettes. Refine paper depth and separators, and draw the shared edit action as a pixel pencil. This supersedes D334 only for route timing, easing, blur, lift and scale parameters. The previous early opacity peak made focus hard to perceive. Use a 500 ms base with a 460 ms first focal entrance, 5 px initial blur and a 70 ms body delay when a title is present. Keep the existing motion layers, static frame, theme overrides and reduced motion. See [3.249](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.249.md).

### D409 · Use Chinese for collaboration and English for documentation (2026-12-18)

This supersedes D393. The maintainer prefers to discuss work in Chinese while keeping project documentation consistent in English. Use Chinese for conversations, progress updates, issues, pull requests, reviews, and commit messages. Write task documents, progress logs, handoffs, decisions, and inline documentation in English. Keep the root `README.md` and user-facing UI text in Chinese. Preserve historical records and runtime language behavior.

### D410 · Share learning scopes and expose session opt-in (2026-12-18)

Use one directory for expressions and jargon. The catalog is global and a session filters by source. Remove the redundant sharing-group category. Replace the D337 bulk-disable entry point in these lists with the existing session learning permission. This lets the maintainer stop future learning without changing existing records or recall. Update only that field to preserve unrelated session edits. Keep D330 card lift independent of layout positioning so sticky cards rise like ordinary cards. See [3.250](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.250.md).

### D411 · Share the rounded picker and one switch material (2026-12-18)

The closed field already has rounded corners. Style the open single-select picker in the shared UI using native customizable select where supported. This keeps keyboard, form and selection behavior in the browser. Use the existing pill track and circular thumb for all switches, including immediate model enablement. Retire the square memory variant so theme and motion changes reach all switches. Keep selection and confirmation checkboxes distinct. See [3.251](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.251.md).

### D412 · Consolidate console materials and expansion motion (2026-12-18)

Complete the five D411 audit findings. Keep theme-aware assets and the compact variants that fit dense layouts. Share the visual parts of the pickers while preserving their different selection models. Use the existing control-feedback preset for disclosure height, reveal and menu opening. A single owner for each effect keeps native and controlled interactions consistent and respects instant and reduced motion. See [3.252](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.252.md).

### D413 · Make QQ Zone participation optional and address replies explicitly (2026-12-18)

Supersedes D300/D305 for post and comment defaults. Both start enabled without individual approval. Preserve explicit restrictions, quotas, emergency stop and private audit. Keep deletion under the post switch. All QQ Zone operations start enabled, including deletion of confirmed own posts. A visit may end silently. Prefer a like when appropriate and reserve posts for a genuine observation or thought grounded in a real source. Separate replies from top-level comments in the Planner and check the returned parent identity. Show publication times and discourage browsing beyond seven days while preserving recent replies to older posts. See [3.253](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.253.md).

### D414 · Maintain person clues and recover invalidated rolling summaries (2026-12-18)

Extend D301 to confirmed new personal facts. Check current ownership, permission and source evidence for both chat and person details. A verified web user and their registered QQ account refer to the same person. Keep shared events separate. Reuse D301 publication and draft rules. Include the verified user in D354 person retrieval and in current-speaker briefs under the existing switches and limits, superseding the contact-only restriction of D176. Keep group windows and account verification.

Keep D385 immediate invalidation. A global exclusion can hide a summary indefinitely in quiet sessions. When no normal batch is ready, rebuild from a bounded set of still-visible originals behind the previous summary, without inheriting old text or consuming pending messages. Preserve history and never emit the same learning batch twice. See [3.254](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.254.md).

### D415 · Verify relationship, recall and learning inputs at their point of use (2026-12-18)

Apply D295 to the verified participant and original message. A group destination cannot stand for a personal account. Apply D354 to every personal claim supporting an automatically selected paragraph, including vector matches. Keep D402 when a group reply selects one speaker. Under D167, D337 and D410, later compaction must not enroll skipped or cleared samples. Check changing eligibility during processing and validate learned expressions at the same boundaries as jargon. Preserve valid independent evidence and keep historical records. See [3.255](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.255.md).

### D416 · Keep people available across group pages (2026-12-18)

The maintainer chose topic-based automatic recall for every known person and continuity across page changes. This supersedes the current-page person restrictions in D339, D354, D414 and D415. A page describes what is on screen. It cannot determine whom Aureus knows. Allow relevant memories from absent people in group conversation. Keep recalled material and verified speaker briefs available throughout the turn, including after scrolling. Preserve source permissions, withdrawal and version checks, the speaker identity of each message, linked accounts for first-person questions, explicit queries and existing prompt limits. See [3.255](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.255.md).

### D417 · Prefer QQ nicknames in model inputs (2026-12-18)

This supersedes D335 for Bot history and speaker names in model inputs. Keep the console display and store the QQ nickname separately. Different groups can assign one account different cards. Use the QQ nickname first and show a distinct group card as an alias of that sender. Preserve account identifiers through selection and summarization so namesakes remain distinct. Keep existing contact names, original records and written summaries. Use the historical display when no source nickname survives. See [3.256](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.256.md).

### D418 · Match restored data and asynchronous results to their owners (2026-12-18)

Treat SQLite journals and the displaced database as one recovery unit. Check export limits before publishing any bundle, including pre-import backups. A worker must own its current lease attempt to finish it. Retired plugin instances cannot report failure for their successors. Expose worker failure immediately. See [3.257](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.257.md).

### D419 · Preserve valid experiences across changes of source (2026-12-18)

Distinguish authored content from displayed forwards and actual delivery from draft text. Revalidate working material across chats and form new automatic profiles from still-valid facts when earlier evidence is withdrawn. Keep D416 across pages and retain historical records. Settle each outstanding proactive contact independently of the wake-up policy, including overlapping group contacts. Use the first successful web receipt per part. See [3.257](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.257.md).

### D420 · Consistent cancellation, cost and console state (2026-12-18)

Apply D54, D134 and D152 at every request boundary. Stop active indexing for both emergency-stop entry points and suspend automatic public catalog updates while halted. Finish accounting for sent attempts across cancellation. Scope drafts to the entry where they can be reviewed. Use source timestamps for learning order and the server's time boundary for Timeline. Retire the inactive emoji refresh control without rejecting saved configurations. See [3.257](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.257.md).

### D421 · Keep bounded evidence of actual inbox intake (2026-12-18)

Advancing a conversation's read cursor can skip muted or older material. It cannot prove that the heartbeat experienced those messages. For [3.257](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.257.md), retain at most 1,000 recent message references from actual intake for overnight review, within the existing material cap. Keep originals in the inbox under D360. Recheck current visibility, withdrawal, day and D296 eligibility on use. Do not infer prior intake from old cursors. Older history requires independently verifiable references.

### D422 · Make the memory directory reflect effective recall (2026-12-18)

Use one set of six destinations across the long-term memory pages. Keep both text entry URLs and their shared cache. Replace the overlapping inclusion and removal checkboxes with explicit recall scopes. The directory filters on effective recall. The switch still controls enablement, which alone cannot guarantee recall. Show counts for the current result only. Let readers open the body directly and act from details while keeping D372 source checks and confirmation. See [3.258](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.258.md).

### D423 · Keep long-term memory navigation in place during tab changes (2026-12-18)

Refine D422 in [3.258](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.258.md). Put the six links below the stitched page title, as in Learning. Keep that header mounted between memory destinations. Share the tab indicator and panel motion with Learning so the selection moves while only the content below the links enters. Reserve the full route entrance for entering the workbench from outside. Preserve destination URLs and lazy reads.

### D424 · Non-blocking session touch persistence and wider timeline read pool (2026-12-19)

Supersedes synchronous write waiting in `SessionStore.touch()` (D121/D211) without changing the `web_sessions` schema or 30-second throttle interval. When a validated session passes `TOUCH_WRITE_INTERVAL`, `touch()` updates in-memory activity immediately and enqueues `(session_id, last_active_at)` into a coalesced background flush worker instead of blocking the HTTP request on `aureus.db` write locks. `SessionStore.close()` drains pending touches cleanly, and `revoke()`/`revoke_all()` cancel pending writes for revoked tokens. Expand `TimelineDatabase._READ_WORKERS` from 2 to 6 so concurrent page transitions do not serialize behind heartbeat reads. See [3.259](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.259.md).

### D425 · Shared SQLite read pool, warm page cache, and persistent write-queue connection (2026-12-19)

Eliminate per-query `sqlite3.connect()` / `close()` churn and cold 2 MiB page-cache resets on `aureus.db` without changing WAL or `PRAGMA synchronous = NORMAL` durability (D209). Configure `PRAGMA cache_size = -32000` and `PRAGMA temp_store = MEMORY` on opened connections (plus `PRAGMA query_only = ON` for read-only connections). Register a process-scoped shared `ReadOnlyConnectionPool` (`max_connections = 8`) in core runtime startup and route `SqliteStoreBase.read_connection()` and hot read stores through `read_only_connection()` (falling back to transient connections when no shared pool is registered). Reuse a single thread-owned writable connection on `DatabaseWriteQueue` across queued transactions, reopening only on `sqlite3.Error` and closing on `close()`. See [3.260](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.260.md).

### D426 · Lock-free web read snapshots and bounded route-reveal wait (2026-12-19)

Reduce read-only `CoreBridge` round-trips and eliminate multi-second `inert` page freezes during navigation. Maintain an atomically swapped `frozenset[int]` snapshot on `PeopleAttention` for lock-free `special_ids()` reads in `people_api`, and keep mutations on `CoreBridge`. In `ConsoleShell` and `revealReadyRoute`, bound route-reveal waiting with `maxWaitMs = 450` so slow secondary queries reveal the page shell progressively instead of locking the viewport behind `inert`. See [3.261](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.261.md).

### D427 · Interrupted calls are cancelled, not failed; reranking and last-round time in the call card (2026-12-19)

Applies D152 to the round trace and the console. A call or planner tool interrupted by a new message is recorded with the status `cancelled` and shown as 已取消, never as a failure; it adds no `organ_call_failed` event and no stress or hormone input (the gateway, ledger and circuit breaker already treat `OrganCallCancelled` as non-failing). The call card lists reranking as its own stage after vector recall instead of under 其它, and shows the previous finished round's time at the very top. See [3.262](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.262.md).

### D428 · Vision visibility, distinct emoji/image tags, and similar-image recall (2026-12-19)

Ensure Planner reliably sees attached ordinary images and distinguishes emojis from ordinary pictures in context. Stop `ChatHistory.inbox_page()` from injecting `没有已取得的说明` into live chat and viewport views (keeping it only on `InboxMessage.media_notes` for `read_platform_history`). Compare immutable source fields in `vision_selection` so cosmetic nickname/card updates never drop images, include `来信 m<id>` in vision labels, and populate `image_history` when entering a conversation. Tag emoji placeholders and recalled emoji semantics with `【表情包】` (recalling registered emoji tags even without `vlm`), and tag ordinary images with `[图片]` / `[图片：<caption]`. Keep `vision_selection` concurrent with `enrich`, skip stale placeholders for directly attached images (up to `vision.max_images_per_request`), and for earlier ordinary images first recall saved VLM captions via `InboxImageIndex.recall_similar_caption` (exact digest then vector similarity, enforcing strict visibility isolation so private captions never leak into group chats) before falling back to parallel background `ImageDescriptionWorker` VLM recognition. See [3.263](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.263.md).

### D429 · Configurable rolling-summary capacity, shutdown grace, and timeline label (2026-12-19)

Double the default rolling-summary budget from 500 target / 800 max characters to 1000 target / 1600 max characters, and expose `heartbeat.working_memory_summary_max_chars` (range `400–4000`, target scaled as `round(max_chars * 5 / 8)` with a floor of 100) so cross-session summaries are less prone to `too_long` rejection and hold more useful context. Keep immediate SQLite persistence for summaries, uncompacted focus items, seen markers, and activity logs; during normal shutdown with `shutdown_grace_seconds > 0`, give in-flight focus tasks up to `min(shutdown_grace_seconds, _CANCEL_WAIT_SECONDS)` to finish persisting before cancelling. Add the Chinese timeline label `工作记忆滚动摘要` for `working_memory_summary`. See [3.264](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.264.md).

### D430 · Expose QQ native +1 repeat button tool on consecutive identical messages (2026-12-19)

Replicate the native QQ client `+1` repeat button as a `qq_plus_one` tool in `QQ_NATIVE_TOOLS`, available in both group and private QQ sessions whenever the current conversation has 2 or more consecutive identical incoming verified messages (same or different senders) within 300 seconds, with no intervening non-notice message (including outgoing or recalled). Reuse `repeat_signature()` for short plain text, native QQ faces, and single images, and re-verify the streak before sending. Text repeats use `QQChatAction("plus_one", target_id=...)` with per-target deduplication; face and image repeats reuse existing `face` and `resend_image` actions. Surface the prompt `(调用后按下复读，这个按钮让人有种想按下去的冲动)` in both the tool description and `QQNativeConversation.target_guide()`. See [3.265](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.265.md).

### D431 · Gate QQ group ban and kick tools on live admin role verification (2026-12-19)

OneBot v11 / SnowLuma supports `get_group_member_info(group_id, user_id=self_id, no_cache=True)` returning `role` (`owner`, `admin`, or `member`). Add `QQDirectory.is_group_admin()` (60-second cache per `(socket, group_id)`, invalidated on `group_admin` notices for `self_id` and role rejections) and expose `qq_group_ban` (requiring `duration_seconds` in `0..2592000`, where `0` unmutes) and `qq_group_kick` (optional `reject_add_request: bool = False`) only in QQ group chats where the bot is `owner` or `admin` and `chat_actions_enabled` is on. Re-verify both bot and target roles via `QQDesktop.member_role()` before calling `set_group_ban` / `set_group_kick`, refusing actions against `owner` or peer `admin` (when bot is not `owner`) and wrapping OneBot rejections with a permission hint. Do not add these two actions to `_recent_actions` so sequential mute/unmute/re-mute calls succeed. See [3.266](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.266.md).

### D432 · Self-behavior timeline for consistency, no cross-session memory isolation (2026-12-19)

Repurpose the bot-facing self-behavior timeline (`working_memory_activity_log` plus `tool_called` and `inner_monologue` events on `/timeline`) to keep bot behavior consistent like a human remembering recent actions, while keeping the underlying `timeline.db` intact for system recovery and audit. Remove `state` entries from `working_memory_activity_log` and filter out historical `kind='state'` rows; exclude `cognitive_state`, `hormone_triggered`, `boredom_triggered`, and `boredom_relieved` from default `/timeline` queries (still available via explicit `types=`). Record tool calls after execution with tool name, key arguments (excluding `monologue` / `judgment`), status, and one-line result with no single-entry length truncation, and interleave non-internal inner monologues chronologically into the same self-behavior timeline. Drop duplicate `navigation` activity entries for tool-driven navigation. Default bot context retention (`heartbeat.focus_activity_retain`) is `10` entries while the frontend `/timeline` remains paginated and monitor snapshots retain up to `max(50, focus_activity_retain)`. **Standing rule:** do not implement cross-session memory isolation (remove `target_scope` monologue filtering in `GlobalMonologueBuffer` and fallback queries); instead include a non-disclosure prompt reminder ("do not leak private information to other sessions"), document this rule in `AGENTS.md`, and warn users in `README.md`. See [3.267](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.267.md).

### D433 · Maintainer chat commands and context clearing (2026-12-19)

Handle standalone /help, /clear_soft, /clear_hard and the existing QQ /梗 lookup outside model planning. Gate the explicit dictionary command on the same maintainer and foreground checks, retain plugin switches and keep account linking independent. Require the authenticated maintainer. In admitted QQ groups check the bound sender separately from normal contact trust and only accept commands while viewing that group at arrival. Never replay missed commands. Keep ordinary private QQ and trusted local channels available. Soft clear drops shared active working items and hides the last heartbeat.working_memory_capacity incoming and delivered messages of the source conversation from bot chat reads. Hard clear also resets the rolling summary. Retain local history, the append-only timeline, long-term memory, nightly reflection and D432 self-behavior records. A platform-history query records its outcome without copying chat rows into the shared activity log, which would reintroduce cleared content. This lets the maintainer reset a conversation without deleting evidence or granting general group privileges. See [3.268](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.268.md).

### D434 · Maximize LLM prompt-cache hit rate without changing behavior (2026-12-19)

Eliminate preventable LLM prompt-cache prefix invalidations across all six layers without altering runtime behavior, permissions, or safety boundaries. Remove per-turn `enum` and dynamic numeric `default` values from Planner `reply.target_record_id` and `reply.open_loop_id` JSON schemas while retaining exact runtime membership enforcement and single-target fallback; keep D430 `qq_plus_one` gating intact and place `qq_plus_one` last in `QQ_NATIVE_TOOLS`. Keep `system_context` speaker-independent by adding `OrganRequest.system_suffix` for per-speaker contact notices (`_USER` / `_CONTACT_NOTICE`) at the tail of the system message (preserving D61). Move static Planner instructions, tool descriptions, tool directory, and subagent guidance—and Replyer instructions, split rules, and static review protocol—into `system_context`; emit the per-turn random `review_sentinel` via a one-line `reply_review_sentinel` template in the final user message (preserving D349). Add provider-aware cache markers automatically: Anthropic `cache_control: {"type": "ephemeral"}` on `tools[-1]`, the static `system` block (excluding `system_suffix`), and the trailing `tool` result on multi-round loops; OpenAI `prompt_cache_key = f"aureus:{organ_id}"` strictly on verified official endpoints (`api.openai.com` or default `base_url=None`, never proxies or loopback); read Anthropic `cache_read_input_tokens` fallback in `extract_usage`; log `tools_tag` alongside `prefix_tag` in `model_prompt_measurement`. Freeze Round-1 `brief_profiles` during Planner multi-round loops while re-verifying against SQLite and aborting with `_SummaryRecallChangedError` on mid-turn changes (preserving D401/D414). Order dynamic blocks slow-to-fast via `FocusMemory.tiered_context`, placing rolling summaries, curated items, open loops, session context, and append-only history before volatile self-behavior logs, last tool summaries, social/native guides, dynamic state, emotion, flow, jargon/recall, and new messages. See [3.269](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.269.md).

### D435 · Shared Windows desktop console (2026-12-19)

The Windows launcher opens one WebView2 window at the existing local console URL. This replaces automatic browser opening for the root launcher. Reuse its WinForms process, tray and supervision to avoid a second launcher or UI build. Both clients load the same React console. Only the desktop adds a compact pixel title bar with installation folder, back, forward, source and license, minimize, maximize or restore, and hide to tray. Use same-origin console history for back and forward. Exclude the separate startup page and previous host runs. Keep source access in the web sidebar and ordinary browser access by URL. Restrict native commands to the announced local console and fixed actions. See [3.270](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.270.md).

### D436 · Empathy source eligibility and recovery (2026-12-19)

The maintainer confirmed both [R1](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R1.md) rules. Restore temporary empathy only from evidence with an explicit store and a retained, readable original. Preserve untagged events unchanged in history. A number alone cannot distinguish an inbox message from a timeline entry, even if only one is still present.

QQ empathy requires curated working memory because ordinary WorkingMemory retains only timeline experiences. Turning off curation stops new and restored QQ contributions while local messages keep their existing retention window. Disabling working memory stops both. These rules leave direct stimuli and the current reply snapshot unchanged.

### D437 · DQ01 · Autonomous speech and M05 (2026-12-20)

The lobby decides when to explore or enter. Only a genuine pending incoming message qualifies as a reply. Gate unsolicited speech from every route before dispatch and account once on first confirmed delivery. Retire the separate legacy group trigger because it cannot supply a valid reason. Preserve the private route, browsing and reply permissions. See [R16](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R16.md).

Keep initiative.enabled off by default. Apply target access, friend opt-in and affinity (55), private ignoring and backoff, group opt-in, silence (90 minutes) and cooldown (6 hours), daily allowance (6, halved when cautious) and existing body gates. Use the target's own history. Distinguish a synthetic navigation event or stale timer from an eligible original. Keep pending historical outcomes restorable. Preserve D433 and suppress duplicate legacy group proposals.

### D438 · DQ03 · Independent persona evidence (2026-12-20)

A diary is optional context. Each mutable persona proposal must have independently eligible, relevant evidence still valid at adoption. A mixed diary may describe events from ineligible sources. An unrelated identifier cannot authorize a change. See [R17](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R17.md).

Preserve D81 review timing, D296 opt-ins, original authorship, confirmed segments and existing trust rules. Separate background from citable support throughout prompt, validation and adoption. Require a checkable connection to the proposed change. Recheck live permissions and originals. Keep D81's single proposal per review. Compare each substantive edit with its cited originals in the existing judge pass, without showing the diary or proposed rationale. If immutable conflict checks are disabled, a proposed change still needs an optional evidence check. Without affirmative support, leave the layer unchanged. Record only supported changes through the owning subsystem.

### D439 · DQ04 · Mood continuity across switches and restart (2026-12-20)

Disabling a hormone stops new stimuli. Existing mood effects decay naturally over elapsed time. Restore the full eight-half-life window so traffic volume cannot change mood or caution after restart. Preserve D436 temporary empathy eligibility. See [R18](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R18.md).

Apply the same cutoff, order, clock, stress and caution hysteresis on both paths. Default window is 48 hours. Preserve the difference between disabled current hormone concentration and an earlier mood contribution. Read bounded time ranges without blocking the heartbeat or a fixed row ceiling. The two caution thresholds leave an interval where the last state matters. Persist only baseline transitions as private events and keep observations read-only. Old histories without a transition start from the previous default.

### D440 · DQ06/DQ07 · Model-visible tool history (2026-12-20)

Amend D432 for model-visible history. Preserve the original audit and actual execution arguments. Show only action, status and necessary safe structured fields on later reads. Exclude unverifiable historical tool copies and affected rolling summaries from prompts and further compaction. This limits repeated disclosure without isolating sessions. See [R19](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R19.md).

Use explicit provenance or versioned safe projections. A matching phrase cannot establish origin. Exclude free-form searches, task descriptions, quotes, constraints and arbitrary nested text. Cover old rows and caches after restart, active history and subsequent summaries. Keep valid originals, monologues, current authorized results and the shared non-disclosure reminder. Preserve D433 clear behavior.

### D441 · DQ09 · Daytime memory consolidation (2026-12-20)

Keep normal night processing and allow one idle daytime batch at a time. After a successful daytime commit, wait at least one elapsed hour before the next daytime batch across restarts. This supports machines switched off at night. A completed batch creates candidate material without invoking reflection. See [R20](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R20.md).

Use existing consolidation_enabled, energy, optional budget, source permission and idle gates. Disabled sleep uses daytime rules. Night ignores the daytime cooldown. A committed cursor advance including zero novel facts counts. Preserve rejection delays without charging an unsuccessful attempt. Keep session readiness separate from global cadence. Default 64, short eligible conversations after one quiet hour, full batches for other sources. Expose accurate Chinese settings and status. Give incoming messages priority and revalidate before writes.

### D442 · DQ02 · Autonomous reflection (2026-12-20)

This supersedes the timing rules of D299 and D304 while preserving source checks and abstraction. An idle Aureus may reflect on new eligible experience at any hour. Do not depend on diary completion or a night session. Count actual reflection organ calls, including unsuccessful calls, across restart. Avoid invented offline activity, daily catch-up and self-triggered work. See [R21](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R21.md).

Retain nightly_reflection_enabled and the 160-character body limit. Expose configurable positive daily limit (3 per 04:00 budget day), elapsed cooldown (4 hours) and lookback (24 hours) with validation and Chinese settings and status. Reuse scheduling and optional budget. Accept traceable conversations, exploration, outcomes, diary and consolidation with current permissions checked through publication and use. Never count a scan. Record the source references on admission so a failed, interrupted or overlong attempt cannot repeatedly trigger on the same material. Wait for a full idle beat after the first minute of operation. This preserves earlier foreground and background work, including diary completion and lobby wake-up. Prevent duplicate material, self-reflection, repeated open loops and sharing. Use real timestamps and refresh the next eligible context. Apply R16 to sharing. Keep diary 22:00–04:00 and persona timing intact.

### D443 · DQ05/DQ08 · Confidence and reply adoption (2026-12-20)

Keep confidence indirect through expectation error and mood. Adoption makes a reply an independent action. Recheck selected memory until adoption. Its later change alone does not cancel a queued first part or later parts. This preserves the approved delivery contract while retaining D433 controls. See [R22](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R22.md).

For each category use the last 50 known results. Below 10, shrink toward 0.5. Keep missing data distinct from low confidence. Add no direct action penalty or ranking override. Preserve permission and original-message checks, clear cancellation and confirmed receipts. Prefer behavioral regression coverage without production changes.

### D444 · Preserve acquired memories after later permission changes (2026-12-20)

The maintainer closed [ML01](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/memory-learning-audit.md#ml01) without a repair. A later change to platform permissions does not retroactively invalidate memories already acquired. Preserve continuity under D432. R23 covers capacity only. This decision grants no new access to a platform and does not change original withdrawal, explicit memory edits or removal, D433 clearing, or D443 delivery rules. See the subsequent [Round 2 decisions](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/memory-learning-questions.md).

### D445 · DQ10 · Keep acquired memory available when producers stop (2026-12-20)

The maintainer chose A. Turning off consolidation or extraction stops the corresponding new work. Keep previously acquired valid facts and summaries eligible for keyword, vector, graph, explicit and reflection reads under the same evidence rules. Otherwise a different query route alone can change what Aureus knows. Preserve withdrawal, edits, D433, D444 and independent recall controls. See [R24](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R24.md) and [R25](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R25.md).

### D446 · DQ11 · Keep muted experience eligible for reflection (2026-12-20)

The maintainer chose A. D298 mute suppresses automatic replies. Allow already admitted new experience from a muted conversation to contribute directly and through derived material to reflection under the same applicable platform, source and learning rules. Do not enable new platform access, automatic replies or unsolicited contact. Retain D442 limits. This avoids routing identical experiences differently. See [R31](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R31.md).

### D447 · DQ12 · Automatically merge exact duplicates only (2026-12-20)

The maintainer chose B. By default, automatic vocabulary maintenance may merge verified exact local duplicates while preserving provenance, human protection, restoration and reversibility. Identical wording with distinct situations or meanings must stay separate. Report near matches, persona judgments and inactivity without automatically suppressing them. Keep explicit report-only mode read-only and distinguish proposals from applied changes. Preserve explicitly selected legacy modes within their documented authority. This narrows D296 to protect expressive variation. See [R27](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R27.md) and [R28](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R28.md).

### D448 · DQ13 · Withhold superseded automatic profiles (2026-12-20)

The maintainer chose A. When automatic correction supersedes a supporting fact, withhold the entire affected automatic profile from current model context until a valid replacement is available. Other valid facts remain usable. Show the pending state without presenting stale text as current. Retain history, explicit rollback and D301 manual protection. Existing attribution cannot safely isolate individual stale sentences. See [R29](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R29.md).

### D449 · DQ14 · Use group relationships as conversational context (2026-12-20)

The maintainer chose B. Provide a small, bounded set of relevant, fresh and traceable observations between people for interpreting tone. Present them as uncertain context. Exclude withdrawn, misattributed and unsupported observations. Do not turn them into Aureus affinity, recipient selection or proactive scores. A recent interaction may be unrepresentative. Preserve D302 budgets and D432. See [R30](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R30.md).

### D450 · DQ15 · Use reflection as background for persona review (2026-12-20)

The maintainer chose B. Allow valid reflection notes as optional background for interpreting eligible experiences. Like diary material under D438, notes provide no independent evidence or authority. Require eligible independent primary evidence and the judge. A diary and reflection of one event do not multiply its weight. Revalidate selected sources and preserve identity, immutable layers, manual locks and history. This lets experience inform growth without self-confirmation. See [R31](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R31.md).

### D451 · Expression clusters · Recall one eligible variant per usage cluster (2026-12-20)

Use the Chinese console term 表达方式簇. Group interchangeable expressions by usage and situation, preserving different meanings of identical text. Rank relevant clusters for the current context and draw one eligible member per selected cluster per request. Preserve distinct variants, speaker and relevance cues, exclusions, evidence, authorization, budgets and usage accounting for actual selections only. Integrate ordinary and vector recall with the existing cluster infrastructure. Provide a control to disable clustered recall. Keep local usage grouping available without new model calls or additional embedding permissions. Clustering changes selection, never vocabulary ownership. See [R28](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R28.md).

### D452 · Fold QQ merged forwards and read them on demand (2026-12-20)

Supersedes the automatic expansion of merged forwards in bot context under D371. Several long forwards can crowd out the current conversation. Show a forward marker and the first five characters of the first inner message followed by an ellipsis by default. Keep the outer message and its arrival order. Let Planner explicitly open a selected forward through a tool. Delimit the quoted block at both ends and clearly identify it as separate from the current group conversation. Preserve original author attribution, source validity and permission checks. Avoid blocking ordinary messages on remote expansion. See [R32](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R32.md) for the behavior and offline checks.

### D453 · DQ16 · Protect owner input during priority overflow (2026-12-20)

This refines D145 because a cursor can advance past an unseen owner message during a burst. Retain each verified owner message until a planning opportunity while authorized, fresh, uncleared and unwithdrawn. Use bounded batches, combining consecutive input when appropriate. The Planner remains free to stay silent. Apply this across cursor advances, including residence, handoff and debounce. Trust in a group does not confer owner priority. Rotate remaining priority capacity across conversations, sampling newer direct mentions, replies and special contacts first, then display in chronological order. Other overflow stays in history without an unbounded queue. Preserve the ordinary recent window (default 15), current expiry (default 30 minutes) and final-receipt handoff without an added wait. See [R33](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R33.md).

### D454 · DQ17 · Budget each complete planning request (2026-12-20)

History trimming alone misses viewport content and later tool exchanges. A cumulative allowance would penalize later decisions. Estimate the complete assembled input at each Planner dispatch, including tools, dynamic state, pages, briefs and prior exchanges. Apply the same per-request policy independently to delegated planning. Protect identity, rules, current input, legal targets and evidence needed for the decision. Deduplicate first, shorten older pages and low-relevance background, and provide marked, resumable previews of long tool results. Preserve D434 prefixes, coherent tool pairs, original evidence and D452 boundaries. Treat planner_context_max_tokens (default 12,000) as a target. Record the reason when essentials alone exceed it. Respect the actual available model input window after output reservation. Split oversized bodies into explicitly marked readable parts at that boundary. Never silently discard the question. Reuse estimates and avoid additional model calls on normal turns. See [R41](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R41.md).

### D455 · DQ18 · Source-specific owner grants (2026-12-20)

A manual edit must neither leave stale trust nor revoke separate verification. Track profile, verified and internal grants independently. Revoke a removed source immediately and at startup. Show effective sources, support explicit complete external revocation and let the owner review uncertain legacy links without granting unproven privileges. Preserve contacts, history and internal access. Validate competing ownership before persistence, including concurrent edits. No partial file, directory, version or live changes. See [R42](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R42.md).

### D456 · DQ19 · Always-on working memory (2026-12-20)

The two switches produced inconsistent public drafts and stalled local learning. Retire only heartbeat.working_memory_enabled and heartbeat.focus_working_memory_enabled. Accept all legacy values as obsolete, disclose changed behavior, and always run ordinary and curated working memory. Enforce current exclusion revisions before adoption across chat, lobby and Qzone. Preserve learning and source permissions, historical material, capacity settings, and all independent long-term memory controls. See [R47](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R47.md).

### D457 · DQ20 · Disable or permanently remove selected memories (2026-12-20)

This supersedes D99 only for selected text memories. Keep language learning and bundle management separate. Replace the ambiguous removal switch with explicit disable, restore and permanent removal actions. Disable retains content without recall. Upgrade old reversible removals to disabled without data loss. Require a distinct, confirmed destructive intent, including batch counts and plain tooltips. Legacy reversible requests must never delete. Delete selected memory content, edits and retrieval copies irreversibly, retaining only necessary exclusion identifiers to prevent the same source rebuilding it. Preserve append-only chat, timeline and audit originals, protected entries and independent unselected records. Recheck stale work. A new independent source remains eligible. See [R48](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R48.md).

### D458 · DQ21 · Retire memory.max_results (2026-12-20)

No active retrieval path uses this limit. Remove it from the schema, console and examples. Load old files compatibly without changing automatic, explicit, profile, character or exploration limits. See [R48](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R48.md).

### D459 · DQ22 · Time-based sticker repeat suppression (2026-12-20)

A single suitable image may still win. Describe the existing per-image cross-session weight reduction accurately. Count only successful sends. Zero disables the timed factor only. Retain recent-use diversity, independent follow-up and duel limits and legacy compatibility. See [R49](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R49.md).

### D460 · DQ23 · Separate private and group response windows (2026-12-20)

Different conversation rhythms need separate tuning. Keep initiative.answer_window_hours for private contacts and add initiative.group_answer_window_hours with the same bounds. Both default to six hours. Preserve private overrides and prior six-hour group behavior. Persist the effective window at send time for new contacts. Recover using original send time and first eligible incoming message, strictly before expiry. Use the prior private setting or group six hours for legacy pending records lacking a snapshot. Never resettle completed contacts. Preserve response eligibility and D437 cooldowns. See [R50](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R50.md).

### D461 · DQ24 · Scenario navigation (2026-12-20)

Use nine destinations for basics, chat and replies, initiative, memory and learning, body and emotions, pictures and stickers, platforms and permissions, models and usage, and advanced settings. Keep one editor per field with old links, search aliases, custom values and accessible help. Reduce everyday choices without imposing the estimated 80–110 field target. See [R57](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R57.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq24).

### D462 · DQ25 · Explicit QQ moderation (2026-12-20)

Ordinary actions never grant moderation. Default all groups including existing groups to off. Explicit per-group levels allow mute and unmute, then also kick. Refusing re-entry requires a separate opt-in with kick. Recheck live roles and group grants during discovery and execution. Confirm owner authority explicitly and preserve D455 sources. See [R54](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R54.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq25).

### D463 · DQ26 · Protected resets (2026-12-20)

A normal reset applies only to ordinary preferences in the selected scope. Preserve permissions, public actions, lists, credentials, quotas and retention protections. Separate local appearance. Remove site reset from QQ. Show actual changes, pending edits and activation before broad resets. Bind sensitive resets to the reviewed snapshot and password. Confirm retention reductions to prevent unintended pruning. See [R55](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R55.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq26).

### D464 · DQ27 · Independent Qzone deletion pacing (2026-12-20)

Share the posting permission with deletion. Only confirmed own posts qualify. Use a separate short deletion interval. Classify historical receipts by action. Post exhaustion and cooldown must leave authorized deletion reachable. A deletion never refunds or consumes a post. Disabling the shared permission stops both. See [R60](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R60.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq27).

### D465 · DQ28 · Fast manual sticker review (2026-12-20)

Keep review, registration and ban independent. Put 通过 and 封禁 directly beside previews for rapid manual decisions. Approval attempts eligible registration. A ban prevents use even after approval and releases the slot, preserving review, description and tags. Approval never unbans. Keep rejection distinct. Show eligibility and blockers including capacity. Restore without eviction. Derive recognition read-only. Align single and bulk behavior. See [R56](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R56.md) and [choice A](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq28).

### D466 · DQ29 · Content-aware repetition (2026-12-20)

Check planned repeats and QQ native +1 by content. Text repetition works independently of sticker selection. Images, faces and mixed content still require corresponding grants. Preserve native restrictions, timing and receipt accounting. Upgrades must not silently enable previously suppressed output. See [R65](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R65.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq29).

### D467 · DQ30 · Long-term retrieval modes (2026-12-20)

Offer natural association, explicit cues or tools only, and no long-term retrieval during replies. Preserve unmatched combinations as custom. Explain independent profile context, including any conditions for its inclusion. Keep shared memory, working memory and background indexing. Verify each retrieval path rather than hiding controls. See [R66](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R66.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq30).

### D468 · DQ31 · Independent model error detection (2026-12-20)

Separate model error interception from style cleanup at both detection and final pre-delivery checks. Default on for new settings. Migrate the effective conjunction of old guard and block flags, preserving patterns, session bindings and Qzone semantics. Do not broaden the error rules. See [R65](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R65.md) and [choice B](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq31).

### D469 · DQ32 · Automatic persistence and undo (2026-12-20)

Autosave all eligible settings including session notes and ordering. Submit valid toggles and choices immediately and coalesce text or number edits. Keep invalid or failed input recoverable. Prevent stale writes, isolate scopes, distinguish saved from active and offer undo for reversible changes. Sensitive grants, credential changes, broad resets and irreversible actions still require explicit confirmation. Saving must not initiate paid work. See [R59](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R59.md) and [choice C](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq32).

### D470 · DQ33 · Inline cost disclosure (2026-12-20)

Keep possible recipients, request scope and charges visible before execution. Clicking runs the operation without fee prompts even for first use, target changes, batches and retries. Preserve budget enforcement. Distinguish connectivity from inference and paid extraction from importing selected results. Show progress, allow pausing between segments and retry only failures. See [R67](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R67.md) and [choice C](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/console-settings-questions.md#dq33).

### D471 · Manual sticker registration and setting tooltips (2026-12-20)

Clarify D465 after maintainer review. Automatic recognition supplies meaning for incoming messages. It must leave newly collected stickers in the recognized queue even when slots are available. The card checkmark is an explicit manual registration with approval. The cross bans use. Keep the counted status selector in the toolbar so reviewers can reach the queue directly. Preserve existing records, the distinct review-only workflow and all eligibility checks. Restore compact help on setting names to avoid an extra button per row. The name remains a separate focus and touch target so reading help cannot change a value. See [R56](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R56.md) and [R58](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R58.md).

### D472 · Compact model, persona and memory pages (2026-12-20)

Show the setting name and controls in each row. Move explanatory copy, timing, ranges and technical keys to the original compact hover tooltip, with focus and touch access. Keep actual errors and pending changes visible. Align section headings and reset actions for wide and narrow screens. See [R58](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R58.md). Restore the pre-audit density of the model and persona pages at the maintainer's request. Keep diagnostics available on demand, one short fee notice before paid actions, actual progress and errors, automatic lock saves and explicit permission confirmation. Remove both expandable maintenance panels from memory flow and transfer. The panels added unrelated tasks to those pages. Preserve server operations and existing data. Remove the prompt-page subtitle and instructional disclosure and trim redundant static copy on other pages while preserving actionable feedback. See [R68](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R68.md). This supersedes the panel placement in 3.238. See [R66](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R66.md) and [R67](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R67.md).

### D473 · Fixed UTC offset selection (2026-12-20)

Supersede R63's city picker. Show fixed UTC offsets in numeric order, including fractional offsets, without a region catalog. Store the chosen fixed offset so its sign and minutes apply year-round. Retain null for host time and honor existing named zones and their daylight-saving rules until explicitly changed. Never convert a saved region to today's offset when loading the editor. See [R63](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R63.md).

### D474 · DQ34 · Gradual group participation (2026-12-20)

Refine D342. Unread group traffic provides context only. Reading fresh material can build limited interest. Verified direct contact carries more weight. High flow requires actual participation in a conversation. Count a delivered turn once and preserve natural decay. This prevents a busy room from appearing to be a conversation Aureus has joined. See [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md).

### D475 · DQ35 · Interest and available energy (2026-12-20)

Supersede the fatigue component of D342. The same interactions and elapsed time produce the same interest at any fatigue level. Fatigue still regulates outward effort, including timing, optional emoji, segmentation and wording. This lets Aureus stay interested while too tired to respond energetically. Preserve negative emotional cooling and D368 and D380 activity rules. See [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md).

### D476 · DQ36 · Direction of surprise (2026-12-20)

Use the nature of each event to direct surprise. A favorable surprise can encourage positive expression. An adverse surprise calls for attention and restraint. Both retain their salience. Unknown direction alone cannot supply positive affect. An unexpected failure should never make a reply more cheerful merely because its magnitude was large. Preserve D69 and D73 limits and the existing feedback signals. See [R79](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md).

### D477 · DQ37 · Explicit reminders under fatigue (2026-12-20)

A due, still authorized explicit reminder retains an opportunity for Planner judgment even at high fatigue. The Planner can stay silent. Consuming the reminder without consideration would lose a deliberate commitment. Preserve the normal delivery, permission and initiation rules and the existing fatigue policy for automatic rechecks. See [R71](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R71.md).

### D478 · DQ38 · Early lobby review for real motives (2026-12-20)

Unshared exploration findings, eligible private reflection and expiring unfinished conversation topics may bring the unified lobby forward. The Planner chooses whether to enter, wait or stop. Preserve source eligibility, foreground priority, energy, quiet periods, cooldowns, quota and D437 first-receipt accounting. This restores a route for real motives without creating a second sender or disclosing private material. See [R77](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R77.md).

### D479 · Skip typo correction on long segments and delay post-recall resend (2026-12-20)

Refine D299 and supersede D397's immediate post-recall resend rule. When a QQ text segment's total length exceeds `chinese_typo.correction_max_text_chars` (default `25`; `0` disables the cap), typo generation may still introduce a typo, but correction is skipped (`mode="none"`, `correction=""`, `defer=False`) so long replies leave typos uncorrected. After a typo recall succeeds, wait `delay * chinese_typo.recall_resend_delay_multiplier` (default `1.0`, matching the pre-recall delay for ~2x total delay; `0.0` resends immediately) before resending `plan.original`, rechecking `can_deliver` and `ACTION_REPLY_TO_USER` permission both when scheduling and when firing. See [typo_generator.py](../aureus/heartbeat/typo_generator.py) and [heartbeat_delivery.py](../aureus/heartbeat/heartbeat_delivery.py).

### D480 · Preserve model preferences and media visibility in QQ chat (2026-12-21)

Keep D59 ordering for mixed Planner and Replyer bindings, including energy-based selection and fallback. The maintainer chose to preserve the configured route order. Only the active vision-capable route receives image bytes. A text route can use existing descriptions or picture markers. Do not add a model call or wait for background recognition. Keep D366 scheduling and order background work by submission because timeline and inbox IDs overlap.

For D428, ordinary static images can reach thumbnail preparation up to 8 MiB and 16 million pixels. Keep sticker and GIF recognition limits separate. For D452, preserve opaque resource IDs for explicit reads and exclude quoted images from automatic recognition. For D331, preserve motion within the QQ size limit and reject a conversion that loses animation. See [QQ media regressions](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-media-regressions.md).

### D481 · Bound ordinary chat picture inputs across model calls (2026-12-21)

Extend D185 and D480 to VLM captions and ordinary inbox image embeddings. The D480 replay showed a thumbnail in the Planner request and the full screenshot in the VLM request. Apply vision.image_max_side before dispatch to each model, including picture files queued for captions, index backfill and similarity queries. Check the source after resizing. Keep originals for exact matches, storage and resends. D143 animation handling, sticker budgets and D59 route ordering remain unchanged. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-image-size-private-quotes.md).

### D482 · Use message distance for private QQ auto-quotes (2026-12-21)

Partially supersede D156 and D360 for private QQ replies. A delay while waiting or thinking could make even the latest private message cross the age threshold and trigger a visible quote. Ignore elapsed time in private QQ auto mode after planning and immediately before the first text segment. Keep the configured distance and window rules, explicit quote choices, reply attribution, quote receipts and group timing. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-image-size-private-quotes.md).

### D483 · Separate sticker scenes from labels and reuse verified originals (2026-12-21)

Partially supersede D178 and D399 for exact incoming stickers that have labels but no scene. MaiBot 1.4.8 and the old Aureus recognition path both put joined labels into description fields. Ask for a visible scene and both tag groups in one request. The maintainer approved an optional background request on a subsequent exact receipt. Recheck the original and catalog, preserve authored text, reuse the result and never initiate a bulk scene pass. Similar matches remain read-only. Only restore missing sticker bytes with collection enabled and a verified exact original. Preserve manual registration and D59 model order.

Use explicit staged publication for MaiBot originals and optional grouped tags. Never import embeddings. For ordinary images reuse an authorized exact inbox caption before paying for background recognition. Keep D428 visibility restrictions. See [comparison and acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-sticker-scenes.md).

### D484 · Show unresolved QQ stickers to the visual Planner (2026-12-21)

Partially supersede D185 item 2 and the direct-vision exclusion in the D483 task. The old selection filter skipped every sticker even when no scene was available. The maintainer wants visual evidence on a miss. After immediate lookup, show an authorized original as a bounded thumbnail to a vision-capable Planner when the scene is missing, including known label-only entries. A usable description remains text. Keep the existing ordinary image selection for Replyer. Preserve route order and D483 background recognition without waiting for it.

Apply the same recent history window, visibility checks and shared per-request image count. Limit sticker thumbnails to 256 pixels on the long side and keep ordered GIF frame sheets. Preserve original files. This can add image tokens to a visual Planner request, with no additional model call. See the [source comparison and acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-planner-stickers.md).

### D485 · Share unresolved sticker evidence with Replyer (2026-12-21)

Supersede D484's Replyer exclusion. A visual Replyer previously received no unresolved sticker even when Planner could see it. Reuse the current turn's visual selection across both roles, with independent model capability and final visibility checks. Give text Replyer the relevant visible facts from the existing reply tool and available descriptions, including those completed during planning. Do not wait for recognition, submit another model request or reorder candidates. Keep D483 recognition and the D484 sticker bounds. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-replyer-and-image-threshold.md).

### D486 · Trigger ordinary image compression by encoded size (2026-12-21)

Partially supersede D481 for ordinary static inputs. The maintainer wants a file-size threshold so a small encoded screenshot can retain fine text. Compare original bytes before base64 encoding against vision.image_compression_threshold_mb (default 1.5 × 1024 × 1024 bytes). Resize only above that threshold, using vision.image_max_side as the post-trigger target. Zero triggers preparation on every valid input. Preserve decode limits, original storage, exact matching and GIF and sticker preparation. Use the same threshold for both direct routes, background image descriptions including files, and ordinary image embeddings. Larger pixel dimensions may increase model input charges. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-replyer-and-image-threshold.md).

### D487 · Keep selected originals visible in the dispatched Planner context (2026-12-21)

A live focus query can delay the first monitor read and its result can differ from the request. Read the dispatch snapshot independently. Allow one automatic recovery for a transport failure on this read. Preserve R53 redaction and access checks. Include original message times in curated context. Under D454, try recent complete selections within the available space before dropping the whole block. Mark reductions when space allows. Keep the current question and required evidence first. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/monitor-planner-context.md).

### D488 · Adapt Planner budgets to configured model routes (2026-12-21)

Extend D454. A fixed 12,000 target discards useful context on larger models. Default to automatic sizing from the local catalog or the model's explicitly configured total window. Respect output reservation, active route constraints and the operator's target and input limit. Use 12,000 as a soft target for unidentified routes. Preserve explicit older settings. The catalog is an estimate and never requires a remote lookup. See [adaptive planning](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/adaptive-planner-context.md).

### D489 · Preserve the rolling summary and recent originals (2026-12-21)

Supersede D487's best-effort retention for the rolling summary and working_memory_retain most recent selections. A synthetic 20-message case lost the summary and 12 rows under the former policy. Protect this material alongside essential input, use marked accessible fragments under a hard limit and fail explicitly if it cannot fit. Start idle compaction on capacity or selected text pressure, always retaining recent originals. Carry long source material through bounded summary calls without truncation. Additional background calls and larger inputs can increase usage. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/adaptive-planner-context.md).

### D490 · Keep acquired working memory after QQ withdrawal (2026-12-21)

Amend D385, D414 and D456 for QQ withdrawal. The maintainer wants Aureus to remember previously selected originals and rolling summaries. A withdrawal previously advanced a shared revision and could interrupt an unrelated conversation. Continue using the existing selection and summary across withdrawal, compaction and restart. Track explicit history cleanup independently. Preserve D433 clear commands and D440 projection checks.

Live QQ originals remain withdrawn. Exclude them from new selections, chat history, quotes and delivery targets. Keep original evidence checks for tools, learning and derived facts. Preserve the stricter public Qzone checks. Show the failed check in call details without inventing a memory query. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-recall-working-memory.md).

### D491 · Share the console settings template across platforms (2026-12-21)

QQ and every future platform must use the console settings layout in RuntimeSettings. A separate QQ layout placed a sticky save bar over controls and stretched related fields across two columns. Provide platform sections, content and scoped actions to the shared header, search, navigation, scrolling detail card, field rows and feedback. Reuse the registered UI icons and accessible controls. Keep account workflows and permissions local to their platform. Do not create another platform shell, sticky save bar or independent responsive grid. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/platform-settings-layout.md).

### D492 · Complete missing sticker fields independently (2026-12-21)

Extend D483 at the maintainer's request. Existing bounded background maintenance may fill any blank scene, missing emotion group or missing content group from a verified catalog original. Emotion-only selection permanently skipped incomplete records. Preserve populated fields, legacy content, provenance, exclusions, manual registration and the existing idle budget. Save useful partial results without inventing a scene. D483-proven label placeholders still lack a scene. Preserve their original labels and keep them recognizable until a real scene arrives. Protect all other nonempty descriptions. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/sticker-completion.md).

### D493 · Show all usable expression clusters in the signed-in workbench (2026-12-21)

The maintainer chose default visibility. Supersede R28 and R66 per-entry display gating for the console workbench only. The signed-in expression list already exposes the shared corpus, while an empty grant table hid every group. Use the current eligible pool, protect source metadata and keep resource API grants separate. Show situations and counts with larger groups first. The D451 recall switch, similarity rules and embedding permissions stay independent. See [acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/expression-cluster-console.md).

### D494 · Repair lobby delegation and split backend responsibilities in dependency order (2026-12-21)

The maintainer chose Option B for [Round 7](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/backend-structure-tracker.md). Isolate the F01 lobby executor repair first. Bind the existing no-retrieval callback explicitly for the lobby child and retain scoped retrieval in both conversation paths. Then address S01–S23 by moving cohesive responsibilities to their owners and grouping related inputs. The six batches protect shared interfaces, receipt ordering, operational budgets and source validation. Prove zero violations against the existing D312 caps before tightening any touched exception. Aim for 900 lines, 40 methods and 12 arguments. Leave unrelated historical exceptions outside this round. Minimal line cuts would leave oversized orchestration in place, while a full migration of unrelated compatibility interfaces would broaden the regression surface. [R80–R97](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/backend-structure-tracker.md#task-register) passed D77 within scope. See [joint results](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/backend-structure-tracker.md#joint-results) for acceptance evidence and baseline failures.

### D495 · Resolve the remaining regressions and retire structural allowances (2026-12-21)

The maintainer approved [R98–R113](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md). Establish the first lost vocabulary stage and restore D203 core ownership before migrating Web callers and person responsibilities. Preserve the typed legacy Web surface and the grouped runtime factory. Finish route and delivery changes in dependency order. Require all production code to meet D312 defaults before removing all fourteen historical entries, including the obsolete directory file entry. The three historical daily failures and repository style findings now belong to acceptance. Verify thirty joint behaviors before release.

Under D454 and D489 a current-message jargon match can be decision evidence. In the parent, message 105 had two supported meanings before fitting and neither after trimming. The complete request was estimated at 12,406 against a 12,000 target. Try to fit the intact reference with its privacy note and producer identity using existing reductions, including the compact page if necessary. Keep protected recent selections and the summary. Permit ordinary trimming if the complete reference cannot fit. Charge and validate actual dispatched evidence. See [R98](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R98.md).

[Round 8 acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md#acceptance-review) passed on 2026-12-22. The shared estimate retains the original code point weights and rounding. Keep the D312 defaults with no historical allowances. See [R113](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R113.md) for regression and performance evidence.

### D496 · Read selected QQ forward layers and report failures (2026-12-22)

Extend D452. Keep every nested card folded unless the Planner explicitly selects its one-based child path, up to five levels below the outer card. Preserve validated references and inline layers privately with the original. Recheck the original and permission on use. Only a usable quoted page counts as a successful read. Unknown segments and empty platform results previously collapsed to the same placeholder while tool records claimed success. Keep distinct safe reasons and the existing monitor. See [3.271](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.271.md).

### D497 · Show the current path and explain how to switch conversations (2026-12-22)

Extend D340 and D345. The monitor stores the location in layers while the Planner sees only the current title. The exit declaration leaves the default return to selection implicit. Put a readable path in the dynamic title and describe the default return, optional end and silent browsing in the available navigation tools. Reuse the existing limits and authorization checks. See [3.272](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.272.md).

### D498 · Choose whether to continue after confirmed delivery (2026-12-22)

Extend D345, D355 and D497. Replace implicit resumption of a standalone conversational reply with a stable after_reply choice. Default to stop and use continue for unfinished actions. Confirm the complete delivery before resuming once under the original budgets. A patrol or unrelated background job must not consume the opportunity. Preserve newer foreground ownership and D437 authorization at the destination. The maintainer authorized a narrow exception to D380. A confirmed explicit continuation may navigate under high fatigue for the remaining foreground chain. Ordinary patrol stays paused. See [3.273](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.273.md).

### D499 · Organize shared memory by four time scales (2026-12-22)

The maintainer requested one short-term account of selected messages, viewed material and recent actions. Separate instantaneous perception, short-term experience, the global mid-term rolling summary and long-term recall. A person can remember seeing a post without agreeing with it and remember attempting a reply without knowing it arrived. Preserve the observer, author, evidence and outcome so the same distinctions survive a change of scene, compression and recall.

[3.274](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md) keeps originals with their owners. Combine selected originals with safe recent activity. Count up to five contiguous observations of one thread per slot on one page. Default to 50 slots and protect the latest 20. Independently enable short-term action receipts and long-term episodes by default. Admit directed encounters, verified interactions, completed commitments and findings to bounded recall by topic or local calendar date. Keep fact acquisition independent so an unselected correction can supersede an earlier claim. Preserve D432–D434, D436, D440–D446, D454, D456, D489–D490 and D498.

Use `heartbeat.remember_action_outcomes` for short-term admission and `memory.record_lived_episodes` for new indexed anchors. The independent switches let the maintainer control idle summary work and later recall separately. Keep the 0031 schema and version the metadata on existing records. `query_memory` accepts `kind="lived"` with a topic, `local_date` or both. A civil day follows the configured time zone. Check actual fitted bodies before reinforcement so a duplicate reference cannot strengthen itself. The monitor pages through 20 complete groups with `memory_before`. A `memory_record_id` link rechecks authorization and the current public projection. See the [review and measured costs](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md#acceptance-review).
