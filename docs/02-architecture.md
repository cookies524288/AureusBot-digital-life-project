# 02 · Overall Architecture

> This document describes the parts that make up AureusBot, how they work together, and how it runs on your computer.

---

## 1. Overview

The diagrams show the design across phases. For implemented features follow the [developer handbook](handbook/README.md). The [roadmap](08-roadmap.md) tracks delivery. Pinned task links preserve design and acceptance evidence at the reviewed revisions. The [task register](tasks/README.md) lists current work and archived records.

```text
Outside world: user, online contacts, platforms, internet, other agents
      │ messages, events                   ▲ messages, actions
      ▼                                    │
  channels                              actions
      │ perception                         ▲ decisions that passed safety checks
      ▼                                    │
  Core (only one, running continuously)
  │
  │  heartbeat → attention → organs → decision → feedback
  │
  │  State: identity · body · hormones · mood · agenda
  │  Experience: timeline · memory · people · skills
  │
  Safety applies across every layer: permissions · approvals · audit · budget limits · emergency stop
```

In one sentence: **Everything from the outside world first passes through a channel and becomes "perception," entering the core; the core decides what to do at its own pace, and the action layer executes after safety checks; the outcome returns to the core as new perception.**

---

## 2. Four Subsystem Groups

| Group | Subsystems | Purpose |
|---|---|---|
| Who am I | Identity, body, hormones, mood | Who it is and who it wants to become; its bodily state; its current emotions and overall mood |
| My experiences | Timeline, memory, people, skills | What happened, what it remembers, whom it knows, and what it can do |
| How I think and act | Heartbeat, attention, agenda, organs, actions, feedback | When and what to think, how to act, and what to learn afterward |
| Me and the world | Channels, safety | How it interacts with the outside world and maintains boundaries |

See [03-subsystems.md](03-subsystems.md) for each subsystem's responsibilities.

---

## 3. Heartbeat: The Main Loop

The [heartbeat](../aureus/heartbeat/main_loop.py) runs continuously. These steps describe its responsibilities across beats. Planning, delivery and feedback can finish on different beats.

| Step | What it does | Does it cost money? |
|---|---|---|
| 1. Measure the body | Update bodily signals: read the ledger, load, failure records, and clock | No, pure code |
| 2. Receive perception | Original platform chat is written to the inbox; major experiences such as action outcomes and agenda events are appended to the timeline (D360) | No |
| 3. Set focus | Attention selects the most important item to handle now according to rules | No |
| 4. Think | Assemble context and call the planner for suggestions: whether to act, what to do, and what outcome to expect; when speech is needed, the replyer then puts it into human-like words | Yes, only when needed |
| 5. Pass security checks | Check permissions, budget, and risk level; ask the user when necessary | No |
| 6. Act | The action layer executes, and the outcome returns as new perception at step 2 | Depends on the action |
| 7. Compare outcomes | Feedback compares expectations with observed results. The outcome can affect confidence, hormones and mood | Occasionally (when judgment is needed) |
| 8. When idle | Choose to rest, organize, advance the agenda, or talk to someone according to bodily state | Depends |

The loop responds to wake-ups and scheduled work. A timer can trigger a review even without a new message. See [scheduling and delivery](handbook/behavior.md#incoming-messages-and-delivery).

**The heartbeat itself is ordinary code and costs no tokens. Organs are called only when thought is needed.** This is key to controlling costs.

---

## 4. The Journey of a Message

For example, the user says on the web interface, "I was rejected after an interview today."

1. **Channel**: The web channel turns it into a piece of "perception": its source is the web, the account is the user, its trust level is high, and its visibility is "user private chat."
2. **Source record**. Store the original through its channel owner. QQ uses inbox originals. A verified local Web statement can be backed by a timeline message. Keep the source kind with every identifier (D360).
3. **Attention**: The user's message has the highest priority and becomes the current focus. If it is doing something lower-priority, that task is paused and queued.
4. **Assemble context**. Combine identity, current state, the speaker, current input, retained experiences, rolling context and relevant long-term evidence such as last week's interview preparation. Preserve the original attribution, the question and required evidence through request fitting (D432, D454, D489).
5. **Planner**: Suggest an intent to comfort the user and ask for details; expect that the user may share more; no other action is needed.
6. **Replyer**: Express the intent in human-like language according to the expression style: conversational, short sentences, perhaps sent as two messages.
7. **Safety check**: Pass. **Action**: Send through the web channel.
8. **Feedback**. Record confirmed delivery separately from a proposed reply. A later reaction may affect feedback. A selected statement can enter recent memory. Eligible evidence can support a future fact or an agreed follow-up through its own subsystem.

---

## 5. When Nobody Contacts It

This sketch illustrates possible idle choices. The [behavior handbook](handbook/behavior.md#behavioral-regulation) describes the checks for each activity.

```text
Idle
 ├─ Low energy?                              → Rest; do not initiate anything that costs money
 ├─ Idle with eligible experience?          → Reflect or consolidate within limits. Keep diary writing in its scheduled window.
 ├─ Is something in the agenda due?          → Do it
 ├─ Is the timing right, with someone to contact and something to say? → Reach out proactively
 └─ None of the above                        → Explore a little based on interests (research, read an article); add anything useful to the agenda
```

Rules determine whether the "timing is right": it is not during the user's rest period, and the daily proactive-contact limit has not been exceeded. If the "user state" signal is enabled later, it will also avoid contacting the user while they are gaming. All autonomous behavior is constrained by energy and frequency limits.

---

## 6. Time Scales

| Scale | Duration | Activities |
|---|---|---|
| Reaction | Seconds | Reply to messages, execute actions |
| Emotional fluctuation | Minutes | Events trigger hormones, which then gradually decay according to their half-lives |
| Daily life | Minutes to hours | Advance the agenda, socialize proactively, explore |
| Organization | Idle periods and scheduled windows | Index committed records incrementally. Compress older selections at eligible idle beats. Consolidate one eligible batch at a time under [D516](tasks/3.276.md#m2), with a persistent daytime interval. Reflection has its own conditions under D442. Diary writing retains its schedule |
| Growth | Weeks to months | Weekly and monthly reviews; build skills, change relationships, and change what it knows about its strengths |

### Memory across four time scales

Aureus shares one history of experience across conversations. [Long-term memory V2](tasks/3.276.md) retains the four time scales and the same source owners. Its approved design separates confirmed-reply facts from summary windows, then traces the selected evidence through both fitted requests. Each time scale answers a different question. [D499](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md) models selective attention, limited recent capacity, idle compression and recall by association. The same source can contribute to more than one time scale.

| Time scale | Question | What the system uses | What it preserves |
|---|---|---|---|
| Instantaneous | What can I perceive or act on now? | Current viewport, heard messages, available attachments and tool results | The live scene determines legal targets. The authenticated dispatch snapshot records what reached the Planner independently of later page changes |
| Short-term | What did I just see, say or do? | Selected conversations, Qzone observations and settled actions with a bounded continuation of recent activity | Actor, time, source and outcome. Up to five new originals from one thread and visit share a slot. The default window has 50 groups with the newest 20 protected |
| Mid-term | What has been happening recently? | One rolling summary updated during idle time from older groups, including actions in quiet periods | Compressed context with archived source references. Reflection remains a separately checked interpretation |
| Long-term | What can a later cue bring back? | Local episodes, imported knowledge, supported conversation facts and paragraphs, profiles and relationships | Search by topic or retrieve personal episodes by local calendar day. Corrections can replace a claim while preserving what happened |

```text
Current scene ── attention ──▶ recent experiences ── idle compression ──▶ rolling summary
      │                              ▲
      └── topic, person or time ─────┼─────────────────────▶ recall
                                     │                         ▲
Originals and receipts ───────────────┘                         │
      ├── verified encounters ──▶ long-term episodes ──────────┤
      └── eligible statements ──▶ knowledge and corrections ───┘

Current input + recent experiences + rolling summary + recalled evidence
      └── fitted request ──▶ decision ──▶ confirmed outcome ──▶ new source record
```

A fact can come from an eligible statement that never attracted attention. A rolling summary cannot certify its own content. The evidence for a like is a confirmed receipt. The evidence for what a post said is the observed post. A recalled intention supplies no authority to act.

Capacity pressure reduces access to exact wording. A topic or time cue can restore detail from an eligible original. Time reduces retrieval rank, and actual exposure in the main Planner can reinforce a source. The underlying record survives ordinary forgetting. Distinguish that process from explicit clearing, source cleanup and permanent removal. See the [lifecycle matrix](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md#6-lifecycle-and-concurrency) and [subsystem boundaries](03-subsystems.md#memory-memory).

### Shared interaction context

[D500](decisions-archive-d401-d500.md#d500--unify-interaction-context-and-dispatch-inspection-2026-12-22) defines how the Planner and Replyer read the four time scales above. See the [implementation and offline evidence](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md).

The system needs to distinguish a remembered remark from a message on screen, a current intention from a confirmed action and a personal interpretation from an observed fact. Keep the information that changes least near the beginning. Place the immediate scene and decision together near the end. This reading order leaves the storage and learning paths unchanged.

| Order | Question | Source and meaning |
|---|---|---|
| 1 | Who am I and what is my role? | Identity, persona and stable role instructions. Contact-specific notices use the separate system suffix. |
| 2 | What do I remember? | Mid-term rolling text and separate reflection, then short-term selections, actions and activity, then relevant long-term evidence, people and language references. Recall changes with the cue. |
| 3 | How am I now? | Clock, body, mood, attention, interests and current schedule, using only available signals. |
| 4 | What am I doing? | Autonomous thoughts, manually maintained memos, pending intent, session notes and results that still require a decision. See [D501](10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23). Unconfirmed delivery remains uncertain. |
| 5 | What can I see and act on? | Instantaneous perception under `【当前页面信息】`. One current location, contents, page state and applicable targets, plus any clearly identified off-page input. |
| 6 | Why act now? | Trigger and current task. The Planner chooses an action. The Replyer receives the selected target, intent and expression constraints. |

```text
Source owners                       Request assembly                    Observation
Identity, state, activity ────┐
Frozen memory and recall ─────┼─▶ ordered sections ─▶ fit and recheck ─▶ attempted Planner input
One live page and targets ────┘             ▲                   │
          ▲                                 │                   └─▶ surviving evidence only
          └──── confirmed navigation ───────┴──── next tool turn
```

Chat, the lobby, Qzone, proactive contact and timed review use the same section meanings. A platform supplies a page and its legal targets. A successful navigation replaces the current page. Earlier pages remain labelled observations in ordered tool history. A memory search leaves the page in place. The Replyer uses the final validated scene and the selected message even if it has scrolled out of view. Specialist calls retain their own input and tool limits.

Use `【短期记忆】` before `[精选消息]` under every budget. Preserve `【仅保留本轮或最近消息】` only for a reduced page and `【QQ 动作可选消息记录编号】` for eligible QQ actions. Being visible, supporting a native action and being a legal reply target are independent properties. A new platform supplies them through the [page contract](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#3-one-page-across-interactions).

The authenticated monitor separates the last attempted Planner input, the live page and current memory. The request keeps the resolved roles, instructions, persona, private material, tools and image positions. Only its submitted media remain available through temporary, access-checked references. Destination changes do not suppress acquired memory. [Disclosure and action checks](06-safety.md#shared-memory-and-disclosure) apply to what may be shared or done. See [fitting](15-model-management.md#interaction-context-fitting) and the [offline acceptance matrix](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#tests).

---

## 7. How It Runs on Your Computer

Start terminal chat with `aureus chat` or use `Aureus.exe` on Windows. Both use the [host and worker](../aureus/cli/host.py) by default. On Windows, terminal chat can attach to an existing host for the same data root. Startup options such as `--fake` apply when creating a new instance. The authenticated React console includes [Monitor](handbook/frontend.md#pages-and-routing) at `/monitor` and `/monitor/logs`. The optional `aureus monitor` command runs the separate read-only Streamlit viewer. The sandbox in this diagram belongs to the [Phase 4 plan](08-roadmap.md#phase-4--hands).

```text
Your computer (for example, a laptop with a discrete GPU)
├── Console host and worker (one active core per data root)
│   ├── Channels for terminal, Web, QQ and platform integrations
│   ├── Aureus memory in local SQLite with derived search indexes
│   └── Organs using configured cloud APIs or local models
├── React console in the browser or Windows WebView2 desktop window
├── Optional legacy Streamlit monitor with read-only database access
├── Optional local model service for embeddings or other configured tasks
└── Restricted-operation sandbox (Phase 4, D314)
    └── Windows-MCP                                  Its "hands" operate only within the personal work directory and allowlist,
                                                     with Manual / Auto / Bypass approvals; may later move to a dedicated host or VM
```

When the laptop lid is closed or the computer is shut down, it really does "sleep"—after waking, it knows how long it slept.

If you want it online 24 hours a day in the future, the core can move to an always-on small computer, while the laptop's GPU becomes an "organ that is sometimes online." This decision is still pending; see [10-decisions.md](10-decisions.md).

---

## 8. Its "Home": The Data Directory

```text
<data root>/
├── config/            Runtime settings, identity and model configuration
├── data/
│   ├── aureus.db      Inbox, timeline, selection references, knowledge and core state
│   ├── diary/         Daily Markdown entries
│   ├── memory/        Local memory assets
│   ├── media/         Archived attachments
│   └── logs/          Runtime logs
└── …                  Other data-root assets and protected settings
```

This abbreviated layout follows [the data-root specification](14-user-data.md). The source default is the project-root `aureus_home/`. Ordinary CLI commands check `--home` before `AUREUS_HOME`. Desktop startup checks `AUREUS_HOME` before the legacy `aureus-home.txt` pointer. Pass a pointer-selected directory explicitly for CLI maintenance. Back up the complete data root. The SQLite database alone omits linked assets and configuration. Keep one active worker per root. A_Memorix supplies migration data and selected algorithms. Aureus owns storage and retrieval at runtime.

---

## 9. Data-Flow Rules

```text
Channels only translate: they do not decide or store long-term state
Organs only make suggestions: they do not write state directly
State writes use their owning subsystem. Keep chat originals in their source store and append significant events to the timeline
Memory references retain the source kind, source ID, speaker and time. Each consumer checks the evidence it uses
All actions pass safety checks before execution, and their outcomes return to the timeline
The timeline is append-only: never edit or delete; corrections are appended as new records
Only the user may change identity facts and immutable personality; the other three persona layers may change according to rules, with every change recorded
Get all "what time is it now?" values from the clock object; do not read system time directly (time may be accelerated in experiments)
```

---

## 10. Experimentability

Part One requires validation experiments, so the following four capabilities are part of the architecture from Phase 0; they are not test code added afterward:

| Capability | Implementation | Purpose |
|---|---|---|
| Injectable clock | All subsystems obtain time from the same clock object | Accelerate time in experiments and run "a month" in a few hours |
| Replaceable organs | Organs use a unified interface; experiments can replace them with "fake organs" that return preset results and report virtual usage | Run experiments repeatedly at no cost |
| Mechanism switches | Every bodily signal, hormone, mood, feedback, and attention rule can be disabled independently in configuration | On/off comparisons (ablation) |
| Traceable records | Source owners retain originals, the timeline records significant events and the ledger records costs | Calculate experiment metrics directly from the database and reproduce results |

See the [kernel design](12-kernel.md#6-built-in-experiment-capabilities) for the intended experiments. [D89](08-roadmap.md#finalization--core-validation) defers the E1–E7 validation series.

---

## 11. Key Design Decisions

| Decision | Reason |
|---|---|
| Independent process, not a MaiBot plugin | A unique individual must exist above all chats |
| Platforms are only channels; the user's primary channel is a first-party web interface | Platforms can disappear at any time and impose various restrictions |
| Heartbeat is code; organs are called on demand | Keep it "always present" without spending money continuously |
| Append-only timeline with visibility metadata | The foundation of continuity and information boundaries; difficult to add afterward |
| Bodily signals are tied to real data | Nothing is decorative |
| Experiment capabilities are built in from Phase 0 | Validation experiments must be reproducible and inexpensive |
| Organs choose the transport by model and endpoint | D24 introduced protocol support. D128 and D131 added direct HTTP for eligible loopback embeddings and chat. See [runtime routes](07-tech-stack.md#11-runtime) |
| Hormones are implemented in code, not delegated to a large model | D20, "nothing is decorative" |

See [10-decisions.md](10-decisions.md) for the complete decision record.
