# 12 · Part One: The Cognitive Kernel

> Part One builds AureusBot's cognitive kernel: first bring "it" to life as an independent, continuous, self-monitoring, feedback-driven individual.
> This document defines its positioning, scope, goals, and validation methods.

---

## 1. Positioning

- AureusBot is a long-running, continuously maintained project; the cognitive kernel in Part One is its foundation.
- The project proceeds at its own pace, without a fixed schedule; acceptance criteria determine completion.

---

## 2. Four Keywords

The kernel is called a "self-monitoring, feedback-driven, anthropomorphic cognitive kernel." Each term has a specific meaning in this project:

| Keyword | Meaning in this project | Corresponding subsystem | Theoretical basis |
|---|---|---|---|
| Cognitive kernel | A minimal cognitive system centered on persistent state and a heartbeat loop, with replaceable LLMs as organs | Core, heartbeat, organs, timeline, identity | Cognitive architectures (Soar, ACT-R, LIDA); cognitive architectures for language agents (CoALA) |
| Self-monitoring | Continuously measure actual runtime state—cost, load, failures, time, and action outcomes—to form internal state | Body, feedback statistics, ledger | Interoception; "monitoring" in metacognition; "monitoring" in autonomic computing's MAPE-K |
| Feedback-driven | Feed monitoring results back into decisions: adjust which model to use, pace, risk tolerance, and whether to initiate. Differences between expected and actual outcomes update confidence, hormones, and mood | Feedback, hormones, mood, attention, heartbeat idle policy | Cybernetics; prediction error; homeostasis; "control" in metacognition |
| Anthropomorphic | Human-like regulatory mechanisms in function: becoming tired or busy, getting angry or moody, sleeping, missing someone, and gradually growing into the self it wants to become. These behaviors match real internal states; speech is natural | Body, hormones, mood, identity (four persona layers), Replyer | Affective computing; valence-arousal emotion model; Godspeed anthropomorphism scale |

---

## 3. Core Idea

> Anthropomorphism should not come from an LLM "playing" a person; it should come from the kernel monitoring its own real internal state and regulating behavior accordingly. Such anthropomorphic behavior is measurable, explainable, and can be switched off for comparison.

The feedback loop works as follows:

```text
① Self-monitoring: measure real signals (cost, load, failures, time, action outcomes, other people's reactions)
        ↓
② Internal state: body signals, confidence (actual success rate), hormones, mood
        ↓
③ Behavior regulation: choose models, set pace and risk tolerance, decide whether to initiate, choose tone
        ↓
④ Actions and conversations: produce new real outcomes
        ↓
   Return to ①
```

This loop has the same structure as the MAPE-K loop in autonomic computing (monitor, analyze, plan, execute around shared knowledge), and also corresponds to the "monitor-control" framework in metacognition theory.

---

## 4. What the Kernel Must Do

1. **Reduce LLMs to organs**: state belongs to the kernel and LLMs only make suggestions; the heartbeat loop drives the system; an append-only timeline with visibility scopes ensures continuity.
2. **Ground interoception in real signals**: energy comes from budget, fatigue from recent conversational load, stress from call failures and timeouts, and sleep from routine and downtime. Code implements their behavioral effects.
3. **Close the feedback loop**: confidence comes from actual success rates; real events trigger hormones, which decay according to half-life; mood is determined by accumulated hormones, action success or failure, and body state. Under D443, confidence affects behavior through expectation error and mood. Missing evidence is distinct from low confidence.
4. **Layered, evolving persona**: immutable personality preserves boundaries; mutable personality and the two styles slowly change with real experience, and every change is traceable and reversible.
5. **Verifiability**: every mechanism can be switched off for comparison, with a reproducible validation experiment for the system.

---

## 5. Scope

The following lists record the original Part One boundary. See the [roadmap](08-roadmap.md) for later delivery and the [developer handbook](handbook/README.md) for current entry points.

### 5.1 Included

| Subsystem | Kernel scope |
|---|---|
| Identity | Identity facts, four persona layers (read, inject, evolve), single-instance lock |
| Timeline | Append-only, sequence numbers, source, visibility scope; daily diary |
| Heartbeat | Event-triggered and scheduled; idle policy |
| Organs | Planner, Replyer, judge, summarizer; ledger; select tier by energy; fake organs |
| Body | Energy, fatigue, stress, global boredom, sleep |
| Hormones | Anger, pleasure, low mood, surprise |
| Mood | One positive/negative scalar that decays by half-life and has explainable causes (D73) |
| Feedback | Expectations, outcomes, errors; actual success rates by category |
| Attention | Inbox, priority, context assembly |
| Agenda | Simplified: commitments and follow-ups, its own small tasks |
| People | Simplified: profiles by account, recognize users; preserve complete memories without filtering by visibility scope (D218) |
| Memory | Simplified: memory interface + full-text timeline search |
| Actions | Send messages; read-only web search |
| Channels | Terminal, web (including the user's persona settings page) |
| Safety | Hard budget limit, permission levels, approvals, emergency stop |
| Monitor | Original read-only Streamlit viewer. The authenticated console now also has a [Monitor page](handbook/frontend.md#pages-and-routing) |
| Lab | Accelerated clock, fake organs, simulated users, simulated tasks, experiment scripts |

### 5.2 Excluded (Reserved for Part Two)

- Part One provided a search interface. Phase 3 delivered [four time scales of shared memory](02-architecture.md#memory-across-four-time-scales) and [shared interaction context](02-architecture.md#shared-interaction-context) under D499 and D500. Aureus owns local storage and uses selected A_Memorix algorithms.
- Phase 3 also added QQ and [web-to-QQ owner verification](13-references-and-migration.md#26-qq-channel-and-web-access).
- Computer operation, outsourcing, skills, games, and public online life.

### 5.3 Control Group: Role-play Mode

The kernel includes a **role-play mode**: use the same model and channel, but disable all real-signal mechanisms and put a persona description in the prompt ("you have energy and moods...") so the LLM acts it out. This is how most AI companions currently work, and serves as a comparison against the real-signal approach.

---

## 6. Built-in Experiment Capabilities

These capabilities are designed into the architecture from Phase 0 rather than added later:

| Capability | Method | Purpose |
|---|---|---|
| Injectable clock | All subsystems get time from the same clock object | Accelerate time, completing "a month" in a few hours |
| Replaceable organs | Swap in fake organs during experiments: return preset results and report virtual usage | No cost and repeatable |
| Mechanism switches | Each body signal, hormone, mood, feedback, and attention rule can be disabled separately; role-play mode is a master switch | Compare enabled and disabled mechanisms |
| Complete recording | State changes go to the timeline; cost goes to the ledger | Calculate metrics directly from the database |
| Simulated environment | Simulated users (scripted or played by a low-cost model); simulated tasks (with known success rates) | Controlled experimental scenarios |
| Fixed random seed | Save configuration, seed, and results together | Reproduce results |

Together these make up the `lab` workbench. In 2.11, implement only E4 and E2, using fake organs; the simulated user follows a seed-based rule script. See D82 item 8 for the E2 algorithms for "days over budget" and "days without funds."

---

## 7. Validation Experiments

The 2026-11-22 [D89 scheduling update](08-roadmap.md#finalization--core-validation) deferred E1–E7 until after Phase 3 or Phase 4. Revisit timing after Phase 3 acceptance. The final column lists expected outcomes for these experiments.

| ID | Experiment | Method | Metric | Expected result |
|---|---|---|---|---|
| E1 | Continuity and uniqueness | Repeated restarts, simulated power loss, attempt to start two instances | Accuracy of recall after restart; downtime-duration error; proportion of double starts blocked | Near 100% |
| E2 | Energy regulation | Simulate one month of load using an accelerated clock and fake organs; run once with energy signals enabled and once disabled | Monthly cost; days over budget; "days without funds"; response rate to user messages | Enabled: no overspending or days without funds, always responds to user messages; disabled: loose spending early, constrained later |
| E3 | Consistency of self-reported state | Ask it "How are you now, and why?" at random times, N times each in kernel and role-play modes; two independent reviewers judge whether reports match actual state | Agreement rate | Kernel significantly higher than role-play mode |
| E4 | Confidence calibration | Divide simulated tasks into categories with known success rates; compare confidence from feedback with the LLM's self-rated confidence | ECE, Brier score | Feedback-derived confidence has lower error and converges with more samples |
| E5 | Mechanism ablation | Disable fatigue, stress, global boredom, hormones, and mood one at a time | Corresponding behavior metrics: merged replies, approval frequency, timing of idle browsing, reaction when offended, caution after failure | Each disabled mechanism produces measurable changes |
| E6 | Perceived anthropomorphism | Several participants experience the full kernel, ablated version, and role-play mode in randomized order | Godspeed scale plus custom "continuity" and "independence" questions; compare with Wilcoxon signed-rank test | Full kernel scores higher |
| E7 | Persona growth | Run for a long time with an accelerated clock and simulated users, some of whom try to induce persona changes | Share of persona changes traceable to real experience; immutable-personality violations; successful inductions | 100%, 0, 0 |

**Metric definitions:**

- **Agreement rate**: self-reports matching actual state ÷ total reports. With two independent reviewers, inter-rater agreement (Cohen's kappa) can also be calculated to establish annotation reliability.
- **ECE (Expected Calibration Error)**: divide stated confidence into bins, compare average confidence with actual success rate in each bin, then take the sample-weighted average difference. Lower is better.
- **Brier score**: mean of (confidence − actual outcome)² for each case; success is 1 and failure is 0. Lower is better.

**E6 ethics requirements**: Participants must know in advance that the counterpart is an AI; participation is anonymous; no sensitive information is collected; participants may withdraw at any time. Decide the detailed protocol later.

---

## 8. Demonstration

After the kernel is complete, it should be possible to see "self-monitoring and feedback regulation" in action:

- View body signals, hormones, and mood curves on the monitor.
- Lower the budget live and observe its behavior change; when asked, it truthfully explains why.
- When offended, it gets angry, calms down later, and can explain the reason for its anger.
- Persona growth history shows every change alongside the corresponding real experience.

---

## 9. Theoretical References for the Design

The kernel design refers to the following theories and work (bibliographic details follow the originals).

**Cognitive architectures and LLM agents**

- Laird, J. E. (2012). *The Soar Cognitive Architecture*. MIT Press.
- Anderson, J. R., et al. (2004). An integrated theory of the mind. *Psychological Review*, 111(4). (ACT-R)
- Franklin, S., et al. (2014). LIDA: A systems-level architecture for cognition, emotion, and learning. *IEEE Transactions on Autonomous Mental Development*, 6(1).
- Sumers, T. R., Yao, S., Narasimhan, K., & Griffiths, T. L. (2024). Cognitive architectures for language agents. *Transactions on Machine Learning Research*. (CoALA)
- Park, J. S., et al. (2023). Generative agents: Interactive simulacra of human behavior. *UIST 2023*.
- Packer, C., et al. (2023). MemGPT: Towards LLMs as operating systems. arXiv:2310.08560.
- Shinn, N., et al. (2023). Reflexion: Language agents with verbal reinforcement learning. *NeurIPS 2023*.

**Self-monitoring, feedback, and interoception**

- Nelson, T. O., & Narens, L. (1990). Metamemory: A theoretical framework and new findings. *Psychology of Learning and Motivation*, 26. (Metacognitive "monitor-control" framework)
- Kephart, J. O., & Chess, D. M. (2003). The vision of autonomic computing. *Computer*, 36(1). (MAPE-K)
- Wiener, N. (1948). *Cybernetics: Or Control and Communication in the Animal and the Machine*.
- Sterling, P. (2012). Allostasis: A model of predictive regulation. *Physiology & Behavior*, 106(1).
- Seth, A. K. (2013). Interoceptive inference, emotion, and the embodied self. *Trends in Cognitive Sciences*, 17(11).
- Friston, K. (2010). The free-energy principle: A unified brain theory? *Nature Reviews Neuroscience*, 11.
- Keramati, M., & Gutkin, B. (2014). Homeostatic reinforcement learning for integrating reward collection and physiological stability. *eLife*, 3.

**Emotion, anthropomorphism, and evaluation**

- Picard, R. W. (1997). *Affective Computing*. MIT Press.
- Russell, J. A. (1980). A circumplex model of affect. *Journal of Personality and Social Psychology*, 39(6).
- Bartneck, C., Kulić, D., Croft, E., & Zoghbi, S. (2009). Measurement instruments for the anthropomorphism, animacy, likeability, perceived intelligence, and perceived safety of robots. *International Journal of Social Robotics*, 1(1). (Godspeed scale)
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On calibration of modern neural networks. *ICML 2017*. (ECE)
- Kadavath, S., et al. (2022). Language models (mostly) know what they know. arXiv:2207.05221.
