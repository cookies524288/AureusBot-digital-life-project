# AureusBot

**An independent digital life.**

[Chinese version](README.md)

AureusBot runs on your own computer, independently of any chat platform. Models interpret messages, propose plans and compose replies. The kernel decides whether to act: body signals, emotions and feedback from earlier actions affect attention and reply strategy, not just the dashboard.

It is first a companion. It talks with you in a human-like way and offers emotional support. When work needs doing, it only outsources specialist tasks to other agents. Its own part is limited to deciding, delegating, accepting results, and reporting. These abilities arrive step by step, following the roadmap.

## Status

The cognitive kernel has completed Phases 0 through 2. In Phase 3, a test bot retained its Aureus persona while importing MaiBot memories, expressions, slang and relationship history. Live delivery and recall of pre-migration memories were verified in the authorized QQ group and direct conversation. The maintainer accepted work through `13b80d9de`. Phase 3 governance is in progress. Archived task results describe the versions reviewed at the time. [Roadmap](docs/08-roadmap.md#phase-3--memory-and-relationships-final-review) · [Current work](docs/handoff.md) · [Task register](docs/tasks/README.md) · [Migration acceptance record](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.9.md) (in Chinese)

## Quick start

Run these commands from the project root for a fresh checkout using its default data directory. Start with that directory idle. Terminal chat can attach to an existing instance, and `--fake` selects fake organs only when starting a new one. You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                         # install dependencies
uv run aureus --home ./aureus_home init         # create the data root
# Copy config/identity.example.toml to aureus_home/config/identity.toml, then fill it in
uv run aureus --home ./aureus_home chat --fake  # try the fake Planner and Replyer
# Enter /quit and wait for the terminal chat to exit before continuing
uv run aureus lab list                          # list registered experiments
```

On Windows x64 the desktop console requires the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Run `.\Aureus.exe --fake` from PowerShell to continue with fake organs. A new instance started by double-clicking `Aureus.exe` uses real models. Configure the Planner and Replyer in `config/models.toml` under the selected data root first. See [model management](docs/15-model-management.md).

Closing the window hides it to the tray. Click the tray icon or launch again to restore it. Use Exit in the tray menu to stop Aureus.

While Aureus runs, a browser can open the same console at [http://127.0.0.1:28976](http://127.0.0.1:28976) or the configured port. The desktop and browser maintain separate login sessions and local display preferences. The desktop title bar provides the installation folder, Back, Forward, and the source and license dialog. The browser keeps the dialog in its sidebar.

The CLI checks `--home` first, resolving relative paths from the working directory, then `AUREUS_HOME`, which requires an absolute path after user-directory expansion. The desktop checks `AUREUS_HOME` first, then the legacy project-root `aureus-home.txt` pointer. This UTF-8 file must name an existing directory by absolute path. Invalid contents stop startup. Pass that path explicitly for CLI maintenance. Both entry points default to `aureus_home/` in the checkout root. Installations without `pyproject.toml` default to the system user data directory.

Before updating, confirm the active data root, shut down normally and back up the entire directory. After updating the checkout, run `uv sync` from the project root and restart through the original entry point. ZIP exports omit credentials and other local files. When moving an external root to the Windows default, copy it to an empty destination while stopped. Verify the copy before switching and retain the original. [Data and updates](docs/14-user-data.md) · [Windows cutover](docs/default-home-cutover.md)

The full check, `uv run python scripts/check.py`, covers formatting, types, architecture and tests; see the [development guide](docs/11-dev-guide.md) for the release workflow.

Aureus shares memory and its behavior timeline across conversations. A prompt reminds it to protect private information. Keep passwords, financial details and other sensitive information out of chat. [Disclosure rules](docs/06-safety.md#shared-memory-and-disclosure)

---

QQ uses OneBot v11 over a forward WebSocket. Local protocol tests cover the client. Qualification of specific bridge builds is pending. [Setup](docs/13-references-and-migration.md#26-qq-channel-and-web-access) · [Compatibility list](docs/03-subsystems.md#qq-bridge-compatibility)

## Four core traits

| Trait | Meaning | How it is achieved |
|---|---|---|
| **Independent** | Does not depend on any platform or model vendor | Its own process and data directory. Platforms are pluggable channels, and models are replaceable organs. |
| **Continuous** | Its experience is one unbroken line, and restarts do not erase it | One timeline that only grows. All state is persisted. It knows how long it slept. |
| **Unique** | At any moment there is only one of it, the same one on every platform | A single-instance lock. The timeline never forks. All channels share one attention, one memory, and one set of relationships. |
| **Autonomous** | Acts on its own state and plans even when nobody is talking to it | An always-on heartbeat loop and its own agenda. Driven by real body signals, and limited by budget and permissions. |

## Two principles

**The LLM is an organ, not the subject.**
Identity, body, emotion, memory, and relationships belong to the core program, and they change only by its code rules. The LLM understands, thinks, and speaks, but it can only offer suggestions. It cannot rewrite any state directly.

**No decoration.**
Every internal feeling must meet two requirements:

1. It comes from real, measurable signals, such as budget, load, faults, and time. It does not come from text the LLM invents.
2. Code changes its behavior for real, such as switching models, slowing down, or asking for approval. A line in the prompt that says "you are tired" does not count.

If a state cannot meet both requirements, it is not implemented.

---

## Two parts

| Part | Contents | Notes |
|---|---|---|
| **Part 1: Cognitive kernel** | Core skeleton; four persona layers; self-monitoring (body signals); feedback-driven behavior (confidence, hormones, mood, autonomous action); terminal and web channels; observation console and experiment bench | See [docs/12-kernel.md](docs/12-kernel.md) |
| **Part 2: Extensions** | Long-term memory; QQ and other platforms; cross-platform identity; operating a computer; outsourcing and skills; internet life | Added on top of the kernel step by step |

## Subsystems

The table includes planned capabilities. Computer control, specialist delegation and writing skills belong to later phases of the [roadmap](docs/08-roadmap.md).

| Group | Subsystem | Code name | Summary |
|---|---|---|---|
| Who it is | Identity | `identity` | Identity facts and four persona layers: immutable character, mutable character, behavior style, expression style |
| | Body | `body` | Energy, fatigue, stress, global boredom, and sleep |
| | Hormones | `hormones` | Short-term feelings on a scale of minutes: anger, pleasure, low mood, surprise |
| | Mood | `mood` | Overall mood on a scale of hours to days |
| What it has lived through | Timeline | `timeline` | Append-only record of significant events and action outcomes. The inbox holds QQ originals |
| | Memory | `memory` | Indexes experiences and knowledge locally and preserves links to the source evidence |
| | People | `people` | One profile for each person it knows, whichever platform they use |
| | Skills | `skills` | Ways of doing things it has learned, which it can summarize and write itself |
| How it thinks and acts | Heartbeat | `heartbeat` | The always-running main loop. Each beat decides what to do next |
| | Attention | `attention` | What it focuses on right now, and what goes into the prompt |
| | Agenda | `agenda` | Scheduled work, commitments, decaying thoughts and manually maintained memos |
| | Organs | `organs` | The single entry point for all LLM calls: planner, replier, judge, summarizer, vision |
| | Actions | `actions` | Sending messages, calling tools, operating a computer, outsourcing work |
| | Feedback | `feedback` | Writes an expectation before acting, compares it with the result, and learns from the gap |
| Its world | Channels | `channels` | Terminal, web and QQ |
| | Safety | `safety` | Permissions, approval, audit, budget ceiling, and emergency stop. Applies to every layer |

Two more tools: the **observation console** (`monitor`) shows its body signals, emotions, attention, timeline, and spending at any time. The **experiment bench** (`lab`) runs reproducible experiments that compare settings on and off.

## Existing projects it builds on

| Purpose | Project | How it is used |
|---|---|---|
| Long-term memory | [A_memorix](https://github.com/A-Dawn/A_memorix) | Migration source and selected retrieval and organization algorithms. Aureus manages storage and retrieval locally |
| Human-like speech | [MaiBot](https://github.com/Mai-with-u/MaiBot) | Reference for the planner and replier split, speaking style, group chat behavior, and platform adapters |
| Operating a computer | [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | Planned for a restricted local environment in Phase 4 |
| Local models | [Ollama](https://github.com/ollama/ollama) | Embeddings and light tasks on a local GPU |

For the reasons behind these choices, see [docs/07-tech-stack.md](docs/07-tech-stack.md).

## Relationship with MaiBot

AureusBot is an independently developed derivative of MaiBot. It adapts GPL-3.0 code from MaiBot to split and merge replies, format memory references, match slang, normalize learned expressions, and map person identifiers. Its long-term memory also adapts validity filtering, full-text ranking, and time-based decay from A_Memorix. AureusBot as a whole is licensed under AGPL-3.0. [MaiBot upstream](https://github.com/Mai-with-u/MaiBot) · [Upstream license](https://github.com/Mai-with-u/MaiBot/blob/main/LICENSE) · [Third-party notice](THIRD_PARTY.md) · [AureusBot license](LICENSE)

## Documents

Start with the [developer handbook](docs/handbook/README.md) for current mechanisms, configuration, interfaces and source links.

```text
docs/
├── 01-vision.md                    Goals and boundaries (read first)
├── 02-architecture.md              Overall architecture and main loop
├── 03-subsystems.md                Responsibilities and rules of each subsystem
├── 04-body-signals.md              Body signals: inner sensations tied to real signals
├── 05-people.md                    Relationships and cross-platform identity
├── 06-safety.md                    Safety and permissions
├── 07-tech-stack.md                Technology choices and budget
├── 08-roadmap.md                   Roadmap and acceptance criteria
├── 09-glossary.md                  Glossary
├── 10-decisions.md                 Decision log and open questions
├── 11-dev-guide.md                 Development guide (read before writing code)
├── 12-kernel.md                    Part 1: cognitive kernel
├── 13-references-and-migration.md  Reference projects, license findings, MaiBot data migration
├── 14-user-data.md                 User data kept apart from the program: data root, updates, export and import
├── 15-model-management.md          Model management: providers, models, and organs
├── 16-organ-architecture.md        Early organ architecture draft (partly superseded by later decisions)
├── 17-neuroscience-optimization.md Early biological model proposal and later decisions
├── 18-neuroscience-completeness.md Neuroscience mapping (self-assessment, not experimentally validated)
├── 19-code-review.md               Phase 0 code review and follow-up fixes
├── tasks/                          Current tasks and links to accepted revisions
└── archive/                        Local copies of early drafts and accepted task records
```

Suggested reading order: 01, 02, 12, 08. To see how the code is organized, read 11.

## Contributing

AI writes most of the code. The maintainer shapes the project, makes design decisions, and reviews the results. Issues are welcome, including design flaws. Project documentation is in English. Historical records retain their original language.

## License

[AGPL-3.0](LICENSE) (GNU Affero General Public License v3.0). See [D12](docs/decisions-archive-d1-d200.md#d12--许可证2026-11-15).

---
