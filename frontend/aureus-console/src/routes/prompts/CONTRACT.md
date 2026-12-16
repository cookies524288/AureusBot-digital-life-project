# 3.138 Prompt-Management Contract

- Enter the standalone `/prompts` page from main navigation or `/#prompts`. Read the directory only on entry; cache only in memory for the current login; do not prefetch previews.
- `/api/prompts` provides organ mapping, template names, keys, source text, variables, and editability. Search names, keys, and variables case-insensitively; organ filtering uses the server mapping. Fixed fragments can be selected and copied as source text; no writes are provided.
- Save and single-item restore remain single-click operations and write only the selected key. After server receipt, reread the directory. Separate readback failure from write failure; do not send another write. On failure, retain the current session's draft.
- Keep the existing preview entry on organ cards; the prompt directory adds no preview entry. The standalone component is reusable by a future organ page via `/api/organs/{organ}/prompt-preview`: synthetic cases show description, role, text, and image placeholders without calling a model. Do not manually substitute variables into templates or fabricate previews from drafts.
- A read-denial 403 must not show old values; 401 is handled by the shell, which clears the session and preserves the precise `/prompts` destination for login. After a session change, write responses must not update drafts, success notices, or cache.
- Real HTTP/Chromium contract uses synthetic configuration, temporary directories, and databases. It also checks persisted values, readback, preview activation, and mobile/desktop cache-switching gates (1-second first paint, 300ms p95).

## Candidate Verification (Baseline `de1e3f98`)

- Offline `npm ci`, 100 `npm test` cases, `npm run build`, and targeted Ruff, formatting, and Pyright passed. Static build does not include the standalone preview fixture.
- `test_console_prompts.py`, `test_console_assets.py`, `test_prompt_api.py`, and `test_prompt_http_integration.py`: 35 passed. Browser tests verify one write and restore, retaining drafts on real validation failure, readback retry only after post-save read failure, hiding old directory on 403, and accurate return on 401. Standalone preview verifies active overrides, scene switching, and image placeholders; HTTP integration uses MockTransport only.
- At 390/1280px, first entry from overview took 50.6/58.8ms; legacy-bookmark first paint took 58.0/44.3ms; 20-run cached-return p95 was 17.9/18.5ms, with no extra directory or preview requests. Screenshots at both sizes were reviewed.
