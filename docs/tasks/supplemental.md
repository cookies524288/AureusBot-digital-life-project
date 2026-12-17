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
