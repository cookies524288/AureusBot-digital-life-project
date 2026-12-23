# Aureus Collaboration Guidelines

This file contains the sole collaboration guidelines for AI assistants working on this project (the root `CLAUDE.md` only points here). See `README.md` for a project overview.

## Model Responsibilities (D112, effective 2026-11-25)

- **Planning, design, and acceptance**: The main session writes decisions and task documents, reviews code quality, and merges changes serially to avoid conflicts. The main session assigns work to subagents.
- **Code implementation**: A subagent, usually using the same model as the main session. Set reasoning level according to task difficulty, and default to Medium. Implement, revise, and self-check against the task document. The main session does not write implementation code directly. After two failed attempts, switch to a stronger model (usually the same model as the main session) as a repair subagent.
- **Document reading**: DeepSeek V4.1 Flash, medium or high reasoning; read-only.
- **Document writing**: The main session writes directly or uses the same model as the main session.
- Use a stronger model such as 6.3 Astra only when work is blocked.
- The user's instructions take precedence for each specific assignment.

## Project Language (D409)

- Use Chinese for conversations with the maintainer and between agents, progress updates, issues, pull requests, reviews, and commit messages.
- Write project documentation in English, including task documents, handoffs, progress logs, roadmaps, decision records, and inline documentation such as code comments and docstrings. Keep established identifiers and subsystem names.
- Keep the root `README.md` and user-facing UI text in Chinese. Write UI design and implementation documentation in English.
- Apply this rule going forward. Preserve historical records and runtime language behavior.

## Taking Over Work

- At the start of a new session, read `docs/handoff.md` for the previous baseline, next steps, and pitfalls.
- Before development, read the [Developer Handbook index](docs/handbook/README.md). Find the relevant mechanism, interface, tag, parameter, or shared asset in the frontend or backend volume, then locate its source and callers. Reuse an existing entry point when available.
- When adding, renaming, or removing a public interface, tag, config, page, component, or asset, update the handbook entry and index in the same change. For runtime parameters or HTTP contracts, regenerate the relevant pages and run `uv run python scripts/export_handbook.py --check` before committing.
- Before ending a session, if work remains, rewrite `docs/handoff.md` (the prior version remains in Git history).
- Accessing GitHub requires using the local proxy 7897.

### Process for Work Requiring Design

1. **Read documents**: A small model reads all non-archived documents under `docs/` (README, documents 01–19, and handoff), excluding `docs/archive/`. Read only; report current progress, established constraints, document conflicts, and open questions.
2. **Design and planning**: Opus handles design, decisions, document conflicts, and complex bugs. If maintainer input is needed, use AskUserQuestion to present options. Once decided, record it in `docs/10-decisions.md`, update conflicting documents, create `docs/tasks/<step>.md` (format in `docs/tasks/README.md`), rewrite `handoff.md`, and commit the documentation.
   **Note:** When adding a feature, carefully design its frontend console and UI as part of the work.
3. **Implementation**: Implement from the task document; commit each runnable increment separately. On completion, check each item in the self-check list and record the corresponding test or command result.
4. **Acceptance** (D77): Opus reviews design principles, structure, whether tests exercise behavior, and unnecessary code. Record feedback under “Acceptance Review” in the task document and return it to the implementer for revisions. After approval, merge serially into local `main`, and update the status in roadmap 08 and `handoff.md`.

### Release and Restart (D102, D104)

- The maintainer gives standing approval to run or rerun the manual [Windows quality workflow](.github/workflows/quality.yml) without asking first (D403). Automatic CI remains governed by D387.

- After review, commit each runnable increment separately and merge serially into local `main`. Do not routinely run the full suite; use `uv run python scripts/check.py` (ruff, pyright, import-linter, pytest) for troubleshooting and isolated pre-release checks (D103).
- When new code is ready for acceptance, remind the user to restart the root `Aureus.exe` and list observation points; do not remind for documentation-only changes. Agents do not restart or launch another instance. Waiting for acceptance must not block further work.
- Write commit messages in Chinese that clearly describe the change. Ask the user before pushing to a remote.

### QQ regression checks

For changes crossing these boundaries, use the [historical counterexamples](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-regression-audit.md). The deterministic cases run under `scripts/check.py --daily`. For QQ delivery or routing changes, include the synthetic OneBot replays with `uv run --no-sync python -m pytest -q -m qq_integration`. This selects the QQ integration cases from the full Windows suite, including CLI and deployment scenarios.

| Behavior to preserve | Enforcement |
|---|---|
| Keep a sender's picture and its captions when a forward preview resolves. Reject source edits and withdrawals. | `same_image_source` and `matches_attachment_snapshot` · `tests/heartbeat/test_vision_selection.py` |
| Retain model order and verify the original byte threshold, actual picture size and description switch for each input path. | `prepare_vision_image` and `VisionConfig` · `test_vision_image.py`, `test_vision_flow.py`, `test_background_image_runtime.py`, `test_image_reindex.py`, `test_vision_messages.py` |
| Submit new pictures even after a higher-numbered notice. | `ImageDescriptionWorker` submission order · `test_image_description_worker.py` |
| Preserve visible sticker scenes independently of labels and keep manual registration intact. Reuse only eligible originals. | `EmojiRecognition`, `EmojiRecognitionStore` and `InboxImageIndex.recall_exact_caption` · `test_background_image_runtime.py`, `test_maibot_emoji.py`, `test_vision_flow.py` |
| Show unresolved stickers on the first visual Planner and Replyer calls. Preserve the text handoff and captions completed during planning without waiting for recognition. | `select_vision_images`, `visible_images` and `reply_scene` · `test_unknown_qq_sticker_reaches_first_plan_without_vlm` in `test_native_chat_actions.py`, `test_vision_flow.py`, `test_vision_selection.py` and `test_reply_image_handoff.py` |
| Preserve forward tickets in both envelope formats and visible motion in transmitted GIFs. | `test_qq_components.py`, `test_gif_normalize.py` and the decoded OneBot payloads in `test_native_chat_actions.py` |
| Keep private and group quote decisions consistent through first-text delivery. | Required `should_quote` conversation argument · `test_quote_distance_realtime.py` and `test_qq_private_quotes.py` |

## Requirements for Implementers

1. Match surrounding code style: naming, comment density, docstring conventions, and test conventions.
2. Do only what the task document requests. Do not touch its “Out of Scope” section or perform incidental refactors.
3. Avoid excessive defensive programming. Do not add retries, supplemental recording, reconciliation, or fallback branches not required by the task (D78).
4. Do not decide unclear design issues or conflicts with existing decisions yourself. Record them under “Open Design Questions,” inform the user, and stop.
5. Keep code and assets reusable. Do not reinvent existing functionality; reuse existing assets.

## Working with the Project User

- The user knows some C, has limited Python experience, and has not completed a full project. Communicate in plain Chinese and briefly explain technical terms on first use.
- Work style: AI proceeds independently; the user makes decisions. Do not ask the user to write code. Prioritize robustness and extensibility: test edge cases, fail safely, and leave room for extension without designing unused features in advance.
- After each completed step, briefly state what changed and how it was verified. Explain trade-offs so the user can decide.
- Before writing code, identify the relevant phase and acceptance criteria in `docs/08-roadmap.md`.
- Ask the user first before pushing to a remote, spending money (including real model calls), changing persona content, or deleting/overwriting data.

## Prohibited Actions

- Do not call real models. Tests must use fake clocks, fake organs, and `httpx.MockTransport`; do not connect to real networks.
- Never read or print secrets, including API keys, tokens, passwords and private keys. Do not open `secrets.key`, `secrets.vault` or `.env`. For mixed sources, select only the relevant non-secret fields.
- Do not use irreversible commands such as `git reset --hard` or force-push. Do not delete or overwrite user data.

## User Data and Privacy

- The maintainer grants AI assistants standing read-only access to task-relevant personal information, including real chat history, databases, logs and non-secret settings in Aureus and local MaiBot. No separate permission is needed for these reads. Exclude secrets wherever they are stored. Keep private records local, report only necessary findings and use fabricated examples for tests and committed artifacts. This grant covers reading only.
- MaiBot is installed on the user's machine. The project intends to migrate its expression style, jargon, memories and persona (D29, see `docs/13-references-and-migration.md`). The user runs migration tools themselves.
- User data is kept in a separate directory (D28, D31; see `docs/14-user-data.md`). Source runs default to `aureus_home/` under the project root; `--home` and `AUREUS_HOME` override it. Software upgrades preserve the data directory; it can move with the project and supports export/import.
- Reference projects and license conclusions are in `docs/13-references-and-migration.md`. Suggested references: MaiBot (expression and jargon), A-Memorix (memory), OpenClaw or VCP (autonomous action), Hermes (self-evolution), and digital-life-core (hormones and emotions). Where licenses are incompatible, borrow ideas only.

## Development Rules (see `docs/11-dev-guide.md`)

1. **Prefer mature open-source projects and code**: check the standard library and mature libraries first, then other open-source projects, and write new code only when needed. Files containing ported code must state source and license at the top and be registered in `THIRD_PARTY.md`.
2. **Keep the architecture clear**: directories map to subsystems; dependencies flow in one direction (checked by import-linter); each table belongs to one subsystem; update documentation before code.
3. **Keep code readable**: use complete English words consistent with the glossary; short functions; complete type annotations; English comments and docstrings; comments explain why and cite design rationale; no magic numbers.
4. **Ensure code quality**: correctness, robustness, reliability, performance, usability, clarity, security, extensibility, compatibility, and portability. Keep code and assets reusable; reuse existing functionality and assets instead of reinventing them.

## Running, Debugging, Building, Testing, and Dependencies

- When an error occurs, find its root cause, explain the trigger and proposed fix, then make a root-cause change. Do not substitute fallbacks for diagnosis.
- Expose errors promptly and fully; preserve the original exception and necessary context without leaking secrets or personal data. Do not swallow errors or manufacture success through defaults, alternate paths, or skipped checks.
- Make small commits and keep the working tree clean.
- Do not reflexively add fallback behavior. Precisely identify the core problem and propose a fix; unnecessary fallbacks are hard to maintain.
- Do not hide errors behind fallbacks; expose them promptly and completely.

## Documentation Conventions

 - Design documents live in `docs/`; use the “Subsystem Overview” in `README.md` as the subsystem authority. `docs/archive/` contains obsolete drafts and must not be used as reference.
- When making or reversing a decision, update `docs/10-decisions.md` with date, decision, and rationale.
- In English project materials, use the established English subsystem names and code identifiers (see `docs/09-glossary.md`); do not introduce decorative new names.
- When completing a roadmap step, update its status in `docs/08-roadmap.md`.
- **Core-document anti-bloat rules (D311)**:
  - Rewrite `docs/handoff.md` each time rather than appending; retain only current baseline, pending acceptance, next steps, and pitfalls; maximum **120 lines**.
  - Keep `docs/08-roadmap.md` to phase goals, step-status tables, and acceptance criteria. Do not add dated journal paragraphs; maximum **420 lines**.
  - Maintain a topic index at the top of `docs/10-decisions.md`; archive each volume at 100 active decisions (main file maximum **130 active entries**) and preserve pure CRLF line endings.
  - After changing core documents, run `uv run python scripts/check_docs_hygiene.py`.

## Design Principles (Required for Code Changes)

- A large model is an organ: organs return suggestions only and never write state directly; state writes go through the owning subsystem interface.
- Nothing is decorative: for every new internal state, state its real source and behavioral effect and provide an independent off switch. Hormones are also a code-implemented regulatory system; a large model does not choose their concentrations.
- Only the user can change identity facts and invariant persona. The agent may change the other three persona layers under rules, with every change recorded.
- The timeline is append-only: never update or delete entries; every record carries source and visibility scope.
- Read all time from a clock object; never read the system clock directly.
- Consider safety review while preserving digital-life integrity. Do not erase agent memories or context for safety reasons.
- Do not implement memory isolation across sessions or scopes; use shared memory and self-timeline with a non-disclosure prompt reminder ("do not leak private information to other sessions") instead (D432).
- Do not perform blocking operations in the heartbeat loop.

## Technical Conventions

- Python 3.12+ (development uses 3.13); manage dependencies with uv; use asyncio and SQLite.
- The system is Windows: explicitly use UTF-8 for Chinese I/O; new Python files use LF line endings; `docs/10-decisions.md` uses CRLF, which must be preserved when editing.
- Store secrets in encrypted `secrets.vault`, with master key `secrets.key` alongside it (D36; see Section 7 of `docs/15-model-management.md`). `.env` is only a lowest-priority fallback. User-specific settings belong only in `identity.toml`. None of these files go into Git. During development, the data root is `aureus_home/` under the project and is ignored by `.gitignore` (D31; see `docs/14-user-data.md`). See `docs/15-model-management.md` (D30) for model/provider configuration.
- Portability, easy installation, and updates (D38; details in Section 6 of `docs/14-user-data.md`): keep the program in one relocatable/reinstallable directory; keep all user data under the data root for complete export/import; never hard-code drive letters or absolute paths—derive paths from the install directory or data root. Put growing data (databases, diaries, memory indexes, snapshots, logs, models, and dependency caches) under a data root the user can locate on another drive, with retention periods or size limits; by default, do not write large files to `C:`.




