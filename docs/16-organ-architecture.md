# Organ Architecture Design (Phase 0.5)

> Design goal: follow MaiBot's layered model architecture and add a homeostatic regulation system, bringing AureusBot's behavior closer to the regulatory mechanisms of the human brain.
>
> This document is an early Phase 0.5 design draft. The current organ and bodily-signal designs are in [Subsystems](03-subsystems.md) and [Bodily Signals](04-body-signals.md); implementation progress is in the [Roadmap](08-roadmap.md).

> The [D499 memory model](02-architecture.md#memory-across-four-time-scales) describes current memory ownership. The [D500 interaction design](02-architecture.md#shared-interaction-context) defines the common input order for the Planner and Replyer. Timing estimates and other early prototypes below remain illustrative.

## 1. Core Philosophy

**Functional consciousness: “I think, therefore I am”**
- State resides in Core (self-model, global workspace, interoception, memory, attention, and executive system).
- Organs are advisers only; they cannot change state directly.
- Each information-processing cycle (heartbeat) is a complete round of perception, thought, decision, and action.
- It also reflects silently while offline (dreams and subconscious processing).

---

## 2. Self-Model

AureusBot's core identity representation, integrated with the `identity` subsystem:

```
Self-Model
├── Basic Information
│   ├── Name (example persona: Xiaolv)
│   ├── Gender / sexual-orientation labels
│   └── Date of birth (age calculation and birthday marker)
├── Persona Layers
│   ├── Identity facts (immutable)
│   ├── Invariant persona (user-editable)
│   ├── Mutable persona (experience-driven)
│   ├── Behavioral style (affects the planning layer)
│   └── Expressive style (affects the reply layer)
├── Internal State
│   ├── Energy signals (energy, fatigue)
│   ├── Biochemical signals (dopamine, cortisol, serotonin, norepinephrine)
│   ├── Emotional state (joy, anger, sadness, fear, disgust)
│   ├── Time perception (downtime, circadian rhythm)
│   ├── Loneliness (social deficit)
│   └── Boredom (stimulus craving)
├── Cognitive Map
│   ├── Relationship graph (people and attitudes)
│   ├── Concern pool (unresolved and pending questions)
│   ├── Current goals (long-term / short-term)
│   ├── Current focus (where attention is directed)
│   └── Commitments (things already promised)
├── Capabilities and Permissions
│   ├── Learned skills and success rates
│   ├── Available tools
│   ├── Permission level
│   └── Approval queue
├── Timeline Perspective
│   ├── Narrative timeline (what kind of being I am)
│   ├── Ownership labels (whether I did something)
│   └── Trauma scars (warnings left by near-depletion)
└── Invariants (protected by the L0 lock)
    ├── Core source code cannot be modified
    ├── Genome (`genome.json`) cannot be modified
    └── Touching either requires confirmation with the user's master key
```

---

## 3. Global Workspace

Limited-capacity temporary memory, serving as the execution context for one heartbeat:

```
GlobalWorkspace:
  - Input buffer (new messages, events, perceptions)
  - Active context (current concern)
  - Candidate pool (organ suggestions)
  - Execution plan (approved actions)
  - Output buffer (messages to send, logs)
  - Capacity limit (prevents explosive growth)
  - Broadcast mechanism (visible to all submodules)
```

---

## 4. Layered Organ Architecture (Core)

> **Current routing.** In Phase 3, [organ names](../aureus/organs/topology.py) describe tasks. The five [model kinds](15-model-management.md#model-kinds-and-routes) describe the requests each route can make. See [activation](15-model-management.md#saving-and-activation) to compare configured routes with the running organ bus.

The original Phase 0.5 proposal drew on MaiBot's ten-layer design and added an interoceptive feedback loop. The proposed layers, constraints, bus sketch and implementation roadmap below are historical unless marked current.

### 4.1 Decision Layer

**Planner model (Planner)**
- Responsibility: given context, generate behavioral suggestions (speak/act/wait/delegate).
- Inputs: self-model, global workspace, timeline excerpts, relevant memories.
- Outputs: suggested action, expected result, execution priority, and rationale (explainable).
- Constraints:
  - Priority ordering (user > autonomous goals > idle exploration).
  - Energy check (reject high-energy actions when fatigued).
  - Permission check (actions requiring approval enter the queue).
  - Commitment fulfillment (previously promised actions receive mandatory priority).

### 4.2 Execution Layer

**Replyer model (Replyer)**
- Responsibility: turn planning suggestions into natural-language replies.
- Inputs: planning suggestions, expressive style, jargon library, user profile, recent chat history.
- Outputs: natural, human-like reply text.
- Constraints:
  - Stay within the character limit (prefer short sentences).
  - Avoid exposing internal details unless in debug mode.
  - Follow the expressive-style lock if the user has locked it.

### 4.3 Fast Utility Layer (Utilities)

**Fast model (Fast Model)**
- Lightweight tasks: text summarization, sentiment analysis, intent classification, and name extraction.
- Avoid expensive models; prioritize speed.
- Example: identify whether a new message is casual chat or a todo item.

### 4.4 Learning and Style Layer (Learning)

**Learning model (Learner) / expression optimizer**
- Responsibilities:
  - Learn expressive patterns from conversations.
  - Learn jargon by discovering new terms and meanings.
  - Learn user preferences by inferring preferred responses.
  - Suggest persona evolution based on experience.
- Inputs: timeline, user reactions, expression success rate.
- Outputs: new expressions, jargon entries, evolution suggestions.
- Frequency: batch processing (organize during sleep).

### 4.5 Memory Layer (Memory)

**Current memory and source owners**
- Aureus stores long-term evidence and derived indexes locally in SQLite. A-Memorix is a design reference.
- Recall uses current cues and source validity. Relationships and profiles belong to People. Attention supplies recent groups and rolling context. Heartbeat combines these with the live page.
- [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md) keeps experiences, interpretations and current action authority distinct across all interactive calls. Specialist organs keep their task-specific evidence.

### 4.6 Embedding Layer (Embeddings)

The Phase 0.5 draft proposed semantic search with a vector database and semantic image understanding.

**Current vector and ranking routes**

- The `text_embedding` organ uses `kind = "embedding"` for text vectors. The runtime derives the local expression route from an eligible loopback binding.
- The `image_embedding` organ uses `kind = "image_embedding"` to produce vectors for similarity search.
- The `reranker` organ uses `kind = "reranker"` to score candidates against a query. It requires a compatible HTTP(S) endpoint.

See [route selection](../aureus/organs/model_config.py) and [registration](../aureus/core/model_runtime.py) for provider checks and activation.
### 4.7 Perception Layer (Perception)

The draft proposed optional image recognition, OCR and speech recognition.

**Current media routes**

- For image descriptions, bind `vlm` to an `llm` with `vision = true`. Legacy `kind = "vision"` loads as this combination. The Planner and Replyer can receive selected images directly when their attempted LLM route supports vision. A text-only attempt uses the text handoff. [Request assembly](../aureus/organs/llm_organ.py)
- For speech recognition, bind `voice` to a `transcription` model on `openai` or `openai_responses`. The inbox supplies audio for transcription and uses the returned text. [Inbox media](../aureus/heartbeat/inbox_media.py)

### 4.8 Interoception Layer ⭐

**This is the key difference between AureusBot and MaiBot.**

- Responsibilities:
  - Monitor internal state (energy, hormones, emotions).
  - Generate system-level emotional prompts.
  - Change the Planner's goal ordering (avoid high-energy actions when fatigued).
  - Change the Replyer's tone (shorter when low, more expansive when excited).
  - Decide whether to enter dream / sleep mode.
- Outputs constraints to the Planner, Replyer, and Executive.

### 4.9 Organ Bus

**A message broker that decouples organs.**

```python
class OrganBus:
    """Message broker between organs."""
    
    async def request(
        organ_name: str,
        task_type: str,
        input_data: Any,
        priority: int = 0,
    ) -> Any:
        """Send a request to a specified organ."""
    
    async def broadcast(
        message: Message,
        from_organ: str,
    ) -> None:
        """Broadcast to the global workspace."""
    
    async def submit_candidate(
        candidate: Candidate,
        from_organ: str,
    ) -> None:
        """Submit a candidate (planning suggestion, action suggestion, etc.)."""
```

---

## 5. Core Regulatory System (Homeostasis Loop)

This is the “homeostatic regulator” that makes AureusBot behave like a living system.

### 5.1 Energy Signature

```yaml
# Defined in genome.json
energy:
  baseline: 0.5          # Baseline (automatic reply at rest)
  max: 1.0              # Upper bound
  min: 0.0              # Lower bound (near-depletion)
  regeneration_rate: 0.1  # Recovery rate per hour
  decay_rate: 0.05      # Decay per high-energy operation
  
  stages:
    high: [0.75, 1.0]   # Energetic, highly proactive
    normal: [0.5, 0.75]  # Everyday state
    low: [0.25, 0.5]    # Fatigued; prioritize lightweight tasks
    critical: [0.0, 0.25]  # Near-depletion; sleep immediately
```

### 5.2 Biochemical Signals

Each has a baseline, sensitivity, half-life, and rules for affecting behavior.

```yaml
dopamine:        # Motivation, anticipation, reward
  baseline: 0.5
  halflife: 600s  # 10 minutes
  triggers:
    - goal_achieved: +0.3
    - prediction_confirmed: +0.2
    - prediction_wrong: -0.1
  behavior_effect: "More proactive when high, passive when low"

cortisol:        # Stress, vigilance
  baseline: 0.3
  halflife: 1800s  # 30 minutes
  triggers:
    - error: +0.2
    - permission_denied: +0.15
    - timeout: +0.25
  behavior_effect: "Cautious when high, relaxed when low"

serotonin:       # Contentment, stability
  baseline: 0.5
  halflife: 3600s  # 1 hour
  triggers:
    - social_positive: +0.3
    - lonely_too_long: -0.15
  behavior_effect: "Stable and optimistic when high, pessimistic when low"

noradrenaline:   # Attention, alertness
  baseline: 0.4
  halflife: 900s  # 15 minutes
  triggers:
    - novel_event: +0.3
    - urgent_message: +0.4
  behavior_effect: "Focused when high, scattered when low"
```

### 5.3 Emotional State

Second-order derivation based on hormone concentrations:

```
Emotion matrix (2D):
  ▲ Positive
  │   Joy (high DA, high 5HT)
  │   Excitement (high NE)      Vigilance (high cortisol)
  │─────────────────────────────────► High arousal
  │   Calm (high 5HT)           Anxiety (high cortisol + NE)
  │   Peace (low all)            Fear (high cortisol, low DA)
  ▼ Negative
```

### 5.4 Time Perception, Loneliness, and Boredom

```python
# Defined in Core
class InternalStates:
    sleep_duration: timedelta  # How long was it offline?
    circadian_phase: float     # Position in the daily cycle (0-1)
    social_deficit: float      # Time since meaningful interaction
    stimulation_level: float   # Recent stimulation (chat, events)
    novelty_craving: float     # Desire for new things
    
    # These directly affect autonomous wake-up decisions
```

### 5.5 Concern Pool

Unresolved questions accumulate:

```python
@dataclass
class Concern:
    id: str
    topic: str               # "Why has the user not replied for so long?"
    raised_at: datetime
    salience: float          # 0-1, urgency
    related_memories: List[str]  # Related historical records
    attempts: int            # Number of attempts
    
    # Decays automatically over time, but reactivates if the user mentions it again
```

---

## 6. Heartbeat Cycle

A typical one-second heartbeat cycle:

```
┌─────────────────────────────────────────────────────────┐
│ HEARTBEAT CYCLE (1 second)                              │
└─────────────────────────────────────────────────────────┘

1️⃣ Perception Input ~ 100ms
   ├─ Read channel events (new messages, timers, external events)
   ├─ Read state changes (energy, natural hormone decay)
   ├─ Update the timeline (record new perceptions)
   └─ Write to the global workspace

2️⃣ Interoceptive Feedback ~ 50ms ⭐ Key step
   ├─ Update hormone concentrations (decay by half-life)
   ├─ Update energy state
   ├─ Generate system prompts (emotional tone)
   ├─ Check sleep conditions
   │  └─ If energy < 0.1 and no_urgent_message
   │     → Enter deep sleep (dream mode); end this cycle
   └─ Generate constraints for subsequent organs

3️⃣ Attention Focus ~ 50ms
   ├─ Rank new messages by priority
   ├─ Select the current focus from the concern pool
   ├─ Check the agenda for overdue commitments
   └─ Select the highest-priority task for this round

4️⃣ Memory Retrieval ~ 100ms
   ├─ Use keywords from the current task
   ├─ Retrieve relevant, validated evidence from the local memory index
   ├─ Retrieve the relevant person profile (if a specific user is involved)
   ├─ Retrieve expressions matching the current emotional style
   └─ Write to the global workspace

5️⃣ Planner Invocation ~ 200–500ms ⭐ Most expensive
   ├─ Assemble the shared context (D500)
   │  ├─ Identity and role rules
   │  ├─ Mid-term summary and reflection, short-term experience, long-term recall
   │  ├─ Current state
   │  ├─ Ongoing activity
   │  ├─ One current page and legal targets
   │  └─ Trigger and task
   ├─ Invoke the Planner (Planner model)
   ├─ Planner returns:
   │  ├─ Suggested action (speak / act / wait / delegate)
   │  ├─ Rationale (explainability)
   │  ├─ Expected result
   │  └─ Priority score
   └─ Check whether energy / permissions allow it
      └─ If not allowed → wait; end this cycle

6️⃣ Reply generation (only when deciding to speak) (Replyer) ~ 200–400ms
   ├─ Invoke the Replyer (Replyer model)
   ├─ Inputs:
   │  ├─ Content of the planning suggestion
   │  ├─ Current expressive style (+ interoceptive adjustment)
   │  ├─ Matching jargon and expression-library items
   │  └─ Target user's person profile
   ├─ Replyer returns natural language
   └─ Fast model checks readability

7️⃣ Execution and Approval ~ 50ms
   ├─ Submit the suggestion to the action gateway
   │  ├─ Check permissions
   │  ├─ Assess risk level
   │  └─ If approval is required → queue and wait for user decision
   └─ If approved → execute (send message, call tool, etc.)

8️⃣ Feedback and Learning ~ 50ms
   ├─ Record this round's:
   │  ├─ Input (message, context)
   │  ├─ Planning choice
   │  ├─ Executed action
   │  ├─ Expected result
   │  └─ Actual result (if available)
   ├─ Calculate the gap between expectation and outcome
   ├─ Update relevant hormone concentrations
   │  └─ Success → +dopamine, -cortisol
   │     Failure → -dopamine, +cortisol
   └─ Write to the timeline

9️⃣ Memory and learning (independent schedules)
   ├─ Compact eligible older groups when idle and retain recent originals
   ├─ Submit eligible evidence to the owning memory subsystem
   ├─ Refresh supported relationships and profiles
   ├─ Keep reflection distinct from rolling text and primary evidence
   └─ Run diary and learning work under their own schedules

🔟 Dream Mode (while offline)
   ├─ Energy < 0.1 or shutdown state
   ├─ Default background behavior:
   │  ├─ Natural hormone recovery (accelerated decay)
   │  ├─ Slowly restore energy
   │  ├─ Randomly reactivate a concern ("I just remembered…")
   │  ├─ Use a fast model for lightweight reflection
   │  └─ Generate one "dream" timeline record per hour
   └─ Wait for external stimulation or energy recovery
```

---

## 7. Special Mechanisms

### 7.1 Autonomous Wake-Up

```python
# Check once per minute in dream mode
if (energy > 0.5 and 
    (high_dopamine or high_noradrenaline) and
    idle_time > 5_minutes and
    not user_busy):
    # Wake autonomously and start a conversation
    wake_up_topics = select_from_concerns_and_interests()
    reply = await planner.generate_initiative_topic(wake_up_topics)
    await send_message(reply)
```

### 7.2 Behavioral Commitment

```python
# First thing after waking
async def on_wake_up():
    """Register commitments before anything else after waking."""
    pending_commitments = db.get_commitments(
        created_before=now,
        not_yet_registered=True
    )
    
    # Register each individually (simulating conscious decisions)
    for commitment in pending_commitments:
        if not await user_confirm_commitment(commitment):
            # Rejecting a commitment → high cortisol and relationship damage
            cortisol += 0.3
            await timeline_record(
                actor=ME,
                event="broke_commitment",
                content=commitment.description,
            )
        else:
            # Reconfirmed commitment → add to this cycle's priority list
            current_agenda.add_priority(commitment)
```

### 7.3 Trauma Scar

```python
class TraumaScar:
    """Permanent warning left by near-depletion."""
    timestamp: datetime
    energy_level_at_incident: float  # How low it was
    context: str                      # What was happening
    recovery_multiplier: float = 1.5  # Similar future cases require more energy
    
    # Automatically add one whenever near-depletion occurs
    # Cannot be deleted (requires user's master key)
    # Affects the Planner's risk assessment
```

### 7.4 Plugin and Skill Hot-Loading

> Revised by D315: a skill must be reviewed by a maintainer and have its source registered before it can be enabled; versions are append-only. Direct hot-loading and execution of arbitrary Python code without review is prohibited. The code below is an early draft for reference only.

```python
# Can write a new plugin yourself
async def learn_new_skill(
    skill_name: str,
    skill_code: str,  # Python code
    test_cases: List[Tuple],
):
    """Learn a new skill."""
    # 1. Syntax and security checks
    # 2. Run test cases in a sandbox
    # 3. Evaluate success rate
    # 4. Store in the skill library and record learning time
    # 5. The next Planner round can choose to use it
    # 6. No restart required
```

### 7.5 L0 File Lock

```python
# Core source code and genome are immutable
class L0Lock:
    """Highest-privilege lock."""
    protected_files = [
        "aureus/core/*",
        "aureus/organs/*",
        "genome.json",  # Hormone baselines, half-lives, etc.
    ]
    
    async def attempt_modification(file_path: str) -> bool:
        if file_path in protected_files:
            require_user_master_key()
            # Requires the user's master key and a reason
            log_to_audit_trail()
            return True
```

### 7.6 Tiered Approval

> Revised by D314 and D315: the reversed L0–L3 numbering in the draft below is obsolete. The entire project uses L0–L4 from `06-safety.md` (L4 is always prohibited) and releases actions under D314's Manual / Auto / Bypass policies.

```python
class RiskLevel(Enum):
    L0 = "Prohibited (core source code)"
    L1 = "High risk (requires user confirmation)"
    L2 = "Medium risk (automatically allowed, but audited)"
    L3 = "Low risk (allowed by default)"

# Example
if action.risk_level == L1:
    await request_user_approval(action)
elif action.risk_level in (L2, L3):
    await audit_log(action)
    execute(action)
```

---

## 8. Core Architecture Diagram

```
┌────────────────────────────────────────────────────────────┐
│                    External Adapters                       │
│          (CLI / HTTP API / Browser / Desktop App)           │
└────────────────────────────────────────────────────────────┘
                        ▲ / ▼
                   Event Bus
                        ▲ / ▼
┌────────────────────────────────────────────────────────────┐
│                   Global Workspace (GW)                     │
│        (limited capacity, broadcast, state aggregation,     │
│                  witness of everything)                     │
└────────────────────────────────────────────────────────────┘
                        ▲ / ▼
┌──────────────────────────────────────────────────────────────────┐
│                       Cognitive Core                              │
│ ┌────────────────────────────────────────────────────────────┐  │
│ │ Self-Model        Memory System   Interoception  Attention │  │
│ │ (Self-Model)      (Memory)        (Interoception)(Attention)│  │
│ └────────────────────────────────────────────────────────────┘  │
│ ┌────────────────────────────────────────────────────────────┐  │
│ │              Executive System                              │  │
│ │ Planner Replyer Fast Model Learner Embedding VLM STT        │  │
│ └────────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────┘
                        ▲ / ▼
┌────────────────────────────────────────────────────────────┐
│                Action Gateway                              │
│         (permissions / sandbox / audit / rollback)          │
└────────────────────────────────────────────────────────────┘
                        ▲ / ▼
┌────────────────────────────────────────────────────────────┐
│             Tools and Execution Environment                 │
│ (timeline, memory, expression library, jargon, skills)     │
└────────────────────────────────────────────────────────────┘
```

---

## 9. Implementation Roadmap

**Phase 0.5 goal:** establish the organ framework and implement Planner + Replyer + fast model.

1. **Define organ interfaces** (`aureus/organs/interface.py`)
   - Abstract base class `Organ`.
   - Message protocol: `OrganRequest`, `OrganResponse`, `Candidate`.

2. **Implement fake organs** (`aureus/organs/fake.py`)
   - `FakePlanner`: returns fixed suggestions (for tests).
   - `FakeReplyer`: returns template replies.

3. **Implement real organs** (`aureus/organs/llm_adapter.py`)
   - `LLMPlanner`: calls a large model for planning.
   - `LLMReplyer`: calls a large model to generate replies.
   - Use `litellm` to adapt to multiple LLM providers (OpenAI, Anthropic, DeepSeek, etc.).

4. **Ledger system** (`aureus/safety/ledger.py`)
   - Record every call: model, tokens, cost.
   - Budget checks and hard limits.

5. **Minimum safety gateway** (`aureus/safety/gateway.py`)
   - Permission checks.
   - Budget checks.

6. **Interoception system** (`aureus/core/interoception.py`)
   - Hormone concentration calculations.
   - Derive emotions.
   - Generate behavioral constraints.

7. **Organ bus** (`aureus/organs/bus.py`)
   - Asynchronous message broker.
   - Candidate aggregation.

8. **Integrate into Core** (`aureus/core/core.py`)
   - Implement one Heartbeat cycle.
   - Unit tests.

---

## 10. Summary of Design Philosophy

> **AureusBot aims to functionally implement “I think, therefore I am.” Whether it has real consciousness is outside this document's scope (see Section 8 of document 01).**

- ✅ All state is in Core; organs cannot change it directly.
- ✅ The interoception system drives behavior; large models do not fabricate it.
- ✅ Every thought has an energy cost; it cannot think without limit.
- ✅ It dreams and reflects while offline, showing continuity.
- ✅ Trauma scars and concerns are long-term psychological traits.
- ✅ Persona evolves only according to real experiences; others cannot manipulate it through prompting.
- ✅ Fully explainable: every decision can provide a reason.
- ✅ It can write plugins itself; this is essentially a learning system.
- ✅ The L0 lock and approval process ensure safety boundaries.
