# Phase 3 · Round 12 · Public imports, state ownership and structural checks

Status: Reviewed · P2 · R129–R132

Design: [D502](../10-decisions.md), D6, D40, D248, D312, D381, D390, D494–D495. Use the [Heartbeat inventory](round10.md) and [Web route split](round11.md) for final measurements.

## Read First

- [Subsystem authority](../../README.md), [architecture](../02-architecture.md), [subsystems](../03-subsystems.md), [glossary](../09-glossary.md), [development guide](../11-dev-guide.md) and [handbook](../handbook/README.md).
- [Import contracts](../../pyproject.toml), [D312 scanner](../../scripts/check_backend_guardrails.py), [baseline](../../scripts/backend_guardrails_baseline.json), [unified checks](../../scripts/check.py) and [guardrail tests](../../tests/test_guardrails.py).
- [Core assembly](../../aureus/core/runtime.py), [Core exports](../../aureus/core/__init__.py), [cognitive layer](../../aureus/core/cognitive_layer.py), [Heartbeat](../../aureus/heartbeat/main_loop.py) and [Web context](../../aureus/web/app_context.py).

## Goal and Acceptance

A contributor can identify who owns a state change, which import is supported and which check detects an invalid dependency. Preserve the modular monolith and keep D312 at its approved limits.

| ID | Deliverable | Exit criterion |
|---|---|---|
| R129 | Reproducible dependency and ownership inventory | Every cross-subsystem edge has an owner, direction and entry-point classification. Explain the counting scope and exceptions. |
| R130 | Public import policy and Core–Heartbeat dependency | Record the chosen policy and align the guide, handbook, callers and enforcement. Show the actual dependency path and cold-import results. |
| R131 | Structural measurement and regression checks | D312 reports zero violations with empty allowances. Demonstrate how cross-module bindings are detected and reviewed. |
| R132 | Cross-subsystem acceptance | Reconcile retained compatibility paths, check write ownership and replay the normal constructors and entry points. |

## Change Summary

At `5fc5b6d6e` an initial scan found 1,411 absolute cross-package `from` statements under `aureus/`. Of those, 701 used a submodule path across 281 files. The guide describes package-root exports as the only public interface. The count is a review inventory. Its interpretation depends on Q1.

- Maintain one ownership table in the existing architecture or handbook volume. For each affected area list state, allowed writer, supported reader, composition site, public module and enforcement. Link to it from the development guide.
- Prefer existing import-linter contracts for package direction. Extend the current scanner or its tests only for a demonstrated gap. Keep each diagnostic actionable with the source file, symbol, rule and observed value.
- Review `CognitiveObserver` and `CognitiveState` at the composition boundary. Core constructs Heartbeat and Heartbeat imports these two names via `aureus.core`. This is a package-level reverse edge. Confirm runtime load order independently.

## Interfaces

- Preserve supported imports, `Heartbeat.from_deps`, `open_core`, Web assembly and the typed legacy constructor during migration. Document the actual supported paths before changing a caller.
- For each edge classify package export, documented public submodule, private implementation, type-only reference, composition or compatibility export. Record why the dependency belongs there and whether it takes ownership of state.
- For D312 keep `scan`, `snapshot`, `check` and existing CLI exit semantics. Separate direct method counts from externally bound callable counts in any proposed report. Keep fixtures for ordinary constants, descriptors, static and class methods, aliases and nested scopes.

## Configuration

The current limits are 900 lines per file, 40 direct methods per class and 12 function arguments under the scanner's receiver rules. The baseline has empty `files`, `classes` and `functions` maps. Preserve all eleven existing import contracts. Any new blocking metric requires Q2 and a measured migration plan.

## Behavioral Details and Edge Cases

### R129 · Recount and attribute

1. Parse tracked production Python files under `aureus/` with the Python syntax tree. Count absolute `from aureus.X... import ...` statements when caller and target have different first-level packages. Count one statement regardless of alias count. Report statements, distinct files and package pairs.
2. Keep additional categories for direct `import`, relative imports crossing boundaries, type-only edges, late imports and re-exports. Review dynamic dispatch sites separately. Explain variation from the baseline before comparing totals.
3. Trace representative writes for thought ownership, timeline appends, memo mutations, memory indexes, inbox media and Web commands. Check that the owning subsystem performs the mutation, including failure and cancellation paths. Map readers that also prune, cache or update derived state.

### R130 · Resolve the contract

- Compare a strict package-root policy with explicit supported submodules. For each option estimate caller churn, initialization cost and compatibility exposure. Prefer a small set of documented public modules where stable contracts already exist, subject to Q1.
- For the Core edge compare injecting the observer at assembly, relocating a genuinely shared value type, and retaining a deliberately narrow public contract. Check imports in fresh processes in both orders before labeling a runtime cycle. Preserve the same clock, feedback source and cognitive output.
- Migrate confirmed private crossings owner by owner. Demonstrate an allowed edge and a rejected reverse dependency with isolated fixtures. Keep deprecated paths only while a supported caller depends on them.

### R131–R132 · Measurements and integration

| Finding on the review parent | Responsible increment | Closure proof |
|---|---|---|
| `heartbeat_navigation.py` 901 lines | R122 | Cohesive navigation split and window/continuation behavior tests. |
| `timeline_api.py` 912 lines | R125 | Independent registration with identical route coverage. |
| `register_timeline_routes` 13 arguments | R125 | Explicit dependency groups and successful legacy and context assembly. |
| 204 functions assigned in the Heartbeat class body | R119, R123, R131 | Compare direct definitions, bound imported functions and remaining compatibility surface. Detect a synthetic new binding in the scanner or review report. |

Use fixtures immediately below, at and above the existing thresholds. Include `self`, `cls`, keyword-only arguments, static methods, nested functions and ordinary class attributes. A moved file, wildcard export or unconstrained context object requires the same ownership review as the original implementation.

## Tests

- Extend `tests/test_guardrails.py` for any new measurement. Assert positive and negative examples and check that the single writer of the thought slot remains enforced.
- Run `tests/core/test_cognitive_layer.py` and the affected Heartbeat and Web construction suites. Exercise a fake clock through normal assembly, both import orders and the existing schema-only app. Compare outputs and verify disposal of resources.
- Run `uv run --no-sync python scripts/check_backend_guardrails.py` and the import-linter invocation defined in `scripts/check.py`. Record the contract count, findings and baseline diff. Use `--daily` through the unified check for joint acceptance once R122 and R125 are integrated.

## Substeps

1. R129. Capture the inventory and owner table against one commit. Link the R119 dependency groups.
2. R130. Resolve Q1, document the chosen contract and migrate one owner at a time. Review the Core direction before moving types.
3. R131. Verify the three original findings against their owning changes. Add the agreed binding visibility and fixtures after Q2.
4. R132. Repeat the inventory, import-order and behavior checks. Record remaining compatibility edges with their owners and proof of use.

## Self-Check

- [x] Reconcile the R129 and R132 counts using identical scope and explain every category of remaining direct imports.
- [x] Link the public import decision, state ownership table and one accepted and rejected example for each new rule.
- [x] Record both Core import orders, cognitive state behavior and normal assembly results.
- [x] Show zero D312 violations, empty allowances, successful import contracts and the [shared checks](README.md#verification-and-evidence).

## Known Pitfalls

An acyclic import-linter report covers its configured rules. Package-level direction and a runtime circular import are different measurements. Class-body method assignments escape the current direct method count. Promoting every implementation symbol to a root export expands the compatibility burden.

## Out of Scope

Splitting services into processes, replacing the dependency framework, mass renaming, widening D312 limits or filling the empty baseline to clear findings.

## Open Design Questions

1. Resolved in [D504](../10-decisions.md#d504--document-supported-imports-and-review-bound-functions-2026-12-23). Use reviewed package exports and [supported submodules](../11-dev-guide.md#22-dependencies-flow-in-one-direction).
2. Resolved in D504. Report imported function assignments, including compatibility aliases, separately from direct methods. Exclude ordinary descriptor instances. Retain the blocking limits and empty allowances.

## Acceptance Review

R129 measured production sources at `a9b572fcd`. The [register](evidence/round12-dependencies.md) reconciles both scopes and lists the 115 directed pairs. Follow the [ownership table](../handbook/backend.md#state-ownership-and-imports) for mutation, cancellation and read effects. The AST recount and documentation hygiene check exited 0. Return behavioral regressions to the owning round.

R130 at `ab93f2a79`. `core.runtime.open_core` assembles `Heartbeat.from_deps`. Only `heartbeat.main_loop` imports the observer and state from Core. The package initializer re-exports these two definitions from `cognitive_layer`. Construction passes the original clock and feedback. Injecting the observer would change both construction paths. Moving only the value type would keep the observer dependency and require migrating the Web readers. The narrow export retains both paths with no additional imports. In fresh processes import `open_core` and `Heartbeat` in each order, assert both Core exports are identical to their definition objects, then call `web.schema_app.build_schema_app().openapi()`. Both processes produced 202 paths, exit 0.

With only contract 3 from `pyproject.toml` in a temporary package, `channels.adapter` importing `heartbeat.messages` passed `lint-imports --no-cache` (1 kept, exit 0). Adding `heartbeat.driver` importing `channels.adapter` failed at driver line 1 (1 broken, expected exit 1). D311 passed. No new import rule or private-path migration was needed.

### R131 · Binding report

Parent `28e07c7c4`. Run `uv run --no-sync python scripts/check_backend_guardrails.py --report-bindings`. The report traces explicit imports, re-exports, aliases, nested classes and static and class wrappers without executing production modules. Count each assigned name. Dynamic `setattr`, wildcard imports, custom decorators and runtime branch selection still require review. The default CLI, `scan`, `snapshot` and `check` keep their existing semantics.

| Owner | Direct definitions | External bindings | Public bindings |
|---|---:|---:|---:|
| QQChannel | 30 | 1 | 1 |
| Heartbeat | 18 | 173 | 47 |
| ExpressionIndexBuild | 13 | 1 | 0 |
| ExpressionVectorIndex | 26 | 2 | 0 |
| PeopleDirectory | 29 | 6 | 6 |

All 31 removed bindings came from R119's local group. The remaining 173 retained source and wrapper form. Fixtures cover a new external binding at 40 methods, a rejected 41st direct method, threshold neighbors, shadowing, ordinary descriptors, re-export cycles and extra thought-slot writes. D312 reported zero violations with empty allowances. Navigation is 770 lines and timeline registration has 9 arguments in a 427-line file after R128. Both export checks, Ruff format and lint, Pyright, D311 and all eleven contracts passed. D77 accepted the reporting scope.

### R132 · Integrated review

The R129 register still matched at `df34c8ee7`. The original scope had 1,453 statements, including 726 submodule statements. The complete scan had 612 files, 1,468 cross-owner absolute from statements and 731 submodule statements. The CLI monitor import brings the total to 1,469 references over 115 directed pairs. D504 covers the package roots, submodules, delayed assembly, type-only dependencies and compatibility exports in that register. Both fresh import orders returned 202 OpenAPI paths. With a manual clock, the observer, feedback, assembly, thought owner, reversible resources, media, memo, queue and Web tests passed 373 with two warnings, zero skips and exit 0.

```text
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/test_guardrails.py tests/core/test_cognitive_layer.py tests/heartbeat/test_thought_slot.py tests/heartbeat/test_heartbeat_assembly.py tests/heartbeat/test_main_loop.py tests/heartbeat/test_planner_navigation.py tests/heartbeat/test_navigation_continuation.py tests/web/test_app_context.py tests/web/test_timeline_api.py tests/core/test_runtime.py tests/memory/test_memory_index.py tests/memory/test_memory_correction_and_reinforcement.py tests/heartbeat/test_inbox_media_archive.py tests/test_timeline.py tests/common/test_write_queue.py tests/web/test_assemble.py tests/web/test_core_bridge.py tests/agenda/test_memos.py tests/web/test_memo_api.py tests/core/test_export_media.py
```

The first `uv run --offline --no-sync python -X utf8 scripts/check.py --daily` at `501acd38b` exited 1 in 2,095.45 seconds. There were 35 failures, 8,628 passes, four skips, 588 deselections and 1,169 warnings. All 35 failures reproduced at `13b80d9de`. Older tests assumed state lived in the last instruction or searched the wrong role. From parent `1ca40e7e9`, `df34c8ee7` checks the D500 first user message, visible history, retained sources, tool receipts, final instruction and exclusions in the assembled requests. The following replay passed 204 with 18 warnings in 70.76 seconds. An independent check passed 115 and compared 28 requests through `LLMOrgan.process` and `httpx.MockTransport` (17 replies, 10 plans and one lobby, including eight streams and a tool ID pair). The dispatched messages agreed in order and content.

```text
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/heartbeat/test_affinity_flow.py tests/heartbeat/test_empathy_flow.py tests/heartbeat/test_empathy_inbox.py tests/heartbeat/test_flow_and_coupling.py tests/heartbeat/test_hormone_switches.py tests/heartbeat/test_hormones_acceptance.py tests/heartbeat/test_hormones_behavior.py tests/heartbeat/test_hormones_flow.py tests/heartbeat/test_initiative_lobby.py tests/heartbeat/test_mood_flow.py tests/heartbeat/test_mood_recovery.py tests/heartbeat/test_platform_history_tools.py tests/test_acceptance.py tests/test_phase1_acceptance.py tests/test_roleplay_mode.py
```

The daily rerun started at `df34c8ee7` with `PYTHONUTF8=1`, `PYTEST_ADDOPTS=-rs` and `AUREUS_FIXED_BUNDLE_SOURCE` pointing to the fixed upstream `bundle_admin_service.py` (Git blob `60151de71eb41c20b47cb4bb442620bdf62b1b24`). R133–R137 documentation followed during this run. D311, D312 with empty allowances, both exporters, Ruff, Pyright and 11 import contracts passed. Pytest passed 8,664 with 3 skips, 588 deselections and 1,169 warnings in 2,142.27 seconds, exit 0. Windows denied synthetic symlinks in `test_skills_command` and `test_plugin_assets`. The vault mode-bit case requires Unix. The fixed-source interoperability selection separately passed five. D77 accepted the structural checks and dispatch assertions. Repeat the inventory after the J07 late-withdrawal fix and run the complete suite on the isolated Round 14 candidate.
### R132 · J07 inventory update

At `c63aeb06c` the [register](evidence/round12-dependencies.md) matches all 613 tracked production Python files. Three Memory imports now use the local resource transaction, reducing absolute cross-owner from statements to 1,465 (728 submodule), or 1,450 (723 submodule) under the original scope. Including the direct import gives 1,466 references over 115 directed pairs. Both fresh import orders returned 202 paths. D312, all 11 contracts, Ruff, Pyright, D311, both exporters and link checks passed.
