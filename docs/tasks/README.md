# Task Documents

Starting with roadmap step 2.8, the project separates design, implementation, and review. The design phase sets scope and acceptance criteria; implementation follows the task document and performs a self-check; review checks design constraints and code quality. See [D75 and D77](../10-decisions.md) for the process and [D112](../10-decisions.md) for current responsibilities: the main session handles design and acceptance and delegates implementation under the [collaboration guidelines](../../AGENTS.md). Interpret older model references in this document and task documents accordingly.

Use one document per roadmap step, such as `2.8.md`. For Phase 3 governance, group the numbered R items in `round9.md` through `round16.md` and retain per-item evidence under the relevant round. Task documents record the design rationale, implementation scope, and acceptance evidence, and list the references needed for implementation. Earlier supplemental work without a step number is preserved in [Supplemental Tasks and Historical Acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md), using the original filename as the section anchor; numbered tasks can store acceptance evidence in `evidence/`.

Accepted tasks and their supporting records move to the local `docs/archive/` directory. Preserve their original text and link to the last tracked versions in Git. See the [task register](https://github.com/cookies524288/AureusBot-digital-life-project/tree/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks) and [round reports](https://github.com/cookies524288/AureusBot-digital-life-project/tree/a53e46304ee53abc285b810de2c890eb61a21662/docs) through 3.274.

Reviews use the task document, commits, and working tree as evidence, rerunning focused checks as needed. Review feedback and rework records stay in the same task document. If a maintainer decision is needed, record the question and supporting rationale first.

The maintainer accepted all tasks through `13b80d9de`. The latest archived records cover [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md), [thoughts and memos](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/thoughts-and-memos.md) and the worker startup repair (`git show 13b80d9de:docs/tasks/worker-mpo.md`).

## Phase 3 · Long-term image memory

[3.278](3.278.md) specifies C1–C9 under [D524–D528](../10-decisions.md#d524--connect-image-occurrences-to-long-term-memory-2026-12-26). Verify the [P1–P13 source and test map](evidence/3.278-maibot.md) first. Freeze the parent after 3.277 passes integrated offline review. Use [T1–T12](3.278.md#tests) for evidence and both fitted inputs. Historical image work needs a separate reviewed selection.

## Phase 3 · QQ image and sticker context

[3.277](3.277.md) implements [D520–D523](../10-decisions.md#d520--preserve-confirmed-qq-media-identity-2026-12-26). See the [verified adaptations](evidence/3.277-maibot.md#verified-adaptations), [T1–T8 and integrated results](evidence/3.277-replay.md#b4) and [D77 review](3.277.md#acceptance-review). Live observation is pending. Long-term image memory remains in 3.278.

## Phase 3 · Long-term memory V2

[3.276](3.276.md) follows [D515–D518](../10-decisions.md#d515--adopt-the-maibot-memory-reference-for-3276-2026-12-25). See the [pinned reference inventory](evidence/3.276-maibot.md), [offline comparison](evidence/3.276-replay.md) and [review register](3.276.md#acceptance-review) for T1–T9 and D77 outcomes. Historical work requires a separate selection and confirmation. The previous governance rounds retain their original scope.

## Phase 3 governance

[D502](../10-decisions.md#d502--plan-phase-3-governance-before-implementation-2026-12-23) records the planning scope after the [accepted Phase 3 baseline](../08-roadmap.md#phase-3--memory-and-relationships-final-review). Rounds 9–16 continue after R113. Each round contains the work items, evidence required for each increment and its D77 review. Under [D503](../10-decisions.md#d503--proceed-with-independent-governance-work-2026-12-23), record choices affecting product behavior with their consequences and continue independent work. Revisit dependent checks after the maintainer decides.

| Round | Tasks | Priority | Deliverable and dependency |
|---|---|---|---|
| [9 · Runtime and data](round9.md) | R114–R118 | P1 | Verify readiness, export consistency, recoverable replacement and concurrent memos against the accepted baseline. |
| [10 · Heartbeat](round10.md) | R119–R123 | P1 | Reduce coupling in collection, delivery and navigation. Preserve the Round 9 memo contract. |
| [11 · Web and console](round11.md) | R124–R128 | P2 | Split routes and reconcile wire responses with generated types and consumers after R117 and R123. |
| [12 · Engineering conventions](round12.md) | R129–R132 | P2 | Resolve public import policy, review ownership and verify D312 after R122 and R125. |
| [13 · Documentation](round13.md) | R133–R137 | P2 | Verify current claims against runtime, tests and the contracts delivered by Rounds 9–12. |
| [14 · Windows acceptance](round14.md) | R138–R143 | P1 | Run 12 joint scenarios, installed-package checks and sustained-load validation on one reviewed candidate from Rounds 9–13. |
| [15 · Product decisions and verification](round15.md) | R144–R150 | P1 | Implemented D506–D511. [Focused verification and short diagnostics](round15.md#integrated-checks) cover memo safety, host health, Overview and QQ evidence. |
| [16 · SQLite write latency](round16.md) | R151–R158 | P0–P2 | Implemented D512–D514. [Short review](round16.md#r158--d77-verdict) verified correctness and connection reuse. One runtime Inbox write exceeded 250 ms. [Measurements](evidence/round16-performance.md). |

P0 covers write latency and correctness in Round 16. P1 covers reliability and final acceptance. P2 covers structural work, documentation and conditional experiments. Integrate in numeric order. Capture baseline measurements before each relevant refactor and update affected handbook entries with each change. Round 16 preserves the pre-change baseline and the measured candidate in R158.

## Verification and evidence

For each ID record the parent and reviewed commit, trigger, expected and observed result, test or command, exit status, skips, review outcome and remaining maintainer observation. Use temporary data, fake clocks and organs, mock HTTP and synthetic loopback traffic. Keep evidence small and free of private records. Commit each runnable increment separately and integrate serially under D77, D102 and D104.

| Surface | Verification from the repository root unless indicated |
|---|---|
| Python | Use `uv run --no-sync python -m pytest -q` with the named files, Ruff format and lint checks, Pyright and relevant import contracts. Run `uv run --no-sync python scripts/check_backend_guardrails.py` and record findings by owner. |
| QQ delivery or routing | Run the [QQ matrix](../../AGENTS.md#qq-regression-checks) and `uv run --no-sync python -m pytest -q -m qq_integration`. |
| HTTP and handbook | Follow the [generation order](../handbook/README.md#maintenance). Verify `scripts/export_openapi.py --check` and `scripts/export_handbook.py --check` with `uv run --no-sync python`. |
| Console | In `frontend/aureus-console` run the relevant Vitest cases and `npm run check`. Follow the [release procedure](../11-dev-guide.md) for changed assets and verify `uv run --no-sync python scripts/build_console.py --check`. |
| Documentation | Run `uv run --no-sync python scripts/check_docs_hygiene.py`, resolve links and anchors, and check staged whitespace. |
| Joint acceptance | [Round 16](round16.md#tests) uses focused cases and short performance checks only. Earlier structural checks used `scripts/check.py --daily`. The isolated `--all --release` evidence belongs to [Round 14](round14.md). |

R122 and R125 resolved the three original D312 findings. [R131](round12.md#r131--binding-report) records the current thresholds, empty allowances and separate review of bound functions. Record policy changes in the [decision log](../10-decisions.md) and update the affected task before implementation. Core validation E1–E7 retains its [separate scheduling decision](../08-roadmap.md#finalization--core-validation).

## Development References

1. This page and the current task document.
2. [Project decisions](../10-decisions.md) and design documents listed at the start of the task document.
3. The [development guide](../11-dev-guide.md) and the code and tests specified in the task document.

## Implementation and Self-Check

- Do only what the task document specifies; do not touch anything in its “Out of Scope” section.
- Under D102 and D104, commit, review, and serially merge each runnable increment into local `main` separately. Only remind the maintainer to restart for acceptance and list observation points; the agent must not restart anything or wait for acceptance before continuing to the next step. Record separately what has been merged, taken over, and tested by the maintainer. D104 takes precedence over conflicting legacy task templates. Do not routinely run the full suite; the final isolated check for 3.15 follows D103.
- Before committing, `git add` only the specified files; do not use `git add -A`. Push only after review passes and the maintainer authorizes it.
- If the task document is unclear or conflicts with an existing decision, do not decide independently: add the issue to “Open Design Questions” at the end of the task document, then stop.
- Follow [the project privacy rules](../../AGENTS.md#user-data-and-privacy) for authorized read-only access to real records. Never read or print secrets. Use fabricated test data. Real model calls require maintainer authorization.
- After implementation, check every item in the “Self-Check” list: mark it `[x]` and add the corresponding test name or a summary of command output. If any item cannot be checked, the work is not deliverable. Finally, change the “Status” to “Ready for Review.”

## Quality Review (D77)

The implementer checks the mechanical items in the checklist. Review checks matters beyond the checklist: design principles (no decorative state, organs only make recommendations, time comes from a clock, append-only data, fail safely), structure (module boundaries, function length, naming aligned with the glossary, comments explain why), whether tests exercise actual behavior, and whether code is unnecessary or duplicated. Record findings under “Acceptance Review” and return them to the implementer for changes.

## Task Document Format

```markdown
# Roadmap X.Y: Title

Status: Planned / Ready for Implementation / In Progress / Ready for Review / Changes Requested / Complete
Design: DXX (docs/10-decisions.md)

## Read First
Decisions and documents to read, plus existing code to inspect (file paths).

## Goal and Acceptance
One-sentence goal; list each roadmap acceptance criterion and the test that covers it.

## Change Summary
Added and modified files and each file's responsibility.

## Interfaces
Names, parameters, return values, and exceptions for new classes and functions; their modules; and how they connect to existing code.

## Configuration
New configuration sections and fields: type, default, range validation; example in config/aureus.example.toml.

## Behavioral Details and Edge Cases
Specify each case, including the safe failure direction.

## Tests
Test files and test cases to add (names and assertions).

## Substeps
1. ... (commit, merge, and release each runnable increment; record takeover status)

## Self-Check
- [ ] Each item is mechanically verifiable and names a corresponding test or command (the implementer checks it and records the result).

## Known Pitfalls
Known repository pitfalls (Windows, line endings, test conventions, etc.).

## Out of Scope
Explicitly list what this step does not cover.

## Open Design Questions
(If the implementer encounters a question, record it here and stop.)

## Acceptance Review
(Record the quality review conclusion and its supporting evidence.)
```
