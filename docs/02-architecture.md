# 02 · Overall Architecture

> This document describes the parts that make up AureusBot, how they work together, and how it runs on your computer.

---

## 1. Overview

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

The heartbeat is AureusBot's main loop, running continuously. Each beat does the following:

| Step | What it does | Does it cost money? |
|---|---|---|
| 1. Measure the body | Update bodily signals: read the ledger, load, failure records, and clock | No, pure code |
| 2. Receive perception | Original platform chat is written to the inbox; major experiences such as action outcomes and agenda events are appended to the timeline (D360) | No |
| 3. Set focus | Attention selects the most important item to handle now according to rules | No |
| 4. Think | Assemble context and call the planner for suggestions: whether to act, what to do, and what outcome to expect; when speech is needed, the replyer then puts it into human-like words | Yes, only when needed |
| 5. Pass security checks | Check permissions, budget, and risk level; ask the user when necessary | No |
| 6. Act | The action layer executes, and the outcome returns as new perception at step 2 | Depends on the action |
| 7. Compare outcomes | Feedback compares expectations with results and updates confidence, hormones, mood, skills, and impressions of people | Occasionally (when judgment is needed) |
| 8. When idle | Choose to rest, organize, advance the agenda, or talk to someone according to bodily state | Depends |

Timing: when new perception arrives, immediately run another beat; otherwise, run on a timer (for example, once per minute), performing only the checks for steps 1–3 and 8.

**The heartbeat itself is ordinary code and costs no tokens. Organs are called only when thought is needed.** This is key to controlling costs.

---

## 4. The Journey of a Message

For example, the user says on the web interface, "I was rejected after an interview today."

1. **Channel**: The web channel turns it into a piece of "perception": its source is the web, the account is the user, its trust level is high, and its visibility is "user private chat."
2. **Timeline**: Append a record.
3. **Attention**: The user's message has the highest priority and becomes the current focus. If it is doing something lower-priority, that task is paused and queued.
4. **Assemble context**: Identity facts and persona, a bodily-state summary, the user's people record, relevant memories (for example, that they mentioned preparing for an interview last week), and recent timeline events. Memories and working-memory summaries remain intact and are not trimmed by visibility; visibility is only a source marker (D218).
5. **Planner**: Suggest an intent to comfort the user and ask for details; expect that the user may share more; no other action is needed.
6. **Replyer**: Express the intent in human-like language according to the expression style: conversational, short sentences, perhaps sent as two messages.
7. **Safety check**: Pass. **Action**: Send through the web channel.
8. **Feedback**: After the user replies, an evaluation organ assesses the reaction. The expectation was met, so "joy" rises slightly; append "disappointed after an interview" to the user's record; add "ask how it went in a couple of days" to the agenda.

---

## 5. When Nobody Contacts It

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
| Sleep organization | Daily | Write a diary, then review experiences and adjust the persona (D80, D81); D441 and D442 permit idle consolidation and reflection throughout the day. Memory indexes are built continuously, while people impressions and skill reviews will be defined in their respective phases |
| Growth | Weeks to months | Weekly and monthly reviews; build skills, change relationships, and change what it knows about its strengths |

---

## 7. How It Runs on Your Computer

```text
Your computer (for example, a laptop with a discrete GPU)
├── AureusBot core process (Python; only one instance)
│   ├── Channels: terminal / web / QQ and others in the future
│   ├── Memory: simple version first, later replaced by A_memorix (running as a library in the core process)
│   └── Organs: call cloud APIs or local models
├── Observatory (Streamlit, read-only database access)   Shows you its internal state
├── Local model service (Ollama, uses the GPU)           Embeddings and lightweight judgments
└── Restricted-operation sandbox (Phase 4, D314)
    └── Windows-MCP                                  Its "hands" operate only within the personal work directory and allowlist,
                                                     with Manual / Auto / Bypass approvals; may later move to a dedicated host or VM
```

When the laptop lid is closed or the computer is shut down, it really does "sleep"—after waking, it knows how long it slept.

If you want it online 24 hours a day in the future, the core can move to an always-on small computer, while the laptop's GPU becomes an "organ that is sometimes online." This decision is still pending; see [10-decisions.md](10-decisions.md).

---

## 8. Its "Home": The Data Directory

```text
data/
├── aureus.db      Core database: timeline, body records, people, agenda, feedback, ledger, audit
├── logs/          Runtime logs (text files, rotated by size; check here first when something goes wrong)
├── diary/         Daily diary (Markdown, which you can open and read directly)
├── memory/        A_memorix data
├── skills/        Skills, one directory per skill
└── snapshots/     Periodic snapshots for recovery
config/
├── identity.example.toml  Identity configuration template (in git)
├── identity.toml          User's personal settings: identity facts and four persona layers (not in git)
└── aureus.toml            Runtime configuration: models, budget, channels, etc.
secrets.vault      Encrypted secret vault (D36), not in git
secrets.key        Master key (D36), not in git
.env               Legacy plaintext secrets, lowest-priority fallback (D36), not in git
```

> The diagram above shows the contents of the **data root** (D28, D31): when run from source, it defaults to `aureus_home/` in the project root. Its location can be overridden with `--home` or `AUREUS_HOME`; see [14-user-data.md](14-user-data.md). This directory is preserved when upgrading the software and can be moved along with the project.

**`data/` is the entity itself.** Backing up `data/` backs it up; running two copies of `data/` simultaneously is prohibited. This is what "uniqueness" means in engineering terms.

---

## 9. Data-Flow Rules

```text
Channels only translate: they do not decide or store long-term state
Organs only make suggestions: they do not write state directly
State writes must use the corresponding subsystem interface and be recorded in the timeline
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
| Complete records | All state changes go into the timeline and all costs into the ledger | Calculate experiment metrics directly from the database and reproduce results |

See Section 6 of [12-kernel.md](12-kernel.md) for details.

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
| Organs support multiple protocols through litellm | D24 |
| Hormones are implemented in code, not delegated to a large model | D20, "nothing is decorative" |

See [10-decisions.md](10-decisions.md) for the complete decision record.
