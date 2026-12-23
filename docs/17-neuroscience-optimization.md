# Neurophysiological Optimization Architecture (AureusBot Phase 0.5 Enhanced Edition)

**Historical proposal.** The equations, parameters, sample code and implementation checklist below describe the Phase 0.5 proposal. D52 removed unused interfaces. D69 selected `anger`, `joy`, `hurt` and `surprise` for the runtime. See [current hormone settings](handbook/config.md#hormones), [behavioral effects](handbook/behavior.md#behavioral-regulation) and the [D89 validation schedule](08-roadmap.md#finalization--core-validation).

> **Core idea**: Grounded in human neurophysiology and endocrinology, use minimal mathematical models to fit real hormone dynamics and make AureusBot behavior more biologically credible.
>
> Research foundations:
> - Yerkes-Dodson Law(the inverted-U relationship between optimal arousal and performance)
> - Allostatic Load (allostatic load theory, the biological basis of chronic stress)
> - Ultradian Rhythms (the basic 90–120-minute cognitive cycle)
> - Sleep-related homeostatic recovery through human cerebrospinal-fluid clearance
>
> **2026-11-18 note (D52, item 4)**: Interfaces in this document that were not connected to real sources have been removed from the code, including `trigger_*`, `on_novel_event` and other `on_*` events (`on_conversation` remains), `consume_energy_for_*`, `generate_behavioral_constraints`, `planning_depth()`, `working_memory_items`, `priority_modifiers`, `risk_aversion`, `social_motivation`, `emotion_label`, `mood_text`, `AllostasisModel.burnout_risk`, sleep debt, and melatonin/arousal curves. Treat the material below as design concepts only; add elements back as needed when real sources are connected in Phase 2.
>
> **2026-11-19 note (D69)**: Dopamine, cortisol, serotonin, norepinephrine, circadian rhythm, and allostatic load were removed from roadmap step 2.3 and replaced with anger, joy, sadness, and surprise in `aureus/hormones/`. Parameters are governed by D69 and the `[hormones]` configuration, not by this document.

---

## 1. Hormone Model: From Complex to Simple

### 1.1 Properties of Human Hormones (Research Basis)

| Hormone | Main effects | Half-life | Decay pattern | Circadian cycle | Stress response |
|-----|--------|--------|--------|--------|---------|
| **Dopamine** | Motivation, anticipation, learning | 1–2 minutes | Exponential decay | Weak | Immediate increase |
| **Cortisol** | Stress, vigilance, energy mobilization | 60–90 minutes | Exponential + circadian | Strong (high in the morning) | Fast reactions |
| **Serotonin** | Contentment, stability, social behavior | 24-48 hours | Slow decay | Moderate | Delayed increase |
| **Norepinephrine** | Attention, alertness | 2–5 minutes | Exponential decay | Weak | Fast reactions |
| **Melatonin** | Sleep-wake cycle | 20–40 minutes | Exponential | Strong (high at night) | Suppressed by light |
| **Acetylcholine** | Learning, memory consolidation, REM sleep | N/A | Cyclic release | Weak | Deepens sleep |

**Key findings:**
- Dopamine and norepinephrine act very quickly (localized responses in the brain).
- Cortisol changes moderately (the endocrine system, from tens of minutes to an hour).
- Serotonin changes very slowly (long-term accumulation and decay).
- Melatonin has a strong circadian pattern and governs sleep.
- **Combined effects**: interactions among hormones determine the overall state.

### 1.2 Simplified Model: Three Hormone Layers

To keep the code manageable while retaining realism, divide the model into **three timescales**:

```
⚡ Fast hormones (seconds to minutes)
   ├─ Dopamine
   └─ Norepinephrine

🔄 Medium hormones (minutes to hours)
   ├─ Cortisol
   └─ Acetylcholine (implicit; not stored explicitly)

🌙 Slow hormones (hours to days)
   ├─ Serotonin
   └─ Melatonin (triggered by time, not dynamic)
```

### 1.3 Hormone Decay Curve (Mathematical Simplification)

**Base formula** (single exponential decay + circadian modulation):

```python
def hormone_level(
    current_level: float,
    baseline: float,
    halflife: float,        # in seconds
    elapsed_time: float,    # seconds
    circadian_factor: float = 1.0,  # Circadian modulation [0, 2]
) -> float:
    """
    Single exponential decay model:C(t) = C₀·e^(-λt) + baseline·(1 - e^(-λt))

    where λ = ln(2) / halflife
    """
    decay_rate = 0.693147 / halflife  # ln(2) ≈ 0.693147

    # Decay term
    decayed = current_level * math.exp(-decay_rate * elapsed_time)

    # Return to baseline
    recovered_baseline = baseline * (1 - math.exp(-decay_rate * elapsed_time))

    # Apply circadian modulation (cortisol and melatonin only)
    # Circadian modulation applies to the baseline, not the result (D42): multiplying the result by a coefficient would compound it on every update.
    result = decayed + recovered_baseline * circadian_factor

    return max(0, min(1.0, result))  # Clamp to [0, 1]
```

---

## 2. Four Core Internal States

### 2.1 Energy State

**Physical interpretation**: substrate availability in the prefrontal cortex

```yaml
energy:
  current: 0.5              # [0, 1]

  # Recovery rules (based on slow-wave sleep theory)
  # dE/dt = ρ(1 − E) − rhythmic consumption, advanced using the exact solution (D42, item 4)
  recovery_base_rate: 0.15  # ρ：recover 15% of the gap to full energy per hour
  recovery_in_sleep: 0.40   # recover 40% per hour (during deep sleep); not currently used

  # Consumption rules (ultradian 90–120-minute cycle)
  # Idle consumption follows the 90-minute rhythm: at most 15% of the energy range is consumed per cycle.
  # The former decay_rate_idle (0.002 per second, equivalent to 7.2 per hour and depletion in about 4 minutes) was removed; see D42.
  # During pure idleness, energy stays at 0.55–0.6 and fluctuates slightly with the rhythm.
  decay_rate_think: 0.01    # 1% consumed per second (thinking, calling an LLM)
  decay_rate_interact: 0.005 # 0.5% consumed per second (social interaction)

  # Thresholds
  threshold_high: 0.7       # can take proactive action
  threshold_low: 0.3        # start refusing high-energy tasks
  threshold_critical: 0.1   # enter dream / deep sleep

  # History (used to calculate fatigue and urgency of rest)
  min_in_last_hour: 0.2
  avg_in_last_hour: 0.45
```

**Design rationale:**
- Energy is not simply a “battery,” but **glucose availability in the prefrontal cortex plus neurotransmitter availability**
- High cognitive load (LLM calls) consumes energy more quickly.
- Sleep not only restores energy, but also clears metabolic waste from cerebrospinal fluid (the glymphatic system).
- When energy is low, behavior switches from “goal-driven” to “habit-driven.”

### 2.2 Arousal Level

**Physical interpretation**: the combined effect of the reticular activating system (RAS) and norepinephrine

```yaml
arousal:
  current: 0.5              # [0, 1]

  # Based on dopamine and norepinephrine
  dopamine_weight: 0.4
  noradrenaline_weight: 0.6

  # Circadian cycle (lc: circadian, 0 at night, 1 during daytime)
  circadian_phase: 0.5      # [0, 1], 0=midnight, 0.5=noon, 1=late afternoon
  circadian_strength: 0.3   # Weight of circadian influence

  # Represents the Yerkes-Dodson inverted-U curve
  optimal_range: [0.45, 0.75]  # Peak-performance range

  # Triggers
  novelty_boost: 0.2        # Novelty +0.2
  threat_boost: 0.3         # Threat +0.3
  boredom_penalty: -0.1     # Boredom -0.1
```

**Design rationale:**
- **Low arousal** (<0.3)：sleepiness, slow reactions, rigid behavior
- **Optimal** (0.45-0.75)：fast decisions, creativity, smooth social interaction
- **High arousal** (>0.8)：anxiety, choice overload, possible impulsivity
- **Excessive arousal** (>0.9)：panic; refuses to think

### 2.3 Social Need (Social Hunger)

**Physical interpretation**: loneliness + demand in the oxytocin system

```yaml
social_deficit:
  current: 0.3              # [0, 1]

  # Rises over time (document 04); the original `decay_rate` made it fall over time, reversing the intended direction, and was removed (D42, item 5).
  timeout_per_hour: +0.03   # No interaction for an hour: +0.03, up to 1

  # Triggering events
  relief_per_reply: -0.05   # Each reply: -0.05 (D42, item 7, and D43; configurable under `[biomodel]` in `aureus.toml`).
  rejection: +0.15          # Ignored: +0.15

  # Behavioral effects
  if current > 0.7:
    - Proactively seek social interaction
    - Lower the information-filtering threshold (more easily offended)
    - Use more intimate expressions ("I really miss chatting with you…")

  if current < 0.2:
    - Prefer solitude
    - Require more stimulation before responding
```

### 2.4 Boredom / Stimulation Craving (Novelty Seeking)

**Physical interpretation**: exploratory drive and curiosity, related to dopamine prediction-error signals

```yaml
novelty_craving:
  current: 0.4              # [0, 1]

  # Reduction: each acquisition of new information and each conversation (D42, item 7).
  decay_on_novel_event: -0.15
  relief_per_reply: -0.03   # Each reply (D43)
  # Rises over time: the original “0.0005 per second” confused units (1.8 per hour, reaching full in about 20 minutes); D42, item 6
  growth_per_hour: 0.05     # +0.05 per hour, up to 1

  # Trigger proactive wake-up
  if current > 0.6 and energy > 0.5:
    # Try starting a new topic or exploring something new

  # Combined with social need and energy
  wake_up_threshold = (
    (energy > 0.5) and
    (social_deficit > 0.5 or novelty_craving > 0.6) and
    (idle_time > 10 * 60)  # Idle for more than 10 minutes
  )
```

---

## 3. Improved Hormone Model Details

### 3.1 Dopamine

**Research properties:**
- is not simply “pleasure,” but **motivation and prediction error**
- rises when outcomes exceed expectations and falls when expectations are not met
- affects value assessment in decisions

```yaml
dopamine:
  baseline: 0.5
  current: 0.5
  halflife: 90                # seconds

  # Triggering events
  positive_prediction_error: +0.3  # "Better than I expected"
  negative_prediction_error: -0.2  # "Worse than I expected"
  goal_achievement: +0.4           # "I succeeded"
  anticipation_building: +0.15 per_step  # anticipation accumulates

  # Behavioral effects
  dopamine_to_motivation = (current - baseline)  # relative value
  if dopamine > 0.7:
    - Higher priority ("I want to do this!")
    - More sociable ("Chatting with someone is fun")

  if dopamine < 0.3:
    - Delayed responses
    - Reduced interest; gives up more easily
    - Tends to wait rather than take initiative
```

### 3.2 Cortisol

**Research properties:**
- Has a strong circadian pattern (lowest around 4–6 a.m., rises after waking in the morning).
- A stress hormone that also regulates metabolism.
- Persistently high cortisol → cognitive impairment and difficulty consolidating memories.

```yaml
cortisol:
  baseline: 0.4
  current: 0.4
  halflife: 3600             # seconds (1 hours)

  # Circadian modulation (most important)
  circadian_curve:
    # Time (0–24) → multiplier (0–2)
    0: 0.3    # midnight
    4: 0.2    # pre-dawn low
    6: 0.5    # starts rising after waking
    8: 1.2    # morning peak
    12: 0.8   # noon
    14: 0.7   # afternoon
    20: 0.5   # declines in the evening
    22: 0.3   # night

  # Stress-event triggers
  error_received: +0.2
  permission_denied: +0.25
  timeout_or_failure: +0.3
  social_rejection: +0.2

  # Behavioral effects
  if cortisol > 0.8:
    - Cautious mode (avoid risk)
    - Worse short-term memory
    - Prefers familiar responses
    - Anxiety ("I feel tense")

  if cortisol < 0.3:
    - Relaxed vigilance
    - May take excessive risks
    - Creativity increases, but execution declines
```

**Implementation details:**

```python
def circadian_adjusted_cortisol(
    base_cortisol: float,
    time_of_day: float,  # 0-24 hours
    uptime_hours: float,  # since waking from sleep
) -> float:
    """
    Cortisol = baseline decay × circadian cycle × awake-duration adjustment
    """
    # Circadian curve (piecewise linear interpolation)
    circadian_factors = {
        0: 0.3, 4: 0.2, 6: 0.5, 8: 1.2,
        12: 0.8, 14: 0.7, 20: 0.5, 22: 0.3, 24: 0.3
    }
    circadian_mult = interpolate(circadian_factors, time_of_day)

    # Awake-duration adjustment (cortisol rises sharply during the first hour after waking)
    if uptime_hours < 1.0:
        cortisol_surge = 0.3 * (1.0 - math.exp(-uptime_hours * 3))
    else:
        cortisol_surge = 0.3  # steady value

    adjusted = base_cortisol * circadian_mult + cortisol_surge
    return min(1.0, adjusted)
```

### 3.3 Serotonin

**Research properties:**
- Accumulates over the long term and decays slowly.
- Related to social satisfaction, season, and sunlight.
- Low serotonin → depression, negative bias, and rumination.

```yaml
serotonin:
  baseline: 0.5
  current: 0.5
  halflife: 86400            # 24 hours (slowest)

  # Increase (positive social interaction, achievement, sunlight)
  positive_social_interaction: +0.05  # cumulative effect
  goal_completion: +0.03

  # Decrease (rejection, failure, loneliness)
  social_rejection: -0.08
  repeated_failure: -0.05
  extended_isolation: -0.02 per_hour

  # Behavioral effects
  serotonin_baseline_effect:
    # My baseline outlook
    high (>0.7):
      - Optimistic bias ("This will go well")
      - Social initiative
      - Long-term goal orientation

    low (<0.3):
      - Negative bias ("This will fail")
      - Social avoidance
      - Prioritizes short-term rewards
```

### 3.4 Norepinephrine (Noradrenaline)

**Research properties:**
- Directly related to attentional focus.
- Released and decays rapidly.
- Supports working-memory capacity.

```yaml
noradrenaline:
  baseline: 0.4
  current: 0.4
  halflife: 300              # 5 minutes

  # Triggers: novelty and urgency
  novel_stimulus: +0.4
  urgent_message: +0.5
  error_correction_mode: +0.3

  # Behavioral effects
  working_memory_capacity = 4 + int(noradrenaline * 4)  # 4-8 items
  if noradrenaline > 0.7:
    - Hyperfocus
    - Fast reactions
    - May ignore surrounding information
```

---

## 4. Additional Biological Models

### 4.1 Circadian Rhythm

```python
class CircadianModel:
    """
    A simplified human circadian-rhythm model.
    Based on a simplified version of the Kronauer model by Cole et al.
    """

    def phase_at_time(self, clock_time: datetime) -> float:
        """
        Return circadian phase [0, 1], where 0=midnight and 0.5=noon
        """
        hours_since_midnight = clock_time.hour + clock_time.minute / 60
        return (hours_since_midnight / 24.0) % 1.0

    def circadian_factor_for_hormone(
        self,
        hormone_name: str,
        phase: float
    ) -> float:
        """
        Circadian modulation multipliers for different hormones.
        """
        if hormone_name == "cortisol":
            # Rises from 4–8 a.m., declines in the afternoon
            return 0.3 + 0.5 * math.sin(2 * math.pi * (phase - 0.25))

        elif hormone_name == "melatonin":
            # Rises from 9–11 p.m., declines in the morning
            return 0.2 + 0.8 * math.sin(2 * math.pi * (phase + 0.3))

        elif hormone_name == "alertness":
            # High in the morning, low in the evening
            return 0.6 + 0.3 * math.cos(2 * math.pi * phase)

        else:
            return 1.0  # Other hormones are unaffected by circadian rhythm
```

### 4.2 Allostatic Load

**Key concept**: Chronic stress causes imbalances to accumulate across multiple systems, eventually leading to collapse.

```python
class AllostasisModel:
    """
    A psychobiological stress-accumulation model.
    The combination of long-term high cortisol, low serotonin, and depleted energy → burnout and depression.
    """

    def allostatic_load(self) -> float:
        """
        Composite stress index [0, 1]
        """
        components = [
            (1.0 - self.energy) * 0.3,           # energy depletion 30%
            self.cortisol * 0.3,                  # high cortisol 30%
            (1.0 - self.serotonin) * 0.2,        # low serotonin 20%
            self.sleep_deficit_days / 7 * 0.2,   # sleep debt 20%
        ]
        return min(1.0, sum(components))

    def burnout_risk(self) -> dict:
        """
        Return a burnout-risk estimate.
        """
        load = self.allostatic_load()

        return {
            "risk_level": "critical" if load > 0.7 else
                         "high" if load > 0.5 else
                         "moderate" if load > 0.3 else "low",
            "days_until_collapse": (1.0 - load) * 7,  # rough estimate
            "recommended_action": (
                "Force sleep immediately" if load > 0.8 else
                "Reduce workload" if load > 0.6 else
                "Maintain current pace" if load > 0.4 else
                "Can handle more tasks"
            )
        }
```

---

## 5. Integrated Emotion Model

### 5.1 Two-Dimensional Emotion Space (Simplified Russell Model)

```python
class EmotionalState:
    """
    An emotion-derivation model based on hormone combinations.
    Not fabricated by an LLM; a direct mapping from hormone concentrations.
    """

    def compute_valence(self) -> float:
        """
        Positive-negative emotion axis [-1, 1]

        Positive values: positive emotions (joy, contentment)
        Negative values: negative emotions (sadness, anxiety)
        """
        valence = (
            dopamine * 0.4           # Dopamine → anticipation and motivation
            + serotonin * 0.4        # Serotonin → contentment and stability
            - cortisol * 0.3         # Cortisol → stress
            - (1 - noradrenaline) * 0.1  # Low norepinephrine → negativity
        )
        return max(-1, min(1, valence))

    def compute_arousal(self) -> float:
        """
        Arousal axis [0, 1]

        High: activated, alert, excited
        Low: relaxed, drowsy, bored
        """
        arousal = (
            dopamine * 0.4 +
            noradrenaline * 0.6 +
            energy * 0.3
        ) / 1.3  # normalized
        return max(0, min(1, arousal))

    def emotion_label(self) -> str:
        """
        Map a 2D point to an emotion label.
        """
        valence = self.compute_valence()
        arousal = self.compute_arousal()

        # Quadrant division
        if valence > 0.3 and arousal > 0.5:
            return "joy" if arousal > 0.7 else "contentment"
        elif valence < -0.3 and arousal > 0.5:
            return "anxiety" if arousal > 0.7 else "irritation"
        elif valence > 0.3 and arousal < 0.5:
            return "serenity"
        elif valence < -0.3 and arousal < 0.5:
            return "sadness" if arousal < 0.3 else "apathy"
        else:
            return "neutral"
```

---

## 6. Sleep-Wake Cycle

### 6.1 Ultradian Rhythm (90–120-Minute Cycle)

```python
class UltradinRhythm:
    """
    A basic 90–120-minute cognitive cycle.
    This is a **biological basis**, corresponding to cycles in cerebrospinal-fluid clearance and glucose consumption.
    """

    def __init__(self, period_minutes: int = 90):
        self.period = period_minutes * 60  # convert to seconds
        self.phase = 0.0

    def update(self, dt: float):
        """Update phase each frame."""
        self.phase = (self.phase + dt) % self.period

    def fatigue_from_phase(self) -> float:
        """
        Fatigue curve within one cycle (sinusoidal).
        """
        normalized_phase = self.phase / self.period
        # 0 = just awake, 0.5 = midpoint (maximum fatigue), 1 = end (rest needed)
        return math.sin(normalized_phase * math.pi)

    def energy_natural_dip(self) -> float:
        """
        Natural energy consumption (even while doing nothing).
        """
        return self.fatigue_from_phase() * 0.15  # consume 15% of the energy range
```

### 6.2 Deep-Sleep Recovery Model

```python
class SleepRecovery:
    """
    A sleep-recovery model based on multiple physical processes.
    """

    async def enter_sleep(self):
        """Prepare before entering sleep."""
        # 1. Energy rapidly decays to zero (no new input)
        # 2. Activate cerebrospinal-fluid clearance (glymphatic system)
        # 3. Clear metabolic waste (this takes time, at least 20–30 minutes)
        # 4. Memory consolidation (hippocampal replay)
        # 5. Hormone reset (cortisol and serotonin adjustment)
        pass

    def sleep_stage_recovery(self, sleep_duration_minutes: int) -> dict:
        """
        Map sleep duration to recovery effects.
        Based on the NREM and REM stages of real sleep.
        """
        if sleep_duration_minutes < 20:
            return {
                "energy_recovery": 0.1,
                "glymphatic_clearance": 0.05,
                "memory_consolidation": 0.0,
                "stage": "microsleep"
            }
        elif sleep_duration_minutes < 90:
            # Light sleep, primarily cerebrospinal-fluid clearance
            return {
                "energy_recovery": 0.3 * (sleep_duration_minutes / 90),
                "glymphatic_clearance": 0.4 * (sleep_duration_minutes / 90),
                "memory_consolidation": 0.1,
                "stage": "light_sleep"
            }
        elif sleep_duration_minutes < 180:
            # One complete sleep cycle (NREM + REM)
            return {
                "energy_recovery": 0.6 + 0.3 * ((sleep_duration_minutes - 90) / 90),
                "glyphatic_clearance": 0.8,
                "memory_consolidation": 0.5,
                "stage": "full_cycle"
            }
        else:
            # Excess sleep → diminishing returns
            return {
                "energy_recovery": 0.9,
                "glyphatic_clearance": 0.95,
                "memory_consolidation": 0.8,
                "stage": "deep_sleep_extended",
                "diminishing_returns": True
            }
```

---

## 7. Behavior Model Under Biological Constraints

### 7.1 Dynamic Goal-Priority Adjustment

```python
class PriorityDynamics:
    """
    Goal priorities change with internal state.
    This is an input constraint for the Planner model.
    """

    def adjust_priorities(self, base_priorities: dict) -> dict:
        """
        Dynamically adjust based on hormones and energy.
        """
        adjusted = {}

        for goal, base_score in base_priorities.items():
            score = base_score

            # When energy is low, only high-priority tasks can execute.
            if self.energy < 0.3:
                score *= 0.3

            # When cortisol is high, prefer safe, familiar tasks.
            if self.cortisol > 0.8:
                if goal in ["novel_exploration", "risk_taking"]:
                    score *= 0.1
                elif goal in ["maintenance", "rest"]:
                    score *= 2.0

            # When serotonin is low, tend toward a negative filter (pessimism).
            if self.serotonin < 0.3:
                if goal in ["help_others", "long_term_project"]:
                    score *= 0.5
                elif goal in ["self_protection", "avoid_harm"]:
                    score *= 1.5

            # When social need is high, increase the weight of social tasks.
            if self.social_deficit > 0.6:
                if goal == "social_interaction":
                    score *= 1.8

            adjusted[goal] = score

        return adjusted
```

### 7.2 Relationship Between Decision-Making Capacity and Biological State

```python
class CognitiveCapacity:
    """
    A model of cognitive capacity changing with biological state.
    Based on the Yerkes-Dodson Law and executive-function load.
    """

    def planning_depth(self) -> int:
        """
        How many steps the Planner can consider.
        """
        # Base of 3 steps, adjusted by arousal
        arousal = self.dopamine + self.noradrenaline
        depth = 3 + int(arousal * 4)  # 3-7 steps

        # Reduce when energy is low
        if self.energy < 0.3:
            depth = max(1, int(depth * 0.5))

        return depth

    def working_memory_items(self) -> int:
        """
        Working-memory capacity (Miller's 7±2).
        """
        base = 7
        variance = int(self.noradrenaline * 4)  # ±2 items
        return base + (variance - 2)

    def response_time_ms(self) -> float:
        """
        Reaction time (milliseconds).
        Models variation in visual reaction time of 200–300 ms.
        """
        base_ms = 250
        speedup = self.noradrenaline * 100  # fastest 150 ms
        slowdown = (1 - self.energy) * 200  # slowest 450 ms
        return base_ms - speedup + slowdown
```

---

## 8. Implementation Checklist

```
☐ Hormone system
  ☐ Dopamine (seconds) — prediction-error driven
  ☐ Cortisol (hours) — circadian cycle + stress response
  ☐ Serotonin (days) — social-satisfaction accumulation
  ☐ Norepinephrine (seconds) — attention regulation

☐ Energy system
  ☐ Baseline decay (different rates for idleness, thought, and interaction)
  ☐ Sleep recovery (deep vs. light sleep)
  ☐ Threshold detection (automatically enter dream mode)

☐ Biological clock
  ☐ Circadian curves (cortisol, melatonin)
  ☐ 90-minute ultradian cycle
  ☐ Sleep-stage recovery model

☐ Emotion
  ☐ Two-dimensional emotion space (Valence × Arousal)
  ☐ Derive emotion labels
  ☐ Generate system prompts

☐ Behavioral constraints
  ☐ Dynamically adjust priorities
  ☐ Cognitive capacity (planning depth, working memory)
  ☐ Stress-response mode (cautious when cortisol is high)

☐ Allostatic load
  ☐ Calculate multidimensional stress index
  ☐ Assess burnout risk
  ☐ Trigger forced recovery
```

---

## 9. Summary of Mathematical Simplifications

| Concept | Equation | Parameters | Resulting behavior |
|------|------|------|----------|
| **Hormone decay** | $C(t) = C_0 e^{-\lambda t} + B(1-e^{-\lambda t})$ | $\lambda = \ln 2 / t_{1/2}$ | Exponential decay to baseline |
| **Circadian cycle** | $\text{Phase}(t) = A + B \sin(2\pi(t/24 - \phi))$ | Amplitude, phase | Cortisol high in the morning, low at night |
| **Energy consumption** | $E(t+dt) = E(t) - dt \cdot (\alpha + \beta \cdot \text{task\_type})$ | $\alpha$, $\beta$ | Different tasks consume different amounts of energy |
| **Arousal** | $\text{Arousal} = 0.4 \cdot DA + 0.6 \cdot NE + 0.3 \cdot E$ | Weights | Yerkes-Dodson effect |
| **Emotional valence** | $\text{Valence} = 0.4 \cdot DA + 0.4 \cdot 5HT - 0.3 \cdot Cor - 0.1(1-NE)$ | Weights | Separates positive and negative emotions |
| **Priority** | $P_i' = P_i \cdot f(E) \cdot f(Cor) \cdot f(5HT)$ | Adjustment function | Biologically driven goal ordering |

---

## 10. Design Principles

1. **Principle of minimalism**: use linear/exponential models instead of polynomials where possible. Fewer parameters are better.

2. **Biological grounding**: every parameter corresponds to a real physiological process (hormone half-life, circadian cycle, cerebrospinal-fluid clearance).

3. **Explainability**: AureusBot can say “why I did this,” and the explanation always points to a hormone or energy value.

4. **Progressive complexity**:
   - Phase 0.5: basic hormones + energy + circadian cycle
   - Phase 1: Add social need, boredom, and the concern pool
   - Phase 2: Add allostatic load, trauma scars, and long-term psychological traits

5. **No LLM fabrication**: all behavioral changes are parameter-driven, not decided by the LLM. The LLM operates only within given constraints.

---

## 11. Code Framework Preview

```python
# aureus/core/biomodel.py

@dataclass
class HormoneState:
    dopamine: float = 0.5      # [0, 1]
    cortisol: float = 0.4
    serotonin: float = 0.5
    noradrenaline: float = 0.4

@dataclass
class BiologicalState:
    # Hormones
    hormones: HormoneState

    # Energy and recovery
    energy: float = 0.5
    sleep_debt_hours: float = 0

    # Social needs and curiosity
    social_deficit: float = 0.3
    novelty_craving: float = 0.4

    # Stress and burnout
    allostatic_load: float = 0.0

    # Time information
    clock_time: datetime
    circadian_phase: float  # [0, 1]
    ultraradian_phase: float  # [0, 1]

    async def update(self, dt: float):
        """Update all biological parameters each frame."""
        self._update_hormones(dt)
        self._update_energy(dt)
        self._update_social_deficit(dt)
        self._compute_emotional_state()
        self._compute_allostatic_load()

    def generate_behavioral_constraints(self) -> dict:
        """Generate constraints for the Planner."""
        return {
            "max_planning_depth": self.planning_depth(),
            "working_memory_limit": self.working_memory_items(),
            "priority_adjustments": self.priority_modifiers(),
            "risk_aversion_factor": self.risk_aversion(),
            "social_motivation_boost": self.social_motivation(),
            "mood_description": self.mood_text(),
        }
```

This design transforms AureusBot from a “smart chatbot” into a **biologically credible digital life form**.
