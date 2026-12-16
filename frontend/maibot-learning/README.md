# Aureus Learning Workbench

Pinned source: MaiBot `062d45cf8bd4272ac57d7ec03fcf405e5a458211`, dashboard 1.9.9, licensed under AGPL-3.0. `upstream-files.json` records source and original digest file by file. `upstream-package.json` and `upstream-package-lock.json` preserve full upstream dependency provenance; the actual build uses this directory's reduced package manifest and lock file.

`public/fonts` distributes fixed versions of Ark Pixel, Departure Mono, and Jersey 20 original glyphs with their respective SIL OFL 1.1 files. Code styling uses a system-font fallback; the JetBrains Mono font file is not distributed.

## Build

From this directory run `npm ci --ignore-scripts`, then `npm run build`. Installation requires an npm cache or network. TypeScript and Vite use locked versions; output goes to `aureus/web/static/learning-workbench`. Aureus serves the result at `/learning-workbench/`, loading scripts, fonts, and APIs from the same origin.

The Aureus learning page displays this workbench directly: the main page creates a Shadow DOM host, injects `workbench.css`, and loads `workbench.js` on demand; it no longer uses an iframe. The current Aureus login is used for both static assets and API calls.

## Adaptation Notes

- `src/main.tsx`, `src/host.css`, and the Vite config adapt the app to the Aureus host with Chinese language, in-memory routing, Shadow DOM mounting, shared theme, and isolated styles.
- `src/lib/http/instances.ts` connects only to the current Aureus instance, returns to the existing login after authentication expiry, and removes external analytics instances.
- Batch classification requests in `src/lib/jargon-api.ts` put item IDs `ids` and boolean classification `is_jargon` in the JSON request body, not in the URL.
- `src/components/ui/streamline-icon.tsx` uses only locally registered icons; missing icons are not loaded from external services.
- The original learning pages, expression/jargon/emoji business components, and hooks are based on the pinned version. Expression clusters, members, vector space, and rebuild progress still use `/api/webui/expression`; cluster members use original IDs returned by the server. Independent quality review uses `/api/resources/learning/quality` and confirms recovery/removal against the same record's preview version.
- List search waits 250ms after typing stops before sending and preserves selected filters; while paging, retain the previous page. The expression library counts and sorts in SQLite under current authorization, session, search, and removal status, and returns only the current page. Emoji and open vector libraries update every 30 seconds and can also be refreshed manually.
- Expressions and jargon do not have human reply-eligibility approval. Keep the approval control at the lower-right of emoji cards, independent of registration. Same-origin thumbnail cache maintenance, importing legacy databases, and other missing APIs remain pending; do not treat them as delivered or intentionally removed.

The installation-package workbench chunk was checked against SHA-256 `6337b1ad95901d1c7f980c337e951d8315a21f61b87d7783ffce60aad836001f`. The original release package had no source maps, so this module rebuilds from the pinned TSX; after UI and business adaptations, its binary digest is not used as a build-artifact assertion.
