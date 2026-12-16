# 3.138 Organs Candidate Contract

- `/organs` is not mounted. Reuse the model page's `modelsOptions` and `queueModelsEdit`; each change to ordered chains or parameters submits one edit. Do not create a separate save queue or silently retry. An internal organ without configuration can be initialized from the existing default; keep invalid references and mark them.
- Filter candidates by compatibility capability and protocol returned by model configuration. Thinking levels are the intersection across all enabled bound models. “Off” is selectable only when provider URL and model match a verified combination. Do not rewrite unsupported legacy values.
- Draw connections only from server topology; do not fabricate live calls. Dragging and keyboard layout save node positions only and do not write model configuration.
- Organ cards reuse `PromptPreview`; open preview only when configuration is saved and there are no failed edits. Show the tool list only for the actual Planner.
- Read embedding progress when entering the editor or after the most recent successful save. During saving, cancel/hide stale statistics; after save failure, do not show stale counts. Closing the editor cancels unfinished reads.
- Progress links target exact fields `language.recall_enabled` and `heartbeat.qq_emoji_visual_enabled`; use settings metadata to select and focus the section, not key-prefix guesses.
- The web-search settings entry opens the search-service field under “Exploration”; retain the legacy page's incoming-message handling description. View and focus settings only; do not call the search service.
- The legacy shell is unchanged. Shared queue behavior with the model page, serialized writes across both pages, and final route switching require independent joint acceptance; this candidate alone cannot substitute for it.

Candidate re-verification: `npm ci --offline --no-audit --no-fund`, `npm test`, and `npm run build`; from repository root run `uv run pytest tests/web/test_console_organs_candidate.py tests/web/test_inbox_candidate_browser.py -k 'organs or runtime_config_search or qq_settings_from_platform' -q -s`. Browser contract uses temporary configuration, real loopback API, and independent candidate entry; it does not mount the production route. Release build is reserved for later serial integration.
