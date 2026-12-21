# Phase 3 · Adaptive planning and protected working memory

Status: Offline acceptance passed on local main. Live observation pending.

Design: D345, D414, D429, D432–434, D454, D456, D487–489. Read the [handoff](../handoff.md), [handbook](../handbook/README.md), [roadmap](../08-roadmap.md#L309) and [monitor acceptance](monitor-planner-context.md).

## Goal and Acceptance

Use actual configured model routes to size Planner inputs. Let the maintainer override context. Preserve the rolling summary and configured number of recent eligible selections, including under pressure. Verify the request that reaches the organ and monitor. No live calls or private data.

## Change Summary and Interfaces

1. Model window. Add optional positive integer ModelConfig.context_window_tokens (total window, chat models only). Resolve automatic sizes using the shipped offline LiteLLM catalog via exact identifiers and protocol variants without importing LiteLLM, networking or blocking the heartbeat. Never infer a window from output tokens alone. Reserve effective route max_tokens, otherwise a bounded documented estimate (one eighth of the window capped at 4096). Respect any known lower input limit. For a shared request take the smallest usable enabled route allowance per organ. Reject impossible explicit settings. Unknown routes use a 12000 soft target in automatic mode with no invented hard ceiling. Forward resolved budgets through prepared/applied ModelRuntime and the existing update_available_organs path on startup and reload. Expose detected window information separately from editable model fields in GET /api/models.
2. Settings and routes. Use heartbeat.planner_context_max_tokens = 0 for automatic, retain explicit positive legacy targets. Expose the setting in the console with explanation. Effective target is capped by known net input and any existing planner_input_limit_tokens. Preserve existing manual hard limits and disabled route filtering. Update chat, lobby, initiative, Qzone and delegated planning. Do not mutate saved settings during reload. The console model editor offers a blank automatic window with detected value or unknown state and a positive override. Preserve unrelated edits. Use existing Chinese UI controls and save/restart semantics.
3. Request packing. Keep the actual rolling summary and at least the newest working_memory_retain eligible selections including their times, source and D432 reminder. Lose older optional rows first. A soft target alone cannot erase the protected material. Under a true input ceiling, reduce optional context and tool history before using marked, recoverable fragments for oversized protected content when possible. Explicitly fail when essentials cannot fit. Never silently drop the summary, a protected row or the current question. Avoid treating every image byte as one token when bounding visual calls. Keep D487 projection and permission rules.
4. Compaction. On an eligible idle beat compact pending eligible originals down to the configured retention count even for a backlog. Trigger also when the selected block exceeds its space allowance (half of the current Planner target) with more than retain rows. Keep selection and summary in one consistent revision. Remove the 400-character summary input cut. Bound long batches to the summarizer's input, using successive rolling updates with complete text and explicit continuation for a single large record. Do not archive incomplete work. Preserve provenance, clearing, recovery, cooldown, original records and concurrency guards. No additional foreground model call.

## Runtime interfaces

- [ContextAllowance](../../aureus/organs/context_window.py) separates a target from an optional input ceiling. ModelRuntime publishes the applied mapping to the heartbeat at startup and reload. [planner_limits](../../aureus/heartbeat/planner_limits.py) resolves the active route on each fit, including a change between tool calls. A pending heartbeat setting takes effect after restart.
- [FocusContext](../../aureus/attention/focus_memory.py) keeps the original eligible rows, summary and count through prompt assembly. [Packing](../../aureus/heartbeat/planner_focus.py) uses that exact selection. A protected fragment stays readable through the current plan's tool result store, subject to the existing source checks.
- [summary_page](../../aureus/attention/focus_summary.py) packs complete inputs before splitting an oversized original by character offsets. Only the final valid summary can archive the original batch. A later invalidation can recover that same batch under D414.
- Routing order, identity, source visibility, permission and usage enforcement are unchanged. Use fake organs and disposable data for all checks.

## Self-Check

- [x] [Active windows](../../tests/core/test_context_window.py), [model configuration](../../tests/web/test_models_api.py) and [delegated requests](../../tests/heartbeat/test_subagent.py) cover offline detection, unknown routes, precedence, startup, disabled routes, reload and switching between tool calls.
- [x] The packaged [console scenario](../../tests/web/test_planner_context_browser.py) saves and clears a model override, checks active and pending targets and restores automatic mode. All 35 selected browser tests and 495 frontend tests passed. An independent rebuild matched 154 files.
- [x] [Dispatch and projection](../../tests/heartbeat/test_planner_focus_budget.py) compare chat and lobby calls with the monitor. Twenty 600-character originals and a summary survive a soft target of 12,000. A hard ceiling preserves source times and provides readable originals. Tests cover oversized summaries, a limit too small for instructions and image size estimates.
- [x] [Idle compaction](../../tests/heartbeat/test_adaptive_focus_compaction.py) covers 49, 50 and 55 originals, smaller configured retention, early pressure, source changes, interruption, rollover and recovery. A 950-token allowance forces multiple pages that reconstruct a long original exactly.
- [x] The joint repeat passed all 1,423 cases. All 307 simulated QQ replays passed, followed by a repeat of 121 relevant cases after the tool history correction. Ruff, formatting and Pyright passed on 35 Python files. All 11 import contracts, OpenAPI, handbook and core hygiene checks passed.

## Acceptance Review

The old implementation could leave 25 originals after summarizing a backlog of 55. It also sent only the first 400 characters of each original to the summarizer. The reviewed behavior keeps the latest 20 by default and supplies complete older inputs across pages. A failed continuation must leave the archive and the previous summary intact.

Review identified a window change during a multi-call loop. The delegated regression now switches from 32,000 to 2,500 and back while retaining access to the original evidence. The first joint run also caught premature shortening of a requested page when a protected selection was very long. The latest requested page now stays intact if shortening the oversized selection is sufficient. The [navigation activity](../../tests/heartbeat/test_navigation_activity.py) checks cover both current and withdrawn originals. Clear cases assert the exact eligible inputs to the summary and the exact remaining original.

Reviewed runtime 6ef0d81a and packaged console 7d2cf7be. No live model calls or personal data were used. Catalog estimates can differ from deployment limits. Token estimates for text, images and tools can differ from provider usage. The maintainer can check the applied target and actual request after restarting the root launcher.
