# Phase 3 · Adaptive planning and protected working memory

Status: In progress

Design: D345, D414, D429, D432–434, D454, D456, D487–489. Read the [handoff](../handoff.md), [handbook](../handbook/README.md), [roadmap](../08-roadmap.md#L309) and [monitor acceptance](monitor-planner-context.md).

## Goal and Acceptance

Use actual configured model routes to size Planner inputs. Let the maintainer override context. Preserve the rolling summary and configured number of recent eligible selections, including under pressure. Verify the request that reaches the organ and monitor. No live calls or private data.

## Change Summary and Interfaces

1. Model window. Add optional positive integer ModelConfig.context_window_tokens (total window, chat models only). Resolve automatic sizes using the shipped offline LiteLLM catalog via exact identifiers and protocol variants without importing LiteLLM, networking or blocking the heartbeat. Never infer a window from output tokens alone. Reserve effective route max_tokens, otherwise a bounded documented estimate (one eighth of the window capped at 4096). Respect any known lower input limit. For a shared request take the smallest usable enabled route allowance per organ. Reject impossible explicit settings. Unknown routes use a 12000 soft target in automatic mode with no invented hard ceiling. Forward resolved budgets through prepared/applied ModelRuntime and the existing update_available_organs path on startup and reload. Expose detected window information separately from editable model fields in GET /api/models.
2. Settings and routes. Use heartbeat.planner_context_max_tokens = 0 for automatic, retain explicit positive legacy targets. Expose the setting in the console with explanation. Effective target is capped by known net input and any existing planner_input_limit_tokens. Preserve existing manual hard limits and disabled route filtering. Update chat, lobby, initiative, Qzone and delegated planning. Do not mutate saved settings during reload. The console model editor offers a blank automatic window with detected value or unknown state and a positive override. Preserve unrelated edits. Use existing Chinese UI controls and save/restart semantics.
3. Request packing. Keep the actual rolling summary and at least the newest working_memory_retain eligible selections including their times, source and D432 reminder. Lose older optional rows first. A soft target alone cannot erase the protected material. Under a true input ceiling, reduce optional context and tool history before using marked, recoverable fragments for oversized protected content when possible. Explicitly fail when essentials cannot fit. Never silently drop the summary, a protected row or the current question. Avoid treating every image byte as one token when bounding visual calls. Keep D487 projection and permission rules.
4. Compaction. On an eligible idle beat compact pending eligible originals down to the configured retention count even for a backlog. Trigger also when the selected block exceeds its space allowance (half of the current Planner target) with more than retain rows. Keep selection and summary in one consistent revision. Remove the 400-character summary input cut. Bound long batches to the summarizer's input, using successive rolling updates with complete text and explicit continuation for a single large record. Do not archive incomplete work. Preserve provenance, clearing, recovery, cooldown, original records and concurrency guards. No additional foreground model call.

## Integration contract

- The model layer defines aureus.organs.context_window.ContextAllowance with target and limit fields (int and int or None). ModelRuntime.context_allowances maps organ ID to ContextAllowance. Heartbeat.update_available_organs receives context_allowances. Heartbeat exposes self._context_allowances as a dictionary updated in place on reload. The route layer supplies planner_limits(config, allowances, organ_id) returning (target, limit) in aureus.heartbeat.planner_limits. The model layer owns route wiring and planner_limits. The compaction layer calls this helper in focus_runtime and reads utils allowance there.
- The compaction layer owns focus_memory.py and its FocusContext, adding .summary (summary prefix string) and .retain (int). with_prefix must keep both. The budget layer owns planner_budget.py, may add a separate packing helper, and uses these fields plus .rows. FocusContext instances constructed with only two arguments in low-level tests can use retain=0. Runtime uses configured retain. Keep the D487 compact path only if needed.
- No unrelated model routing, identity, visibility, quota, cost or storage changes. Test with fake organs and temporary data only.

## Self-Check

- [ ] Automatic, manual, unknown, constrained and reloaded routes, plus console save and reset.
- [ ] Actual chat and lobby calls retain summary and recent rows under soft and hard pressure. Verify current question, image accounting and redaction.
- [ ] Verify default and custom thresholds, backlog, long input, failed and invalidated batches, rollover, restart and original integrity.
- [ ] Focused Python, console and browser tests, contract export, docs hygiene and package verification.

## Acceptance Review

Pending.
