# 07 · Technology Choices and Budget

> Which technologies and existing projects to use, and how to allocate the monthly API budget.
> External project status is current as of November 15, 2026. These projects change quickly; verify again before use.

---

## 1. Core Technologies

The following tools were selected according to the criteria in §1 of [11-dev-guide.md](11-dev-guide.md). Maintenance status was verified on 2026-11-15.

### 1.1 Runtime

| Purpose | Choice | Rationale |
|---|---|---|
| Language | Python 3.12+ | Matches the minimum version declared by the project; organ calls, configuration, and asynchronous tasks use the Python ecosystem |
| Concurrency | asyncio | Single-threaded event loop, built on system calls such as select/epoll |
| Database | SQLite (Python standard-library `sqlite3`) | Data is stored in local files. Timeline appends use a single writer thread; asynchronous queries use reader threads, and post-commit listeners return to the event loop |
| Data structures and configuration | pydantic | Data structures with automatic validation; configuration is checked when loaded |
| Model calls | litellm + openai (Python SDK) | litellm is a unified multi-protocol client library (MIT license) supporting 100+ providers, including OpenAI, OpenAI Responses, Anthropic, and Gemini. Switching models requires only a configuration change; litellm calls the openai SDK internally |
| Networking | httpx, websockets | Call APIs and connect to platforms |
| Web channel | FastAPI + WebSocket | Chat needs the server to proactively push messages (when it contacts you) |
| Monitor | Streamlit | Build a web dashboard in pure Python without learning frontend development; read-only database access. Kept in the `monitor` optional dependency group in pyproject; omitting it does not affect the core. Start with `aureus monitor`, bound to localhost only (D64) |
| Single-instance lock | filelock | Mature cross-platform file lock with Windows support |
| Time zones | zoneinfo (standard library) + tzdata | Handle daylight saving time by IANA time-zone name; Windows has no system time-zone database, so tzdata supplies it |
| Logging | loguru | Simpler than standard-library logging |

### 1.2 Development Tools

| Purpose | Choice | Description |
|---|---|---|
| Dependency management | uv | Fast; installs the environment with one command and locks versions |
| Formatting and linting | ruff | Automatically standardizes code formatting and detects common errors |
| Type checking | pyright | Uses type annotations to find type errors before runtime |
| Architecture checks | import-linter | Automatically checks forbidden dependency directions and protects architecture boundaries |
| Testing | pytest | Automatically checks for regressions |
| Version control | git | Every step can be reverted |

### 1.3 Experiment Analysis

| Purpose | Choice | Description |
|---|---|---|
| Data processing | pandas (not installed yet, D82) | Read experimental data from the database and organize it into tables |
| Plotting | matplotlib (optional `lab` dependency, D82) | Experiment charts |
| Metrics | scikit-learn (not installed yet; calculate Brier score and calibration curves ourselves, D82) | Ready-made Brier scores, calibration curves, and similar metrics |
| Statistical tests | scipy (not installed yet; pending E6, D82) | Statistical significance tests for experimental results |

---

## 2. External Projects

| Project | Purpose | License | Status and notes |
|---|---|---|---|
| [A_Memorix](https://github.com/A-Dawn/A_memorix) | Data migration and selected retrieval and organization algorithms | AGPL-3.0 | Aureus manages its own memory originals and derived indexes; it does not need the upstream service running or the same-named dependency installed. See the [third-party code inventory](../THIRD_PARTY.md) for the ported scope |
| [MaiBot](https://github.com/Mai-with-u/MaiBot) | Reference for human-like expression, group-chat behavior, and QQ official and WeChat ClawBot adapters | GPL-3.0 | Very active. Study and port only; not a runtime dependency |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | Computer control (Phase 4) | MIT | Active; called through MCP |
| [Ollama](https://github.com/ollama/ollama) | Local model service | MIT | Active |
| [Mindcraft](https://github.com/mindcraft-bots/mindcraft) | Play Minecraft (Phase 6) | MIT | Active |
| [OpenClaw](https://github.com/openclaw/openclaw) | Reference for multi-platform gateway, stranger pairing, and skill ecosystem | MIT | Very active. It is centered on large-model agents and has a different philosophy; reference only, no dependency |
| Agent S, Microsoft UFO, cua | Alternative computer-control solutions | Apache-2.0 / MIT / MIT | Reassess in Phase 4 |

---

## 3. Explicitly Excluded

| Excluded option | Reason |
|---|---|
| Build as a MaiBot plugin | MaiBot creates a separate runtime instance for each chat, identifies people by platform account, and uses a large model as decision-maker. This is the opposite of a “single, cross-platform individual”; a plugin cannot change that structure |
| Unofficial QQ protocols (NapCat, etc.) | NapCat stopped maintenance on 2026-11-12; the reason was not made public, and the community speculated about legal pressure. Unofficial protocols also risk account restrictions or bans |
| UI-TARS-desktop | Archived and no longer maintained |

---

## 4. Model Roles

Choose providers after measuring price and human-like quality in Phase 1. Put the choice in configuration so it can be changed at any time.

| Organ | Requirement | Placement |
|---|---|---|
| Replyer `replyer` | Strong Chinese, natural expression, human-like | Cloud, mid-range price |
| Planner `planner` | Accurate judgment and planning | Cloud, low call volume |
| Judge `judge` | Cheap and fast | Local small model or lowest-cost cloud model |
| Summarizer `summarizer` | Cheap, high volume | Local small model or inexpensive cloud model, in overnight batches |
| Vision `vision` | Understand screenshots | Prefer a local vision model; use cloud if insufficient |
| Embeddings | Memory retrieval | Local, always available |

**What a consumer GPU with 16 GB VRAM can do**: keep one Chinese embedding model resident; run a quantized 7B–14B small model on demand for judgment and summarization; later, try a local vision model. Laptop GPUs generate heat and consume power, so yield the GPU when the user is gaming—this is exactly what the “host utilization” signal is for.

**Cost of persona injection**: immutable and mutable persona layers must be injected into organs (see [03-subsystems.md](03-subsystems.md)). Some providers discount prompt prefixes that hit cache, but ordering prompts alone does not establish a cache hit or faster execution. Decision 3.66 retains the existing prompt structure and observes reported cached tokens and per-stage timing; see “Reply Path Measurement” in [15-model-management.md](15-model-management.md).

---

## 5. Budget

**Enforced rules** (implemented in code; see [04-body-signals.md](04-body-signals.md)):

- Set a hard monthly limit in configuration.
- Daily allowance = remaining budget ÷ remaining days.
- Reserve 15% of the daily allowance exclusively for responding to the user.

**Allocation reference** (adjust based on actual data after Phase 1):

| Purpose | Share |
|---|---|
| Talking with people (planner + replyer, including user reserve) | 60% |
| Autonomous activity (proactive contact, exploration, agenda) | 15% |
| Organization (diary, memory, impressions) | 10% |
| Vision and computer control (starting in Phase 4) | 10% |
| Contingency | 5% |

The two most **expensive** scenarios are **group chat** and **screen observation**. Do not call a model for every group-chat message; first use rules to decide whether to speak, as MaiBot does. Strictly limit screen-observation frequency and prefer local models. Fees for delegating work to coding agents are separate and require individual approval.

---

## 6. License

- The project uses AGPL-3.0 (see D12 and the `LICENSE` file at the repository root). A_Memorix is AGPL-3.0 and code ported from MaiBot is GPL-3.0; they can be combined, and using AGPL-3.0 for the whole project is simplest.

---

## 7. Development Environment

- Develop and test on Windows 11; the Phase 4 virtual-machine approach is based on its built-in Hyper-V.
- Editor: VS Code recommended.
- uv, git, Ollama.
