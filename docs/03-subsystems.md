# 03 · Subsystems

> One card per subsystem: a one-line summary, responsibilities, rules, and when it is introduced.
> Names consistently use "Chinese name + English code name"; the code name will be the directory name in the implementation.

---

## Summary Table

| Subsystem | Code name | In one sentence | First introduced |
|---|---|---|---|
| Identity | `identity` | Who it is and who it wants to become | Phase 0 |
| Body | `body` | Real bodily sensations | Phase 1 |
| Hormones | `hormones` | Short-term emotions on the scale of minutes | Phase 2 |
| Mood | `mood` | Overall tone on the scale of hours to days | Phase 2 |
| Timeline | `timeline` | Append significant events and receipts with source identities | Phase 0 |
| Memory | `memory` | Index, consolidate, maintain and retrieve long-term knowledge and experiences | Phase 2 (initial search) |
| People | `people` | A record for every person it knows | Phase 1 |
| Skills | `skills` | Methods it has learned for doing things | Phase 5 |
| Heartbeat | `heartbeat` | Persistent main loop | Phase 0 |
| Attention | `attention` | What to focus on now | Phase 1 |
| Agenda | `agenda` | Its own plans | Phase 2 |
| Organs | `organs` | Unified entry point for all large-model calls | Phase 0 |
| Actions | `actions` | Turn decisions into real actions | Phase 0 |
| Feedback | `feedback` | Compare outcomes with expectations and learn from the gap | Phase 2 |
| Channels | `channels` | Ways to interact with the outside world | Phase 0 |
| Safety | `safety` | Permissions, approvals, audit, emergency stop | Built progressively from Phase 0 |
| Observatory (tool) | `monitor` | Let the user see inside | Built progressively from Phase 0 |
| Lab (tool) | `lab` | Run reproducible on/off comparison experiments | Built progressively from Phase 0 |

---

## Identity `identity`

**In one sentence**: Who it is and who it wants to become.

**Responsibilities**:

- **Identity facts**: Structured information for the program—name, nickname, gender, birth date, the user, and the user's accounts. The system assembles these into prompts automatically;
- **Four persona layers**: Text assembled into prompts for large models;
- **Single-instance lock**: Only one process may open a given data directory at a time.

**Four persona layers**:

| Layer | Responsibility | Author | Who can change it | Injected into |
|---|---|---|---|---|
| Immutable personality | Foundational persona: personality, experiences, values, boundaries | User | User only | All organs |
| Mutable personality | What it wants to become; changes gradually with experience | Initial draft from user, may be empty | It changes it according to rules; user may also change it | All organs |
| Behavior style | How it acts: when to speak and how to respond | Initial draft from user | It changes it according to rules; user may also change it | Planner |
| Expression style | How it speaks: tone, sentence length, catchphrases | Initial draft from user | It changes it according to rules (D81, no approval); user may also change it | Planner, replyer |

**Rules**:

- Only the user can change identity facts and immutable personality: edit the configuration file or the web settings page (enter the password again; D63). Configuration-file edits are recorded in the timeline at the next startup; web edits are recorded immediately, and it knows it was changed;
- The current versions of the other three layers are stored in the database with full history retained. The configuration file contains the user's version: it is used as the initial value on first startup; later configuration edits create a new version at startup as a "user modification";
- **It changes its own three layers**:
  - Only during sleep organization (D81: a persona review immediately after writing the daily diary): review real experiences from the day, have the summarizer organ propose changes, and let code rules decide whether to accept them;
  - None of the three layers requires approval (D81 supersedes D22); accepted changes take effect immediately and are auditable and reversible; all previous versions are retained (D62);
  - At most one layer may change per night; the same layer may change only once in seven days; similarity between old and new text must be at least 0.7 (D81, item 5);
  - A change must cite a verifiable experience supplied to the review. Preserve the distinction between Timeline records and inbox originals (D360, D419).
  - Default material includes the user's private conversations and eligible self records. D296 permits the maintainer to opt into diary background and explicitly allowlisted high-affinity friend DMs. Under D438 and D450, diary and reflection background can help interpret an experience. Neither counts as independent support. Require relevant primary evidence and an independent judgment for each change. Group messages and untrusted web content remain ineligible. Use confirmed reply segments and recheck the eligible inbox originals before adopting a suggestion.
  - It must not conflict with immutable personality: this is written in the prompt and cannot be checked by code, so the user can revert it if needed;
- Record every change as a timeline entry ("I changed: … because …"). The user can view history in the observatory, revert through web settings or the command line (`aureus persona --revert`), and lock a layer in `identity.toml`;
- The user's personal settings are stored in `config/identity.toml`, which is not in git; the repository contains only the template `config/identity.example.toml`.

**First introduced**: Phase 0 (configuration, single-instance lock, reading and injecting the four persona layers); Phase 2 (it adjusts its own three layers).

---

## Body `body`

**In one sentence**: Real bodily sensations.

**Responsibilities**: Energy (today's budget), fatigue (recent conversation load), stress (recent call failures and timeouts), global boredom (time since the last effective activity), and sleep (downtime and nighttime). New signals such as host utilization may be added later.

**Rules**: Calculate only from real sources; organs cannot write them; every signal must have a corresponding behavioral effect; every signal can be disabled independently.

**Details**: [04-body-signals.md](04-body-signals.md).

**First introduced**: Phase 1.

---

## Hormones `hormones`

**In one sentence**: Short-term emotions on the scale of minutes—triggered by events and fading over time, like hormones.

**Responsibilities**: The "concentrations" (0 to 1) of several short-term emotions and the cause of each trigger: who, what, and when.

**Initial version** (half-lives are initial values and configurable):

| Short-term emotion | Code name | Trigger (real event) | Decay | Behavioral effect (implemented in code) |
|---|---|---|---|---|
| Anger | `anger` | Humiliation, teasing (for example, being mocked for being AI), unfair treatment | Half-life about 10 minutes | Allows and favors questioning and rebuttal; sharper tone; temporarily stops proactively helping the offender |
| Joy | `joy` | Praise, things going better than expected, pleasant interaction | Half-life about 15 minutes | More willing to share and initiate; lighter tone |
| Hurt | `hurt` | Rejection, being ignored after reaching out, things going worse than expected | Half-life about 30 minutes | Less initiative; more restrained tone |
| Surprise | `surprise` | Outcome differs greatly from expectation (from feedback) | Half-life about 3 minutes | Raises the attention priority of this matter; favors asking follow-up questions |

**Rules**:

- **Hormone regulation runs in code.** Planner reports emotions and interactions directed at Aureus (offense, praise or rejection) alongside its proposed action. Code determines the increase and decay of each hormone.
- Every type has a cap, as does a single increase; each can be disabled independently;
- Record the reason for each trigger. It may say "I'm a little annoyed" in front of others; the planner decides whether to reveal details according to the context, without hard visibility-based trimming (D218);
- See [06-safety.md](06-safety.md) for boundaries on retaliation.

**Implementation** (D69): Concentration is the sum of each trigger after decay according to its half-life. On restart, recompute it from `hormone_triggered` timeline records. Code tracks retaliation and ignoring behavior. In 2.3 joy appeared only in the factual summary. Actions such as temporarily pausing proactive help require an action that can be paused. D338 connects surprise to real feedback gaps. Under [D476](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/cross-system-questions.md#dq36), R79 uses the direction of each surprise for expression and retains its magnitude for attention.

**Empathy `empathy`** (a source of hormone triggers; design in D44 of [10-decisions.md](10-decisions.md)): When another person or animal feels an emotion, it experiences the same emotion too; empathy is stronger toward those it likes more.

- **Emotional assessment** accompanies the Planner decision on eligible incoming messages. It identifies the sender or a person or animal mentioned in the message, the emotion, its intensity and the confidence of the assessment.
- **Who determines concentration**: Code checks the sequence number and subject of new messages, and treats empathy as a temporary hormone and mood amount rather than writing it into the ordinary stimulus baseline. It considers only sources among the most recent `working_memory_retain` experiences and decays them normally; for the same subject from the same sender, only the latest source counts. When a source leaves focus, only its corresponding temporary amount is removed; other stimuli are not reset;
- **Affinity adjustment**: Increase = base amount × intensity × confidence × affinity factor; affinity factor = lower bound + (1 − lower bound) × affinity. Affinity comes from the relationship impression in `people`; higher affinity means a larger factor. Even at very low affinity the factor is not below 0, so it does not become schadenfreude;
- **Caps**: A single increase has a cap; repeated triggers for the same subject within a short period have diminishing effects, so repeated messages cannot manufacture emotions;
- **Timing** follows [D400](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#one-round-planning-and-judgment). Heartbeat checks the source before applying the assessment. Planner and Replier keep the state snapshot taken at the start of the turn. Later turns can use the change. A missing or malformed assessment leaves the proposed action intact.
- Anger caused by empathy is anger on someone else's behalf; it does not count as an offense by the speaker and does not trigger retaliation;
- Empathy is recorded separately as a private `empathy` timeline event, including the source message, subject, affinity, and increase. On restart, recompute it only from retained, readable chat originals with a known store (D436). Keep old empathetic `hormone_triggered` records outside the baseline. Disabling empathy prevents accumulation. Working memory remains active under D456.

**Relationship with mood**: Hormones are fluctuations over minutes; mood is an overall tone over hours to days. The accumulation of hormonal fluctuations during the day gradually affects mood.

**First introduced**: Phase 2.

---

## Mood `mood`

**In one sentence**: Overall tone on the scale of hours to days.

**Responsibilities**: A slow-changing positive or negative mood determined by accumulated hormones, action outcomes, and bodily state, along with explainable reasons for changes.

**Sources**:

- Accumulated hormones: more joy improves mood; more anger and hurt worsen it;
- Action outcomes (from feedback);
- Bodily state (high stress lowers mood).

**Rules**: Has a baseline and decays toward it; single changes are capped; organs cannot set mood directly; it must always be able to explain the reason for its mood.

**Behavioral effects**: When mood is low, it is more cautious (asks the user about more things) and initiates fewer interruptions; when mood is high, it is more willing to share and explore.

**Implementation** (D73): In 2.6, mood is a single positive/negative variable (add arousal and similar variables only when they can affect behavior); accumulate hormone triggers and feedback outcomes with a 6-hour half-life, then subtract current stress; do not create a new table. D439 retains earlier mood effects after a switch is disabled and restores eight half-lives without a row limit. When mood falls below the caution threshold, add the caution and its reason to the context and provide `cautious` for use by autonomous behavior in 2.8 and approvals in 2.10.

**First introduced**: Phase 2.

---

## Timeline `timeline`

The timeline preserves significant events in append order, including action outcomes, observed Qzone material and local channel records.

Keep original QQ chat messages in the inbox under D360. Refer to the source store and record ID together. The timeline also supports diary production and the separate audit trail. Action time, observation time and publication time can differ.

**Rules**:

- Append only; never edit or delete. Corrections are also appended as new records;
- Each record has a continuous sequence number, making forks detectable;
- Each record identifies "who did it" (me, a person, or an external system) and its **visibility** (who may know about it);
- Record a "time rewind" event when restoring from a snapshot;
- Support retrieving one record by sequence number and exact JSON-type-and-value queries on top-level metadata scalars; filter before applying the result limit (D78).

An audit entry establishes what was recorded. An action receipt determines which outcome it supports. Attention and memory each select eligible material independently. Under D500 the model may recall validated action details and their outcomes. A raw audit body cannot establish an outcome or restore a cleared source.

**First introduced**: Phase 0; diary in Phase 2.

---

## Memory `memory`

The [four time scales](02-architecture.md#memory-across-four-time-scales) span several subsystems. Heartbeat supplies the current scene. Attention selects recent originals and organizes the rolling summary. Memory owns long-term indexing, evidence, correction and recall. People owns identity links, profiles and relationships.

| Long-term material | Save and organize | Read |
|---|---|---|
| Local experience | Incrementally index eligible diary entries, interest changes, agenda creation and successful exploration from the timeline. Keep progress and indexed rows in one transaction | Read effective text through the local search and resource directory with source rechecks, edits and exclusions |
| Imported knowledge | Keep historical paragraphs, episodes, facts, relations and source keys. Batch consolidation can merge candidates and extract supported preferences and facts | Combine eligible text, compatible vectors and graph results under active versions and maintenance rules |
| Conversation knowledge | Read authorized original QQ and verified Web windows independently of selection. Commit accepted summary deltas, grounded facts and cursor progress. Explicit corrections supersede supported earlier claims | Recheck supporting facts for paragraphs, identity and current profile evidence. Preserve the distinction between shared events and personal claims |
| [Personal episodes](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md#4-long-term-memory-and-independence-of-evidence) | Link directed Qzone comments, confirmed interactions and completed commitments to the original event ID. A successful exploration reuses the finding entry. Indexing honors the marker recorded at acquisition | `MemoryIndex.search(kind="lived")` limits retrieval to local encounters by topic or time. Confirmed actions and the facts mentioned in them have independent evidence and maintenance |

**Backend**: Aureus's memory subsystem manages original data in local SQLite, full-text indexes, and vector indexes. A_Memorix is a source for data migration, and some retrieval algorithms have been ported; the runtime does not connect to the A_Memorix service.

**Rules**:

- Under [D444–D446](10-decisions.md), later permission changes preserve acquired memories. Stopping consolidation or extraction leaves valid acquired material eligible for retrieval. Conversation mute governs automatic replies. Admitted experience can still inform reflection directly and through summaries. Keep checks on new access, corrections and withdrawal.
- D447 allows automatic exact deduplication while keeping different meanings and use cases intact. D451 groups interchangeable expressions by use and samples one valid member per selected group. Preserve the variants for later turns. See [R27](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R27.md) and [R28](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R28.md).
- Every memory is traceable to its source record in the inbox, timeline or imported knowledge.
- Distinguish "experienced firsthand," "reported by someone else," and "inferred by me"; inferences are not treated as facts;
- Under D89, Aureus shares one memory store. A single retrieval can associate experiences involving the same person or event on any channel; records preserve the original speaker, time, and evidence. The current conversation address is held by the channel, and outgoing messages pass through the safety gateway.

[3.276](tasks/3.276.md) defines the approved V2 increments. D516 replaces the daytime interval and failed-window handling at M2. M3–M4 add independent confirmed-reply facts and evidence groups. M5–M6 add local topic retrieval and share only actually dispatched, applicable facts with the Replyer under D517. M7–M8 extend derived episodes, profiles and confirmed history processing. The following describes the current processing rules.

Under [D401](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md), original platform messages live in the inbox. Trace derived memories to their current source records. Automatic recall has a separate allowance from working memory and jargon. D516 permits one eligible batch per idle check at night. By day or with sleep off, ordinary batches wait at least 60 seconds by default after a successful daytime commit. A full chat window needs 36 messages by default. A shorter one needs a quiet hour. Reservations advance scanning independently of the first unresolved window. A failed stage pauses after two automatic attempts by default. Pre-upgrade backlog remains dormant until confirmed. Image descriptions are context for human evidence. Archived pictures remain discoverable while indexing is incomplete. Online language learning verifies original evidence before inference, publication and use.

D516 validates the statements, paragraphs and relationships in each conversation proposal against local originals. It commits independent successes and holds invalid groups for review. A confirmed reply and a later summary can support the same fact without counting an original twice. An [optional comparison](handbook/backend.md#conversation-work) can propose reuse for equivalent observations. Corrections are ordered by original time. An unresolved conflicting claim is unavailable for current recall until its evidence changes or the conflict is resolved.

A plain statement can trigger a local topic search before planning. The [topic and impression paths](handbook/backend.md#conversation-work) use verified originals. A cached impression is only a search aid. [Explicit search](handbook/behavior.md#planner-tools) can constrain the person and local dates without changing the existing shared tool budget.

[D517](10-decisions.md#d517--share-verified-automatic-facts-with-the-replyer-2026-12-25) lets the Replyer see up to two relevant facts already sent in full to the main Planner. Recheck the final recipient, subject and topic before fitting within the original automatic allowance. The switch restores Planner-only exposure when off. A second display earns no further reinforcement.

Under D518, [conversation reports](handbook/backend.md#conversation-work) preserve dated statements and their evidence separately from current claims and firsthand experiences. The episode worker can group verified observations in idle time. The model selects positions only. The Memory subsystem validates and reconstructs each report. Use `query_memory` with `kind="episode"` for these accounts and imported experiences or `kind="lived"` for firsthand encounters and action receipts.

[Historical processing](handbook/backend.md#conversation-work) covers only confirmed originals at or before each upgrade boundary. A read-only selection expires and cannot start work on its own. Unselected holes do not block new sources. Operator confirmation enables one reviewed set of windows, subject to current grants and the same dispatch and settlement limits as new summaries. Restart pauses the remaining work. Cancelling a job does not remove accepted facts.

[D490](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-recall-working-memory.md) distinguishes QQ withdrawal from clearing memory. Existing curated messages and rolling summaries survive a withdrawal. Live history, reply targets and evidence for new learning still require a visible original. Explicit cleanup and the maintainer's clear commands retain their effects.

Automatic recall and `query_memory` share evidence checks while retaining separate budgets. `read_platform_history` reads authorized chat originals. Only the portions actually shown to the main Planner earn recall reinforcement, once per source per turn. Time decay lowers ranking. Permanent removal uses explicit exclusions to prevent index replay. A rolling summary, tool audit or inner monologue cannot enter the live index as standalone knowledge. See [source and recall contracts](handbook/backend.md#state-and-source-records).

**First introduced**: Phase 2 provides the memory interface and timeline full-text search; Phase 3 adds historical-data migration, source evidence, and retrieval, still exposed through the same subsystem interface.

---

## People `people`

**In one sentence**: One record for each person it knows, regardless of which platform they use.

**Responsibilities**: Person records; mapping platform accounts to people; relationship impressions; user identity.

D448 withholds affected automatic profiles from current context while superseded evidence is being replaced. Preserve human overrides, history and rollback. D449 permits relevant, recent and supported observations about other people as context for tone. These observations do not update personal affinity or proactive contact priorities.

**Details**: [05-people.md](05-people.md).

**First introduced**: Phase 1 creates records by account; Phase 3 links identities across platforms.

---

## Skills `skills`

**In one sentence**: Methods it has learned for doing things.

**Responsibilities**: Store, find, and record the use and success rates of skills.

**Format**: The industry-standard Skill format: one directory containing an `SKILL.md` guide (when and how to use it), optionally with scripts. This lets other agents use skills it writes and lets it use skills written by others (after review).

**Rules**: Each skill records its source (self-summarized, user-provided, or external) and actual success rate (from feedback); new skills require approval according to the self-evolution level; see [06-safety.md](06-safety.md).

**First introduced**: Phase 5.

---

## Heartbeat `heartbeat`

**Interaction context ownership (D500, [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md)).** Heartbeat assembles the [shared interaction context](02-architecture.md#shared-interaction-context). Attention supplies a frozen selection, rolling text and distinct reflection. Memory and People supply relevant, attributed evidence. Navigation and the platform own current page data. Planning owns the legal reply set and requested action. The channel rechecks the exact target before execution. The organ renders the fitted input and reports any attempted dispatch. Renderers never write memory or grant permissions.

**Round 6** · [R71](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R71.md) preserves judgment for due explicit reminders under fatigue. [R77](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R77.md) routes eligible early motives through the unified lobby. Both retain normal permission and receipt rules.

**In one sentence**: Persistent main loop.

**Responsibilities**: Set the cadence (beat immediately on new perception, otherwise on a timer); drive other subsystems in order; choose what to do when idle. See Section 3 of [02-architecture.md](02-architecture.md) for the flow.

**Rules**:

- The heartbeat itself is ordinary code and costs no tokens;
- It must not be blocked by slow operations; all slow operations run asynchronously;
- During an emergency stop, the heartbeat continues to record but executes no actions;
- Platform sessions remain resident starting at entry, with a default sliding window of 5 minutes. New messages in the same session, successfully queued or delivered replies, and explicit planner requests all reset the timer. The window expires only when there is no thinking task and all segments have been sent; it can then select another session immediately without waiting another 5 minutes. Only an account verified by the channel and still bound as the user can preempt it; an emergency stop, loss of authorization, or disabled route ends residency immediately (D148, D149).

See D41 in [10-decisions.md](10-decisions.md) for details on cadence, background thinking, cognitive broadcasts, downtime, and shutdown.

**First introduced**: Phase 0.

---

## Attention `attention`

**In one sentence**: What to focus on now.

**Responsibilities**:

- **Inbox**. Choose pending items through the existing inbox readers. Keep unread, heard, viewed and selected states distinct.
- **Priority**: User > active task > close contacts > group chat > its own agenda > idle exploration;
- **Context assembly**: Before calling an organ, inject the persona according to the rules, select material from the unified memory store based on the current person and topic, control length, and preserve sources (D89).
- **Recent experience**. [FocusMemory](../aureus/attention/focus_memory.py) reads chat and Qzone originals, verified outcomes, safe activity, the rolling summary and eligible reflection into one snapshot. Its idle compactor archives complete older groups with the final summary. Ordinary `WorkingMemory` retains local boundaries and evidence duties under D456. [D499](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md) keeps reflection separate from the rolling text and preserves the distinction between an attempt and a confirmed action.

**Rules**:

- Deeply process only one matter at a time. Queue other matters or briefly acknowledge them first—but only if it really is busy;
- Delegate long-running work so it does not occupy primary attention;
- Priority rules are implemented in code, and every selection is explainable;
- The planner may decide to leave after the current turn; queued message segments are sent first, and no further batches are started for the old session. When another session receives an @, name mention, or specially cared-about message, queue it in arrival order at the same priority and tell the current planner the names and counts for authorized sessions plus activity in this session during the last 5 minutes; do not include original text or sender account IDs and do not truncate ongoing thought. Explicitly named and unnamed special-care messages are shown separately; count a message only once. Pure quotes of old replies still follow the existing wake-up rules (D147, D148, D149). The timeline and observatory show the window cutoff and current-turn summary captured at batch opening;
- `[heartbeat] inbox_residence_seconds = 0` disables automatic expiry; entry and exit remain planner decisions. `mention_pull_enabled = false` disables summaries and yields to other priority messages only when the current session is idle and delivery has finished. Neither switch restores forced preemption for special-care messages. Residency lasts only for the current run and is not restored after restart.

**First introduced**: Phase 1 (simple version).

---

## Agenda `agenda`

**In one sentence**: Its own plans.

**Responsibilities**: Things the user asked it to do, things it promised others, and things it wants to do itself (small projects, discoveries to share, interest exploration), together with their respective timing.

**Rules**: Every item records its source (who requested it and why); commitments must either be fulfilled or have their reason explained; the heartbeat reminds it about due items.

**Implementation** (D74): When replying, the planner also proposes "what was promised and when" and "what was completed or abandoned." Code validates this and writes it to `agenda_items`; after an item is due, the context includes it the next time it talks to that person; completion, abandonment (with a reason), and expiration are recorded as outcomes in the `commitment_kept` feedback category. Advancing its own agenda and proactively reminding others are autonomous behaviors in 2.8 (`[initiative]`, disabled by default).

**Interests and findings** (D79): The `interests` table stores its interests (starting interests written by the user in `identity.toml`, plus those it adds, removes, or changes according to rules based on chats with the user), append-only, with every change recorded; the `findings` table stores one useful discovery from interest-driven exploration. It may cite one as an additional reason for proactive contact, and marks it as shared afterward.

**First introduced**: Phase 2.

---

## Organs `organs`

**In one sentence**: Unified entry point for all large-model calls.

**Initial design.** The table records the early roles and suggested tiers. For current names and supported bindings see the [organ registry](../aureus/organs/topology.py) and [model routes](15-model-management.md#model-kinds-and-routes). Phase 3 uses `vlm` for image descriptions. The Planner and Replyer can also receive selected images directly on a route with `vision = true`.

| Organ | Responsibility | Persona injected | Model tier |
|---|---|---|---|
| Planner `planner` | Choose an action and report emotions and directed interactions on eligible incoming turns | All four layers | Better model |
| Replyer `replyer` | Turn the planner's intent into human-like language, including messages it initiates (inspired by MaiBot's Replyer) | Immutable personality, mutable personality, expression style | Model with strong Chinese and natural expression |
| Judge `judge` | Check session notes, expression quality and persona changes independently | Depends on the review task | Inexpensive or local model |
| Summarizer `summarizer` | Write diaries, distill memories, organize impressions, and propose persona changes | Immutable personality, mutable personality | Inexpensive model, batched at night |
| Vision `vision` | Inspect screenshots and images (Phase 4) | Immutable personality, mutable personality | Vision model, preferably local, with strict rate limits |

**Rules**:

- Organs do not store or write state; they return structured suggestions only;
- Record every call (tokens, cost, duration); the ledger is the source for the body's "energy";
- Automatically select a tier based on energy: expensive, inexpensive, or local;
- Report timeouts and failures and count them toward "stress."

**First introduced**: Phase 0 has one organ that handles both planning and replies, with all four persona layers injected; Phase 1 splits it into planner and replyer; the judge is added in Phase 2 together with its user (hormones and empathy) (D53). Phase 1, step 1.6 has split planner and replyer: normal tier plans first and then replies, while lower tiers combine them in one call (D59).

---

## Actions `actions`

**In one sentence**: Turn decisions into real actions.

**Responsibilities**:

- Send messages (through channels);
- Call tools: web search, read web pages, read and write its own files;
- Operate a computer (Phase 4);
- Delegate work to other agents (Phase 5): assign, track, accept, and report.

**Rules**:

- All actions pass safety checks first;
- Record all actions and outcomes on the timeline;
- Prefer interfaces or command lines over graphical interfaces when available;
- Verify delegated work; "someone else says it is done" does not mean it is done.

**First introduced**: Phase 0 sends messages; Phase 2, step 2.8b adds read-only web access (search interface and page reading, D79); expanded in Phases 4–5.

---

## Feedback `feedback`

**In one sentence**: Record expectations before acting, compare with the outcome afterward, and learn from the gap.

**Responsibilities**: Record expectations for actions; collect outcomes; compare discrepancies; use them to update confidence (actual success rates for each kind of activity), hormones, mood, skill success rates, and impressions of people.

**Rules**:

- If it acts without recording an expectation, record it as an "impulse";
- If the outcome is unclear, mark it "unknown"; do not guess that it succeeded;
- When it says "I'm 80% confident," that number must come from its actual historical success rate.

**First introduced**: Phase 2.

---

## Channels `channels`

**In one sentence**: Ways to interact with the outside world. Platforms are only channels, not home.

**Plan**:

| Channel | Purpose | Phase | Notes |
|---|---|---|---|
| Terminal `terminal` | Development and debugging, and the most basic conversation | Phase 0 | Entirely under our control |
| Web `web` | The user's primary channel, also usable on a phone; includes a persona settings page | Phase 1 | Entirely under our control and unrestricted by any platform |
| QQ `qq` | Group and private conversations | Phase 3 | [QQChannel](../aureus/channels/qq.py) connects to a OneBot v11 forward WebSocket bridge |
| WeChat ClawBot `wechat` | WeChat private chat | Later | Private chat only; refer to MaiBot's built-in adapter |
| Game `game` | Play Minecraft together | Phase 6 | Use the game interface; do not read the screen |

**Rules**:

- Channels only translate: turn platform messages into unified "perception" and send outgoing messages in platform-specific formats;
- They do not decide or store long-term state; disconnection of any channel does not affect the core;
- Every perception includes a platform account ID and trust level;
- Handle platform-specific conventions (when to speak in group chat, quoting, emojis) within the channel.

**First introduced**: Phase 0 terminal; Phase 1 web; Phase 3 QQ.

### QQ connection and account checks

Aureus opens the connection as the client. The [2026-11-22 deployment baseline](13-references-and-migration.md#25-phase-3-target-deployment-baseline-2026-11-22) records SnowLuma 2.1.1 and snowluma-adapter 1.1.8 as the [protocol reference](../THIRD_PARTY.md#protocol-reference).

[D3, D89 and D93](decisions-archive-d1-d200.md) document distinct decisions. D3 called for the official QQ bot interface only. D89 prioritized migration from the deployed MaiBot instance. D93 authorized the initial test bot for one designated group and the maintainer's ordinary private chat. [D511](10-decisions.md#d511--qualify-individual-onebot-bridges-2026-12-25) extends D3 to individually verified bridge releases. Check the [compatibility list](#qq-bridge-compatibility) when selecting a deployment.

- QQ defaults to disabled. To enable it, set `enabled = true`, the bridge `endpoint` and the bot's numeric `account_id` as a string under `[qq]` in `<data root>/config/aureus.toml`. Use `ws` only for `127.0.0.1`, `localhost` or `::1`. Use `wss` elsewhere. Keep credentials, queries and fragments out of the URL. These deployment fields require a file edit and restart. [Validation](../aureus/common/config_platform.py) · [QQ settings](handbook/config.md#qq)
- For token authentication, set the file-only `token_key` to an `AUREUS_KEY_` name. An empty name selects an unauthenticated handshake. A configured name must resolve at startup. Each connection reads the effective value again for the Bearer header and `access_token` query parameter. A web key rotation can take effect on reconnect. Changing the configured name requires restart. [Runtime wiring](../aureus/core/runtime.py) · [Activation receipts](15-model-management.md#saving-and-activation)
- On every connection, the [transport](../aureus/channels/onebot_transport.py) checks the `user_id` returned by `get_login_info` against `account_id` before dispatching events or making the socket available for sends. On a mismatch, status reports `connected=false` and `last_error=account_mismatch`. The client waits `reconnect_seconds` and verifies the account again. Check [GET /api/qq/status](handbook/http.md#qq) for the running connection. [Binding a person's QQ account](13-references-and-migration.md#26-qq-channel-and-web-access) is a separate verification.
- D136 made `allowed_group_id` optional. Omitting it allows group chats, ordinary private chats and temporary private chats through this filter. A quoted group ID restricts receipt and sending to that group, its temporary chats ([D340](decisions-archive-d301-d400.md#d340--32033204-planner-simulated-platform-frontend-ui-lobby-view-session-navigation-and-human-native-platform-actions-2026-12-07)) and ordinary private chats with a bound owner. The bot account must match. With a test group configured, the source group must match it too, excluding ordinary private chats. [Route checks](../aureus/channels/qq_native.py)

#### QQ bridge compatibility

The supported release list is currently empty. Aureus implements OneBot v11 over a forward WebSocket. The table separates client tests from deployment evidence. Support applies only to the build, platform and features verified together. The client accepts configured endpoints without consulting this table.

| Evidence level and exact release | Platform and mode | Verification date and Aureus revision | Login and reconnect | Private, group and temporary sessions | Limits and redacted evidence |
|---|---|---|---|---|---|
| Protocol simulation · local OneBot v11 test server | Windows, loopback forward WebSocket | 2026-12-25 · [R149 replay on 2baa5da4e](tasks/round15.md#integrated-checks) | Initial account check, mismatch, disconnect and fresh check | Owner private messages and group traffic, temporary sessions restricted by source group | Synthetic messages only. [Transport](../tests/channels/test_onebot_transport.py) · [Route scope](../tests/channels/test_qq_components.py) · [Runtime](../tests/channels/test_qq_runtime.py) |
| Unverified bridge · SnowLuma 2.1.1 with snowluma-adapter 1.1.8 as a reference | Historical local WebSocket deployment, platform for qualification pending | 2026-11-22 reference inventory. Aureus build and verification date pending | Deployment login and reconnect evidence pending | Historical group and ordinary private traffic. Temporary-session qualification pending. All three require build-specific evidence | Local modifications possible. [Migration baseline](13-references-and-migration.md#25-phase-3-target-deployment-baseline-2026-11-22) · [Protocol provenance](../THIRD_PARTY.md#protocol-reference) |

For each supported release, attach a redacted deployment record with the fields above. Identify the tested action subset, account mismatch behavior, platform restrictions and any unsupported routes. Omit accounts, conversation text, endpoints and credentials. Verification of chat delivery covers only the actions exercised. Qzone and extended media operations depend on the bridge's specific actions. Recheck the matrix for each new release.

### Web management settings

[Task 2.12](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/2.12.md) records the original 2.12b contract (D84). See [Model Management](15-model-management.md) for D86, D87 and D98 and the [HTTP reference](handbook/http.md) for current operations. The configuration version and `web.enabled`, `web.allow_remote` and `web.port` are read-only in the editor.

| Console operation | When the change takes effect |
|---|---|
| Save models or organ bindings | A live model runtime switches after a successful write. In-flight calls keep their routes. An offline change takes effect on startup. Sensitive provider edits require the current page's origin. |
| Change a vault entry | A local write with password confirmation refreshes the attached resolver. QQ uses a changed credential at the next handshake. |
| Edit or restore runtime settings | The editor saves overrides or removes them for reset. [Memo capacity](handbook/frontend.md#authorization-and-reset) applies immediately to the running store. Confirm the exact removal list before lowering it. Restart to apply differences shown in `GET /api/config` under `pending_runtime`. File-only connection settings are outside this comparison. |

The write receipt describes that operation. [GET /api/overview](handbook/http.md#overview) reports the combined restart status across pending runtime fields and changes saved without a live model runtime or resolver.

---

## Safety `safety`

**In one sentence**: Permissions, approvals, audit, and emergency stop spanning all layers.

**Details**: [06-safety.md](06-safety.md).

**First introduced**: Built progressively—budget limits in Phase 0, permission levels and emergency stop in Phase 1, approval workflows in Phase 2, and the complete version in Phase 4.

---

## Observatory `monitor` (tool)

**Inspection boundary.** [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#6-monitor-and-http-contract) separates the last attempted main Planner input, the current page and live memory. Capture resolved parts at dispatch. The authenticated console can inspect and copy the complete text and inspect matching media. Reading the monitor must never trigger recall, reinforce a memory or persist private requests.

**In one sentence**: Let the user see inside at any time.

**Contents**: Curves for bodily signals, hormones, and mood; current focus and inbox; timeline; today's costs; historical persona versions; pending approvals. The observatory is read-only and does not change any state.

**First introduced**: Command line in Phase 0; web version in Phase 1 (Streamlit, read-only database access).

**Phase 1 implementation** (D64): The observatory is a separate process that reads the database through a read-only SQLite connection and does not acquire the single-instance lock, so it can run alongside `aureus chat`; it binds only to the local machine and has no login. Bodily-signal charts come from the `body_samples` table, periodically written by the body subsystem; focus and inbox count are stored in the same table (only the inbox count is stored, not message content). Hormone and mood charts, pending approvals, and similar items are added after their subsystems are implemented (Phase 2).

---

## Lab `lab` (tool)

**In one sentence**: Run reproducible on/off comparison experiments.

**Contents**: Accelerated clock; fake organs; simulated users (speak from scripts or be played by an inexpensive model); simulated tasks (with known success rates); experiment scripts—one command runs an experiment and outputs metrics and charts.

**Rules**: Save the experiment configuration, random seed, and results together; the same configuration must reproduce the same outcome.

**Details**: Sections 6 and 7 of [12-kernel.md](12-kernel.md).

**First introduced**: Phase 0 establishes the clock and fake organs; Phase 2 adds simulated users, simulated tasks, and experiment scripts.
