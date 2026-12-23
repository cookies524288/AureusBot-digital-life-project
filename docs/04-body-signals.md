# 04 · Bodily Signals

> All of AureusBot's "interoception" is tied to real signals. This document explains what the signals are, where they come from, how they are calculated, and what behavior they change.

---

## 1. Why Have a "Body"?

Many human behaviors are constrained by the body: when tired, people rest; when hungry, they look for food; when busy, they cannot attend to others. These constraints give human behavior its rhythm and reasons.

AureusBot also faces real constraints: money (API budget), compute, failures, time, and the computer it runs on. Modeling these constraints as "bodily signals" gives its rhythm and emotions real reasons instead of merely acting them out according to its persona.

---

## 2. Four Rules

1. **Real source**: Calculate every signal from measurable data; organs cannot write it.
2. **Real impact**: Every signal changes at least one behavior through code.
3. **Honest description**: It may describe its state in a human-like tone, but the reason must be real.
4. **Can be disabled and compared**: Every signal has a switch; if disabling it changes no behavior, remove it.

---

## 3. Signal Summary

### Initial Signals (Phase 1)

| Sensation | Code name | Real source | Behavior changed |
|---|---|---|---|
| Energy | `energy` | Remaining budget for today | Which model to use, reply length, whether to do optional activities |
| Fatigue | `fatigue` | Chat replies successfully delivered in the last 30 minutes, converted into effective load using a half-life (D380) | Pace, whether to batch several messages into one reply |
| Stress | `stress` | Failure rate and timeout rate (D153) | Whether to enter cautious mode and ask the user more often |
| Global boredom | `boredom` | Time since the last effective activity | Proactively browse groups or spaces while idle |
| Sleep | `sleep` | Downtime, computer sleep, nighttime hours | Catch up on missed messages after waking; organize at night and disturb people less |

### Future Signals

| Sensation | Code name | Real source | Behavior changed |
|---|---|---|---|
| Battery | `battery` | Whether the laptop is plugged in and its remaining charge | Disable local GPU models on battery and lower various frequencies |
| Host utilization | `host_load` | GPU and CPU use by other programs (for example, when the user is gaming) | Yield the local model, use an API or queue instead; disturb people less |
| User presence | `user_presence` | Recent keyboard/mouse activity and whether the foreground program is a game (requires user opt-in) | Avoid interrupting when the user is away or gaming |
| Curiosity | `curiosity` | Prediction error (areas where outcomes differ greatly from expectations) | Explore and learn more in those areas |

---

## 4. Energy = Budget

This is the most important signal.

**Calculation**:

- The monthly budget is set in configuration and is a **hard limit**, enforced by code and never to be exceeded under any circumstances;
- Daily allowance = remaining budget for the month ÷ remaining days in the month. Savings from earlier days are automatically spread across the remaining days, like "storing energy";
- Reserve 15% of the daily allowance; it may be used **only to respond to the user**, not for exploration or casual conversation;
- Energy = today's remaining allowance ÷ today's total allowance;
- Recalculate at 4 a.m. local time each day—after sleeping, energy recovers. The month also resets at 4 a.m. on the first day of each month (D53);
- Local models cost nothing. Model calls themselves do not increase fatigue.

**Tiers** (thresholds configurable):

| Energy | Tier | Behavior |
|---|---|---|
| Above 50% | Normal | Each organ uses its preferred model |
| 20%–50% | Saving | Planner switches to a cheaper model; planner and replyer combine into one call; context is shorter; no interest-based exploration (D79) |
| 5%–20% | Low energy | Most organs switch to local models; respond only to the user and close contacts; pause proactive socializing and exploration |
| Below 5% | Overdraft protection | Use only the user reserve to respond to the user; queue everything else until tomorrow |

---

## 5. Other Initial Signals

### Fatigue `fatigue`

**Round 6** · [D474 and D475](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R79.md) separate gradual participation from available energy. Fatigue regulates effort while interest follows actual interaction and elapsed time. [D477](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/R71.md) preserves a judgment opportunity for an eligible explicit reminder. Ordinary browsing and automatic rechecks keep their fatigue rules.

- **Source**: Chat replies successfully delivered in the last 30 minutes; split messages count as one turn. Receiving messages, background tasks, model calls, and retries do not increase load.
- Default effective load per turn is `3 × 0.5 ^ (minutes_ago ÷ 8)` points. The first 4 points are free; every subsequent 12 points add 100% fatigue, capped at 100%. Keep the `fatigue_free_calls` and `fatigue_full_calls` configuration keys; their units are load points.
- Four replies in a short period amount to about 12 points and approximately 67% fatigue, above the 65% high-fatigue threshold. After 8 minutes of rest, about 6 points remain and fatigue falls to approximately 17%.
- **Scope**: Calculated globally; switching between group and private chats does not reset it.
- **Impact**: Slow down when fatigue is high—batch queued messages into fewer replies, postpone non-urgent tasks, and reduce various polling frequencies.

### Stress `stress`

- **Source**: Failure and timeout rates for recent actions and organ calls (D153: no longer based on message backlog; a normal volume of chat messages should not make it tired).
- **Impact**: When stress is high, use a response tier one step below the energy tier (switch to a cheaper model, combine calls, shorten replies; D70), and enter cautious mode—ask the user about all risky actions and stop accepting new tasks. If stress remains high, run a self-check (network down? budget insufficient? channel broken?) and tell the user.
- **Recovery**: Decreases after success.

### Global boredom `boredom`

From the last completed effective activity, it rises according to `1 − exp(−idle hours ÷ 0.35)`. By default, it reaches the 50% action threshold in about 15 minutes. Proactive group browsing, browsing spaces, and successfully delivered replies settle it according to activity evidence; simply receiving a new group message does not reset the timer. Similar boredom-relief actions have a default 15-minute cooldown after success and are reconsidered 3 minutes after an incomplete attempt.

### Sleep `sleep`

- **Source**: Time from the previous core-process shutdown to this startup; computer sleep duration (clock jump between heartbeats); configured nighttime hours.
- **Impact**: On waking, record "how long I slept" in the timeline, catch up on messages missed during sleep, and handle them by priority; while idle at night, organize (write a diary, consolidate memories) and disturb people less. D441 and D442 also allow rate-limited daytime consolidation and reflection during idle time.
- **Note**: This is actual sleep—the process really was not running during that time.

---

## 6. What to Tell the Large Model

Give the large model facts, not performative instructions. Put a summary like this in its context:

```text
[Body state]
Energy 35% (today's allowance: ¥10.0, spent: ¥6.5) — saving tier
Fatigue 17% (low): 4 conversation turns in the last 30 minutes, equivalent to 6.0 load points; the first 4 points do not count toward fatigue
Stress low (1 failure in the last 20 actions)
Global boredom 51% (15 minutes since the last effective activity)
Sleep: offline from 01:40 to 08:20 last night
```

Also tell it that these are real states; it may describe them naturally when needed, but must give the real reason, without exaggerating or inventing sensations.

**Key point: behavior changes are implemented in code, not left to the large model's discretion.** For example, when it enters the saving tier, code has already switched models and shortened context; the large model does not need to "act more tired" and only needs to explain truthfully when asked.

---

## 7. How to Verify

Every signal has a switch. Leave it on for a week and off for a week, or replay the same inputs for comparison:

| Signal | Expected change when disabled |
|---|---|
| Energy | Model selection and behavior no longer vary with spending; when enabled, monthly spending stays under the limit and it does not "run out" before month-end |
| Fatigue | It no longer batches messages or slows down under high load |
| Stress | It no longer enters cautious mode after repeated failures |
| Global boredom | Idle time no longer triggers proactive boredom-relief actions |
| Sleep | After restarting, it does not know how long it slept and does not catch up on missed messages |

---

## 8. Privacy

- All hardware and system signals are calculated locally;
- "User presence" is disabled by default. When enabled, it retains only coarse conclusions such as "present / away / gaming" and does not store or upload raw data.
