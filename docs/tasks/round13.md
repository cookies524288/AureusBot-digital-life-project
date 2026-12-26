# Phase 3 · Round 13 · Documentation and runtime agreement

Status: Reviewed · QQ policy resolved in D511 · P2 · R133–R137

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

- [x] Every numbered document has a disposition. Every changed statement links to its authority or has an evidence row.
- [x] Resolve defaults, optional paths and failures for R134–R136 against tests and real entry points.
- [x] Verify current local links, headings and pinned references. Check D311 and decision-file CRLF.
- [x] Run the [shared checks](README.md#verification-and-evidence) for handbook and HTTP drift and record the walkthrough.

## Known Pitfalls

Generated documentation can faithfully reproduce incomplete declarations. A historical decision can describe a previous UI accurately. A stored setting and a live setting can differ until activation.

## Out of Scope

Rewriting historical facts, reopening accepted tasks, changing runtime policy to match outdated prose, modifying user data or implementing planned features.

## Open Design Questions

The maintainer settled the product choices in [Round 15](round15.md#goal-and-acceptance). The following options and observations describe the original review.

For any contradiction between a current decision and observed behavior, record both sources, the affected users and whether the decision or implementation must change. Defer policy choices to the maintainer.

**QQ transport policy.** [D3](../decisions-archive-d1-d200.md#d3--qq-只用官方机器人接口2026-11-15) selects official interfaces. [Channels](../03-subsystems.md#qq-connection-and-account-checks) implements OneBot. D93 covers the original test deployment and D340 describes group temporary sessions. The maintainer can restrict bridge support to that deployment and require a separately designed official adapter for broader use, or explicitly support selected OneBot bridges with documented compatibility, account checks and platform constraints. This decision affects the supported deployment scope.

## Acceptance Review

### R133–R137 · Discrepancy register

| Page and scope | Previous claim or ambiguity | Verified behavior and replacement | Reproduction |
|---|---|---|---|
| README and English companion · mixed | Earlier launch and update steps assumed a new source instance | Quick start distinguishes attaching, fake startup, Windows real mode, tray exit and the backup required for an update. The subsystem table labels later expansion. | Parse the CLI examples, follow WindowsLauncher.cs and host.py, then run the launcher and cutover tests. |
| 01 and 02 · mixed | A restore event, a fixed beat sequence and uniform model transport appeared current | Vision marks the proposed event. Architecture §7 describes the single data root and separate viewers. The beat sketch allows later completion and points to runtime routing. | Check the lock, migration and transfer suites and the transport tests below. |
| 03 · mixed | Official QQ interface and a generic restart rule | Channels gives the OneBot client, account and D340 temporary-session filters. Web management separates activation by operation. Organs labels the original table. | R134, including the account mismatch and reconnect cases. |
| 04 · mixed | Simplified daily energy and reply behavior | §4 calculates allowance from earlier spending, remaining days and the configured budget boundary. Optional calls use the reserve threshold. | R135 covers default 04:00, zero allowance, unlimited energy and user replies. |
| 05 · mixed | Original account linking and merging proposals | Account ownership follows the web session, QQ verification and the independent D455 grant sources. | AccountLink and tests/people/test_account_link.py. |
| 06 · mixed | Group evidence, read-only observation, reserve and monthly limits were conflated with earlier proposals | §§1–3 and 12 describe the persona eligibility checks, explicit memo commands, read pruning, monthly admission and daily reserve. Q3 in decision log 10 retains the QQ policy conflict. | R135 and the two QQ scope tests. |
| 07 · mixed | A single LLM transport and Monitor, historical deployment estimates | §1.1 lists direct HTTP and LiteLLM routes and the separate viewers. The original survey, estimates and exclusions are dated design context. | Check tests/organs/test_llm_adapter.py and the Monitor command. |
| 08 · mixed | Dated pending labels could reopen accepted work | Phase 3 gives precedence to the accepted revision through 13b80d9de. Finalization locates D89 scheduling. | Compare the pinned roadmap and the task register. |
| 09 · current terms and historical names | Vision named as an organ, snapshot described as full backup, time rewind as implemented | §1 distinguishes the vision capability and vlm, data-root ownership, D501 terms, backup types and monitor actions. §4 retains aliases. | Check topology, the D501 migration, exports and R118. |
| 10 · current index and historical decisions | The assessment found a stale latest pointer. D393 in the historical volume linked a renamed heading. | Active D501–D504, next D505. D393 links to the original guideline. D409 governs current language. | Check headings across all five volumes, fixed Git objects and CRLF. |
| 11 · current | Incomplete package tree, root-only imports and ambiguous build checks | §§2.1–2.2, 2.8 and 3.8 list tracked packages, D504, legacy verification, independent builds, strict candidate requirements and the writing command. | Compare tracked files, the R132 register and R136 build tests. |
| 12 · historical plan with scheduling update | Part One limits and E1–E7 could be read as current requirements | Original boundaries, delivered memory and channel changes, separate D89 schedule in §6. | Compare D89, 08 and the experiment list. |
| 13 · mixed | Cutover assumptions and older migration versions appeared general | §2.5 remains the dated deployment. §2.6 gives current QQ filtering, account binding and access. Migration examples identify the corresponding source and CLI. | Parse the ten migration examples and run the migration command tests. |
| 14 and default-home cutover · mixed | One assumed root and incomplete transfer tree | §§2–4 distinguish explicit home, environment, launcher pointer and installed defaults. ZIP-root manifest, selection, backup and rollback are explicit. The cutover rehearsal uses temporary paths. | R136 and the synthetic stopped-home rehearsal. |
| 15 · mixed | Model types, validation and restart guidance had diverged | Model kinds and routes and Saving and activation give five kinds, provider eligibility, legacy vision, in-flight requests, offline writes, resets and reconnect. The early vault snapshot is dated. | R134 and a parsed TOML and active-line comparison of the example. |
| 16 · historical proposal with current callouts | Phase 0.5 organ sketches read like live bindings | Current memory, media, vector and ranking callouts point to 15 and the runtime. | Compare model_config.py, topology.py and model_runtime.py. |
| 17, 18 and 19 · historical | Proposed equations, design percentages and the Phase 0 review appeared current | Opening notes identify each scope and retain the original findings and the later 3.66 follow-up. | Compare D52, D69, D89 and the dated headings. |
| Handbook · current | Multiple sources for features and declarations | Index leads to backend ownership, behavior and frontend consumers. Generated config and HTTP pages give the declarations. Events gives persisted labels. | Run both exporters and compare source callers with the API, configuration and event entries. |
| Handoff and task register · current with historical links | Superseded structural findings and an implied one-file rule | Handoff lists pending decisions and current evidence. The register explains round files and links to historical tasks at fixed revisions. | Follow the active round links, R131 measurements and the acceptance baseline. |

### Independent walkthrough

From the root quick start, follow the data-root link before picking a launcher or making an export. A relative CLI home resolves from the working directory. For the same external desktop root, pass its resolved path to the CLI. From the handbook, find QQ and model settings, follow the write routes and compare the operation receipt with the next running read. A model switch can leave an in-flight call on its original route. A changed QQ credential can await reconnect while a runtime field awaits restart.

Follow Monitor to the actual status request. The UI requests `include_memory=false`, while the API default is true. A successful list can still enforce memo capacity. Check the selected persona evidence against both the allowed groups and the affinity threshold. Follow the energy entry into admission. With a 10,000-token day and the default reserve, 8,500 recorded tokens block the next optional call. A user reply still faces the monthly limit. From development §3.8 use `--verify-only` for an existing package and `--check` for a source comparison. Review the strict candidate prerequisites separately.

The independent 501acd38b checkout used Python 3.13.17 and all locked extras. With both frontend dependencies initially absent the build preflight case failed (621 passed, 1 failed, exit 1). After npm ci --offline --no-audit --no-fund in both projects, the identical command passed 622, one warning, zero skips, exit 0 in 227.86 seconds. Run from the root with the selections below in order. The three lines of file arguments form a single invocation.

```powershell
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --disable-warnings --tb=short `
  tests/channels/test_qq_runtime.py tests/channels/test_qq_components.py tests/web/test_qq_key_activation.py tests/organs/test_model_config.py tests/web/test_models_api.py tests/web/test_config_api.py tests/web/test_qq_status_api.py tests/web/test_model_reranker_api.py tests/web/test_config_pairs.py `
  tests/heartbeat/test_persona_growth_upgrade.py tests/body/test_energy.py tests/heartbeat/test_conversation_energy.py tests/web/test_web_pseudo_cli_api.py tests/agenda/test_memos.py tests/web/test_memo_api.py tests/heartbeat/test_memo_tool.py tests/safety/test_gateway.py tests/heartbeat/test_reply_strategy.py tests/body/test_signals.py `
  tests/common/test_paths.py tests/core/test_export_import.py tests/core/test_export_media.py tests/core/test_import_recovery.py tests/test_build_console.py tests/cli/test_windows_launcher.py tests/cli/test_portability_commands.py tests/test_home_cutover.py
```

The R133 rehearsal also parsed ten migration commands, six bilingual examples and the settings command. Its 145 tests passed with six warnings and zero skips. It covered the seven `tests/cli/test_maibot_*` command, migration, memory, memory_graph, people, language and emoji files, home cutover, Windows launcher, init and monitor commands, paths, account link, lab registry, the two QQ scope tests and the five direct/remote chat, embedding and image-protocol cases in test_llm_adapter.py. All fixtures used synthetic data.

R133–R136 integrated in order from parent `df34c8ee7` at `b03dc5145`, `42f695b80`, `f47201e86` and `f37587cd8`. The fresh R137 checkout at `f37587cd8` passed 622 with one warning, zero skips and exit 0 in 238.02 seconds. The lock check found 121 compatible packages. Both generated reference checks, D311 and verification of 158 console files passed. The audit covered 44 tracked pages, 2,075 local references including 527 Markdown anchors (109 on the same page) and 642 pinned references to 283 distinct paths with 59 anchors. Resolve relative paths and heading slugs from the containing page and pinned paths with `git cat-file --batch`. All resolved. Decision headings cover D1–D504 continuously and the active volume uses CRLF. D77 accepted the corrections. The maintainer owns the QQ policy above. Use these operating instructions for [Round 14](round14.md).
