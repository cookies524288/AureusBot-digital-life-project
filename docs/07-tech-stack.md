# 07 · Technology Choices and Budget

> Which technologies and existing projects to use, and how to allocate the monthly API budget.
> External project status reflects the review on November 15, 2026. Verify maintenance and licensing again before adoption.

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
| Model calls | LiteLLM and HTTPX | Eligible loopback `openai` chat routes use direct HTTP. Other chat routes use LiteLLM. Zero-priced loopback `openai` and `openai_responses` text embeddings can use direct HTTP. Image embeddings and reranking use dedicated HTTP requests. [Chat routing](../aureus/organs/http_transport.py) · [Embedding](../aureus/organs/embedding_organ.py) · [Reranking](../aureus/organs/reranker_organ.py) |
| Networking | httpx, websockets | Call APIs and connect to platforms |
| Web channel | FastAPI + WebSocket | Chat needs the server to proactively push messages (when it contacts you) |
| Monitor | Authenticated React console and optional Streamlit viewer | The console provides `/monitor` and `/monitor/logs`, including memo controls in the status view. Install the optional `monitor` dependency for `aureus monitor`, a separate loopback-only viewer with read-only database access (D64). [Console pages](handbook/frontend.md#pages-and-routing) · [Viewer command](../aureus/cli/monitor_command.py) |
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

This table records the original project survey and proposed uses. For software actually incorporated into Aureus, see the [dependency manifest](../pyproject.toml) and [third-party code inventory](../THIRD_PARTY.md).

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

These were the original exclusions. D3 limited QQ to official interfaces. D89 specified a migration baseline and D93 authorized a particular test deployment. Aureus now implements a [OneBot WebSocket connection](13-references-and-migration.md#26-qq-channel-and-web-access). D511 extends D3 to [individually verified bridge releases](03-subsystems.md#qq-bridge-compatibility). [Early decisions](decisions-archive-d1-d200.md)

| Excluded option | Reason |
|---|---|
| Build as a MaiBot plugin | MaiBot creates a separate runtime instance for each chat, identifies people by platform account, and uses a large model as decision-maker. This is the opposite of a “single, cross-platform individual”; a plugin cannot change that structure |
| Unofficial QQ protocols (NapCat, etc.) | NapCat stopped maintenance on 2026-11-12; the reason was not made public, and the community speculated about legal pressure. Unofficial protocols also risk account restrictions or bans |
| UI-TARS-desktop | Archived and no longer maintained |

---

## 4. Model Roles

The table and hardware estimates describe the original deployment proposal. Actual provider selection and organ bindings come from [model configuration](15-model-management.md).

| Organ | Requirement | Placement |
|---|---|---|
| Replyer `replyer` | Strong Chinese, natural expression, human-like | Cloud, mid-range price |
| Planner `planner` | Accurate judgment and planning | Cloud, low call volume |
| Judge `judge` | Cheap and fast | Local small model or lowest-cost cloud model |
| Summarizer `summarizer` | Cheap, high volume | Local small model or inexpensive cloud model, in overnight batches |
| Vision `vision` | Understand screenshots | Prefer a local vision model; use cloud if insufficient |
| Embeddings | Memory retrieval | Local, always available |

**What a consumer GPU with 16 GB VRAM can do**: keep one Chinese embedding model resident; run a quantized 7B–14B small model on demand for judgment and summarization; later, try a local vision model. Laptop GPUs generate heat and consume power, so yield the GPU when the user is gaming—this is exactly what the “host utilization” signal is for.

The original plan assumed repeated persona material could benefit from provider caching. The [interaction context](02-architecture.md#shared-interaction-context) defines what each role receives. Check provider-reported cached tokens and actual stage timings using the [3.66 measurements](15-model-management.md#reply-pipeline-measurements-366).

---

## 5. Budget

The monthly token limit is optional and defaults to unlimited. With a configured limit, the gateway checks recorded usage before a new call. In-flight requests can exceed the limit. Energy regulation uses a daily allocation and a configurable reserve for user replies, defaulting to 15% of that allocation. The percentages below are a deployment estimate. [Monthly check](06-safety.md#124-monthly-token-limit) · [Energy settings](handbook/config.md#body) · [Budget settings](handbook/config.md#safety)

| Purpose | Share |
|---|---|
| Talking with people (planner + replyer, including user reserve) | 60% |
| Autonomous activity (proactive contact, exploration, agenda) | 15% |
| Organization (diary, memory, impressions) | 10% |
| Vision and computer control (starting in Phase 4) | 10% |
| Contingency | 5% |

The early plan anticipated heavy use from group chat and screen observation. It proposed rule-based message selection, limits on screen observation and local models where practical. Fees for delegating work to coding agents require individual approval.

---

## 6. License

- The project uses AGPL-3.0 (see D12 and the `LICENSE` file at the repository root). A_Memorix is AGPL-3.0 and code ported from MaiBot is GPL-3.0; they can be combined, and using AGPL-3.0 for the whole project is simplest.

---

## 7. Development Environment

- Develop and test on Windows 11. D314 plans a restricted local environment first and leaves a dedicated host or VM as a later option. [Phase 4](08-roadmap.md#phase-4--hands)
- Editor: VS Code recommended.
- Use uv and Git. Ollama is one option for local models.
