# Long-Term Memory Page Contract

## 3.238 Entry Points and Behavior

- `/memory` and `/memory/text` reuse the text-directory query and cache. The directory shows only paragraphs, episodic memories, and facts. Each card offers edit, delete, and enable/disable; deleted items can be restored from the removed-items filter.
- Legacy `/memory/inspection` and `/memory/operations` redirect to the text page. Remove both navigation items from the home page.
- Changes to individual facts and episodic memories still pass source and version checks before calling the existing lifecycle-application API. Ordinary paragraphs retain the existing edit API. If the server returns failure, show the explicit error.
- `/memory/transfer` expands corpus import/export and integrity preview on demand, reusing `CorpusMaintenance`; write only after confirmation of the preflight.
- `/memory/flow` expands correction records and corpus reports on demand, reusing existing correction rollback and curation-report components. Do not mount query components while the section is collapsed.
- Images, people profiles, relationship graph, memory flow, and import/export continue to use the authenticated shell. A background 403 clears the directory and drafts; a 401 returns to login and preserves the destination.

## Verification

Use temporary SQLite, synthetic materials, loopback HTTP, and real Chromium. The text candidate contract covers mobile/desktop editing, enable/disable, delete and restore, and revocation cleanup. The production-shell contract covers home navigation, pagination, resource events after leaving the page, legacy redirects, and independently collapsed tools. Candidate builds write only to a temporary directory.
