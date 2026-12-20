# Round 2 · Memory and learning repair tracker

[Audit and code evidence](memory-learning-audit.md) · [Approved decisions](memory-learning-questions.md) · [Phase 3 roadmap](08-roadmap.md) · [D77 process](tasks/README.md)

Baseline `531f4173` · 2026-12-20 · Implementation assigned. **22/24 repairs accepted**, 9 packets, 48 individual checks, 9 decision checks and 12 joint scenarios. ML01 remains excluded under D444.

## Packet assignments

Use this page as the shared status record. The task files carry technical evidence and review history. Assign one owner and branch per packet. Update the packet and finding rows at handoff. Record exact checks and results in the linked task. A dash means no evidence yet.

| Packet | Work | IDs | High / Medium / Low | Owner and branch | Status | Reviewed commit / merge | Maintainer observation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [R23](tasks/R23.md) | Working memory capacity | [ML02](memory-learning-audit.md#ml02) | 0 / 1 / 0 | codex/round2-memory | Complete | `fde08cb4` / `4520ea2a` | Pending |
| [R24](tasks/R24.md) | Consolidation, duplicates and corrections | [ML03](memory-learning-audit.md#ml03), [ML04](memory-learning-audit.md#ml04), [ML05](memory-learning-audit.md#ml05) | 2 / 1 / 0 | codex/round2-memory | Complete | `7353aa98` / `76ce40b4` | Pending |
| [R25](tasks/R25.md) | Retrieval paths and evidence validity | [ML06](memory-learning-audit.md#ml06), [ML07](memory-learning-audit.md#ml07), [ML08](memory-learning-audit.md#ml08) | 1 / 2 / 0 | codex/round2-memory | Complete | `ef98aa91` / `4b96eb23` | Pending |
| [R26](tasks/R26.md) | Recall feedback and reinforcement | [ML09](memory-learning-audit.md#ml09) | 1 / 0 / 0 | codex/round2-memory | Complete | `cadd01d4` / `f0bad652` | Pending |
| [R27](tasks/R27.md) | Language maintenance schedule and coverage | [ML10](memory-learning-audit.md#ml10), [ML11](memory-learning-audit.md#ml11) | 0 / 2 / 0 | codex/round2-language | Complete | `ebad3189` / `890ee8da` | Pending |
| [R28](tasks/R28.md) | Expression selection and jargon evidence | [ML12](memory-learning-audit.md#ml12), [ML13](memory-learning-audit.md#ml13), [ML14](memory-learning-audit.md#ml14), [ML15](memory-learning-audit.md#ml15), [ML16](memory-learning-audit.md#ml16) | 1 / 3 / 1 | codex/round2-language | Complete | `2f6736e9` / `a494fe89` | Pending |
| [R29](tasks/R29.md) | People, identity links and profile renewal | [ML17](memory-learning-audit.md#ml17), [ML18](memory-learning-audit.md#ml18), [ML19](memory-learning-audit.md#ml19), [ML20](memory-learning-audit.md#ml20) | 3 / 1 / 0 | codex/round2-social | Complete | `ab71cb93` / `e8111807`, `663ed192` / `8a6d6287` | Pending |
| [R30](tasks/R30.md) | Social observation and response accounting | [ML21](memory-learning-audit.md#ml21), [ML22](memory-learning-audit.md#ml22), [ML23](memory-learning-audit.md#ml23) | 1 / 2 / 0 | codex/round2-social | Complete | `e6602273` / `143b232f` | Pending |
| [R31](tasks/R31.md) | Reflection validity and interest evidence | [ML24](memory-learning-audit.md#ml24), [ML25](memory-learning-audit.md#ml25) | 1 / 0 / 1 | codex/round2-social | In Progress | — | — |

Ready for Implementation describes a prepared task. Work starts only after assignment. Use In Progress, Ready for Review, Changes Requested and Complete as in the task template. Record D77 approval separately from the local merge and maintainer observation. Keep a blocked check visible with its question ID. Count a finding as accepted only after both checks and D77 review.

## Integration order

Three worktrees implement R23–R26 (memory), R27–R28 (language) and R29–R31 (social) concurrently. Review and merge serially. Reconcile shared draft checks, settings, handbook exports and evidence projections on main. Each packet has an additional decision check marked Rxx.D. Record its result in the task.

## Per-finding ledger

Follow each ML link for the trigger and source ranges. The two suffixes refer to the numbered checks in both the report and the packet. Replace empty result fields with evidence links or concise outcomes.

| ID | Severity | Packet | Finding | .1 result | .2 result | Implementation commit | D77 reviewer / outcome |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [ML02](memory-learning-audit.md#ml02) | Medium | [R23](tasks/R23.md) | Curated context ignores the configured capacity | Pass | Pass | `fde08cb4` | Main · D77 approved |
| [ML03](memory-learning-audit.md#ml03) | High | [R24](tasks/R24.md) | Shared facts collide across subjects | Pass | Pass | `7353aa98` | Main · D77 approved |
| [ML04](memory-learning-audit.md#ml04) | High | [R24](tasks/R24.md) | An explicit correction can miss older facts | Pass | Pass | `7353aa98` | Main · D77 approved |
| [ML05](memory-learning-audit.md#ml05) | Medium | [R24](tasks/R24.md) | Stale background can reach the summarizer | Pass | Pass | `7353aa98` | Main · D77 approved |
| [ML06](memory-learning-audit.md#ml06) | High | [R25](tasks/R25.md) | Imported graph and extraction hits escape revalidation | Pass | Pass | `ef98aa91` | Main · D77 approved |
| [ML07](memory-learning-audit.md#ml07) | Medium | [R25](tasks/R25.md) | QQ inbox IDs suppress unrelated timeline hits | Pass | Pass | `ef98aa91` | Main · D77 approved |
| [ML08](memory-learning-audit.md#ml08) | Medium | [R25](tasks/R25.md) | Semantic impressions bypass keyword search | Pass | Pass | `ef98aa91` | Main · D77 approved |
| [ML09](memory-learning-audit.md#ml09) | High | [R26](tasks/R26.md) | Timeline ratings leave an audit event but no ranking weight | Pass | Pass | `cadd01d4` | Main · D77 approved |
| [ML10](memory-learning-audit.md#ml10) | Medium | [R27](tasks/R27.md) | Daily shutdown can prevent language maintenance indefinitely | Pass | Pass | `ebad3189` | Main · D77 approved |
| [ML11](memory-learning-audit.md#ml11) | Medium | [R27](tasks/R27.md) | Bounded maintenance repeatedly reviews the same entries | Pass | Pass | `ebad3189` | Main · D77 approved |
| [ML12](memory-learning-audit.md#ml12) | Medium | [R28](tasks/R28.md) | Ordinary expression selection loses the speaker | Pass | Pass | `2f6736e9` | Main · D77 approved |
| [ML13](memory-learning-audit.md#ml13) | Medium | [R28](tasks/R28.md) | Jargon rechecks count forwarded text as personal use | Pass | Pass | `2f6736e9` | Main · D77 approved |
| [ML14](memory-learning-audit.md#ml14) | High | [R28](tasks/R28.md) | Automatic curation can modify an expression after learning eligibility changes | Pass | Pass | `2f6736e9` | Main · D77 approved |
| [ML15](memory-learning-audit.md#ml15) | Medium | [R28](tasks/R28.md) | Legacy observed vocabulary can outlive all supporting originals | Pass | Pass | `2f6736e9` | Main · D77 approved |
| [ML16](memory-learning-audit.md#ml16) | Low | [R28](tasks/R28.md) | Failure status implies an unavailable same-batch retry | Pass | Pass | `2f6736e9` | Main · D77 approved |
| [ML17](memory-learning-audit.md#ml17) | High | [R29](tasks/R29.md) | Replyer-only person material is absent from adoption checks | Pass | Pass | `ab71cb93`, `663ed192` | Main · D77 approved |
| [ML18](memory-learning-audit.md#ml18) | High | [R29](tasks/R29.md) | Linked accounts can select the oldest same-platform automatic profile | Pass | Pass | `ab71cb93` | Main · D77 approved |
| [ML19](memory-learning-audit.md#ml19) | High | [R29](tasks/R29.md) | First-person recall can retain another person's facts after unlinking | Pass | Pass | `ab71cb93`, `663ed192` | Main · D77 approved |
| [ML20](memory-learning-audit.md#ml20) | Medium | [R29](tasks/R29.md) | A manual fact edit can hide an automatic profile indefinitely | Pass | Pass | `ab71cb93` | Main · D77 approved |
| [ML21](memory-learning-audit.md#ml21) | High | [R30](tasks/R30.md) | Social observation can attribute forwarded material to the sender | Pass | Pass | `e6602273` | Main · D77 approved |
| [ML22](memory-learning-audit.md#ml22) | Medium | [R30](tasks/R30.md) | A pending thread survives withdrawal of its evidence | Pass | Pass | `e6602273`, `663ed192` | Main · D77 approved |
| [ML23](memory-learning-audit.md#ml23) | Medium | [R30](tasks/R30.md) | Delayed inbox processing can credit a response before delivery | Pass | Pass | `e6602273` | Main · D77 approved |
| [ML24](memory-learning-audit.md#ml24) | High | [R31](tasks/R31.md) | An ordinary reply can retain a stale reflection through adoption | — | — | — | Pending |
| [ML25](memory-learning-audit.md#ml25) | Low | [R31](tasks/R31.md) | Interest changes lose direction and source identity in later use | — | — | — | Pending |

## Excluded by decision

| ID | Decision | Disposition |
| --- | --- | --- |
| [ML01](memory-learning-audit.md#ml01) | [D444](10-decisions.md) | Closed by maintainer. Later platform permission changes do not affect acquired memories. No task, test obligation or repair credit. |

## Approved design scope

- [DQ10](memory-learning-questions.md#dq10) · D445 · A · Keep acquired memory available when producers stop
- [DQ11](memory-learning-questions.md#dq11) · D446 · A · Keep muted experience eligible for reflection
- [DQ12](memory-learning-questions.md#dq12) · D447 · B · Automatically merge exact duplicates only
- [DQ13](memory-learning-questions.md#dq13) · D448 · A · Withhold superseded automatic profiles
- [DQ14](memory-learning-questions.md#dq14) · D449 · B · Use group relationships as conversational context
- [DQ15](memory-learning-questions.md#dq15) · D450 · B · Use reflection as background for persona review

- D451 · R28 · Expression clusters (表达方式簇), one eligible random member per relevant selected usage across ordinary and vector recall.

Track choices and rationale in the [question register](memory-learning-questions.md). A decision is separate from a repair acceptance.

## Joint acceptance

Use synthetic data, controlled time and fake organs. Capture the actual inputs and persisted effects at the named boundaries. Record commit, command, result and reviewer for each scenario after integration. All rows are proposed checks.

| ID | Packets | Scenario | Required observation | Review evidence |
| --- | --- | --- | --- | --- |
| J01 | [R24](tasks/R24.md), [R25](tasks/R25.md), [R29](tasks/R29.md) | Correct a residence outside the recent window, then ask about it. | Only the corrected city is current in search and the next refreshed profile. Retain the prior version for audit. | Pending |
| J02 | [R24](tasks/R24.md), [R25](tasks/R25.md) | Give two projects the same venue. Repeat one fact and change the other. | Both subjects remain independently searchable. Only the intended relation changes. | Pending |
| J03 | [R25](tasks/R25.md), [R26](tasks/R26.md) | Rate timeline and structured evidence, reverse the vote and revoke it. | Check the audit event, net weight and next ranking after each step. Keep automatic reinforcement independent. | Pending |
| J04 | [R25](tasks/R25.md), [R28](tasks/R28.md), [R29](tasks/R29.md), [R30](tasks/R30.md), [R31](tasks/R31.md) | Withdraw an original used for a fact, language term, profile, pending topic and reflection. | Inspect each later input and drafts before adoption. Retain history and unrelated material. A later platform permission change alone is outside this withdrawal case. | Pending |
| J05 | [R25](tasks/R25.md), [R29](tasks/R29.md) | Unlink two accounts during a first-person question and navigate to a different page. | Prevent stale first-person attribution. Preserve ordinary topic recall about the other person. | Pending |
| J06 | [R24](tasks/R24.md), [R27](tasks/R27.md), [R31](tasks/R31.md) | Restart after short daily sessions. Interrupt due maintenance with a chat. | Permit fair idle progress on later days. Keep consolidation, language scheduling and reflection accounting independent. | Pending |
| J07 | [R27](tasks/R27.md), [R28](tasks/R28.md) | Learn a phrase and verify a term from independent authors. Ask about the same topic later. | Inspect actual Replyer references, speaker preference and usage accounting. Separate attempted exposure from delivered wording. | Pending |
| J08 | [R28](tasks/R28.md), [R30](tasks/R30.md) | Forward the same card twice, then add an authored comment. | Do not infer independent jargon use or an unsupported personal plan. Preserve the authored statement. | Pending |
| J09 | [R27](tasks/R27.md), [R28](tasks/R28.md) | Change learning eligibility while a maintenance judgment is in flight. | Stop stale automatic writes, including merge effects. Keep prior legitimate vocabulary available and preserve scheduling progress. | Pending |
| J10 | [R23](tasks/R23.md), [R25](tasks/R25.md), [R29](tasks/R29.md), [R31](tasks/R31.md) | Change a note dependency or a Replyer-only profile during generation, then repeat after adoption. | Reject the stale draft before adoption in both working memory modes. Preserve adopted delivery after a memory edit. Explicit clearing still cancels unsent parts. | Pending |
| J11 | [R24](tasks/R24.md), [R25](tasks/R25.md), [R26](tasks/R26.md) | Repeatedly reinforce a wrong value, then explicitly correct it. | High prior weight cannot make the old version current. Future feedback targets the evidence actually presented. | Pending |
| J12 | [R23](tasks/R23.md), [R24](tasks/R24.md), [R27](tasks/R27.md), [R30](tasks/R30.md) | Accumulate pending messages while compaction and background work are busy. Process an older incoming message after a newer receipt. | Respect the configured prompt bound, preserve pending originals, resume eligible idle work and avoid false response credit. | Pending |

## Integrated review

Pending. Record the final integrated revision, focused results, unresolved questions affecting coverage, reviewer disposition and any separately authorized live observations. Keep all historical evidence in the individual task documents.
