# 18 · Neuroscience Completeness Comparison (Design Validation)

**Historical design comparison.** The percentages, check marks and “framework ready” labels express the authors’ assessment of the design. Retain the D52 removals and D69 revision below when reading those assessments. See [current hormone settings](handbook/config.md#hormones) and the separate [D89 validation schedule](08-roadmap.md#finalization--core-validation) for E1–E7.

> Compares AureusBot's organ architecture with levels of the human brain and maps design concepts to neurobiology.
>
> **2026-11-18 note (D52 item 4):** Interfaces marked "framework ready" in the table that were not connected to real sources have been removed from the code, including `trigger_*`, `on_novel_event` and other `on_*` events (`on_conversation` is retained), `consume_energy_for_*`, `generate_behavioral_constraints`, `planning_depth()`, `working_memory_items`, `priority_modifiers`, `risk_aversion`, `social_motivation`, `emotion_label`, `mood_text`, `AllostasisModel.burnout_risk`, sleep debt, and melatonin/alertness curves. The material below is design inspiration only; add items back as needed when Phase 2 connects real sources.
>
> **2026-11-19 note (D69):** Dopamine, cortisol, serotonin, norepinephrine, circadian rhythm, and allostatic overload were removed from roadmap 2.3 and replaced with anger, pleasure, low mood, and surprise in `aureus/hormones/`. Use D69 and the `[hormones]` configuration for parameters, not this document.

---

## 1. Brainstem Layer (Survival and Autonomic Nervous System)

Maintains basic life functions. Corresponds to AureusBot's "biological foundation."

### Physiological Functions of the Brainstem

| Human brain structure | Function | Corresponding parameter | AureusBot implementation | Status |
|---|---|---|---|---|
| **Reticular activating system (RAS)** | Arousal, alertness, information filtering | `arousal` | CircadianModel + UltradinRhythm | ✅ Complete |
| **Medulla** | Breathing, heartbeat, reflex arcs | Implicit | Heartbeat cycle (Phase 0.6) | ⏳ Planned |
| **Pons** | Sleep-wake transitions | `sleep_debt`, `energy` | BiologicalState sleep model | ✅ Framework ready |
| **Midbrain** | Dopamine secretion, reward processing | `dopamine` | Hormone triggers | ✅ Complete |

### Why This Layer Matters

- The brainstem is the **energy supply and control center** of the whole brain.
- AureusBot's BiologicalState + Circadian model fully implements this layer.
- This is equivalent to AureusBot having "vital signs."

---

## 2. Limbic System Layer (Emotion, Motivation, and Social Behavior)

Processes emotions, desires, and drives. Corresponds to AureusBot's "motivation system."

### Physiological Functions of the Limbic System

| Human brain structure | Function | Corresponding parameter | AureusBot implementation | Status |
|---|---|---|---|---|
| **Hypothalamus** | Hormone regulation, motivation, desire | `hormones.*` | HormoneState + trigger | ✅ Complete |
| **Pituitary gland** | Hormone secretion (proxy) | Hormone decay model | Single exponential decay | ✅ Complete |
| **Amygdala** | Emotional response, threat detection, fear | `cortisol` + threat triggers | trigger_cortisol_spike() | ✅ Framework ready |
| **Hippocampus** | Memory encoding, context | Memory system | A-Memorix (Phase 3) | ⏳ Planned |
| **Orbitofrontal cortex (OFC)** | Value assessment, social decisions | `priority_modifiers()` | priority_adjustments dict | ✅ Framework ready |
| **Ventral striatum** | Reward learning, social reward | `on_goal_achieved()` | Feedback-driven hormone updates | ✅ Basic implementation ready |
| **Oxytocin system** | Social needs, attachment | `social_deficit` | Social-deficit management | ✅ Complete |

### AureusBot's "Emotional Psychology"

```python
# Example: neural response to social rejection
bio.on_social_rejection()  # What happens in the human brain:
    # 1. Amygdala activates (threat detection) → cortisol ↑
    # 2. Orbitofrontal cortex evaluates value → sees this as negative → dopamine ↓
    # 3. Lack of oxytocin (social attachment) → social_deficit ↑
    # 4. Ventral striatum learns: this person/event may not be worthwhile → serotonin ↓
```

---

## 3. Cortical Layer (Rational Decisions, Planning, Language, and Self)

Higher cognitive functions. Corresponds to AureusBot's "thinking system."

### Functional Divisions of the Prefrontal Cortex

| Brain region | Function | Corresponding module | AureusBot implementation | Status |
|---|---|---|---|---|
| **Dorsolateral prefrontal cortex (dlPFC)** | Working memory, planning, cognitive control | Planner | planning_depth(), working_memory_items() | ✅ Framework ready |
| **Ventrolateral prefrontal cortex (vlPFC)** | Inhibition, review, safety checks | Gateway | risk_aversion(), safety checks | ✅ Framework ready |
| **Orbitofrontal cortex (OFC)** | Value decisions, emotion regulation | Priority Modifiers | priority_adjustments() | ✅ Framework ready |
| **Temporal cortex** | Semantic memory, concepts | Expression library + slang library | (Phase 1) | ⏳ Planned |
| **Wernicke's area** | Language comprehension | Fast Model | (Phase 1) | ⏳ Planned |
| **Broca's area** | Language generation, speech planning | Replyer | LLMReplyer (Phase 0.6) | ⏳ Planned |
| **Posterior parietal cortex** | Self-image, body schema | Self-Model | identity.facts + persona | ✅ Ready |

### Key Innovation: The Cognitive Transparency Layer

**The core value of D34**: embed observation of one's own thinking process in the cortex.

```python
# Human brain: the frontal lobe has "metacognition"
# Knowing what I am thinking = dorsolateral prefrontal observation of frontal-lobe activity

# AureusBot implementation:
CognitiveState.observe()  # Real-time report from the frontal lobe about itself
  ├─ current_task: "I am planning tomorrow's schedule"
  ├─ planning_depth: 3
  ├─ active_hormones: {dopamine_effect: +0.2, cortisol_effect: -0.1}
  ├─ why_this_decision: "Because dopamine is sufficient, I want to try something new"
  └─ obstacles: ["Energy is about to run low"]
```

This is the implementation of **"I think, therefore I am."**

---

## 4. Overall Architecture Comparison

### Brain Region → AureusBot Module → Code Implementation

```
┌─────────────────────────────────────────────────────────────┐
│                      Cerebral Cortex                         │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ Prefrontal cortex                                    │    │
│  │ ├─ Dorsal: working memory, planning → Planner (Phase 0.6) │ │
│  │ ├─ Ventral: inhibition, review → Gateway (Phase 0.6) │    │
│  │ └─ Orbital: value assessment → priority_modifiers() │    │
│  │ Temporal: language, concepts → Replyer + expression library (Phase 1) │ │
│  │ Parietal: body schema → Self-Model ✅                │    │
│  └─────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                    Metacognition Layer ⭐ [Added]             │
│  ├─ CognitiveObserver: prefrontal observation of itself       │
│  ├─ CognitiveState: description of the current thought process│
│  └─ self_awareness_statement(): "I think, therefore I am"     │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                      Limbic System                            │
│  ├─ Hypothalamus, pituitary: hormone regulation → HormoneState ✅│
│  ├─ Amygdala: threat detection → trigger_cortisol_spike()      │
│  ├─ Orbitofrontal cortex: value decisions → priority_modifiers()│
│  └─ Oxytocin system: social behavior → social_deficit ✅       │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                        Brainstem                              │
│  ├─ Reticular activating system: arousal → arousal + circadian ✅│
│  ├─ Pons: sleep-wake transitions → energy + ultradian ✅       │
│  └─ Midbrain: dopamine → dopamine trigger ✅                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 5. Self-assessed Completeness (Not Experimentally Validated)

### By Brain Region

```
Brainstem functions       ████████░░ 80%
  ✅ Arousal, dopamine, and sleep-wake transitions complete
  ⏳ Real-time physiological feedback still missing (body signals may be added later)

Limbic system             █████████░ 90%
  ✅ Hormones, motivation, emotion, and social needs complete
  ⏳ Hippocampus/memory system needs A-Memorix integration

Cortical rational decisions ████████░░ 80%
  ✅ Prefrontal cortex framework (Planner/Gateway)
  ✅ Metacognition layer designed (D34)
  ⏳ Language areas need completion in Phase 1

Overall brain functions   ████████░░ 83%
  ✅ Energy supply chain complete (brainstem → hormones → energy)
  ✅ Decision loop complete (perception → emotion → planning → execution → feedback)
  ✅ Self-model complete (identity + timeline + metacognition)
  ⏳ Long-term memory integration (needs A-Memorix)
  ⏳ Complete language processing (needs Phase 1)
```

### By Cognitive Dimension

```
Survival and recovery (brainstem)  ████████░░ 80% ✅ Sufficient
Emotion and motivation (limbic)    █████████░ 90% ✅ Sufficient
Reasoning and planning (cortex)    ████████░░ 80% ✅ Adequate
Self-awareness (metacognition)     █████████░ 90% ✅ D34 complete
Social understanding               ███████░░░ 70% ⏳ Needs person profiles
Long-term learning                 ██████░░░░ 60% ⏳ Needs memory system
─────────────────────────────────────────
Overall                             ████████░░ 83%
```

---

## 6. Neuroscience Validation Checklist

### ✅ Neuroscience Foundations Implemented

1. **Single global workspace** → Brodmann areas 6, 8, 9, 10 (prefrontal cortex)
   - ✅ AureusBot has a unique focus (it cannot truly think about two things at once).
   - ✅ Information integration occurs in the global workspace.

2. **Hormone cascade** → hypothalamic-pituitary-target gland axis (HPA axis)
   - ✅ Single exponential decay matches the Williams-Yudkin model.
   - ✅ Parameters come from medical literature.

3. **Circadian rhythm** → suprachiasmatic nucleus (SCN)
   - ✅ Piecewise linear interpolation is sufficiently realistic.
   - ✅ Cortisol curve matches real human rhythms.

4. **Energy model** → prefrontal cortex glucose metabolism
   - ✅ The 90-minute ultradian cycle matches cerebrospinal fluid clearance rhythms.
   - ✅ Energy-decay rate matches Baumeister's ego-depletion theory.

5. **Emotion space** → Russell's circumplex model (experimental cognitive science)
   - ✅ Two-dimensional space (valence × arousal) is mainstream today.
   - ✅ Consistent with neuroimaging studies.

6. **Metacognition** → prefrontal observation of its own processes (D34)
   - ✅ Consistent with Friston's predictive-coding framework.
   - ✅ Implements "I think, therefore I am."

### ⏳ Neuroscience Foundations to Complete

1. **Memory integration** → hippocampal-cortical dialogue (Phase 3)
2. **Social brain** → person representations in the temporoparietal junction and medial prefrontal cortex (Phase 1)
3. **Body signals** → interoceptive processing in the insular cortex (future Phase)
4. **Dreams/offline processing** → REM sleep and reactivation across the brainstem-thalamus-cortex (Phase 0.6+)

---

## 7. Design Comparison: Why Not Multiple Planners?

### Neuroscience Problems with Parallel Multiple Planners

| Assumption | Actual situation | Conclusion |
|---|---|---|
| "The human brain can work in parallel" | ✓ True (basal ganglia, cerebellum, and visual cortex can operate in parallel) | ❌ But the prefrontal cortex **must** be serial |
| "Therefore planning can also be parallel" | ✗ False (planning is in the dorsolateral prefrontal cortex and is highly serial) | ❌ This would cause conflicts |
| "Locks and synchronization are enough" | ✗ False (that would not be true parallelism) | ❌ Adds complexity without benefit |

### "Parallelism" in the Human Brain

```
Prefrontal cortex (planning)  ▓▓▓▓▓▓▓▓  Highly serial
                              ↓
                 One decision at a time
                 Decisions are influenced by:
                     ↙    ↓    ↘
               Brainstem  Limbic system  Sensory input
               (parallel) (parallel)     (parallel)
```

**Key point**: multiprocessing occurs in the **constraint systems** (hormones, energy, emotion), not in the decision system itself.

### What Makes D34 Elegant

```python
# Not multiple Planners
decision = await planner.decide(context)

# Instead, multiple constraint systems influence a single Planner in real time
context.constraints = {
    "energy": bio.energy,           # contributed by the brainstem
    "risk_aversion": bio.risk_aversion(),  # contributed by the limbic system
    "social_boost": bio.social_motivation(),  # contributed by the social brain
    "meta_awareness": bio.observe_cognitive_state(),  # metacognition
}

# The Planner operates under these constraints
decision = await planner.decide(context)

# Multiple Planners are unnecessary because their influences are already in the constraints
```

This is the **perfect combination of biological parallelism and cognitive serial processing.**

---

## 8. Summary and Next Steps

### Architecture Already Implemented

- ✅ Brainstem survival functions (energy, arousal, rhythms)
- ✅ Limbic emotion and motivation (hormones, social behavior, value)
- ✅ Prefrontal rational decision framework (planning, inhibition)
- ✅ Metacognitive self-observation (D34)

### Missing Parts

1. **Dreams and offline processing** (Phase 0.6)
2. **Hippocampal-cortical dialogue for long-term memory** (Phase 3)
3. **Social-brain person representations** (Phase 1)
4. **Full language-area integration** (Phase 1)

**This is a design-stage comparison, not an experimental result; the completeness percentages are the author's self-assessment.**
