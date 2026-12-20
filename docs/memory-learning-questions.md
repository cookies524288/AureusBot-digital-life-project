# Round 2 · Memory and learning decisions

[Audit](memory-learning-audit.md) · [Repair tracker](memory-learning-tracker.md) · [Decision log](10-decisions.md)

The maintainer approved A, A, B, A, B and B on 2026-12-20. D445–D450 record these choices. D451 adds expression clusters (表达方式簇) to R28. Alternatives below are historical. D444 closes ML01 separately. A later platform permission change leaves acquired memories intact. This rule applies to all six decisions.

| ID | Approved scope | Related packets | Status |
| --- | --- | --- | --- |
| [DQ10](#dq10) | What remains searchable when new learning stops? | R24, R25 | Approved |
| [DQ11](#dq11) | Can a muted conversation supply new reflection material? | R31 | Approved |
| [DQ12](#dq12) | Which maintenance operations may change vocabulary automatically? | R27, R28 | Approved |
| [DQ13](#dq13) | What should be shown while an automatic profile is being regenerated? | R29 | Approved |
| [DQ14](#dq14) | Should group relationship edges influence conversation? | R30 | Approved |
| [DQ15](#dq15) | May reflection notes inform persona review? | R31 | Approved |

## DQ10

**What remains searchable when new learning stops?**

The switches for consolidation and extraction affect the keyword candidate pool. Existing material can still reach other paths through vectors, graphs or reflection. A user may see different answers to the same question depending on retrieval mode.

**Evidence** — [memory/index.py:387–415](../aureus/memory/index.py#L387-L415) · [memory/index.py:461–468](../aureus/memory/index.py#L461-L468) · [memory/index_summary.py:247–275](../aureus/memory/index_summary.py#L247-L275) · [memory/index_store.py:426–443](../aureus/memory/index_store.py#L426-L443) · [heartbeat/main_loop.py:464–494](../aureus/heartbeat/main_loop.py#L464-L494)

**Related work** — [R24](tasks/R24.md), [R25](tasks/R25.md) · [ML03](memory-learning-audit.md#ml03), [ML06](memory-learning-audit.md#ml06), [ML08](memory-learning-audit.md#ml08)

- **A.** Stop new production while keeping eligible acquired material available to all readers.
- **B.** Suspend production and access to that category everywhere, keeping the stored history intact.
- **C.** Separate production and retrieval controls, with explicit UI descriptions and defaults.

**Rationale** — Prefer A for continuity. B needs a clear explanation of disappearing results. C offers the most control and adds settings and state combinations.

**Acceptance after a decision** — With an existing fact and all three search routes available, toggle each producer separately. Compare keyword, vector, graph, explicit query and reflection inputs before and after restart. Check whether any new record is written.

**Maintainer decision** — A · [D445](10-decisions.md) · Turning off consolidation or extraction stops the corresponding new work. Keep previously acquired valid facts and summaries eligible for keyword, vector, graph, explicit and reflection reads under the same evidence rules. Otherwise a different query route alone can change what Aureus knows. Preserve withdrawal, edits, D433, D444 and independent recall controls.

## DQ11

**Can a muted conversation supply new reflection material?**

D298 distinguishes automatic responses from other activity. Direct conversation reflection checks session enablement. Derived material can follow routing and consolidation checks instead. A muted room could influence a new note indirectly.

**Evidence** — [heartbeat/reflection_runtime.py:132–146](../aureus/heartbeat/reflection_runtime.py#L132-L146) · [heartbeat/heartbeat_navigation.py:187–193](../aureus/heartbeat/heartbeat_navigation.py#L187-L193) · [heartbeat/heartbeat_channels.py:294–317](../aureus/heartbeat/heartbeat_channels.py#L294-L317) · [heartbeat/memory_summary_source.py:201–212](../aureus/heartbeat/memory_summary_source.py#L201-L212) · [heartbeat/reflection_material.py:185–196](../aureus/heartbeat/reflection_material.py#L185-L196)

**Related work** — [R31](tasks/R31.md) · [ML24](memory-learning-audit.md#ml24)

- **A.** Mute automatic replies only. Keep newly eligible direct and derived material consistent under the existing learning and routing rules.
- **B.** Exclude new experiences from a muted conversation from direct and derived reflection while muted.
- **C.** Provide independent controls for responding and admitting new reflection material.

**Rationale** — Prefer A if mute is intended only to stop replies. Choose B if silence also means that new experiences should not trigger reflection. C adds finer control at a configuration cost. D444 already settles retained memories. This question concerns new material and triggers only.

**Acceptance after a decision** — Mute a room between two otherwise identical experiences. Compare admission of the new direct message and its later summary, reflection budget and automatic reply behavior. Previously acquired memories remain available under D444.

**Maintainer decision** — A · [D446](10-decisions.md) · D298 mute suppresses automatic replies. Allow already admitted new experience from a muted conversation to contribute directly and through derived material to reflection under the same applicable platform, source and learning rules. Do not enable new platform access, automatic replies or unsolicited contact. Retain D442 limits. This avoids routing identical experiences differently.

## DQ12

**Which maintenance operations may change vocabulary automatically?**

The default report path takes precedence over older maintenance behaviors such as exact merging and disabling unused entries. Apply mode does not reproduce every legacy operation. Completion of the scheduled run says little about actual cleanup.

**Evidence** — [common/config_memory.py:319–357](../aureus/common/config_memory.py#L319-L357) · [heartbeat/main_loop.py:364–388](../aureus/heartbeat/main_loop.py#L364-L388) · [heartbeat/language_maintenance.py:53–72](../aureus/heartbeat/language_maintenance.py#L53-L72) · [heartbeat/language_curation.py:477–531](../aureus/heartbeat/language_curation.py#L477-L531)

**Related work** — [R27](tasks/R27.md), [R28](tasks/R28.md) · [ML10](memory-learning-audit.md#ml10), [ML11](memory-learning-audit.md#ml11), [ML14](memory-learning-audit.md#ml14)

- **A.** Keep all judgments and cleanup proposals in reports until explicitly applied.
- **B.** Automatically merge only deterministic exact duplicates with preserved evidence. Report subjective judgments and inactivity separately.
- **C.** Allow broader automatic cleanup with explicit rules for protection, recovery and user review.

**Rationale** — Prefer B if provenance and manual protection can be retained. A is easiest to audit. C reduces manual review at the risk of suppressing distinctive or infrequent language.

**Acceptance after a decision** — Compare an exact duplicate, a near match, an unused entry and a manually protected entry. Check reports, active selection, provenance, reversibility and the displayed mode.

**Maintainer decision** — B · [D447](10-decisions.md) · By default, automatic vocabulary maintenance may merge verified exact local duplicates while preserving provenance, human protection, restoration and reversibility. Identical wording with distinct situations or meanings must stay separate. Report near matches, persona judgments and inactivity without automatically suppressing them. Keep explicit report-only mode read-only and distinguish proposals from applied changes. Preserve explicitly selected legacy modes within their documented authority. This narrows D296 to protect expressive variation.

## DQ13

**What should be shown while an automatic profile is being regenerated?**

A superseded fact can remain available for historical validation. An existing automatic profile can therefore still describe the old value until a new version is ready. This differs from ML20, where a same-ID manual edit can prevent regeneration from starting.

**Evidence** — [heartbeat/profile_refresh.py:264–293](../aureus/heartbeat/profile_refresh.py#L264-L293) · [memory/summary_store.py:344–365](../aureus/memory/summary_store.py#L344-L365) · [memory/correction.py:112–121](../aureus/memory/correction.py#L112-L121)

**Related work** — [R29](tasks/R29.md) · [ML18](memory-learning-audit.md#ml18), [ML20](memory-learning-audit.md#ml20)

- **A.** Hide an affected automatic profile from current model input pending a valid replacement. Retain history and manual rollback.
- **B.** Continue showing the last automatic profile until a replacement is published, marking that it may be stale.
- **C.** Suppress only the affected claims if each sentence can be traced to supporting facts.

**Rationale** — Prefer A for reliable current attribution. B retains continuity during a long refresh. C has the smallest visible gap but requires dependable claim-level provenance. Preserve D301 manual control in all cases.

**Acceptance after a decision** — Supersede a city automatically, delay regeneration and inspect the detail view, brief and full reply context. Cover failure, restart, explicit rollback and a manual profile.

**Maintainer decision** — A · [D448](10-decisions.md) · When automatic correction supersedes a supporting fact, withhold the entire affected automatic profile from current model context until a valid replacement is available. Other valid facts remain usable. Show the pending state without presenting stale text as current. Retain history, explicit rollback and D301 manual protection. Existing attribution cannot safely isolate individual stale sentences.

## DQ14

**Should group relationship edges influence conversation?**

Observation can store relations between people and the people API exposes them. Active topics reach conversation context. The reviewed path did not establish equivalent downstream use of group edges for reasoning about other people.

**Evidence** — [heartbeat/social_observer.py:230–271](../aureus/heartbeat/social_observer.py#L230-L271) · [people/social_ledger.py:218–242](../aureus/people/social_ledger.py#L218-L242) · [web/people_api.py:281](../aureus/web/people_api.py#L281) · [heartbeat/people_context.py:148–226](../aureus/heartbeat/people_context.py#L148-L226)

**Related work** — [R30](tasks/R30.md) · [ML21](memory-learning-audit.md#ml21), [ML22](memory-learning-audit.md#ml22)

- **A.** Keep edges for inspection and correction only.
- **B.** Supply a small number of relevant, well-supported edges as context when the people or topic are relevant.
- **C.** Also use edges to change contact selection or relationship scores.

**Rationale** — Prefer B with authorship, freshness and withdrawal checks. Preserve the distinction between a relationship among others and Aureus's own affinity. A avoids speculative attribution. C needs a separate scoring rationale.

**Acceptance after a decision** — Compare a relevant pair, an unrelated pair, a forwarded claim and a withdrawn source. Inspect actual prompt material, relationship scores and proactive candidates for each.

**Maintainer decision** — B · [D449](10-decisions.md) · Provide a small, bounded set of relevant, fresh and traceable observations between people for interpreting tone. Present them as uncertain context. Exclude withdrawn, misattributed and unsupported observations. Do not turn them into Aureus affinity, recipient selection or proactive scores. A recent interaction may be unrepresentative. Preserve D302 budgets and D432.

## DQ15

**May reflection notes inform persona review?**

D442 makes reflection available to conversation. Persona review separately selects trusted messages, events and optional diary background. A note shown in an ordinary turn does not automatically enter the growth evidence set.

**Evidence** — [heartbeat/persona_growth.py:131–194](../aureus/heartbeat/persona_growth.py#L131-L194) · [heartbeat/persona_growth_runner.py:144–171](../aureus/heartbeat/persona_growth_runner.py#L144-L171) · [heartbeat/reflection_runtime.py:298–312](../aureus/heartbeat/reflection_runtime.py#L298-L312)

**Related work** — [R31](tasks/R31.md) · [ML24](memory-learning-audit.md#ml24), [ML25](memory-learning-audit.md#ml25)

- **A.** Keep notes in conversation and leave the current persona review inputs unchanged.
- **B.** Allow notes as background with independent primary evidence and the D438 judge still required.
- **C.** Use notes only to identify eligible primary sources for a later review, without sending the note body.

**Rationale** — Prefer B if reflection should help interpret experience. A preserves the current separation. C limits self-reinforcement but adds source traversal. No option authorizes a note to approve its own conclusion or alter protected identity.

**Acceptance after a decision** — Compare a note alone, a note plus a diary based on the same event and a note with independent eligible evidence. Withdraw the original during review. Verify judgment, locks and the resulting audit record.

**Maintainer decision** — B · [D450](10-decisions.md) · Allow valid reflection notes as optional background for interpreting eligible experiences. Like diary material under D438, notes provide no independent evidence or authority. Require eligible independent primary evidence and the judge. A diary and reflection of one event do not multiply its weight. Revalidate selected sources and preserve identity, immutable layers, manual locks and history. This lets experience inform growth without self-confirmation.

## Expression clusters

[D451](10-decisions.md) · [R28](tasks/R28.md) · Approved and implemented.

Use the Chinese console term 表达方式簇. Each selected usage contributes a single random eligible example to the current request. Compatible paraphrases can share a group with existing vector support and lexical overlap. A small existing index can supply labels without embedding the query. With no usable vectors the grouping uses normalized situation text. A repeated draw can legitimately return the same example. The control is `language.expression_clusters_enabled`, default on.

Clustering retains different expressions. D447 exact cleanup has its own setting, `language.curation_mode`. The default is `exact`. Explicit `report` is observational. Explicit `apply` permits broader automatic changes. Web display still requires its own per-entry authorization.
