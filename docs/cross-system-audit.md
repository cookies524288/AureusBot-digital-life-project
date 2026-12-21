# Round 6 · Cross-system audit

## Scope

Static review of local main at `2175b788c` on 2026-12-20. File links locate the baseline call chains. Confirm each before editing. No reproduction, frequency, timing result or regression claim is implied. [Repair plan](cross-system-tracker.md) · [Five decisions](cross-system-questions.md)

P1 covers a direct path to a wrong judgment, lost opportunity or unnecessary cancellation. P2 covers conditional interactions, secondary effects and configuration-dependent inconsistencies. Priorities guide sequencing. The five choices are separate from the thirteen findings.

## CS01

**One outcome can exceed the mood limit** · P1 · [R69](tasks/R69.md)

A feedback record produces both an outcome and a hormone trigger. The trigger path has the feedback ID. The mood reader projects the outcome to time, success and category. Both converters clip separately before summation.

With default weights a failed expectation of 0.5 can contribute −0.10 and −0.125 at once. Starting at −0.09 gives −0.315 instead of −0.29 under one 0.20 cap, enough to change the caution decision. These are arithmetic examples with no elapsed decay or stress.

Carry the causal identity to the mood calculation. Bound the combined effect of one known outcome. Preserve hormone responses, unrelated events and D439 replay.

[heartbeat/feedback_hormones.py L45](../aureus/heartbeat/feedback_hormones.py#L45) · [heartbeat/heartbeat_judgments.py L253](../aureus/heartbeat/heartbeat_judgments.py#L253) · [mood/mood.py L63](../aureus/mood/mood.py#L63) · [mood/state.py L111](../aureus/mood/state.py#L111) · [common/config_body.py L593](../aureus/common/config_body.py#L593)

## CS02

**The current owner can lose priority at handoff** · P1 · [R70](tasks/R70.md)

While resident in A, a fresh authorized owner message arrives in A and an ordinary direct mention arrives in B. External candidate selection excludes A before comparing priority.

The external mention can win even though the owner is waiting. Repeated traffic can extend the delay. D453 retention alone does not order the next opportunity.

Compare eligible work including the current room at a safe boundary. Preserve final receipts, rotation, expiry and the right to stay silent.

[heartbeat/heartbeat_rounds.py L173](../aureus/heartbeat/heartbeat_rounds.py#L173) · [heartbeat/heartbeat_rounds.py L269](../aureus/heartbeat/heartbeat_rounds.py#L269) · [heartbeat/heartbeat_inbox.py L658](../aureus/heartbeat/heartbeat_inbox.py#L658) · [attention/inbox.py L64](../aureus/attention/inbox.py#L64) · [heartbeat/heartbeat_inbox.py L255](../aureus/heartbeat/heartbeat_inbox.py#L255)

## CS03

**A successful wait can look like another rejection** · P1 · [R71](tasks/R71.md)

A successful wait follows the no-reply path that records a decline. A timed recheck can revisit the original anchor while the earlier decline remains active.

Repeated judgments about one input can move the conflict score toward the force-reply threshold. A later stop can turn into a text request even without another ignored message. Dispatch still has other gates.

Distinguish pending work from a terminal decline and attribute a genuine decline once. Keep explicit reminder eligibility separate from conflict pressure.

[heartbeat/planner_tool_catalog.py L714](../aureus/heartbeat/planner_tool_catalog.py#L714) · [heartbeat/heartbeat_outcomes.py L449](../aureus/heartbeat/heartbeat_outcomes.py#L449) · [heartbeat/heartbeat_inbox.py L745](../aureus/heartbeat/heartbeat_inbox.py#L745) · [hormones/effects.py L134](../aureus/hormones/effects.py#L134) · [heartbeat/conversation.py L92](../aureus/heartbeat/conversation.py#L92) · [heartbeat/conversation.py L543](../aureus/heartbeat/conversation.py#L543) · [heartbeat/conversation.py L690](../aureus/heartbeat/conversation.py#L690)

## CS04

**Mixed speakers can lose personal facts** · P1 · [R72](tasks/R72.md)

A QQ batch mixes speakers. A first-person question needs a speaker-specific fact. The initial lookup lacks a single safe speaker. After target selection the later lookup forwards memories only.

With explicit search unavailable, a relevant personal fact can miss the Planner entirely. Substituting the last speaker would risk attributing another person's fact to the requester.

Bind eligible facts to verified candidate speakers before the planning decision. Enforce D402 globally and keep automatic facts Planner-only.

[heartbeat/conversation_recall.py L429](../aureus/heartbeat/conversation_recall.py#L429) · [heartbeat/conversation_planning.py L487](../aureus/heartbeat/conversation_planning.py#L487) · [heartbeat/conversation.py L617](../aureus/heartbeat/conversation.py#L617) · [heartbeat/heuristic_recall.py L91](../aureus/heartbeat/heuristic_recall.py#L91) · [memory/index_store.py L261](../aureus/memory/index_store.py#L261)

## CS05

**Trimmed material can remain a draft dependency** · P1 · [R73](tasks/R73.md)

A recalled brief is registered before the full request budget removes it. A later withdrawal checks registered evidence, even when no dispatched prompt ever contained that brief.

A draft can be discarded for unused material and recall counters can describe text the organ never saw. The reverse risk is forgetting an earlier dispatched brief after a tool round.

Track sources on the final request at dispatch and retain the union through adoption. Revoke only when a real dependency is invalidated.

[heartbeat/conversation_recall.py L151](../aureus/heartbeat/conversation_recall.py#L151) · [heartbeat/conversation_recall.py L956](../aureus/heartbeat/conversation_recall.py#L956) · [heartbeat/conversation_planning.py L818](../aureus/heartbeat/conversation_planning.py#L818) · [heartbeat/planner_tools.py L448](../aureus/heartbeat/planner_tools.py#L448) · [heartbeat/planner_budget.py L199](../aureus/heartbeat/planner_budget.py#L199) · [heartbeat/conversation_recall_status.py L42](../aureus/heartbeat/conversation_recall_status.py#L42)

## CS06

**Two feedback categories can amplify a single continuation** · P2 · [R69](tasks/R69.md)

With initiative enabled, a confirmed unsolicited timed QQ follow-up can start both proactive-contact and self-talk-continuation feedback. Their observation periods differ.

The same response can influence two confidence histories and reach affect twice under distinct feedback IDs. A short timeout and a later success may also be legitimate distinct evidence. CS01 alone cannot distinguish them.

Trace the first delivered action and its actual response evidence. Keep separate category outcomes and D460 windows. Agree on attribution before collapsing any affect.

[heartbeat/chat_plugins.py L72](../aureus/heartbeat/chat_plugins.py#L72) · [heartbeat/heartbeat_outcomes.py L589](../aureus/heartbeat/heartbeat_outcomes.py#L589) · [heartbeat/heartbeat_outcomes.py L792](../aureus/heartbeat/heartbeat_outcomes.py#L792) · [heartbeat/heartbeat_delivery.py L573](../aureus/heartbeat/heartbeat_delivery.py#L573) · [heartbeat/initiative_runner.py L347](../aureus/heartbeat/initiative_runner.py#L347) · [heartbeat/initiative_runner.py L481](../aureus/heartbeat/initiative_runner.py#L481)

## CS07

**Two schedules can reconsider unchanged work** · P2 · [R77](tasks/R77.md)

The inbox patrol defaults to 300 seconds of idle time and natural browsing to 15 minutes. A zero inbox delay removes the idle threshold. The natural zero setting instead checks for fresh unread evidence. With unchanged unread input, a fresh fingerprint check can be bypassed on another path. A configured 60-second patrol may intersect a 180-second lobby wait.

A stop may be revisited for the same material or the wait cleared early. Zero intervals and the distinction between new and still unread evidence need a single contract.

Classify wake reasons once per beat and share eligibility across the unified paths. Separate due routine work, new input, explicit waits and real motives.

[heartbeat/main_loop.py L835](../aureus/heartbeat/main_loop.py#L835) · [heartbeat/heartbeat_inbox.py L395](../aureus/heartbeat/heartbeat_inbox.py#L395) · [heartbeat/inbox_attention.py L437](../aureus/heartbeat/inbox_attention.py#L437) · [heartbeat/navigation_refresh.py L109](../aureus/heartbeat/navigation_refresh.py#L109) · [heartbeat/heartbeat_navigation.py L709](../aureus/heartbeat/heartbeat_navigation.py#L709) · [heartbeat/heartbeat_navigation.py L834](../aureus/heartbeat/heartbeat_navigation.py#L834)

## CS08

**Empty explicit recall can hide usable automatic evidence** · P2 · [R74](tasks/R74.md)

The Planner has seen automatic memories. A valid tool lookup returns an empty tuple. The delivery selector treats the explicit result as a complete replacement.

The Replyer can lose all the usable material while the automatic selection has already influenced planning or reinforcement.

Preserve authorized automatic memories on a genuine zero-hit search. Separate absence, denial, invalidation and errors. Reconcile dependencies with R73.

[heartbeat/conversation_planning.py L768](../aureus/heartbeat/conversation_planning.py#L768) · [heartbeat/planner_tools.py L1033](../aureus/heartbeat/planner_tools.py#L1033) · [heartbeat/conversation_delivery.py L580](../aureus/heartbeat/conversation_delivery.py#L580) · [heartbeat/conversation_delivery.py L766](../aureus/heartbeat/conversation_delivery.py#L766) · [heartbeat/conversation_recall.py L188](../aureus/heartbeat/conversation_recall.py#L188)

## CS09

**Recall limits apply to different slices** · P2 · [R74](tasks/R74.md)

Multiple tool calls can each consume an intermediate 900-character allowance before the Replyer sees its own configured aggregate limit.

A large configured allowance cannot recover an earlier truncation. A small one may admit a different subset at delivery. Character limits and D454 full-request token limits can obscure which source was lost.

Define one explicit evidence budget per receiving context across calls. Preserve natural recall limits, source ranking and the independent whole-request token ceiling.

[common/config_memory.py L188](../aureus/common/config_memory.py#L188) · [heartbeat/recall.py L107](../aureus/heartbeat/recall.py#L107) · [heartbeat/conversation_delivery.py L580](../aureus/heartbeat/conversation_delivery.py#L580) · [heartbeat/conversation_delivery.py L766](../aureus/heartbeat/conversation_delivery.py#L766) · [heartbeat/planner_budget.py L199](../aureus/heartbeat/planner_budget.py#L199)

## CS10

**A stale persona can drive automatic curation** · P2 · [R75](tasks/R75.md)

Under a policy that applies a judge recommendation, an edit to the active persona can land after the snapshot and before the expression mutation.

A recommendation based on obsolete constraints can disable a learned expression. This is conditional on an applying policy and timing. The default exact duplicate path has different evidence.

Validate the relevant persona and expression state at the write boundary. Discard a stale recommendation without replaying the model.

[heartbeat/language_curation.py L174](../aureus/heartbeat/language_curation.py#L174) · [heartbeat/language_curation.py L627](../aureus/heartbeat/language_curation.py#L627) · [heartbeat/heartbeat_controls.py L44](../aureus/heartbeat/heartbeat_controls.py#L44) · [memory/language_workbench_store.py L36](../aureus/memory/language_workbench_store.py#L36)

## CS11

**A closed social topic can survive async work** · P2 · [R76](tasks/R76.md)

An open topic is selected. It is closed while a delegated task or an independent legacy proactive proposal is pending. Check which selected topic references survive each transfer.

A callback or a legacy contact may still use an obsolete reason. The latter path requires unified navigation off and initiative enabled. Unrelated valid tasks must survive closure.

Propagate the exact dependencies through callback and proposal adoption. Recheck the selected reason and distinguish a sole motive from other independently authorized work.

[heartbeat/conversation_round.py L103](../aureus/heartbeat/conversation_round.py#L103) · [heartbeat/conversation_round.py L179](../aureus/heartbeat/conversation_round.py#L179) · [heartbeat/conversation_planning.py L965](../aureus/heartbeat/conversation_planning.py#L965) · [heartbeat/conversation_recall.py L914](../aureus/heartbeat/conversation_recall.py#L914) · [heartbeat/conversation_recall.py L956](../aureus/heartbeat/conversation_recall.py#L956) · [people/social_ledger.py L497](../aureus/people/social_ledger.py#L497) · [web/people_api.py L401](../aureus/web/people_api.py#L401) · [heartbeat/proactive_coordinator.py L187](../aureus/heartbeat/proactive_coordinator.py#L187) · [heartbeat/heartbeat_delivery.py L751](../aureus/heartbeat/heartbeat_delivery.py#L751)

## CS12

**Scoped curiosity can be selected but never closed** · P2 · [R78](tasks/R78.md)

A scoped curiosity can reach the unscoped exploration path. The recorded outcome later attempts closure with an empty scope.

The owner can reject completion after work has been spent. The same item can remain eligible for repeated selection. This depends on a scoped candidate existing and exploration being enabled.

Match selection and start checks to the unscoped contract in D344. Preserve the owner's strict close operation.

[heartbeat/open_loop_runtime.py L190](../aureus/heartbeat/open_loop_runtime.py#L190) · [heartbeat/open_loop_runtime.py L262](../aureus/heartbeat/open_loop_runtime.py#L262) · [heartbeat/heartbeat_navigation.py L947](../aureus/heartbeat/heartbeat_navigation.py#L947) · [heartbeat/exploration_runner.py L235](../aureus/heartbeat/exploration_runner.py#L235) · [heartbeat/exploration_runner.py L283](../aureus/heartbeat/exploration_runner.py#L283) · [heartbeat/heartbeat_outcomes.py L318](../aureus/heartbeat/heartbeat_outcomes.py#L318) · [agenda/open_loops.py L210](../aureus/agenda/open_loops.py#L210)

## CS13

**A callback can start during foreground debounce** · P2 · [R70](tasks/R70.md)

The normal conversation path returns while combining incoming messages. A callback can see an empty job slot even though foreground input or an unanswered Web wait still owns the next turn.

Starting a callback can delay the user or change the observed Web wait. A free worker alone is insufficient evidence of idleness.

Check pending foreground ownership before dequeue and after asynchronous preparation. Keep the callback available and preserve already running work.

[heartbeat/heartbeat_rounds.py L109](../aureus/heartbeat/heartbeat_rounds.py#L109) · [heartbeat/subagent_callbacks.py L85](../aureus/heartbeat/subagent_callbacks.py#L85) · [heartbeat/heartbeat_rounds.py L530](../aureus/heartbeat/heartbeat_rounds.py#L530) · [heartbeat/heartbeat_navigation.py L198](../aureus/heartbeat/heartbeat_navigation.py#L198)

## Design evidence

- D474 and D475. [Arrival](../aureus/heartbeat/heartbeat_channels.py#L452) feeds [flow](../aureus/heartbeat/flow.py#L107) before reading. Four quick increments after the first arrival can approach 0.8. The [reading](../aureus/heartbeat/flow.py#L87) uses current suppression for the entire elapsed interval. At a 12-minute half-life an initial 1.0 after six minutes can read 0.50 while tired and about 0.71 immediately on recovery.
- D476. [Signed feedback](../aureus/hormones/hormones.py#L323) becomes an unsigned surprise magnitude. [Expression](../aureus/heartbeat/flow.py#L33) takes the maximum positive signal including that magnitude. [Attention](../aureus/heartbeat/heartbeat_observation.py#L489) uses a separate threshold.
- D477. [Due work](../aureus/heartbeat/chat_plugins.py#L462) is taken before the [fatigue return](../aureus/heartbeat/heartbeat_inbox.py#L745). A registered reminder can disappear without judgment.
- D478. [Unified scheduling](../aureus/heartbeat/heartbeat_rounds.py#L118) bypasses [legacy arbitration](../aureus/heartbeat/impulse_runtime.py#L125). Inspect [idle work](../aureus/heartbeat/heartbeat_idle_tasks.py#L46) and [proactive selection](../aureus/heartbeat/proactive_coordinator.py#L187) for gates that no longer provide a prompt wake in unified mode.

## Observations requiring evidence

- O1 · J20. [Indexing](../aureus/heartbeat/heartbeat_indexing.py#L239), [shared admission](../aureus/safety/gateway.py#L106) and [foreground planning](../aureus/heartbeat/conversation.py#L383) can compete under tight limits. Measure queue delay separately from model time with controlled permits. Static sharing cannot establish starvation. No scheduler change is scheduled.
- O2. Follow [exhausted task errors](../aureus/heartbeat/background_tasks.py#L79) through [the loop](../aureus/heartbeat/main_loop.py#L791) and [shutdown](../aureus/heartbeat/heartbeat_lifecycle.py#L120). Classify the task and D381 failure contract first. Preserve failure visibility. No automatic retry, exception suppression or lifecycle change is planned.

## Limits of the findings

A Planner opportunity can end in silence. Retention of owner input alone cannot prove immediate selection. Two confidence windows serve different purposes. A personal fact missing from automatic Replyer input is expected under D402. D443 allows delivery after adoption unless an independent cancellation applies. Use paired controls before accepting a repair.
