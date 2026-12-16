# New-Shell Timeline “All Experiences” Contract

Baseline: released commit `37b8bf0b`. This is a React new-shell-only Chromium contract for 3.130. It reads the real loopback API and synthetic `FakeHeartbeat`; it does not modify timeline production code, the old shell, the backend, or static assets.

- The `/timeline` first view reads the real `summary` field from `/api/timeline`; `{"all": "…"}` must display the “All Experiences” title and summary text.
- The same response may include an old-style JSON source key. Its title must follow existing source semantics for platform, account, group/direct message, and temporary group; do not merge it into “All Experiences” or drop it.
- `{"all": ""}` keeps the “All Experiences” title and empty body without incorrectly showing “No rolling summary”; only an empty object shows the summary empty state.
- The browser verifies empty values, other sources, and API shape from actual responses, not source-string assertions.

Verification:

```powershell
uv run --offline python -m ruff check tests/web/test_console_timeline_all_summary.py
uv run --offline python -m ruff format --check tests/web/test_console_timeline_all_summary.py
uv run --offline python -m pyright tests/web/test_console_timeline_all_summary.py
uv run --offline pytest -q -s tests/web/test_console_timeline_all_summary.py --basetemp E:/Temp/aureus-timeline-all-contract-check3-37b8bf0b
```

This contract excludes the old frontend, the latch, full builds, and real model calls.
