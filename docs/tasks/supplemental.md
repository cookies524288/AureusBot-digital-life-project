# Supplemental Tasks and Historical Acceptance

## Long-term memory page loading

Status: Complete (offline acceptance)

### Goal and Acceptance

Restore the shared text list on `/memory` and `/memory/text` (Phase 3, D372).
See the [frontend handbook](../handbook/frontend.md), `routes/memory/text.tsx`
and `routes/memory/text.css` under `frontend/aureus-console/src`.

### Scope

The empty list gained top padding in `2c79b77d`. The capacity observer counts
that padding as a one-row viewport while a query is pending. Keep the empty
list at zero height and preserve spacing on populated lists. Retain responsive
pagination, shared caching and the current API. Rebuild the tracked console.

### Self-Check

- [x] All four cases in `tests/web/test_console_memory_home.py` went from
  failing to passing at 390 and 1280 px. They cover one initial catalog read,
  cached navigation, paging, filtering, error recovery and reauthentication.
  The home and text candidate tests and graph tests passed all eight cases.
- [x] `scripts/build_console.py` passed type and UI checks and 363 frontend
  tests. `--verify-only` validated all 182 output files.

### Acceptance Review

With a synthetic 125 ms delay at 1280 px, the old home page alternated
between 6 and 440 px list heights and stayed hidden after 95 fetch attempts
in 1.25 seconds. With zero top padding on the empty list, both routes issued
one request, rendered four cards and became interactive. The populated list
kept its 6 px spacing. Only the text route stylesheet changed beyond generated
asset references and checksums.

## Planner addressee guidance

Status: Ready for Implementation

### Goal and Acceptance

Phase 3, steps 3.158 and 3.222 (D309, D358, D394). In
`aureus/heartbeat/context.py`, use “先判断对方是否在对你说话，再考虑是否回复以及说话的方式。”
in the default `plan_task`. Remove the demand to report that judgment in
`plan_format`. The model should be able to reply without classifying the speaker.

### Scope

Remove `addressed_to_me` from the reply tool declaration and plan construction,
argument normalization, Plan metadata, replyer input and fake calls. Ignore
the obsolete key on incoming reply calls only. Preserve D358, including
the schema hint for monologue and runtime acceptance of omitted monologue.
Keep correction and privacy tests using other invalid arguments. Preserve
other tools, target checks, user overrides and historical data.

### Self-Check

- [ ] Check planner arguments, delivery, metadata, tool retries and fixtures offline.
- [ ] Check the prompt preview and schema, including absence of the old property.
- [ ] Check handbook and document hygiene.
