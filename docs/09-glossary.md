# 09 · Glossary

> Plain-language explanations of terms used in this project.

---

## 1. Project Terms

| Name | Code name | Explanation |
|---|---|---|
| AureusBot | `aureus` | The project's public name (D47). Package names, commands, and environment variables in code continue to use `aureus`; they are not being renamed for now |
| Core | `core` | Owns runtime state and coordinates startup and shutdown for one active instance per data root |
| Identity | `identity` | Who it is and who it wants to become: identity facts and the four persona layers |
| Identity facts | `facts` | Structured information for the program: name, gender, birth date, user, and the user's accounts |
| Immutable persona | `immutable` | The foundational persona written by the user; it can never change itself. Injected into all organs |
| Mutable persona | `mutable` | The kind of being it wants to become, gradually changed by real experiences; injected into all organs |
| Behavior style | `behavior_style` | How it acts: when to speak and how to respond; injected into the planner |
| Expression style | `expression_style` | How it speaks: tone, sentence length, and catchphrases; injected into the planner and replyer |
| Injection | — | Adding persona, state, and other content to the prompt for an organ |
| Body | `body` | Bodily sensations grounded in real signals |
| Energy | `energy` | Today's remaining budget as a proportion of today's allowance |
| Fatigue | `fatigue` | Recent delivered chat turns, weighted by elapsed time, with split replies counted once (D380) |
| Stress | `stress` | Load caused by recent failures and timeouts |
| Global boredom | `boredom` | Rises over time since the last completed effective activity; at a threshold it can prompt proactive group browsing, Qzone visits, and similar activity (D368) |
| Sleep | `sleep` | The duration of shutdown or computer sleep; also the period for overnight organization |
| Hormones | `hormones` | Short-term emotions on a scale of minutes: triggered by events and decaying according to a half-life |
| Anger / joy / hurt / surprise | `anger` / `joy` / `hurt` / `surprise` | The four short-term emotions in the initial version |
| Empathy | `empathy` | After recognizing another person's or animal's emotion, it feels a similar emotion; the stronger its affinity, the stronger the response. One source of hormone triggers |
| Affinity | `affinity` | How much it likes someone, scored from 0 to 100 |
| Half-life | — | The time required for a concentration to fall by half. With a 10-minute half-life, half remains after 10 minutes and one quarter after 20 minutes |
| Mood | `mood` | Overall tone over hours to days, determined by accumulated hormones, success or failure of actions, and bodily state |
| Timeline | `timeline` | The shared append-only sequence of significant events and receipts. QQ chat originals live in the inbox |
| Diary | `diary` | A daily summary organized from the timeline in Markdown format |
| Visibility scope | `visibility` | A source marker describing “who may know” a record; used only for display and traceability, not to trim memory, summaries, or context (D218) |
| Memory | `memory` | Subsystem for long-term indexing, consolidation, maintenance and recall. The [four time scales](02-architecture.md#memory-across-four-time-scales) also involve attention, heartbeat and people |
| Instantaneous memory | Current scene | Messages, page, media and tool results available now. The last dispatched input is a separate recorded view |
| Interaction context | [3.275](02-architecture.md#shared-interaction-context) | Ordered identity, memory, current state, ongoing activity, live page and decision shared by interactive roles |
| Current page | `【当前页面信息】` | The one effective scene, including location, visible content, page state and available objects. Earlier tool pages are historical observations |
| Reply target | `target_record_id` | A signed handle for an admitted message or notice. Native QQ candidates and Qzone thread identifiers have separate eligibility checks |
| Dispatch snapshot | `model_context_text` and request origin | Last attempted main Planner input, recorded separately from live memory. Authenticated inspection includes ordered roles, media references and tools under D500 |
| Short-term memory | `FocusMemory` | [A bounded view](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md) of recent conversations, observations and action outcomes with a safe activity continuation |
| Experience group | `ExperienceGroup` | One short-term slot containing a single admitted original or up to five contiguous observations of one Qzone thread on the same visit |
| Mid-term memory | `working_memory_summary` | One rolling account of older groups updated during idle time, with reflection kept separate |
| Long-term memory | `MemoryIndex` and source owners | Experiences and knowledge retrievable after recent context fades, including supported facts, profiles and relationships |
| Working memory | `WorkingMemory`, `FocusMemory` | Existing implementation names for local context boundaries, recent selections and rolling context. Only the selected path currently schedules compaction |
| Episodic memory | `episodes` | An encounter tied to participants, time and circumstances. `lived_episode` identifies an eligible local experience. Imported episodes retain their original provenance |
| Semantic memory | Facts and knowledge | Supported knowledge about people, events and the world. Corrections can change the current claim while preserving a historical encounter |
| Original | `FocusItemKey` for selected records | Source record identified by its store and ID. A reference, summary and retrieved excerpt can point to the same original |
| Self-activity | `working_memory_activity_log` | Bounded history of safe tool details, navigation, actions and eligible thoughts. Completion requires a receipt |
| Reflection | `nightly_reflection` | An interpretation of eligible material, separately scheduled under D442. Its historical name survives daytime operation |
| People | `people` | Person profiles, account links, and relationship impressions |
| Person profile | `person` | One profile for each person it knows, identified by (platform, account ID); the user is also one of these profiles |
| Contact | `contact` | A person profile other than the user's; a new account is a new contact |
| Skills | `skills` | Methods it has learned for doing things |
| Heartbeat | `heartbeat` | The always-running main loop; each beat decides what to do next |
| Attention | `attention` | Determines what it focuses on now and what goes into the prompt |
| Inbox | `InboxStore` | Owns platform chat originals, intake evidence and read cursors |
| Context | `context` | Everything shown to the large model for each call |
| Agenda | `agenda` | Scheduled work, commitments, thoughts and memos |
| Thought | `thoughts` | Short-lived autonomous idea whose strength decays over time under [D501](10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23) |
| Memo | `memos` | Persistent note with a revision for edits and deletion. [Capacity](tasks/round15.md#r145--capacity-at-startup-and-on-ordinary-operations) controls additions. Reads preserve every entry. |
| Interests | `interests` | What it is interested in: initial interests written by the user, plus interests it changes by rule based on conversations with the user (D79); exploratory downtime selects topics from here |
| Findings | `findings` | An interesting fact found while exploring an interest, recorded with its webpage source; it can bring it up during proactive contact (D79) |
| Organs | `organs` | Unified entry point for all large-model calls |
| Planner | `planner` | Organ that proposes the next action and can include an emotional assessment of incoming messages |
| Subagent | `subagent` | Independent-context tool executor dispatched by the planner: makes multiple calls to authorized tools and returns only concise conclusions to the planner; does not speak externally (D339) |
| Replyer | `replyer` | Organ that turns the planner's intent into human-like language (inspired by MaiBot) |
| Judge | `judge` | Organ used for separate checks of expression quality, persona changes and session notes |
| Summarizer | `summarizer` | Organ that writes diaries, distills memories, organizes impressions, and proposes persona adjustments |
| Vision | `vision` | Model capability for visual input. The `vlm` organ describes images. Visual Planner and Replyer routes can also receive images [directly](15-model-management.md#model-kinds-and-routes) |
| Actions | `actions` | Turn decisions into real actions |
| Delegate | `delegate` | Assign specialist work to another agent and then review the result |
| Feedback | `feedback` | Compare expectations with outcomes and learn from the difference |
| Expectation | `expectation` | The “what I expect to happen” record written before an action |
| Confidence | `confidence` | The actual historical success rate for a category of tasks |
| Channels | `channels` | Ways of interacting with the outside world, such as terminal, web, and QQ |
| Perception | `perception` | A unified format into which a channel translates external messages |
| Safety | `safety` | Permissions, approvals, auditing, budget limits, and emergency stop |
| Permission level | L0–L4 | Risk level of an action; see 06-safety.md |
| Emergency stop | — | Immediately pause all actions |
| Snapshot | `data/snapshots/` | Holds pre-migration database copies and pre-import ZIPs with [different coverage](14-user-data.md#4-export-and-import) |
| Time rewind | — | Proposed restore event in the [early design](01-vision.md). Current recovery uses checked backups and explicit replacement |
| Single-instance lock | — | Restricts each data root to one active instance |
| Monitor | `monitor` | Standalone read-only viewer. The authenticated [console Monitor](handbook/frontend.md#pages-and-routing) also provides explicit memo commands |
| Lab | `lab` | Tool for reproducible on/off comparison experiments |
| Clock | `clock` | The sole source of time for all subsystems; can be accelerated during experiments |
| Fake organ | — | Substitute organ for experiments: returns preset results and reports simulated usage without spending money |
| Roleplay mode | — | Control group: turns off all real-signal mechanisms and relies only on persona prompts to have the large model simulate state |

---

## 2. Terms Related to Theory

| Term | Plain-language explanation |
|---|---|
| Cognitive core | The project's first part: a minimal cognitive system centered on persistent state and a heartbeat loop, with large models as organs |
| Self-monitoring | The system continuously measures its real state: cost, load, failures, time, and outcomes of actions |
| Feedback-driven | Monitored outcomes feed back into behavior regulation, forming a closed loop |
| Metacognition | “Cognition about one's own cognition,” such as knowing how confident one is about something |
| Interoception | Perception of internal bodily state, such as hunger, tiredness, or a fast heartbeat in humans |
| Homeostatic regulation | A regulatory mechanism that keeps bodily state within an appropriate range |
| MAPE-K | A closed loop in autonomic computing: Monitor, Analyze, Plan, Execute, centered on shared Knowledge |
| Confidence calibration | If it says it is 80% confident, it should actually succeed about 80% of the time; the closer these are, the better calibrated it is |
| ECE | Expected Calibration Error: measures the difference between stated confidence and actual success rate; lower is better |
| Brier score | The mean of (confidence − actual outcome)² over predictions; lower is better |
| Godspeed scale | Common questionnaire measuring how human-like people perceive a robot or AI to be, across anthropomorphism, animacy, likability, perceived intelligence, and perceived safety |
| Control group | The “ordinary approach” used for comparison; in this project, roleplay mode |

---

## 3. General Technical Terms

| Term | Plain-language explanation |
|---|---|
| API | Agreed-upon way for programs to call one another. “Calling a model API” means sending text to the model provider's server and receiving generated text |
| token | Unit used to measure model billing and input length; one Chinese character is roughly one or two tokens |
| Prompt | Text instructions and materials sent to a large model |
| Local model | A model running on your own GPU; it costs no API fees but uses the GPU |
| Vector / embedding | Converts text into a sequence of numbers; texts with similar meaning have similar numbers. Used for semantic search |
| MCP | A standard connector for AI to call external tools, like USB: if both ends support it, they can connect |
| ACP | Communication rules for programs to assign work to one another |
| Skill | A folder with a `SKILL.md` instruction file (and optionally scripts) that teaches an agent how to perform a task |
| agent | AI program that can call tools and complete a task in multiple steps |
| Adapter | Code that translates a platform's message format into ours |
| Async / asyncio | A way for one thread to handle many tasks at once instead of idling while waiting for network responses |
| SQLite | A database stored as a single file |
| TOML | Configuration-file format using `name = value`; easier to read than JSON and supports comments |
| git / commit / branch | Code archiving system. A commit saves a checkpoint; a branch creates a parallel line for experiments without affecting the main line |
| Virtual environment / .venv | Python environment dedicated to a project; installed libraries are used only by that project and do not affect other programs on the computer |
| Virtual machine | A simulated computer inside your computer; problems inside do not affect the host |
| Sandbox | Isolated test environment; code breaking inside it cannot harm the outside environment |
| Prompt injection | Instructions hidden in webpages or messages to trick AI into carrying them out |
| On/off comparison / ablation | Turn off a component and see whether behavior changes, to establish whether it is useful |
| Circuit breaker | Automatically pause something after repeated errors to prevent further failures |

---

## 4. Names in Old Drafts

Names from early drafts (now moved to `docs/archive/`) and their current equivalents:

| Old name | Current name |
|---|---|
| MirrorSelf | Identity `identity`: immutable layer maps to immutable persona; mutable layer maps to mutable persona and the two styles |
| MindDome, Spotlight | Attention `attention` |
| Soma | Body `body` + hormones `hormones` + mood `mood` |
| OrganBus | Organs `organs` |
| Executive | Heartbeat `heartbeat` + attention `attention` |
| PredictionLoop | Feedback `feedback` |
| Hippo | Memory `memory` |
| Thread | Timeline `timeline` + diary |
| Warden | Safety `safety` |
| Adapter, Sensory | Channels `channels` |
| Effector | Actions `actions` |
| Percept | Perception |
| Intent | Decision |
| CognitiveFrame | Context |
