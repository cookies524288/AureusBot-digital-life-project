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
| Stress | `stress` | Recent failures in the ledger (D153) | Trigger a self-check and optionally lower the effective reply tier |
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

Energy tracks the fraction of today's token allowance still available. The [Safety Gateway](06-safety.md#124-monthly-token-limit) checks the monthly limit separately. It rejects new budgeted calls once recorded usage reaches the limit. Calls already admitted can finish above it.

With `body.energy_enabled` on (the default) and a finite `safety.monthly_token_limit`, each reading uses current ledger totals. The budget day begins at `time.day_start_hour` (default 04:00) in `time.timezone` or the host timezone. The month begins at that hour on the first day. [Budget calendar](../aureus/common/budget_calendar.py) · [Settings](handbook/config.md#time)

1. Clamp today's usage to the range from zero to this month's usage. Subtract it from this month's usage to obtain the total spent before today.
2. Subtract that earlier spending from the monthly limit, floor the result at zero and divide by the number of days left in the month, including today. Round down to whole tokens to obtain today's allowance.
3. Subtract today's usage from the allowance and floor the remainder at zero. Divide the remainder by the allowance to get the energy fraction. A zero allowance gives zero energy. [Calculation](../aureus/body/energy.py)

The daily gate rejects an optional call when today's total usage reaches `int(daily_quota * (1 - body.user_reserve_fraction))`. The reserve defaults to 0.15 and accepts values in `[0, 1)`. With that default and a 10,000-token allowance, 8,500 tokens of recorded use, including replies, block the next optional call. `USER_REPLY` bypasses this daily gate. Replies to incoming private and group messages use this purpose, as do manual model tests. Optional follow-ups and rewrites face a fresh check on each call. [Daily gate](../aureus/body/body.py) · [Conversation tests](../tests/heartbeat/test_conversation_energy.py)

With energy disabled or the monthly limit omitted, the reading is `UNLIMITED`, its numeric fields are null and the daily gate allows optional calls. A configured monthly limit still applies with energy disabled.

The reply strategy keeps the Planner step at every tier. Model preference affects selection among configured routes. The table uses the default thresholds before stress adjustments. [Reply strategy](../aureus/heartbeat/reply_strategy.py) · [Threshold settings](handbook/config.md#body)

| Energy | Tier | Reply strategy and activity |
|---|---|---|
| At least 50% | Normal | Prefer the primary model and use the full recent-message limit. Unlimited energy uses this strategy too. |
| 20% to below 50% | Saving | Prefer a cheaper model, cap recent messages at `saving_message_limit` and limit replies to medium length. Pause interest-based exploration. |
| 5% to below 20% | Low energy | Prefer the cheapest model, cap recent messages at `low_message_limit` and limit replies to short. Skip additional Planner assessment. |
| Below 5% | Overdraft protection | Use the low-energy reply strategy. Defer activities such as diary writing and persona review. |

Both shorter context limits are bounded by `recent_message_limit`. Each activity checks its own eligibility. The reserve controls admission to optional calls independently of these tiers. [Exploration](../aureus/heartbeat/exploration.py) · [Diary](../aureus/heartbeat/diary_runner.py) · [Persona review](../aureus/heartbeat/persona_growth.py)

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

[Stress](../aureus/body/signals.py) counts failures in the most recent `body.stress_window_calls` ledger entries and divides by the configured window size even while the window is filling. At `body.stress_high_at` the Heartbeat records a private self-check and sends a notice if it has a recent user contact.

With `body.stress_lowers_tier` enabled, high stress moves normal and unlimited energy to the saving strategy, and saving to low energy. Low energy and overdraft keep their own strategies. The measured energy stays available for inspection. Falling below half the high threshold clears the adjustment and rearms the notice. [Heartbeat observation](../aureus/heartbeat/heartbeat_observation.py) · [Effective tier](../aureus/heartbeat/reply_strategy.py)

### Global boredom `boredom`

From the last completed effective activity, it rises according to `1 − exp(−idle hours ÷ 0.35)`. By default, it reaches the 50% action threshold in about 15 minutes. Proactive group browsing, browsing spaces, and successfully delivered replies settle it according to activity evidence; simply receiving a new group message does not reset the timer. Similar boredom-relief actions have a default 15-minute cooldown after success and are reconsidered 3 minutes after an incomplete attempt.

### Sleep `sleep`

- **Source**: Time from the previous core-process shutdown to this startup; computer sleep duration (clock jump between heartbeats); configured nighttime hours.
- **Impact**: On waking, record "how long I slept" in the timeline, catch up on messages missed during sleep, and handle them by priority; while idle at night, organize (write a diary, consolidate memories) and disturb people less. D441 and D442 also allow rate-limited daytime consolidation and reflection during idle time. [3.276 M2](tasks/3.276.md#m2) changes consolidation pacing under D516 while retaining the energy, idle and reflection conditions.
- **Note**: This is actual sleep—the process really was not running during that time.

---

## 6. What to Tell the Large Model

With `body.state_in_prompt_enabled` on, the Heartbeat can supply a [body summary](../aureus/heartbeat/body_summary.py). The following example illustrates the reported values.

```text
[Body state]
Energy 35% (today's allowance 10,000 tokens, spent 6,500) — saving tier
Fatigue 17% (low): 4 conversation turns in the last 30 minutes, equivalent to 6.0 load points; the first 4 points do not count toward fatigue
Stress low (1 failure in the last 20 recorded requests)
Global boredom 51% (15 minutes since the last effective activity)
Sleep: offline from 01:40 to 08:20 last night
```

Also tell it that these are real states; it may describe them naturally when needed, but must give the real reason, without exaggerating or inventing sensations.

The Heartbeat applies the model preference, context limit and reply length in code. The model can describe the resulting strategy when asked.

---

## 7. How to Verify

Every signal has a switch. Leave it on for a week and off for a week, or replay the same inputs for comparison:

| Signal | Expected change when disabled |
|---|---|
| Energy | The reading becomes `UNLIMITED` and the daily gate stops restricting optional calls. Verify that a configured monthly limit still rejects new budgeted calls at the threshold. |
| Fatigue | It no longer batches messages or slows down under high load |
| Stress | Repeated failures cease to trigger stress notices or reduce the effective reply tier. |
| Global boredom | Idle time no longer triggers proactive boredom-relief actions |
| Sleep | After restarting, it does not know how long it slept and does not catch up on missed messages |

---

## 8. Privacy

- All hardware and system signals are calculated locally;
- "User presence" is disabled by default. When enabled, it retains only coarse conclusions such as "present / away / gaming" and does not store or upload raw data.
