# Phase 3 · Round 13 · Documentation and runtime agreement

Status: In progress · P2 · R133–R137

Design: [D502](../10-decisions.md), D28, D31, D86–D87, D311, D409, D432 and D499–D501. Reconcile the contracts delivered by [Round 9](round9.md), [Round 11](round11.md) and [Round 12](round12.md).

## Read First

Read the [root overview](../../README.md), [roadmap](../08-roadmap.md#phase-3--memory-and-relationships-final-review), [decision index](../10-decisions.md), [glossary](../09-glossary.md), [development guide](../11-dev-guide.md), [handoff](../handoff.md) and [handbook maintenance rules](../handbook/README.md#maintenance). Use tracked historical decisions to establish intent. Use the candidate's code, actual callers and focused tests to establish behavior.

## Goal and Acceptance

A maintainer can use the current documentation to configure the application, predict activation and persistence, locate the supported API and interpret a verification result. Every discrepancy below needs a disposition and a source or test that another reviewer can repeat.

| ID | Scope | Acceptance |
|---|---|---|
| R133 | Authority, navigation and history | One current source per topic, current decision pointer, working cross-links and dated historical material clearly identified. |
| R134 | QQ, model management and settings | Examples and promises match supported transports, model kinds, validation and activation receipts. |
| R135 | Persona, budget and observation | Default, optional and disabled cases agree with the executing code and console actions. |
| R136 | Storage, development and distribution | Data-root tree, import rules, transfer behavior and package verification modes agree with their owners. |
| R137 | Independent walkthrough | Verify each corrected claim from the user or developer entry point and attach the final discrepancy table. |

## Change Summary

Maintain a short review table with document and heading, original claim, evidence, disposition, replacement location and verification. Resolve confirmed wording drift in the owning page. If the implementation violates an approved decision, report the behavior for a separate decision or repair. Keep contract updates in their implementation increments. This round checks across documents after integration.

| Topic | Current authority | Other pages should point to it for |
|---|---|---|
| Subsystem names and terms | Root README and glossary | Names, ownership vocabulary and navigation |
| Design intent and current status | Decision log, roadmap and handoff | Rationale, milestones and next steps respectively |
| Runtime behavior | [Backend](../handbook/backend.md), [behavior](../handbook/behavior.md) and [frontend](../handbook/frontend.md) volumes | Owner, callers, observable effects and exceptions |
| Schema and defaults | [Generated configuration](../handbook/config.md) and [HTTP](../handbook/http.md) from their exporters | Types, ranges, defaults, paths and responses |
| Installation and data | [User data](../14-user-data.md) and [developer guide](../11-dev-guide.md) | Storage layout, transfer policy, developer checks and release evidence |

## Interfaces

Treat documentation links, command names, exported option names, activation receipts and HTTP examples as interfaces. Preserve stable anchors referenced by current pages. Regenerate derived pages from declarations. Verify historical source links against their pinned Git objects. Keep user-facing README text in Chinese and project documentation in English.

## Configuration

Read declared defaults, schema metadata and fabricated test fixtures. Check both saved and running configuration. Include switch-off behavior, restart boundaries and compatibility names in the owning entry. Keep real user settings and private records out of examples.

## Behavioral Details and Edge Cases

### R133 · Entry points and historical material

- Review every current numbered document 01–19, the root index, handbook, handoff and task index. Record each page as current, historical, planned or mixed. For mixed pages mark the boundary at the affected heading. Preserve the original observation date and findings.
- At the review parent the latest pointer referenced D500 while D501 was active. Verify the current highest decision, quick index, volume boundary and next number together after D502. Check that the roadmap's accepted baseline takes precedence over dated milestone status labels.
- In [migration references](../13-references-and-migration.md), label source versions and historical cutover assumptions. In [17](../17-neuroscience-optimization.md), [18](../18-neuroscience-completeness.md) and [19](../19-code-review.md), distinguish proposals, design comparisons and the Phase 0 review from current guarantees. Preserve original historical conclusions.

### R134 · Transport, models and activation

- Reconcile the official-bot row and old restart instructions in [03](../03-subsystems.md) with [OneBot transport](../../aureus/channels/onebot_transport.py), [QQ](../../aureus/channels/qq.py), the SnowLuma deployment description and current settings. Identify the protocol, deployed bridge example, account verification and reconnect boundary.
- Align [15](../15-model-management.md) and [16](../16-organ-architecture.md) with [ModelKind](../../aureus/organs/model_config.py). Check `llm`, `embedding`, `image_embedding`, `transcription` and `reranker`. Document legacy vision conversion, provider restrictions, routing by organ and the distinction between kind and vision capability.
- Compare [configuration service](../../aureus/web/config_files.py) and [routes](../../aureus/web/config_api.py). Trace a successful model edit, failed validation, an in-flight call, offline editing, runtime-field reset and QQ reconnect. Match `restart_required`, `pending_runtime` and `qq_reconnect_required` to what the running consumer actually uses.

### R135 · Material, limits and observing state

- Reconcile [06](../06-safety.md) with [persona selection](../../aureus/heartbeat/persona_growth_runner.py). Test default exclusion, explicit enablement, membership and minimum affinity together. Distinguish evidence eligible for review from permission to change immutable facts.
- Trace [04](../04-body-signals.md) and the pending-work statement in 06 against [energy calculation](../../aureus/body/energy.py) and its callers. Verify finite and unlimited budgets, day boundaries, zero quota and user versus optional calls. Explain `body.user_reserve_fraction` (default 0.15) and the separate monthly cap.
- Reconcile the read-only monitor rule with the actual [Monitor query](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts), supported server paging and [memo operations](../../aureus/web/memo_api.py). Document `include_memory=false` in today's UI, API defaults, explicit commands and any read-triggered pruning after R118. Distinguish the monitor tool from console pages with write controls.

### R136 · Storage and engineering conventions

- Compare [AureusPaths](../../aureus/common/paths.py), [export selection](../../aureus/core/portability.py) and 14. Check home precedence, installed defaults, `config/models.toml`, halt state, chat assets, inbox media, avatars, logs, snapshots, plugin data, authorization and theme files. Verify where the archive manifest lives. Mark which paths are created on demand, exported by default, optional, excluded or rebuilt.
- Check 11's directory tree against tracked files and its public import rule against R130. Align [build checks](../../scripts/build_console.py) with `--verify-only` support for legacy bundles, manifest validation when present, independent `--check` and strict candidate requirements. Confirm which commands write assets.
- Cross-check README launch and update instructions against [default-home guidance](../default-home-cutover.md). Keep deployment observations dated. Verify examples with synthetic paths and fixtures.

## Tests

| IDs | Evidence | Assertion |
|---|---|---|
| R133 | D311, local Markdown link and heading resolution, pinned Git objects | Resolve all changed references, including same-page anchors and retired task paths. |
| R134 | `tests/channels/test_qq_runtime.py`, `tests/web/test_qq_key_activation.py`, `tests/organs/test_model_config.py`, `tests/web/test_models_api.py` and `test_config_api.py` | Protocol, model types, saved values and observed activation match the documented matrix. |
| R135 | `tests/heartbeat/test_persona_growth_upgrade.py`, `tests/body/test_energy.py`, `tests/heartbeat/test_conversation_energy.py`, `tests/web/test_web_pseudo_cli_api.py`, monitor and R118 tests | Check the affinity boundary, finite/unlimited cases, actual UI query and persistence on list. |
| R136 | `tests/common/test_paths.py`, `tests/core/test_export_import.py`, `tests/test_build_console.py` including `test_legacy_and_manifest_bundles` | Compare resolved paths, package contents, missing legacy manifest and strict independent build behavior. |
| R137 | Both exporters in check mode, D311 and a second walkthrough from the root README | Verify the displayed current contract, generated artifacts and actual entry points in the same revision. |

## Substeps

1. R133. Record the authority map, correct status pointers and mark historical scope.
2. R134. Check QQ and model configuration from settings through activation and correct conflicting pages together.
3. R135. Verify each policy against actual consumers and labeled exceptions. Link R118's outcome.
4. R136. Verify storage layout and command behavior using synthetic data. Apply R130's public interface rule.
5. R137. Follow representative tasks from the root without relying on prior session knowledge. Record remaining contradictions, owners and decision links.

## Self-Check

- [ ] Every numbered document has a disposition. Every changed statement links to its authority or has an evidence row.
- [ ] Resolve defaults, optional paths and failures for R134–R136 against tests and real entry points.
- [ ] Verify current local links, headings and pinned references. Check D311 and decision-file CRLF.
- [ ] Run the [shared checks](README.md#verification-and-evidence) for handbook and HTTP drift and record the walkthrough.

## Known Pitfalls

Generated documentation can faithfully reproduce incomplete declarations. A historical decision can describe a previous UI accurately. A stored setting and a live setting can differ until activation.

## Out of Scope

Rewriting historical facts, reopening accepted tasks, changing runtime policy to match outdated prose, modifying user data or implementing planned features.

## Open Design Questions

For any contradiction between a current decision and observed behavior, record both sources, the affected users and whether the decision or implementation must change. Defer policy choices to the maintainer.

**QQ transport policy.** [D3](../decisions-archive-d1-d200.md#d3--qq-只用官方机器人接口2026-11-15) selects official interfaces. [Channels](../03-subsystems.md#qq-connection-and-account-checks) implements OneBot. D93 covers the original test deployment and D340 describes group temporary sessions. The maintainer can restrict bridge support to that deployment and require a separately designed official adapter for broader use, or explicitly support selected OneBot bridges with documented compatibility, account checks and platform constraints. This decision affects the supported deployment scope.

## Acceptance Review

Pending. Attach the discrepancy table, focused checks, link counts and unresolved decisions. Supply the verified operating instructions to [Round 14](round14.md).
