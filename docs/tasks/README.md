# Task Documents

Starting with roadmap step 2.8, the project separates design, implementation, and review. The design phase sets scope and acceptance criteria; implementation follows the task document and performs a self-check; review checks design constraints and code quality. See [D75 and D77](../10-decisions.md) for the process and [D112](../10-decisions.md) for current responsibilities: Opus handles design and acceptance, while other models or Codex implement. Interpret older model references in this document and task documents accordingly.

There is one document per roadmap step, named with the step number, such as `2.8.md`. Task documents record the design rationale, implementation scope, and acceptance evidence, and list the references needed for implementation. Earlier supplemental work without a step number is preserved in [Supplemental Tasks and Historical Acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md), using the original filename as the section anchor; numbered tasks can store acceptance evidence in `evidence/`.

Accepted tasks and their supporting records move to the local `docs/archive/` directory. Preserve their original text and link to the last tracked versions in Git. See the [task register](https://github.com/cookies524288/AureusBot-digital-life-project/tree/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks) and [round reports](https://github.com/cookies524288/AureusBot-digital-life-project/tree/a53e46304ee53abc285b810de2c890eb61a21662/docs) through 3.274.

Reviews use the task document, commits, and working tree as evidence, rerunning focused checks as needed. Review feedback and rework records stay in the same task document. If a maintainer decision is needed, record the question and supporting rationale first.

The maintainer accepted all tasks through `13b80d9de`. The latest archived records cover [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md), [thoughts and memos](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/thoughts-and-memos.md) and the worker startup repair (`git show 13b80d9de:docs/tasks/worker-mpo.md`).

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

Status: Ready for Implementation / In Progress / Ready for Review / Changes Requested / Complete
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
