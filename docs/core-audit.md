# Aureus core mechanisms audit — Round 1

[Repair tracker](core-audit-tracker.md) · [Roadmap](08-roadmap.md) · [Behavior handbook](handbook/behavior.md) · [Decision index](10-decisions.md)

**Baseline** `54e423ab42b6a5c8cdfb1b02b20df445eab29bff` · Phase 3 through 3.270

## Executive summary

Most mechanisms reach a real consumer. The most consequential breaks occur when QQ messages cross into working memory, when autonomous navigation creates a conversation without an incoming message, and when submission, confirmation and feedback use different event boundaries. In particular, a correct emotional assessment can produce no QQ empathy, and a successful proactive private message can leave no relationship update.

Three parallel readers traced body and emotion, persona and feedback, and autonomous behavior and relationships. The main review checked callers, alternative paths and decision history, and consolidated overlaps. This report preserves the original IDs. It records a static source review with no test execution, live model calls, application launch or inspection of personal data. Defaults come from [configuration definitions](handbook/config.md). Code reachability does not establish incident frequency or how a model follows a prompt.

| Classification | Count | Disposition |
|---|---:|---|
| High | 8 | H01–H08 assigned to work packets |
| Medium | 6 | M01–M04 and M06 assigned, M05 awaits DQ01 |
| Low | 2 | L01 and L02 assigned |
| Design questions | 5 | DQ01–DQ05 require maintainer decisions |

The six packets cover 15 findings. One further finding has a design dependency. No fixes have been accepted. The tracker owns changing status. Source links use the audit revision’s line ranges. Recheck symbols and callers if the checkout advances.

## Mechanism assessment

| Mechanism | Verified effect and boundary | Evidence |
|---|---|---|
| Anger | Retort guidance and cold-shoulder allowance enter context. A valid subsequent decline can be turned into a required reply. H06 and M06 affect the switch and accounting. | [hormones/effects.py:80–98](../aureus/hormones/effects.py#L80-L98) · [heartbeat/conversation.py:91–101](../aureus/heartbeat/conversation.py#L91-L101) |
| Joy, hurt and surprise | Joy affects mood and expressive pace. Hurt lowers the length instruction. Surprise can bypass fatigue batching. Actual wording remains model-dependent. | [heartbeat/conversation_feedback.py:191–245](../aureus/heartbeat/conversation_feedback.py#L191-L245) · [heartbeat/conversation_delivery.py:535–539](../aureus/heartbeat/conversation_delivery.py#L535-L539) · [heartbeat/heartbeat_rounds.py:382–390](../aureus/heartbeat/heartbeat_rounds.py#L382-L390) |
| Empathy | Affinity weights temporary stimuli. Empathic anger cannot authorize retaliation. The QQ source test is unreliable under H01. D400 intentionally defers new assessments to later snapshots. | [hormones/hormones.py:244–282](../aureus/hormones/hormones.py#L244-L282) · [hormones/effects.py:123–146](../aureus/hormones/effects.py#L123-L146) |
| Mood and caution | Decayed contributions and outcomes combine with current stress. Enter below −0.30 and recover at the configured −0.15 boundary. Caution enters the lobby prompt and reduces limits on eligible legacy activities. | [mood/state.py:98–138](../aureus/mood/state.py#L98-L138) · [heartbeat/navigation_context.py:54–70](../aureus/heartbeat/navigation_context.py#L54-L70) · [heartbeat/exploration.py:54–56](../aureus/heartbeat/exploration.py#L54-L56) · [heartbeat/initiative.py:45–47](../aureus/heartbeat/initiative.py#L45-L47) |
| Energy and stress | Usage determines energy tiers, model preference and optional admission. High stress triggers one self-check, a possible notice and configured strategy reduction. M02 affects classification. | [core/runtime.py:364–398](../aureus/core/runtime.py#L364-L398) · [heartbeat/heartbeat_observation.py:270–302](../aureus/heartbeat/heartbeat_observation.py#L270-L302) · [heartbeat/reply_strategy.py:89–147](../aureus/heartbeat/reply_strategy.py#L89-L147) |
| Fatigue and sleep | Confirmed reply turns contribute load. Four tightly grouped turns can reach (12−4)/12 ≈ 0.667 against 0.65. Fatigue affects batching and ordinary group speech. Sleep slows ticks and limits nighttime activities. H03, M01 and L02 qualify these results. | [timeline/database.py:555–578](../aureus/timeline/database.py#L555-L578) · [body/signals.py:85–120](../aureus/body/signals.py#L85-L120) · [heartbeat/heartbeat_rounds.py:376–405](../aureus/heartbeat/heartbeat_rounds.py#L376-L405) |
| Boredom and cortisol | Effective activity and idle time affect natural lobby checks. Cortisol can defer legacy outreach. D345 and D368 changed scheduling and removed social need, circadian vitality and session weariness. | [heartbeat/navigation_refresh.py:109–174](../aureus/heartbeat/navigation_refresh.py#L109-L174) · [heartbeat/cortisol.py:28–61](../aureus/heartbeat/cortisol.py#L28-L61) · [heartbeat/proactive_coordinator.py:121–123](../aureus/heartbeat/proactive_coordinator.py#L121-L123) |
| Session flow | Pace uses base − 0.22 × flow − 0.12 × positive + 0.22 × negative with bounds. Emoji threshold, cooldown, segment limits and pacing hints also change. | [heartbeat/heartbeat_flow.py:16–52](../aureus/heartbeat/heartbeat_flow.py#L16-L52) · [heartbeat/flow.py:161–226](../aureus/heartbeat/flow.py#L161-L226) |
| Four persona layers | Planner receives all populated layers. Replyer receives immutable, mutable and expression layers. Omitting behavior style in Replyer follows D59. | [heartbeat/context.py:503–542](../aureus/heartbeat/context.py#L503-L542) · [heartbeat/conversation_context.py:396–404](../aureus/heartbeat/conversation_context.py#L396-L404) · [heartbeat/conversation_context.py:461–462](../aureus/heartbeat/conversation_context.py#L461-L462) · [organs/llm_organ.py:75–101](../aureus/organs/llm_organ.py#L75-L101) |
| Persona growth | Off by default. With prerequisites satisfied, review checks evidence, immutable conflicts and version constraints, records changes, updates runtime identity and restores versions on restart. See DQ03. | [heartbeat/persona_growth_runner.py:141–167](../aureus/heartbeat/persona_growth_runner.py#L141-L167) · [heartbeat/persona_growth_runner.py:228–299](../aureus/heartbeat/persona_growth_runner.py#L228-L299) · [heartbeat/heartbeat_idle_tasks.py:424–444](../aureus/heartbeat/heartbeat_idle_tasks.py#L424-L444) · [identity/history.py:218–273](../aureus/identity/history.py#L218-L273) |
| Self-observation and diary | State changes can feed timeline, attention samples and diary material. H08 concerns task attribution. DQ02 concerns scheduling of overnight material. | [heartbeat/heartbeat_observation.py:341–370](../aureus/heartbeat/heartbeat_observation.py#L341-L370) · [heartbeat/diary_runner.py:112–125](../aureus/heartbeat/diary_runner.py#L112-L125) |
| Feedback and confidence | By default the latest 50 settled outcomes per category count. Fewer than 10 samples blend with a 0.5 prior. No history returns no data. Results affect mood and expectation gaps affect hormones. H07, M03 and M04 affect reliability. | [feedback/store.py:375–400](../aureus/feedback/store.py#L375-L400) · [heartbeat/feedback_hormones.py:26–77](../aureus/heartbeat/feedback_hormones.py#L26-L77) · [mood/mood.py:81–108](../aureus/mood/mood.py#L81-L108) |
| Initiative and attention | Natural wake-up, lobby selection, priority intake and session handoff are connected. Actual entry, idle release, switch semantics and legacy reasons have exceptions below. | [heartbeat/heartbeat_rounds.py:107–128](../aureus/heartbeat/heartbeat_rounds.py#L107-L128) · [heartbeat/heartbeat_rounds.py:173–215](../aureus/heartbeat/heartbeat_rounds.py#L173-L215) · [heartbeat/inbox_attention.py:255–300](../aureus/heartbeat/inbox_attention.py#L255-L300) |
| Personal affinity and relationships | Confidence, intensity, daily limits and interactions update affinity. Relationship history informs the prompt and some legacy eligibility checks. H02 loses the private destination on synthetic entry. | [people/affinity.py:225–269](../aureus/people/affinity.py#L225-L269) · [people/social_ledger.py:259–312](../aureus/people/social_ledger.py#L259-L312) · [heartbeat/people_context.py:148–176](../aureus/heartbeat/people_context.py#L148-L176) |
| Conversation affinity | Recent changes of speaker side affect QQ directory ranking after priority and unread status. The preference is switchable. Ranking does not guarantee Planner selection. | [heartbeat/inbox_queries.py:58–83](../aureus/heartbeat/inbox_queries.py#L58-L83) · [heartbeat/platform_directory.py:159–207](../aureus/heartbeat/platform_directory.py#L159-L207) · [heartbeat/heartbeat_navigation.py:727–731](../aureus/heartbeat/heartbeat_navigation.py#L727-L731) |

## Cross-system findings

**Message identity.** D360 moved platform originals to the inbox and established composite source keys. A projected TimelineRecord can still represent an inbox row. H01 traces the consequences of dropping that distinction. Check eligibility, retention, deduplication and expiry together.

**Autonomous activity.** D345 made the lobby the default daytime entry. The older coordinator still owns several hard gates. Treat the missing legacy group trigger (M05), the explicit inbox switch (H04) and the scope of global contact policy (DQ01) separately.

**Evidence of completion.** Queue submission, platform confirmation, deferred writes and the peer’s next inbound message have independent timing. A success side effect needs the right boundary. Failed initiative attempts still consume the D78 daily allowance.

## Finding index

- [H01](#h01) · QQ empathy compares unrelated record IDs · R1
- [H02](#h02) · Opening a known private chat loses the person before planning and settlement · R2
- [H03](#h03) · High fatigue can discard a bound user’s ordinary group message · R3
- [H04](#h04) · The unified lobby can browse with autonomous reading disabled · R3
- [H05](#h05) · An unfulfilled recheck plan can strand the current conversation · R6
- [H06](#h06) · Disabled direct hormones still affect mood · R5
- [H07](#h07) · A feedback-only write error can shut down the heartbeat · R4
- [H08](#h08) · Self-observation labels unrelated work as replying to the maintainer · R6
- [L01](#l01) · Empathy ignores the configured stranger value when affinity is off · R1
- [L02](#l02) · Legacy working memory exposes downtime with sleep disabled · R5
- [M01](#m01) · Idle browsing can mark messages read before yielding to fatigue · R3
- [M02](#m02) · Self-initiated requests can consume the user’s daily reserve · R5
- [M03](#m03) · A quick QQ response can fall before the delayed observation window · R4
- [M04](#m04) · Legacy QQ outreach records success at queue handoff · R4
- [M05](#m05) · Legacy group outreach has no reachable reason · Design
- [M06](#m06) · Conflict counters update before a reply is delivered · R4

<a id="h01"></a>

## H01 — QQ empathy compares unrelated record IDs

D44, D72, D360, D400 · Roadmap 2.5 · [Task R1](tasks/R1.md)

QQ originals stay in the platform inbox. Their projected record ID is the inbox number. EmpathyFocus reads bare numbers from the timeline working memory, including unrelated events. A valid QQ source such as inbox 18250 fails the intersection when the retained timeline IDs are 62031–62033. A coincidental match can admit or keep the wrong source. Deduplication, latest-source selection and restoration inherit the ambiguity. Direct praise, offense and rejection take a separate path. D400 deliberately keeps the current turn’s snapshot.

**Code evidence**

[heartbeat/heartbeat_inbox.py:460–472](../aureus/heartbeat/heartbeat_inbox.py#L460-L472) · [heartbeat/inbox_projection.py:54–98](../aureus/heartbeat/inbox_projection.py#L54-L98) · [heartbeat/main_loop.py:323–331](../aureus/heartbeat/main_loop.py#L323-L331) · [attention/working_memory.py:265–285](../aureus/attention/working_memory.py#L265-L285) · [attention/working_memory.py:419–432](../aureus/attention/working_memory.py#L419-L432) · [heartbeat/conversation_feedback.py:284–305](../aureus/heartbeat/conversation_feedback.py#L284-L305) · [heartbeat/empathy.py:31–114](../aureus/heartbeat/empathy.py#L31-L114) · [hormones/hormones.py:51–91](../aureus/hormones/hormones.py#L51-L91)

**Acceptance**

- **H01.1** Use an actual inbox projection and a retained QQ original with a different numeric ID from every timeline item. Verify one private empathy event and the expected later-turn hormone and mood contributions.
- **H01.2** Give an unrelated local event the same number as a QQ message. Check both directions of eligibility and deduplication. Never use raw ID magnitude to establish chronology across stores.
- **H01.3** Compare high affinity and stranger responses to equal sadness. Repeat the same source and subject without doubling it. A newer eligible source replaces the older one for that sender and subject. Empathic anger cannot authorize retaliation.
- **H01.4** Withdraw, clear or age out the source. Only its temporary contribution disappears. Restart with valid and invalid sources and check both. Disabling empathy or working memory prevents accumulation.
- **H01.5** Keep QQ originals in the inbox and preserve append-only history. Do not invent provenance for old evidence.

<a id="h02"></a>

## H02 — Opening a known private chat loses the person before planning and settlement

D355 §3, D71, D74 · Roadmap 2.4 and 2.7 · [Task R2](tasks/R2.md)

With no fresh unread message, proactive entry creates a synthetic system record with ID 0. The destination can identify owner trust but the record lacks person_id. The job and receipt handler recover the person from record metadata. Affinity, agenda and relationship context can disappear, and the receipt handler returns before outbound interaction, agenda and eligible interest updates. Fresh incoming messages follow a separate intake branch.

**Code evidence**

[heartbeat/navigation_enter.py:62–115](../aureus/heartbeat/navigation_enter.py#L62-L115) · [heartbeat/navigation_enter.py:153–183](../aureus/heartbeat/navigation_enter.py#L153-L183) · [heartbeat/conversation_round.py:209–214](../aureus/heartbeat/conversation_round.py#L209-L214) · [heartbeat/conversation_round.py:671–715](../aureus/heartbeat/conversation_round.py#L671-L715) · [heartbeat/conversation_context.py:385–445](../aureus/heartbeat/conversation_context.py#L385-L445) · [heartbeat/heartbeat_outcomes.py:359](../aureus/heartbeat/heartbeat_outcomes.py#L359) · [heartbeat/heartbeat_outcomes.py:667–677](../aureus/heartbeat/heartbeat_outcomes.py#L667-L677) · [heartbeat/heartbeat_delivery.py:522–573](../aureus/heartbeat/heartbeat_delivery.py#L522-L573)

**Acceptance**

- **H02.1** Enter an existing bound-owner DM and a known friend DM from the lobby without fresh unread. Inspect the actual requests for the correct person, affinity, eligible relationship material and agenda. Include stale-only and scheduled entry where applicable.
- **H02.2** Confirm delivery once and in multiple segments. Count one outbound interaction and apply eligible agenda changes exactly once. Only an authorized owner action may update interests.
- **H02.3** Reject or cancel delivery and verify no successful interaction or commitment. Recheck the destination if its identity or permissions change.
- **H02.4** Preserve the fresh-unread path. Do not invent an inbound event, in_reply_to reference or person for a group, unknown account or ambiguous destination.

<a id="h03"></a>

## H03 — High fatigue can discard a bound user’s ordinary group message

D352, D368, D380 · Roadmap 3.210–3.224 · [Task R3](tasks/R3.md)

An authenticated bound user speaking in a group keeps VERIFIED_CONTACT trust. Intake assigns USER scheduling priority and may mark the original read. The fatigue filter only sees is_user, mentioned and priority_contact. For an unmentioned USER-priority message all three can be false. The queued batch is removed before the batching exemption runs.

**Code evidence**

[channels/qq.py:293–305](../aureus/channels/qq.py#L293-L305) · [heartbeat/inbox_attention.py:282–289](../aureus/heartbeat/inbox_attention.py#L282-L289) · [heartbeat/heartbeat_inbox.py:142–164](../aureus/heartbeat/heartbeat_inbox.py#L142-L164) · [heartbeat/heartbeat_inbox.py:351–366](../aureus/heartbeat/heartbeat_inbox.py#L351-L366) · [heartbeat/heartbeat_inbox.py:538–544](../aureus/heartbeat/heartbeat_inbox.py#L538-L544) · [heartbeat/heartbeat_rounds.py:220–236](../aureus/heartbeat/heartbeat_rounds.py#L220-L236) · [heartbeat/heartbeat_rounds.py:376–397](../aureus/heartbeat/heartbeat_rounds.py#L376-L397)

**Acceptance**

- **H03.1** Use real group trust and a bound account without an @mention, alone and in a mixed batch. Under high fatigue verify admission to planning with the configured priority. A silent Planner decision is valid.
- **H03.2** With the user batching override off, allow the normal delay without dropping the bound input. Check ordinary members, mentions, special contacts and verified direct quotes independently.
- **H03.3** Preserve group trust, visibility and command permissions. Scheduling priority must confer no private owner privilege.

<a id="h04"></a>

## H04 — The unified lobby can browse with autonomous reading disabled

D94, D345 · Roadmap 3.10 · [Task R3](tasks/R3.md)

The legacy browse path checks inbox_attention_enabled. Natural lobby wake-up can still propose entry. enter_navigation passes allow_empty=True to read_selection, bypassing the enabled check even when actual unread rows exist. Platform and explicit session permissions remain enforced. The missing restriction concerns autonomous reading.

**Code evidence**

[common/config_heartbeat_planning.py:187–196](../aureus/common/config_heartbeat_planning.py#L187-L196) · [heartbeat/main_loop.py:283–305](../aureus/heartbeat/main_loop.py#L283-L305) · [heartbeat/navigation_refresh.py:109–174](../aureus/heartbeat/navigation_refresh.py#L109-L174) · [heartbeat/heartbeat_navigation.py:169–176](../aureus/heartbeat/heartbeat_navigation.py#L169-L176) · [heartbeat/heartbeat_navigation.py:319–363](../aureus/heartbeat/heartbeat_navigation.py#L319-L363) · [heartbeat/inbox_attention.py:413–419](../aureus/heartbeat/inbox_attention.py#L413-L419) · [heartbeat/inbox_attention.py:452–502](../aureus/heartbeat/inbox_attention.py#L452-L502) · [heartbeat/navigation_enter.py:57–70](../aureus/heartbeat/navigation_enter.py#L57-L70)

**Acceptance**

- **H04.1** Disable inbox attention, keep the unified lobby enabled and propose autonomous entry to an ordinary unread group. Verify no ordinary original is consumed, marked read or handed to planning.
- **H04.2** Exercise eligible owner, mention, special-contact and direct-reply wake-ups. Preserve the existing distinction between receiving important messages and changing special contacts.
- **H04.3** Re-enable browsing and verify normal intake. Keep platform authorization, muted sessions, emergency stop and allowed non-chat lobby actions intact.

<a id="h05"></a>

## H05 — An unfulfilled recheck plan can strand the current conversation

D355 §2 · Roadmap 3.210–3.224 · [Task R6](tasks/R6.md)

After a failed send the receipt handler drops continuation, but planned wait or follow-up seconds suppress window release. Only successful delivery registers the recheck. The resulting current window can block natural lobby wake-up until an unrelated event intervenes. A due recheck taken before a high-fatigue return can leave similar stale ownership.

**Code evidence**

[heartbeat/heartbeat_outcomes.py:491–498](../aureus/heartbeat/heartbeat_outcomes.py#L491-L498) · [heartbeat/heartbeat_outcomes.py:596–619](../aureus/heartbeat/heartbeat_outcomes.py#L596-L619) · [heartbeat/heartbeat_outcomes.py:659–664](../aureus/heartbeat/heartbeat_outcomes.py#L659-L664) · [heartbeat/heartbeat_delivery.py:307–309](../aureus/heartbeat/heartbeat_delivery.py#L307-L309) · [heartbeat/chat_plugins.py:414–430](../aureus/heartbeat/chat_plugins.py#L414-L430) · [heartbeat/heartbeat_inbox.py:680–700](../aureus/heartbeat/heartbeat_inbox.py#L680-L700) · [heartbeat/heartbeat_navigation.py:699–708](../aureus/heartbeat/heartbeat_navigation.py#L699-L708) · [heartbeat/navigation_refresh.py:109–119](../aureus/heartbeat/navigation_refresh.py#L109-L119)

**Acceptance**

- **H05.1** Use a private session eligible for followup_seconds. Reject a planned reply and a later segment separately. With no new messages, verify idle release and natural wake-up after the configured interval.
- **H05.2** Consume a due recheck while highly fatigued and allow recovery. Verify the window no longer blocks future lobby checks. Exercise rejected scheduling as well.
- **H05.3** Preserve a successfully scheduled wait, an active continuation, pending navigation and a newer session when an old receipt arrives. Avoid duplicate wake-ups.

<a id="h06"></a>

## H06 — Disabled direct hormones still affect mood

D69 §8, D73 · Roadmap 2.3 and 2.6 · [Task R5](tasks/R5.md)

Direct judgment checks the master switch but omits kind_enabled. The level reader hides a disabled hormone while the adoption path writes the trigger and feeds Mood. With anger disabled and other inputs held constant, two close maximal offenses can add 0.40 and 0.30 to the raw triggers. Mood weight 0.5 yields about −0.35, below the default caution threshold −0.30. This is a calculation, not a live measurement.

**Code evidence**

[hormones/hormones.py:178–213](../aureus/hormones/hormones.py#L178-L213) · [hormones/hormones.py:345–354](../aureus/hormones/hormones.py#L345-L354) · [hormones/hormones.py:392–410](../aureus/hormones/hormones.py#L392-L410) · [heartbeat/conversation_feedback.py:259–272](../aureus/heartbeat/conversation_feedback.py#L259-L272) · [heartbeat/heartbeat_judgments.py:185–202](../aureus/heartbeat/heartbeat_judgments.py#L185-L202) · [mood/mood.py:61–78](../aureus/mood/mood.py#L61-L78) · [heartbeat/feedback_hormones.py:26–43](../aureus/heartbeat/feedback_hormones.py#L26-L43)

**Acceptance**

- **H06.1** Disable anger, joy and hurt one at a time. Check direct offense, praise and rejection respectively. Verify no new disabled trigger, downstream mood contribution, caution change or later prompt effect attributable to it.
- **H06.2** Compare direct, empathic and feedback sources. Preserve independent feedback outcomes and affinity updates, enabled hormones, the master switch and the D400 turn snapshot.
- **H06.3** Check the same two-offense example with anger enabled and disabled. Inspect events, mood and an actual downstream consumer, beyond the displayed concentration. Leave historical policy to DQ04.

<a id="h07"></a>

## H07 — A feedback-only write error can shut down the heartbeat

D67 §6, D296 · Roadmap 2.1 · [Task R4](tasks/R4.md)

Dialogue expectation insertion and outcome settlement can raise through the deferred receipt queue or the direct settle call. An isolated feedback write failure can reach SHUTDOWN_AFTER_ERROR even when critical state is healthy. A later failure in a batch can also prevent already settled items reaching the hormone consumer.

**Code evidence**

[feedback/store.py:240–280](../aureus/feedback/store.py#L240-L280) · [heartbeat/dialogue_feedback.py:49–74](../aureus/heartbeat/dialogue_feedback.py#L49-L74) · [heartbeat/dialogue_feedback.py:103–149](../aureus/heartbeat/dialogue_feedback.py#L103-L149) · [heartbeat/heartbeat_trace.py:315–317](../aureus/heartbeat/heartbeat_trace.py#L315-L317) · [heartbeat/main_loop.py:791–810](../aureus/heartbeat/main_loop.py#L791-L810) · [heartbeat/heartbeat_lifecycle.py:96–116](../aureus/heartbeat/heartbeat_lifecycle.py#L96-L116)

**Acceptance**

- **H07.1** Inject separate feedback-only INSERT and UPDATE failures through a sticker or timed continuation. Verify a later heartbeat handles a new message.
- **H07.2** Expose the original error with safe context. Never manufacture an outcome. In a mixed batch, apply each successfully settled item to hormones once.
- **H07.3** Keep cancellation and critical timeline failures visible. Do not add retries, cross-restart repair or a blanket heartbeat exception handler.

<a id="h08"></a>

## H08 — Self-observation labels unrelated work as replying to the maintainer

D34, D41, D432 · Roadmap 0 and 1 · [Task R6](tasks/R6.md)

Every occupied thought slot is labeled TASK_REPLYING with the maintainer as focus. A diary, persona review, lobby task or another contact’s reply can receive the same description. Some tasks report zero messages. Samples and diary material can inherit false claims. Planning depth defaults to zero, confidence comes from the last settled category, and obstacle explanations use energy. These observations do not prove a misdirected send.

**Code evidence**

[heartbeat/heartbeat_idle_tasks.py:411–444](../aureus/heartbeat/heartbeat_idle_tasks.py#L411-L444) · [heartbeat/main_loop.py:849–874](../aureus/heartbeat/main_loop.py#L849-L874) · [heartbeat/heartbeat_observation.py:141–168](../aureus/heartbeat/heartbeat_observation.py#L141-L168) · [heartbeat/heartbeat_observation.py:249–265](../aureus/heartbeat/heartbeat_observation.py#L249-L265) · [heartbeat/heartbeat_observation.py:341–370](../aureus/heartbeat/heartbeat_observation.py#L341-L370) · [core/cognitive_layer.py:129–151](../aureus/core/cognitive_layer.py#L129-L151) · [heartbeat/diary_runner.py:27–35](../aureus/heartbeat/diary_runner.py#L27-L35) · [heartbeat/diary_runner.py:112–125](../aureus/heartbeat/diary_runner.py#L112-L125)

**Acceptance**

- **H08.1** Compare idle, actual owner and other-contact replies, group selection, diary, learning, exploration, persona review and lobby tasks. Match task and focus to available evidence, including unknown or unselected targets.
- **H08.2** Inspect state text, private change events, focus samples and diary input. Remove spurious zero-message replies. Avoid unsupported planning depth, reasons or claims that prior category confidence is the current decision’s confidence.
- **H08.3** With broadcasting disabled, preserve live observation without new broadcast events. Do not rewrite history, expose private content, add model calls or change scheduling.

<a id="l01"></a>

## L01 — Empathy ignores the configured stranger value when affinity is off

D71 §6, D72 · Roadmap 2.4–2.5 · [Task R1](tasks/R1.md)

When the affinity book is absent, _affinity_of returns a constant from a fresh PeopleConfig. With affinity disabled and stranger_affinity set to 60, it uses 30. For a first stimulus with intensity and confidence 1, base 0.3 and floor 0.2, the calculated rise is 0.132 instead of 0.204.

**Code evidence**

[core/runtime.py:399–409](../aureus/core/runtime.py#L399-L409) · [common/config_social.py:239–250](../aureus/common/config_social.py#L239-L250) · [heartbeat/conversation_round.py:92](../aureus/heartbeat/conversation_round.py#L92) · [heartbeat/conversation_feedback.py:323–332](../aureus/heartbeat/conversation_feedback.py#L323-L332) · [hormones/hormones.py:257–266](../aureus/hormones/hormones.py#L257-L266)

**Acceptance**

- **L01.1** Check at least two configured stranger values with the affinity book off, including 60. Verify the actual rise for a sender and an eligible named subject.
- **L01.2** Confirm no relationship writes or personal affinity prompt while disabled. With affinity enabled, retain the known sender’s own score and the configured value for unknown subjects.

<a id="l02"></a>

## L02 — Legacy working memory exposes downtime with sleep disabled

D57 · Body signals §7 · [Task R5](tasks/R5.md)

With sleep disabled, working memory enabled and curated focus disabled, the dedicated downtime context is suppressed. The recent woke_up event still contains the duration and can re-enter model material via the legacy experience block.

**Code evidence**

[heartbeat/heartbeat_rounds.py:661–667](../aureus/heartbeat/heartbeat_rounds.py#L661-L667) · [heartbeat/heartbeat_lifecycle.py:162–176](../aureus/heartbeat/heartbeat_lifecycle.py#L162-L176) · [attention/working_memory.py:28–39](../aureus/attention/working_memory.py#L28-L39) · [attention/working_memory.py:85–93](../aureus/attention/working_memory.py#L85-L93) · [attention/working_memory.py:395–412](../aureus/attention/working_memory.py#L395-L412) · [heartbeat/conversation_context.py:160–193](../aureus/heartbeat/conversation_context.py#L160-L193) · [heartbeat/conversation_context.py:327–365](../aureus/heartbeat/conversation_context.py#L327-L365) · [heartbeat/conversation_delivery.py:635–640](../aureus/heartbeat/conversation_delivery.py#L635-L640)

**Acceptance**

- **L02.1** Restart with a known synthetic downtime in the recent window. Compare Planner and Replyer requests with sleep on and off under both memory modes.
- **L02.2** Keep the original audit event and unrelated experiences unchanged. Check that no disabled downtime signal is reintroduced into generated working material.

<a id="m01"></a>

## M01 — Idle browsing can mark messages read before yielding to fatigue

D368, D380 · Behavior handbook, Fatigue · [Task R3](tasks/R3.md)

The idle patrol checks night and busy state but omits high fatigue. If the lobby selects fresh unread, navigation can confirm reading before the fatigue guard. An ordinary group batch may then be discarded. Private entry can also bypass the usual batching delay. This concerns unsolicited browsing, separate from a priority arrival.

**Code evidence**

[heartbeat/main_loop.py:834–842](../aureus/heartbeat/main_loop.py#L834-L842) · [heartbeat/heartbeat_rounds.py:125–128](../aureus/heartbeat/heartbeat_rounds.py#L125-L128) · [heartbeat/heartbeat_inbox.py:375–396](../aureus/heartbeat/heartbeat_inbox.py#L375-L396) · [heartbeat/inbox_attention.py:413–483](../aureus/heartbeat/inbox_attention.py#L413-L483) · [heartbeat/navigation_enter.py:37–78](../aureus/heartbeat/navigation_enter.py#L37-L78) · [heartbeat/heartbeat_rounds.py:220–236](../aureus/heartbeat/heartbeat_rounds.py#L220-L236)

**Acceptance**

- **M01.1** Hold fatigue high with an eligible ordinary unread and the idle interval elapsed. Check both idle patrol and natural lobby selection. No unsolicited inbox scan or ordinary read confirmation should occur.
- **M01.2** Restore normal fatigue and confirm the unread can be processed. Check targeted arrivals during fatigue and preserve normal private batching rules.
- **M01.3** Check a fatigue transition between proposing a destination and entering it. Preserve unrelated permitted lobby actions.

<a id="m02"></a>

## M02 — Self-initiated requests can consume the user’s daily reserve

D56 · Body signals §4 · [Task R5](tasks/R5.md)

Timed planning uses OPTIONAL but its text generator hard-codes USER_REPLY. A non-timed self-open without incoming messages can also default to USER_REPLY during planning. That classification bypasses the daily gate. With a daily allowance of 10,000 and a 15% reserve, a plan moving usage from 8,400 to 8,600 must leave the next optional call ineligible. Monthly enforcement is separate. Default monthly limit is unset.

**Code evidence**

[heartbeat/conversation_planning.py:577–584](../aureus/heartbeat/conversation_planning.py#L577-L584) · [heartbeat/conversation_planning.py:627–644](../aureus/heartbeat/conversation_planning.py#L627-L644) · [heartbeat/conversation_round.py:498–501](../aureus/heartbeat/conversation_round.py#L498-L501) · [heartbeat/conversation_round.py:726–758](../aureus/heartbeat/conversation_round.py#L726-L758) · [heartbeat/conversation_delivery.py:668–692](../aureus/heartbeat/conversation_delivery.py#L668-L692) · [heartbeat/navigation_enter.py:86–135](../aureus/heartbeat/navigation_enter.py#L86-L135) · [safety/gateway.py:276–280](../aureus/safety/gateway.py#L276-L280) · [body/body.py:149–164](../aureus/body/body.py#L149-L164)

**Acceptance**

- **M02.1** With a finite ledger, check below, at and across the optional ceiling between planning and reply. Inspect both request purposes and actual gateway admission for a follow-up, scheduled wait and unsolicited entry without new input.
- **M02.2** Verify genuine user replies retain their reserve. Preserve monthly enforcement, unlimited operation and disabled energy behavior. Do not redefine every third-party message.

<a id="m03"></a>

## M03 — A quick QQ response can fall before the delayed observation window

D296, D303 · Behavior handbook, Dialogue feedback · [Task R4](tasks/R4.md)

QQ confirms delivery, the peer replies, then a deferred heartbeat write reads the inbox high-water mark and timestamps the feedback anchor. The peer’s row is now at or below the mark. No later response means a false failure. Both the lower boundary and the timeout can drift. Timing frequency is unknown.

**Code evidence**

[channels/qq.py:1017–1028](../aureus/channels/qq.py#L1017-L1028) · [heartbeat/heartbeat_delivery.py:282–305](../aureus/heartbeat/heartbeat_delivery.py#L282-L305) · [heartbeat/heartbeat_delivery.py:367–375](../aureus/heartbeat/heartbeat_delivery.py#L367-L375) · [heartbeat/reply_records.py:187–208](../aureus/heartbeat/reply_records.py#L187-L208) · [heartbeat/heartbeat_trace.py:293–317](../aureus/heartbeat/heartbeat_trace.py#L293-L317) · [heartbeat/dialogue_feedback.py:49–105](../aureus/heartbeat/dialogue_feedback.py#L49-L105) · [heartbeat/inbox_queries.py:699–731](../aureus/heartbeat/inbox_queries.py#L699-L731)

**Acceptance**

- **M03.1** For a timed continuation and sticker follow-up, deliver the target’s response after platform confirmation but before deferred work runs. With no second message, settle as success once.
- **M03.2** Use a fixed clock to distinguish arrivals before and after confirmation in the same second. Validate the configured window against actual delivery, including its boundary and a late reply.
- **M03.3** Exclude another sender, route, group, withdrawn original, outgoing message and notice. Preserve existing local-channel semantics.

<a id="m04"></a>

## M04 — Legacy QQ outreach records success at queue handoff

D76, D78, D296, D338 · Roadmap 2.8 · [Task R4](tasks/R4.md)

With the unified lobby disabled and initiative enabled, the outbox can call on_delivered as soon as the QQ sink accepts a send task. Platform confirmation arrives later. A failed send can already count as sent, open feedback windows, mark a finding or reflection shared and record a social interaction. D78 intentionally charges the daily attempt even on failure.

**Code evidence**

[heartbeat/heartbeat_delivery.py:687–785](../aureus/heartbeat/heartbeat_delivery.py#L687-L785) · [heartbeat/heartbeat_delivery.py:819–830](../aureus/heartbeat/heartbeat_delivery.py#L819-L830) · [heartbeat/reply_outbox.py:387–410](../aureus/heartbeat/reply_outbox.py#L387-L410) · [channels/qq.py:647–659](../aureus/channels/qq.py#L647-L659) · [channels/qq.py:987–1026](../aureus/channels/qq.py#L987-L1026) · [heartbeat/initiative_runner.py:285–362](../aureus/heartbeat/initiative_runner.py#L285-L362)

**Acceptance**

- **M04.1** Use a real legacy entry with a valid private reason and a delayed fake QQ receipt. Before confirmation, verify no success-only sharing, outbound interaction or response expectation.
- **M04.2** Cover success, rejection, timeout, duplicate callback and split delivery with mixed results. Check each effect once at its documented evidence boundary. Explicitly report which segment counts for each effect.
- **M04.3** Preserve D78 attempt accounting and append-only evidence. Exclude pre-delivery replies and avoid cross-restart reconciliation.

<a id="m05"></a>

## M05 — Legacy group outreach has no reachable reason

D338, D345, D368, D406 · Roadmap 2.8 and 3.198 · [Decision gate](#dq01)

In legacy mode the group candidate has no person, so person-specific due items and threads are absent. Findings and reflections are owner-only. Both production callers supply no forced reasons, and social need was removed. The final empty reason list always fails. The default unified lobby has a separate path to group speech.

**Code evidence**

[heartbeat/proactive_candidates.py:81–89](../aureus/heartbeat/proactive_candidates.py#L81-L89) · [heartbeat/proactive_coordinator.py:169–244](../aureus/heartbeat/proactive_coordinator.py#L169-L244) · [heartbeat/initiative.py:89–94](../aureus/heartbeat/initiative.py#L89-L94) · [heartbeat/heartbeat_idle_tasks.py:41–51](../aureus/heartbeat/heartbeat_idle_tasks.py#L41-L51) · [heartbeat/heartbeat_idle_tasks.py:82–94](../aureus/heartbeat/heartbeat_idle_tasks.py#L82-L94) · [heartbeat/impulse_runtime.py:125–130](../aureus/heartbeat/impulse_runtime.py#L125-L130) · [heartbeat/impulse_runtime.py:196–209](../aureus/heartbeat/impulse_runtime.py#L196-L209)

**Acceptance**

- **M05.1** Resolve DQ01 and record the owner and scope before implementation. If retained, demonstrate a genuine allowed group trigger starting at idle heartbeat with no forced reason, and verify silence without a reason.
- **M05.2** If retired, document the approved replacement and configuration semantics. In either case check group authorization, quiet periods, limits, private contacts and unified lobby behavior.

<a id="m06"></a>

## M06 — Conflict counters update before a reply is delivered

D69 §3, Safety §9 · Roadmap 2.3 · [Task R4](tasks/R4.md)

The outcome handler calls note_reply before timeline append and delivery. A failed reply can consume a retaliation allowance or clear the previous cold shoulder. Counting an allowed retort conservatively even for calm wording is a separate policy choice. Keep that classification unchanged in this timing fix.

**Code evidence**

[heartbeat/heartbeat_outcomes.py:398–411](../aureus/heartbeat/heartbeat_outcomes.py#L398-L411) · [heartbeat/heartbeat_outcomes.py:508–524](../aureus/heartbeat/heartbeat_outcomes.py#L508-L524) · [heartbeat/heartbeat_outcomes.py:611–688](../aureus/heartbeat/heartbeat_outcomes.py#L611-L688) · [hormones/state.py:127–151](../aureus/hormones/state.py#L127-L151) · [hormones/effects.py:129–155](../aureus/hormones/effects.py#L129-L155) · [heartbeat/conversation.py:91–101](../aureus/heartbeat/conversation.py#L91-L101)

**Acceptance**

- **M06.1** Simulate a failed allowed retort and a failed required reply after one decline. Neither may look like a successful reply in the conflict counters.
- **M06.2** Confirm a split reply and duplicate receipt. Update the selected person once. Keep other people independent and preserve normal conflict decay and reset.
- **M06.3** Preserve the valid-plan and permission requirements for mandatory replies. Do not infer aggressive wording with a new model call.

## Questions reserved for the maintainer

These are observations and alternatives. The audit does not adopt new design decisions.

<a id="dq01"></a>

## DQ01 — Which limits apply to autonomous speech from the unified lobby?

D345 intentionally replaces independent daytime wake-ups. The default lobby can enter an authorized chat even with initiative.enabled off. The old private candidate thresholds, group switch and cooldowns, daily quota, neglect backoff, caution and cortisol gates do not automatically govern that action. Platform and session restrictions still matter. Cortisol is off by default and is wired to legacy outreach.

Decide separately for waking, browsing, entering, sending unsolicited messages and answering incoming messages. Specify which constraints are mandatory, which are hints and which legacy paths remain supported. A proposed direction is to keep autonomous planning while enforcing agreed contact constraints at the action boundary. Resolve M05 here. H04 enforces the existing browsing switch independently.

[heartbeat/heartbeat_rounds.py:107–122](../aureus/heartbeat/heartbeat_rounds.py#L107-L122) · [heartbeat/heartbeat_navigation.py:774–861](../aureus/heartbeat/heartbeat_navigation.py#L774-L861) · [heartbeat/navigation_enter.py:62–135](../aureus/heartbeat/navigation_enter.py#L62-L135) · [heartbeat/proactive_coordinator.py:115–125](../aureus/heartbeat/proactive_coordinator.py#L115-L125) · [heartbeat/proactive_coordinator.py:169–244](../aureus/heartbeat/proactive_coordinator.py#L169-L244) · [heartbeat/main_loop.py:539–555](../aureus/heartbeat/main_loop.py#L539-L555) · [common/config_social.py:19–90](../aureus/common/config_social.py#L19-L90)

<a id="dq02"></a>

## DQ02 — Should a completed diary guarantee an opportunity for reflection that night?

Default diary time is 22:00, night runs 01:00–07:00 and the budget day changes at 04:00. A diary finished at 22:00 fails the night-only enqueue check. Night onset does not enqueue it again. A separate consolidation can trigger reflection, but after 04:00 the default diary lookup can point to the next budget day. D299 and D304 require genuine material.

Decide the eligible diary date and whether a daytime completion should be retained for the coming night. Check 22:00, 01:00, 04:00 and 07:00 with and without consolidation, duplicate triggers, revoked sources, disabled reflection and energy constraints. Do not invent missing experiences.

[heartbeat/nightly_coordinator.py:66–95](../aureus/heartbeat/nightly_coordinator.py#L66-L95) · [heartbeat/nightly_coordinator.py:128–195](../aureus/heartbeat/nightly_coordinator.py#L128-L195) · [heartbeat/nightly_coordinator.py:239–245](../aureus/heartbeat/nightly_coordinator.py#L239-L245) · [heartbeat/heartbeat_outcomes.py:244–249](../aureus/heartbeat/heartbeat_outcomes.py#L244-L249) · [heartbeat/main_loop.py:821–825](../aureus/heartbeat/main_loop.py#L821-L825) · [heartbeat/main_loop.py:849–854](../aureus/heartbeat/main_loop.py#L849-L854)

<a id="dq03"></a>

## DQ03 — Can diary material alone support a persona change?

Growth and include_diary default to off. When both are enabled, a diary can summarize group, other private or web material. The stored diary event has day, file and organ metadata without source types for each sentence. The review can admit that diary as evidence. D296 allows diaries while retaining group-influence boundaries. This path alone does not demonstrate successful manipulation.

Decide whether diary entries are context only or independent evidence and how to handle mixed sources. Compare a synthetic group-only day, authorized private evidence, revoked originals and diary inclusion off. Keep invariant persona and identity facts user-controlled.

[heartbeat/diary_runner.py:27–35](../aureus/heartbeat/diary_runner.py#L27-L35) · [heartbeat/diary_runner.py:101–129](../aureus/heartbeat/diary_runner.py#L101-L129) · [heartbeat/diary_runner.py:254–265](../aureus/heartbeat/diary_runner.py#L254-L265) · [heartbeat/nightly_material.py:33–60](../aureus/heartbeat/nightly_material.py#L33-L60) · [heartbeat/persona_growth.py:128–175](../aureus/heartbeat/persona_growth.py#L128-L175) · [heartbeat/persona_growth_runner.py:228–299](../aureus/heartbeat/persona_growth_runner.py#L228-L299)

<a id="dq04"></a>

## DQ04 — What should happen to old mood contributions after a switch change or restart?

Mood can restore historical non-empathy triggers while a specific hormone or the master switch is off. D73 uses an eight-half-life history, roughly 48 hours for default mood. Startup reads at most the latest 1,000 hormone records, so a busy window can lose older contributions that still fall within the horizon.

Choose whether prior contributions decay naturally or stop contributing while disabled. Specify the required restart equivalence and any approved limit. Compare 999, 1,000 and 1,001 in-window records, old out-of-window records and a master or individual switch change. Preserve append-only originals. H06 concerns newly generated stimuli.

[heartbeat/heartbeat_lifecycle.py:70–71](../aureus/heartbeat/heartbeat_lifecycle.py#L70-L71) · [heartbeat/heartbeat_lifecycle.py:207–221](../aureus/heartbeat/heartbeat_lifecycle.py#L207-L221) · [mood/state.py:41–67](../aureus/mood/state.py#L41-L67) · [mood/state.py:98–126](../aureus/mood/state.py#L98-L126)

<a id="dq05"></a>

## DQ05 — Should confidence directly change action selection?

Settled outcomes calibrate category confidence. It seeds later expectations, and expectation gaps can affect emotion and mood. No general rule was found that directly reduces all ordinary speech decisions according to historical confidence. D67 defines calibration and D338 connects the gap to hormones.

Decide whether the indirect loop is sufficient. Before any policy expansion, verify feedback accuracy and compare low and high histories with the same prompt, energy and opportunity. Keep no-data and insufficient-sample cases distinct.

[feedback/store.py:375–400](../aureus/feedback/store.py#L375-L400) · [heartbeat/dialogue_feedback.py:72–74](../aureus/heartbeat/dialogue_feedback.py#L72-L74) · [heartbeat/feedback_hormones.py:26–77](../aureus/heartbeat/feedback_hormones.py#L26-L77) · [heartbeat/heartbeat_judgments.py:212–265](../aureus/heartbeat/heartbeat_judgments.py#L212-L265) · [core/cognitive_layer.py:129–165](../aureus/core/cognitive_layer.py#L129-L165)

## Why isolated checks can miss these conditions

- [Empathy flow](../tests/heartbeat/test_empathy_flow.py#L124-L133) exercises direct submission. Add an inbox original and distinct source numbers.
- [Multi-target outreach](../tests/heartbeat/test_proactive_multitarget.py#L87) supplies a reason. Trace whether idle scheduling can produce it.
- [Navigation continuation](../tests/heartbeat/test_navigation_continuation.py#L111-L147) checks synthetic reply references. Check person-specific downstream state as well.
- [Nightly reflection](../tests/heartbeat/test_nightly_reflection.py#L90-L103) uses a diary time inside the night period. Compare the repository defaults.
- A zero displayed level cannot exclude a residual mood effect. Immediate fake delivery cannot exercise delayed failure or a response arriving before deferred work. These are proposed coverage improvements, without claims about current test outcomes.

## Review handoff

Use the [tracker](core-audit-tracker.md) to dispatch work and preserve evidence. Recheck four complete chains after local integration:

1. Eligible original → assessment → empathy → hormones → mood → later request.
2. Authorized person → relationship context → initiative → confirmed interaction.
3. Delivery receipt → response ordering → outcome → confidence and subsequent behavior.
4. Actual task → self-description → sample and diary input → eligible later reflection.

Future review of memory and learning should include dual-source provenance. This report assigns no second-round work.
