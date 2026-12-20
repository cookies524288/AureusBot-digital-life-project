# Round 2 audit · Memory and learning

2026-12-20 · Phase 3 · Source baseline `531f417364c8ec4abd0f694d7c8da89334400c55` · [Repair tracker](memory-learning-tracker.md) · [Six approved decisions](memory-learning-questions.md)

## Scope

This review followed production code from observation through storage, selection, model input, adoption and later reuse. It extends the [first audit](core-audit-tracker.md) after R1–R22. Parallel reviews covered memory, language and people. The main review followed interactions with reflection, growth, delivery and feedback. This is static evidence. No tests, live calls, private data inspection or frequency measurements were used. Scenarios below are proposed acceptance checks. Line references describe the baseline and can drift after integration.

The initial audit identified 25 findings (11 high, 12 medium, 2 low). The maintainer closed [ML01](#ml01) by design under [D444](10-decisions.md#d444--preserve-acquired-memories-after-later-permission-changes-2026-12-20). The remaining **24 findings** comprise **10 high, 12 medium and 2 low**. High means a wrong fact, attribution, stale decision input or ineffective explicit control. Medium means a conditional gap in availability, coverage or ordering. Low means misleading status or lost explanatory detail. Severity describes consequence. Occurrence rates are unknown.

## What reaches a later conversation

| Stage | Observed effect | Limits exposed by this audit |
| --- | --- | --- |
| Working memory | Recent material and curated summaries feed the current turn. A separate compaction process reduces pending originals. | The curated prompt and compaction have different effective limits (ML02). |
| Extraction and consolidation | Previous context informs new claims. Validation, replacement, graph updates and cursor advancement determine what later searches can find. | Claim identity, the 16-fact window and a stale preparation snapshot affect factual quality (ML03–ML05). |
| Recall | Keyword, vector and graph matches supply planning. Foreground lookup and prefetch take different routes. | A bare ID, missing impression term or untracked source can change the actual result (ML06–ML08). |
| Forgetting and reinforcement | Recent and repeatedly shown evidence can rank higher. Votes supply a second signal. | A timeline vote can appear successful without changing the weight (ML09). |
| Expressions and jargon | Language references enter the Replyer request. Independent maintenance judges and verifies the pool. | Uptime, sampling, authorship, eligibility and status can each diverge from actual use (ML10–ML16). |
| People and relationships | Speaker briefs, linked profiles, pending topics and response history can shape later conversation and proactive contact. | A different profile, stale ownership, a forwarded claim or an older inbound message can change the outcome (ML17–ML23). |
| Reflection and growth | Reflection can supply working context. Interest events and constrained evidence supply a separate persona review. | Ordinary drafts lose the note dependency. Growth can lose the direction of an interest change (ML24–ML25). |

### How to interpret use

- **Model exposure.** The Replyer request combines working context, social context, recall, people history, jargon and expressions. Usage recording can follow an attempted call that failed. These counters establish exposure or attempted use. They cannot establish that a phrase appeared in a delivered message. See [heartbeat/conversation_delivery.py:606–666](../aureus/heartbeat/conversation_delivery.py#L606-L666) · [heartbeat/conversation_delivery.py:688–718](../aureus/heartbeat/conversation_delivery.py#L688-L718).
- **Reinforcement.** D373 accounts for evidence sent to Planner, including visible tool text. The remembered set suppresses repeated credit in the same planning flow. A silent action can still follow an exposure. With the default capped half-life, counts of 0, 1, 2, 4, 6 and 10 imply 30, 45, 60, 90, 120 and 180 days respectively. Decay changes rank and leaves the original in storage. A high score cannot establish that a fact remains current. See [heartbeat/conversation_recall.py:167–210](../aureus/heartbeat/conversation_recall.py#L167-L210) · [common/config_memory.py:233–285](../aureus/common/config_memory.py#L233-L285) · [memory/consolidation.py:28–42](../aureus/memory/consolidation.py#L28-L42) · [memory/index.py:188–229](../aureus/memory/index.py#L188-L229).
- **Scheduling.** [R20](tasks/R20.md) preserves night consolidation and permits idle daytime work, spacing successful daytime batches by one elapsed hour across restarts. A committed cursor advance with zero new facts counts. [R21](tasks/R21.md) permits a separate reflection after the first minute and a fully idle beat, with new eligible experience. Defaults are a 24-hour lookback, four-hour cooldown and three calls per budget day starting at 04:00. A started failure or interruption consumes the attempt and material. A scan does not. Compare language maintenance in ML10.
- **Growth.** [R17](tasks/R17.md) keeps diary material in the background. A separate judgment must support a proposal with independent evidence. Identity, invariant content and locks remain protected. A reflection in working context does not by itself change the persona. See [heartbeat/persona_growth.py:131–194](../aureus/heartbeat/persona_growth.py#L131-L194) · [heartbeat/persona_growth_runner.py:116–174](../aureus/heartbeat/persona_growth_runner.py#L116-L174) · [heartbeat/persona_growth_runner.py:224–308](../aureus/heartbeat/persona_growth_runner.py#L224-L308) · [heartbeat/persona_growth_runner.py:311–399](../aureus/heartbeat/persona_growth_runner.py#L311-L399) · [heartbeat/heartbeat_idle_tasks.py:528–548](../aureus/heartbeat/heartbeat_idle_tasks.py#L528-L548).
- **Attribution and time.** D416 allows relevant people across pages. First-person attribution still depends on current identity links. Under D443 a draft must have current evidence until adoption. Later memory changes alone leave adopted delivery intact. D433 explicit clearing and actual send authorization retain their own checks. D444 concerns previously acquired memories. It does not undo withdrawal or correction.

## Repair priorities

Start with two factual integrity cases ([ML03](#ml03), [ML04](#ml04)), ineffective explicit feedback ([ML09](#ml09)), conflicting profiles ([ML18](#ml18)) and stale reflection ([ML24](#ml24)). On machines shut down regularly, also prioritize [ML10](#ml10). The tracker proposes integration order based on overlapping files, separate from severity.

| Packet | Focus | Findings |
| --- | --- | --- |
| [R23](tasks/R23.md) | Working memory capacity | [ML02](#ml02) |
| [R24](tasks/R24.md) | Consolidation, duplicates and corrections | [ML03](#ml03), [ML04](#ml04), [ML05](#ml05) |
| [R25](tasks/R25.md) | Retrieval paths and evidence validity | [ML06](#ml06), [ML07](#ml07), [ML08](#ml08) |
| [R26](tasks/R26.md) | Recall feedback and reinforcement | [ML09](#ml09) |
| [R27](tasks/R27.md) | Language maintenance schedule and coverage | [ML10](#ml10), [ML11](#ml11) |
| [R28](tasks/R28.md) | Expression selection and jargon evidence | [ML12](#ml12), [ML13](#ml13), [ML14](#ml14), [ML15](#ml15), [ML16](#ml16) |
| [R29](tasks/R29.md) | People, identity links and profile renewal | [ML17](#ml17), [ML18](#ml18), [ML19](#ml19), [ML20](#ml20) |
| [R30](tasks/R30.md) | Social observation and response accounting | [ML21](#ml21), [ML22](#ml22), [ML23](#ml23) |
| [R31](tasks/R31.md) | Reflection validity and interest evidence | [ML24](#ml24), [ML25](#ml25) |

## Finding record

### ML01

**Previously acquired focus items survive platform permission changes** · Original severity High · Closed by maintainer · D444

The timeline projection checks current QQ routing. The inbox branch reopens selected IDs by message direction and can reuse an earlier selection after the allowed group list changes. The original audit treated this difference as a defect. The maintainer explicitly wants acquired memories to survive subsequent permission changes.

**Code evidence** — [attention/focus_memory.py:451–475](../aureus/attention/focus_memory.py#L451-L475) · [heartbeat/inbox_queries.py:619–644](../aureus/heartbeat/inbox_queries.py#L619-L644) · [heartbeat/chat_history.py:247–280](../aureus/heartbeat/chat_history.py#L247-L280) · [heartbeat/heartbeat_channels.py:294–317](../aureus/heartbeat/heartbeat_channels.py#L294-L317)

Closed by design under D444. No repair, migration or acceptance work. R23 owns ML02 only. Keep admission for new platform reads separate from retention of prior experience.

### ML02

**Curated context ignores the configured capacity** · Medium · [R23](tasks/R23.md)

The valid capacity range is 2–300, with a default of 50. Compaction honors the setting, but the curated prompt takes a fixed 200 pending items. Busy periods can exceed a small cap. With 250–300 configured, older eligible items can disappear from the prompt before compaction starts.

**Code evidence** — [common/config_heartbeat.py:700–720](../aureus/common/config_heartbeat.py#L700-L720) · [heartbeat/focus_runtime.py:65–100](../aureus/heartbeat/focus_runtime.py#L65-L100) · [attention/focus_memory.py:389–418](../aureus/attention/focus_memory.py#L389-L418) · [attention/focus_memory.py:424–449](../aureus/attention/focus_memory.py#L424-L449) · [timeline/focus_memory.py:183–207](../aureus/timeline/focus_memory.py#L183-L207)

**Repair objective** — Apply the configured bound to the latest eligible curated items in chat and lobby while retaining pending originals for compaction.

**Acceptance**

- **ML02.1** At capacities 20, 50, 250 and 300 with a valid smaller retain value, inspect actual Planner and Replyer inputs and lobby context just below and above capacity. Verify the selected IDs, order and count.
- **ML02.2** Hold compaction busy, force failure, then resume. Verify no pending originals were deleted to enforce the display limit and the next successful batch preserves the configured recent tail.

### ML03

**Shared facts collide across subjects** · High · [R24](tasks/R24.md)

Shared claims have an empty owner. Both in-batch validation and persisted duplicate detection compare owner, predicate and value. Two projects rehearsing at the same venue collide. One window can be rejected, or a later fact and its graph relation can be dropped while the cursor advances.

**Code evidence** — [heartbeat/memory_consolidation.py:70–80](../aureus/heartbeat/memory_consolidation.py#L70-L80) · [memory/summary_protocol.py:123–126](../aureus/memory/summary_protocol.py#L123-L126) · [memory/summary_protocol.py:343–348](../aureus/memory/summary_protocol.py#L343-L348) · [memory/summary_protocol.py:389–418](../aureus/memory/summary_protocol.py#L389-L418) · [memory/summary_store.py:640–664](../aureus/memory/summary_store.py#L640-L664) · [memory/summary_store.py:688–714](../aureus/memory/summary_store.py#L688-L714)

**Repair objective** — Distinguish independently grounded subjects while retaining true repeat suppression in the same scope.

**Acceptance**

- **ML03.1** Use two projects, one venue and the same predicate, first in one window and then in successive windows. Both facts and relations must be searchable. Inspect the summary and committed cursor.
- **ML03.2** Repeat one confirmation and correct only one project. Verify no duplicate and no change to the other project, including after reopening the store.

### ML04

**An explicit correction can miss older facts** · High · [R24](tasks/R24.md)

Only 16 recent facts are available to the summarizer. Correction validation looks for a matching owner and predicate inside that window. With enough intervening facts, a proposal for a new home city without a replacement ID can leave the old city active. Reinforcement can keep serving both values.

**Code evidence** — [memory/summary_store.py:23](../aureus/memory/summary_store.py#L23) · [memory/summary_store.py:515–564](../aureus/memory/summary_store.py#L515-L564) · [memory/summary_protocol.py:276–297](../aureus/memory/summary_protocol.py#L276-L297) · [memory/summary_store.py:621–628](../aureus/memory/summary_store.py#L621-L628) · [memory/summary_store.py:640–664](../aureus/memory/summary_store.py#L640-L664)

**Repair objective** — Check unambiguous corrections against active history beyond the prompt window. Retain the original and its correction trail.

**Acceptance**

- **ML04.1** Place a previously reinforced residence fact at positions 16 and 17. Submit a clear correction with the older ID outside the prompt. After processing, only the new value should be current in retrieval and profile inputs.
- **ML04.2** Exercise another person with the same predicate, legitimate multiple values and ambiguous corrections. Never replace unrelated facts or silently commit conflicting single-valued facts. Preserve rollback.

### ML05

**Stale background can reach the summarizer** · Medium · [R24](tasks/R24.md)

Preparation snapshots previous summaries and facts. The pre-call check covers current messages and cursor. An edit or withdrawal of previous material between preparation and invocation is detected only at commit, after a potentially unnecessary call with obsolete text.

**Code evidence** — [heartbeat/memory_summary_source.py:190–198](../aureus/heartbeat/memory_summary_source.py#L190-L198) · [heartbeat/memory_summary_source.py:249–265](../aureus/heartbeat/memory_summary_source.py#L249-L265) · [heartbeat/memory_consolidation.py:380–400](../aureus/heartbeat/memory_consolidation.py#L380-L400) · [heartbeat/memory_consolidation.py:424–429](../aureus/heartbeat/memory_consolidation.py#L424-L429) · [memory/summary_store.py:685–687](../aureus/memory/summary_store.py#L685-L687)

**Repair objective** — Revalidate the selected background immediately before invocation and retain transactional checks at commit.

**Acceptance**

- **ML05.1** Pause after preparation. Edit, disable or withdraw a selected previous fact or summary. Expect zero calls, no cursor advance and no successful daytime charge. Unrelated changes must allow the call.
- **ML05.2** Change a selected source during the fake call and verify rejection at commit. Fresh preparation must use the current text and preserve D441 timing.

### ML06

**Imported graph and extraction hits escape revalidation** · High · [R25](tasks/R25.md)

Imported graph relations include an optional paragraph excerpt. The graph search checks validity at retrieval, then constructs hits without the resource recheck flag. Some terminal-only extracted_facts hits from legacy lexical search or derived vectors also bypass tracking. A relation or its evidence may change before adoption. Runtime summary facts already follow a separate verification path.

**Code evidence** — [memory/graph_recall.py:121–183](../aureus/memory/graph_recall.py#L121-L183) · [memory/index_store.py:193–233](../aureus/memory/index_store.py#L193-L233) · [memory/index_store.py:418–455](../aureus/memory/index_store.py#L418-L455) · [memory/index.py:58–110](../aureus/memory/index.py#L58-L110) · [memory/index_summary.py:110–135](../aureus/memory/index_summary.py#L110-L135) · [heartbeat/conversation_context.py:491–495](../aureus/heartbeat/conversation_context.py#L491-L495) · [heartbeat/conversation_round.py:132–140](../aureus/heartbeat/conversation_round.py#L132-L140) · [heartbeat/conversation_round.py:172–191](../aureus/heartbeat/conversation_round.py#L172-L191) · [heartbeat/conversation_recall.py:844–865](../aureus/heartbeat/conversation_recall.py#L844-L865)

**Repair objective** — Track the actual relation, displayed supporting material and eligible extraction origins through draft adoption.

**Acceptance**

- **ML06.1** Use an imported snapshot with a graph-only match. Expire or suppress the relation, edit or remove the displayed evidence after planning, during generation and before adoption. Stop stale use in ordinary and continued turns.
- **ML06.2** Use a verified terminal query for a legacy fact and a vector candidate. Invalidate the supporting original at the same boundaries. Unrelated edits and already adopted replies must remain unaffected.

### ML07

**QQ inbox IDs suppress unrelated timeline hits** · Medium · [R25](tasks/R25.md)

Automatic prefetch sends bare message IDs to a timeline exclusion filter. An inbox message numbered 1234 can exclude a diary entry numbered 1234. A ready result only gets filtered further. The non-prefetched path already selects timeline IDs by source.

**Code evidence** — [heartbeat/inbox_projection.py:97–111](../aureus/heartbeat/inbox_projection.py#L97-L111) · [heartbeat/heartbeat_inbox.py:617–625](../aureus/heartbeat/heartbeat_inbox.py#L617-L625) · [heartbeat/conversation_recall.py:251–259](../aureus/heartbeat/conversation_recall.py#L251-L259) · [heartbeat/conversation_recall.py:527–573](../aureus/heartbeat/conversation_recall.py#L527-L573) · [heartbeat/conversation_context.py:432–439](../aureus/heartbeat/conversation_context.py#L432-L439) · [memory/index.py:331–333](../aureus/memory/index.py#L331-L333)

**Repair objective** — Use the same source-aware exclusion semantics for prefetch and direct lookup.

**Acceptance**

- **ML07.1** Pair a QQ message and an unrelated matching diary with the same numeric ID. Ready, cancelled and unfinished prefetch paths must retain the diary.
- **ML07.2** A timeline item already present in this turn must still be excluded. Include mixed-source batches and an empty exclusion list.

### ML08

**Semantic impressions bypass keyword search** · Medium · [R25](tasks/R25.md)

The lexical worker captures the original words tuple before the impression is appended. Vector and graph calls receive the impression. With no explicit cue, a topic identified only by the impression can miss a text-only record.

**Code evidence** — [heartbeat/conversation_recall.py:423–435](../aureus/heartbeat/conversation_recall.py#L423-L435) · [heartbeat/conversation_recall.py:641–674](../aureus/heartbeat/conversation_recall.py#L641-L674) · [heartbeat/recall.py:42–54](../aureus/heartbeat/recall.py#L42-L54) · [memory/index.py:294–300](../aureus/memory/index.py#L294-L300)

**Repair objective** — Use meaningful impression terms alongside original cues in the lexical branch of D294 hybrid retrieval.

**Acceptance**

- **ML08.1** Use an allowed fake impression containing the only matching project name. Inspect the three query inputs. With vector and graph unavailable, retrieve the lexical record and show it to Planner.
- **ML08.2** Retain original terms, personal ownership filters, limits and deduplication. With impressions disabled, denied or unavailable, keep the existing keyword path and avoid extra calls.

### ML09

**Timeline ratings leave an audit event but no ranking weight** · High · [R26](tasks/R26.md)

Delivered replies can identify evidence by timeline: or source:. The API displays both and appends the rating event for either. Its write filter passes only source: keys to the weight update, even though the index understands timeline: keys. A successful rating can therefore leave future ordering unchanged.

**Code evidence** — [common/config_memory.py:142–150](../aureus/common/config_memory.py#L142-L150) · [heartbeat/conversation_delivery.py:734–743](../aureus/heartbeat/conversation_delivery.py#L734-L743) · [web/recall_feedback_api.py:39–54](../aureus/web/recall_feedback_api.py#L39-L54) · [web/recall_feedback_api.py:123–166](../aureus/web/recall_feedback_api.py#L123-L166) · [memory/index.py:113–165](../aureus/memory/index.py#L113-L165) · [memory/index.py:188–229](../aureus/memory/index.py#L188-L229)

**Repair objective** — Apply effective votes for both evidence types in the existing audited write, independently of automatic reinforcement.

**Acceptance**

- **ML09.1** With otherwise equal candidates, rate a delivered timeline reference useful, change to not useful and revoke. Inspect the weights, actual ranking and returned rating after each step. Repeat for structured evidence.
- **ML09.2** Repeat a rating, use a foreign reference and disable feedback. Verify no double count, unauthorized mutation or change to automatic reinforcement count and timestamp. Reopen the store to confirm persistence.

### ML10

**Daily shutdown can prevent language maintenance indefinitely** · Medium · [R27](tasks/R27.md)

The default 24-hour interval starts on the first beat of each process. A machine used from 09:00 to 23:00 every day may never run maintenance. Starting a run immediately schedules another full interval, even when an incoming message cancels it. Ordinary learning still runs independently.

**Code evidence** — [common/config_memory.py:340–348](../aureus/common/config_memory.py#L340-L348) · [heartbeat/main_loop.py:380–388](../aureus/heartbeat/main_loop.py#L380-L388) · [heartbeat/main_loop.py:874–877](../aureus/heartbeat/main_loop.py#L874-L877) · [heartbeat/language_maintenance.py:27–51](../aureus/heartbeat/language_maintenance.py#L27-L51) · [heartbeat/language_maintenance.py:97–100](../aureus/heartbeat/language_maintenance.py#L97-L100) · [heartbeat/heartbeat_channels.py:419–424](../aureus/heartbeat/heartbeat_channels.py#L419-L424) · [heartbeat/heartbeat_indexing.py:76–85](../aureus/heartbeat/heartbeat_indexing.py#L76-L85)

**Repair objective** — Carry maintenance timing across restarts and retain an overdue opportunity after interruption, using existing idle and foreground gates.

**Acceptance**

- **ML10.1** Simulate successive eight-hour days with a real temporary store and fake clock. Check that the first eligible idle period after the interval runs once and a successful run does not repeat early after restart.
- **ML10.2** Interrupt a due run with incoming chat. Allow foreground work immediately. Verify later idle progress without a new full interval, overlapping workers, a tight loop or offline catch-up bursts. Respect disabled maintenance.

### ML11

**Bounded maintenance repeatedly reviews the same entries** · Medium · [R27](tasks/R27.md)

Expression persona review always takes the last batch of eligible entries. In report mode jargon review takes the first batch without updating verification timestamps. With a stable pool, later runs can miss the rest indefinitely. A scan count alone does not establish review coverage.

**Code evidence** — [heartbeat/language_curation.py:262–277](../aureus/heartbeat/language_curation.py#L262-L277) · [heartbeat/language_curation.py:321–355](../aureus/heartbeat/language_curation.py#L321-L355) · [heartbeat/language_curation.py:373–383](../aureus/heartbeat/language_curation.py#L373-L383) · [heartbeat/language_curation.py:477–528](../aureus/heartbeat/language_curation.py#L477-L528) · [memory/language_store.py:702–735](../aureus/memory/language_store.py#L702-L735)

**Repair objective** — Rotate bounded reviews fairly without changing report or apply authority.

**Acceptance**

- **ML11.1** With batch size one and three eligible nonduplicate expressions plus three eligible jargon entries, inspect actual judgment inputs and reports across three successful runs. Cover each pool, including across restart.
- **ML11.2** Change eligibility between runs and interrupt a batch. Keep the limit, honor existing recheck intervals, wrap safely and leave report-mode entries unmodified. Distinguish scanned and actually reviewed counts.

### ML12

**Ordinary expression selection loses the speaker** · Medium · [R28](tasks/R28.md)

ConversationRecall passes a speaker key, but LanguageStore.expression_reference supplies None to select_expressions. The existing speaker tie-breaker is unreachable through ordinary production selection. This finding concerns the non-vector path.

**Code evidence** — [heartbeat/conversation_recall.py:481–509](../aureus/heartbeat/conversation_recall.py#L481-L509) · [memory/language.py:857–875](../aureus/memory/language.py#L857-L875) · [memory/language_matching.py:176–198](../aureus/memory/language_matching.py#L176-L198)

**Repair objective** — Pass the current speaker identity through ordinary selection while keeping the global expression pool.

**Acceptance**

- **ML12.1** Disable vector selection. Provide otherwise tied expressions observed from different speakers. Switch the current speaker and compare the ordered references in actual Replyer requests.
- **ML12.2** Retain topic and intent relevance, exclusions, quality filters and cross-chat reuse. Missing speaker information must keep deterministic ordinary ordering.

### ML13

**Jargon rechecks count forwarded text as personal use** · Medium · [R28](tasks/R28.md)

Intake separates authored text from embedded QQ material. Periodic group rechecks search the whole rendered record instead. Two people forwarding the same card can count as two independent users of the term. This affects reports and verification state without directly approving new jargon.

**Code evidence** — [heartbeat/language_curation.py:279–313](../aureus/heartbeat/language_curation.py#L279-L313) · [heartbeat/language_curation.py:346–353](../aureus/heartbeat/language_curation.py#L346-L353) · [heartbeat/inbox_projection.py:97–109](../aureus/heartbeat/inbox_projection.py#L97-L109) · [heartbeat/inbox_queries.py:212–227](../aureus/heartbeat/inbox_queries.py#L212-L227) · [heartbeat/heartbeat_inbox.py:477–480](../aureus/heartbeat/heartbeat_inbox.py#L477-L480)

**Repair objective** — Count distinct eligible authors using their own words in the same group and time window.

**Acceptance**

- **ML13.1** Two forwarded cards or quoted excerpts containing the term must fail the two-speaker rule. Two independent authored uses in one group must pass.
- **ML13.2** Cover mixed authored and embedded text, duplicate senders, robots and separate rooms. Check both preview evidence counts and applied verification state.

### ML14

**Automatic curation can modify an expression after learning eligibility changes** · High · [R28](tasks/R28.md)

In apply mode the curator checks group learning and robot status before awaiting the judge. The write transaction reopens the ordinary expression pool, whose evidence check does not enforce the same input eligibility. Turning learning off cancels ordinary learning but can leave curation running.

**Code evidence** — [heartbeat/language_curation.py:202–258](../aureus/heartbeat/language_curation.py#L202-L258) · [heartbeat/language_curation.py:477–501](../aureus/heartbeat/language_curation.py#L477-L501) · [memory/language_workbench_store.py:36–71](../aureus/memory/language_workbench_store.py#L36-L71) · [core/runtime.py:477–484](../aureus/core/runtime.py#L477-L484) · [heartbeat/heartbeat_learning.py:331–355](../aureus/heartbeat/heartbeat_learning.py#L331-L355)

**Repair objective** — Recheck the authority for a new automatic modification at commit for every affected entry, including a merge survivor.

**Acceptance**

- **ML14.1** Pause the fake judge in apply mode. Disable learning, mark a speaker as a robot or withdraw the selected sample. Resume with a rejection or merge. No stale automatic edit or evidence transfer may occur.
- **ML14.2** Unchanged eligible candidates can still be processed. Existing vocabulary remains reusable under D410. Report mode, restored entries and manually protected entries must retain their protections.

### ML15

**Legacy observed vocabulary can outlive all supporting originals** · Medium · [R28](tasks/R28.md)

Older local observed expressions and jargon count joined evidence rows. Selection rechecks live originals for online: terms only. A withdrawn message can leave an evidence row behind. The review did not establish whether this installation contains legacy entries.

**Code evidence** — [memory/language_store.py:702–735](../aureus/memory/language_store.py#L702-L735) · [memory/expression_workbench.py:58–71](../aureus/memory/expression_workbench.py#L58-L71) · [memory/expression_workbench.py:166–189](../aureus/memory/expression_workbench.py#L166-L189) · [memory/jargon_workbench.py:87–107](../aureus/memory/jargon_workbench.py#L87-L107) · [memory/jargon_workbench.py:272–294](../aureus/memory/jargon_workbench.py#L272-L294)

**Repair objective** — Apply source-aware evidence checks to traceable legacy local observations without deleting audit data or treating manual and imported entries as online samples.

**Acceptance**

- **ML15.1** Use a fabricated upgraded store with legacy entries. Withdraw all supporting originals and verify that neither the next request nor an unadopted draft uses the affected term.
- **ML15.2** Keep a valid independent expression example and sufficient usable jargon evidence as controls. Include timeline and inbox IDs with matching numbers. Preserve manual, imported and current online behavior. Escalate ambiguous legacy mappings.

### ML16

**Failure status implies an unavailable same-batch retry** · Low · [R28](tasks/R28.md)

Extraction can be persisted before jargon meaning inference fails. The worker reports retained samples, but the next partition retires already extracted originals. Another encounter with the term may be needed. Replaying extraction would violate existing learning rules.

**Code evidence** — [memory/language.py:491–508](../aureus/memory/language.py#L491-L508) · [heartbeat/language_runner.py:126–131](../aureus/heartbeat/language_runner.py#L126-L131) · [heartbeat/language_runner.py:477–493](../aureus/heartbeat/language_runner.py#L477-L493) · [heartbeat/language_runner.py:563–593](../aureus/heartbeat/language_runner.py#L563-L593) · [heartbeat/heartbeat_learning.py:151–177](../aureus/heartbeat/heartbeat_learning.py#L151-L177)

**Repair objective** — Describe the actual completed stage and remaining work in Chinese status text.

**Acceptance**

- **ML16.1** Fail before extraction, then separately after the candidate is stored. Compare status, persisted evidence and next batch. Only genuinely retryable samples should be described as retained for retry.
- **ML16.2** Verify later eligible evidence can advance the term. Preserve one-time extraction, queue clearing and normal completion. Do not add automatic replay.

### ML17

**Replyer-only person material is absent from adoption checks** · High · [R29](tasks/R29.md)

The reply path separately loads and formats a PersonRecallGroup. Selected hits and Planner briefs are tracked, but this extra rendered material is absent from the draft proof. A profile edit during generation can survive when no other path happens to track it.

**Code evidence** — [heartbeat/conversation_context.py:198–231](../aureus/heartbeat/conversation_context.py#L198-L231) · [heartbeat/conversation_delivery.py:606–666](../aureus/heartbeat/conversation_delivery.py#L606-L666) · [heartbeat/conversation_delivery.py:688–711](../aureus/heartbeat/conversation_delivery.py#L688-L711) · [heartbeat/conversation_round.py:172–191](../aureus/heartbeat/conversation_round.py#L172-L191) · [heartbeat/conversation_recall.py:867–925](../aureus/heartbeat/conversation_recall.py#L867-L925) · [heartbeat/heartbeat_outcomes.py:99–124](../aureus/heartbeat/heartbeat_outcomes.py#L99-L124)

**Repair objective** — Track the person material actually shown to Replyer and revalidate its version and attribution through adoption.

**Acceptance**

- **ML17.1** Set heuristic_profile_max_results to zero while keeping history_in_reply_enabled on. Exclude named and vector matches. Edit only the displayed full profile before generation, during the call and before adoption. No obsolete draft may be adopted.
- **ML17.2** Change an unrelated person, an unshown field or a source after adoption. Preserve unaffected turns, D443 delivery and the existing character budget.

### ML18

**Linked accounts can select the oldest same-platform automatic profile** · High · [R29](tasks/R29.md)

Two linked contacts with only QQ accounts can each have a live automatic profile. Active rows arrive newest first. The platform dictionary keeps the last entry, so dialogue can use an older profile while the person card shows the latest one.

**Code evidence** — [people/directory.py:271–323](../aureus/people/directory.py#L271-L323) · [people/profile_refresh.py:109–132](../aureus/people/profile_refresh.py#L109-L132) · [people/history.py:550–609](../aureus/people/history.py#L550-L609) · [people/history.py:656–692](../aureus/people/history.py#L656-L692) · [people/history.py:695–730](../aureus/people/history.py#L695-L730) · [web/people_api.py:162–178](../aureus/web/people_api.py#L162-L178)

**Repair objective** — Choose the latest eligible profile consistently per linked group and platform under D192, preserving manual precedence.

**Acceptance**

- **ML18.1** Link two ordinary QQ contacts with distinct automatic versions and no imported body. Reverse link direction and creation order. Compare person detail, brief and full reply inputs.
- **ML18.2** Cover equal timestamps with stable IDs, manual aliases and bodies, valid rollback and different platforms. Retain history and independent platform sections.

### ML19

**First-person recall can retain another person's facts after unlinking** · High · [R29](tasks/R29.md)

A first-person question initially filters by the speaker's linked identities. If A and B are split before adoption, the fact about B can still have valid text and sources. The selected hit no longer carries the original ownership constraint, so those checks alone cannot prove that B still represents A.

**Code evidence** — [people/directory.py:201–206](../aureus/people/directory.py#L201-L206) · [heartbeat/conversation_recall.py:626–642](../aureus/heartbeat/conversation_recall.py#L626-L642) · [memory/summary_store.py:746–759](../aureus/memory/summary_store.py#L746-L759) · [memory/index_store.py:178–197](../aureus/memory/index_store.py#L178-L197) · [memory/index_summary.py:701–731](../aureus/memory/index_summary.py#L701-L731) · [web/people_api.py:419–459](../aureus/web/people_api.py#L419-L459)

**Repair objective** — Retain and recheck the identity constraint specific to first-person retrieval through adoption.

**Acceptance**

- **ML19.1** Link A and B, let A ask about their own preference and return only B's matching fact. Split the link after prefetch or generation. Verify that the stale attribution cannot be used or adopted, including after navigation.
- **ML19.2** Keep the link intact as a positive control. A normal topic question about B must still be able to recall B under D416. Check lexical and vector routes.

### ML20

**A manual fact edit can hide an automatic profile indefinitely** · Medium · [R29](tasks/R29.md)

A text edit preserves the fact ID but changes the fingerprint used to validate a generated profile. Backfill seeks newer IDs and renewal looks for withdrawn originals. Without another trigger, a profile can remain hidden across restart even when corrected evidence is available.

**Code evidence** — [memory/lifecycle.py:93–108](../aureus/memory/lifecycle.py#L93-L108) · [memory/lifecycle.py:297–366](../aureus/memory/lifecycle.py#L297-L366) · [heartbeat/profile_refresh.py:47–80](../aureus/heartbeat/profile_refresh.py#L47-L80) · [heartbeat/profile_refresh.py:123–154](../aureus/heartbeat/profile_refresh.py#L123-L154) · [heartbeat/profile_refresh.py:264–293](../aureus/heartbeat/profile_refresh.py#L264-L293) · [memory/summary_store.py:380–413](../aureus/memory/summary_store.py#L380-L413)

**Repair objective** — Schedule a refresh for the affected person when a supporting fact is manually corrected, respecting D301 publication rules.

**Acceptance**

- **ML20.1** Edit a supporting fact without changing its ID. Add no new messages. After restart and an eligible idle run, confirm corrected evidence supplies the new active profile or a review draft where required.
- **ML20.2** Keep unrelated profiles unchanged. Preserve manual bodies, ignored drafts and explicit rollback. Failed generation must retain pending work. Leave the separate interim visibility policy to DQ13.

### ML21

**Social observation can attribute forwarded material to the sender** · High · [R30](tasks/R30.md)

The language path distinguishes a sender's own words. SocialMessage.from_record takes up to 600 characters from the rendered record, including embedded material. Comparing that same rendering again can legitimize a topic or relationship attributed to the wrong author. If A forwards B's competition notice, the observer may conclude that A is competing.

**Code evidence** — [heartbeat/heartbeat_inbox.py:477–523](../aureus/heartbeat/heartbeat_inbox.py#L477-L523) · [heartbeat/social_observer.py:50–60](../aureus/heartbeat/social_observer.py#L50-L60) · [heartbeat/social_observer.py:176–196](../aureus/heartbeat/social_observer.py#L176-L196) · [heartbeat/social_observer.py:230–271](../aureus/heartbeat/social_observer.py#L230-L271) · [heartbeat/inbox_projection.py:97–109](../aureus/heartbeat/inbox_projection.py#L97-L109) · [heartbeat/inbox_queries.py:212–227](../aureus/heartbeat/inbox_queries.py#L212-L227)

**Repair objective** — Use the same authored text boundary for observer input and evidence checks before writing topics or relationships.

**Acceptance**

- **ML21.1** Have A forward B's competition notice, quote it and share it as a card. Inspect the actual observer request, stored threads, edges and later prompt. None may treat the embedded claim as A's own statement.
- **ML21.2** Include a personal comment beside a quote, genuine group and private statements and a withdrawal while the observer is running. Preserve valid authored content and reject the stale result.

### ML22

**A pending thread survives withdrawal of its evidence** · Medium · [R30](tasks/R30.md)

Active thread selection checks scope, status and expiry. Evidence references recorded by observation do not govern this selection. A withdrawn plan can reappear in a prompt, seed another observation or contribute to a proactive contact reason until it expires.

**Code evidence** — [people/social_ledger.py:218–242](../aureus/people/social_ledger.py#L218-L242) · [heartbeat/people_context.py:168](../aureus/heartbeat/people_context.py#L168) · [heartbeat/people_context.py:218](../aureus/heartbeat/people_context.py#L218) · [heartbeat/social_observer.py:215–235](../aureus/heartbeat/social_observer.py#L215-L235) · [heartbeat/proactive_coordinator.py:184–198](../aureus/heartbeat/proactive_coordinator.py#L184-L198)

**Repair objective** — Validate supporting originals at active use sites while retaining the historical thread and its provenance.

**Acceptance**

- **ML22.1** Withdraw the sole source of a pending plan. Before expiry inspect conversation context, the next observer input and proactive candidates. None may use that plan. Keep its audit record.
- **ML22.2** Check an unrelated valid plan, expired and resolved plans, evidence rebinding and independently supported claims. Distinguish withdrawal from D433 context clearing and D444 permission changes.

### ML23

**Delayed inbox processing can credit a response before delivery** · Medium · [R30](tasks/R30.md)

The ledger records processing time for an inbound interaction and for an outbound receipt. A 10:00 mention handled at 10:10 can appear to answer a confirmed 10:05 private message to the same person. This can inflate response rates, reset an unanswered streak and reduce perceived neglect.

**Code evidence** — [heartbeat/heartbeat_inbox.py:143–174](../aureus/heartbeat/heartbeat_inbox.py#L143-L174) · [heartbeat/heartbeat_inbox.py:513–523](../aureus/heartbeat/heartbeat_inbox.py#L513-L523) · [heartbeat/heartbeat_delivery.py:586–606](../aureus/heartbeat/heartbeat_delivery.py#L586-L606) · [people/social_ledger.py:259–312](../aureus/people/social_ledger.py#L259-L312) · [heartbeat/proactive_coordinator.py:184–186](../aureus/heartbeat/proactive_coordinator.py#L184-L186)

**Repair objective** — Establish response order from actual arrival and confirmed delivery evidence, keeping accounting consistent for linked identities.

**Acceptance**

- **ML23.1** Delay handling a 10:00 mention until 10:10 after a 10:05 confirmed send. Inspect response counters, unanswered streak and subsequent proactive inputs. The earlier event must not count as a response.
- **ML23.2** Process a genuine later reply twice. Count it once. Verify same-second ordering with and without reliable order evidence, a failed send, split receipts and linked contacts.

### ML24

**An ordinary reply can retain a stale reflection through adoption** · High · [R31](tasks/R31.md)

Reflection material is checked when a note is read. The curated and rolling paths carry rendered text onwards without a corresponding note version in the ordinary draft check. Editing a linked fact or completing a linked agenda item need not change the inbox revision. A dedicated reflection share already has a separate check.

**Code evidence** — [heartbeat/reflection_runtime.py:276–312](../aureus/heartbeat/reflection_runtime.py#L276-L312) · [heartbeat/reflection_material.py:205–229](../aureus/heartbeat/reflection_material.py#L205-L229) · [attention/focus_memory.py:379–387](../aureus/attention/focus_memory.py#L379-L387) · [attention/working_memory.py:395–413](../aureus/attention/working_memory.py#L395-L413) · [heartbeat/conversation_context.py:528–547](../aureus/heartbeat/conversation_context.py#L528-L547) · [heartbeat/conversation_delivery.py:636–643](../aureus/heartbeat/conversation_delivery.py#L636-L643) · [heartbeat/conversation_recall.py:918–925](../aureus/heartbeat/conversation_recall.py#L918-L925) · [heartbeat/heartbeat_outcomes.py:99–124](../aureus/heartbeat/heartbeat_outcomes.py#L99-L124) · [heartbeat/heartbeat_delivery.py:749–751](../aureus/heartbeat/heartbeat_delivery.py#L749-L751)

**Repair objective** — Carry the selected note and its dependencies through ordinary draft checks until adoption under D443.

**Acceptance**

- **ML24.1** Provide only a reflection, with no direct memory hit. Withdraw an original, edit its fact or complete its agenda item before generation, during generation and immediately before adoption. Inspect actual prompts and adoption in both memory modes.
- **ML24.2** Keep unrelated edits and permission changes harmless. Verify dedicated shares, a post-adoption edit that leaves delivery intact and an explicit clear that cancels outstanding parts.

### ML25

**Interest changes lose direction and source identity in later use** · Low · [R31](tasks/R31.md)

Addition, removal and replacement share the same generic event body. Direction lives in metadata omitted from the text read by growth and recall. A bare source number is ambiguous when a QQ inbox message and a timeline event have the same ID. Later reasoning can mistake dropping an interest for acquiring it.

**Code evidence** — [heartbeat/interest_changes.py:78–100](../aureus/heartbeat/interest_changes.py#L78-L100) · [heartbeat/persona_growth.py:137–145](../aureus/heartbeat/persona_growth.py#L137-L145) · [heartbeat/persona_growth.py:169–194](../aureus/heartbeat/persona_growth.py#L169-L194) · [heartbeat/recall.py:81–87](../aureus/heartbeat/recall.py#L81-L87) · [heartbeat/heartbeat_delivery.py:613–624](../aureus/heartbeat/heartbeat_delivery.py#L613-L624)

**Repair objective** — Expose the recorded operation and typed source to later readers without rewriting append-only history.

**Acceptance**

- **ML25.1** Add, remove and replace an interest. Inspect the recorded action, actual growth evidence and recall rendering. Distinguish the two origins for equal numeric IDs. Keep genuinely unknown legacy data explicit.
- **ML25.2** Check user-origin and confirmed-receipt constraints, failed delivery, repeat receipts and a diary-only proposal. Do not authorize unsupported persona changes or mutate historical entries.

## Cross-mechanism review

Use the [joint scenarios](memory-learning-tracker.md#joint-acceptance) to verify continuity from original evidence to subsequent actual inputs and observed side effects. A stored row, a success response or a displayed count alone cannot establish that a learning outcome is used correctly. The [six policy choices](memory-learning-questions.md) were approved on 2026-12-20 in D445–D450. D451 adds expression clusters to R28. These choices are tracked separately from the original defects.
