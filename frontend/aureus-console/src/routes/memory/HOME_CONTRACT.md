# Long-Term Memory Page Contract

## 3.258 Entry Points and Behavior

- D423 keeps the title above the divider and the six links below it. The shared indicator follows the active link, including when links wrap to two rows. The lower panel uses the Learning tab transition. Internal navigation keeps the header mounted and interactive while the new child loads. Full route motion still applies on arrival from another section.
- Respect the shared instant preset and the system reduced-motion preference. Switching, browser history and direct URLs must agree on the selected destination. No inactive page should read resources to prepare a transition.

- The title links to `/memory`. All six destinations remain reachable directly from each page. Text is current on both directory URLs. The direct text URL focuses the search field on entry.
- The initial view reads the recallable directory once. Each page holds up to 12 records. Resizing the viewport changes the reading area without changing the query or page. Only the selected page is requested.
- Submit a term or change type or scope to apply the visible term and return to the first page. Paging and refreshing use the applied term. Reset restores the initial query. Counts come from the same filtered response as the records.
- Filtering uses `is_recallable`. The switch changes `is_enabled`. A record may be enabled and still lack valid evidence for recall. The normal directory has three scopes. Only show the old-client recovery action when the same authorized response reports `has_legacy_removals`. After restoring the last match, return to All. These scopes map to the API as follows.

| Scope | recall | removed |
|---|---|---|
| Participating in recall (default) | enabled | false |
| Outside recall | disabled | false |
| All remaining records | empty | false |
| Legacy reversible removal | empty | true |

For the recovery scope only, also send `recoverable_only=true`. Older clients use `removed=true` alone to list all authorized removals, including expired records that can still be restored via batch PATCH.

- Open a record from its reading area to see full text, evidence and applicable actions. Keep the row controls separate. Confirm removal and restoration before issuing a write.

## Retained 3.238 Behavior

- `/memory` and `/memory/text` reuse the text-directory query and cache. The directory shows only paragraphs, episodic memories, and facts. Each card offers editing, a reversible recall switch and permanent removal. Disable retains text and edits. Migration 0029 disables previously removed text. Legacy clients can still use reversible removal and restoration. Permanent removal uses a separate request with explicit intent, exact count and selected versions. Check the single or batch selection before confirming. Removing a summary fact also removes its containing paragraph. Keep independent facts.
- Legacy `/memory/inspection` and `/memory/operations` redirect to the text page. Remove both navigation items from the home page.
- Changes to individual facts and episodic memories still pass source and version checks before calling the existing lifecycle-application API. Ordinary paragraphs retain the existing edit API. If the server returns failure, show the explicit error.
- D472 keeps `/memory/transfer` focused on text archives, wiki and bundle operations. It omits the learning corpus panel and its requests.
- `/memory/flow` displays filtered events, paging and event detail. It no longer mounts correction records or curation reports. Both changes leave stored data and backend endpoints intact.
- Opening the work section requests its own authorized page without changing event filters. Review one paused revision before permitting another attempt. A stale or uncertain response requires a fresh read.
- Images, people profiles, relationship graph, memory flow, and import/export continue to use the authenticated shell. A background 403 clears the directory and drafts; a 401 returns to login and preserves the destination.

## Verification

Use temporary SQLite, synthetic materials, loopback HTTP, and real Chromium. The text candidate contract covers mobile/desktop editing, disable/restore, permanent single and batch removal, and revocation cleanup. The production-shell contract covers home navigation, pagination, resource events after leaving the page, legacy redirects, and independently collapsed tools. Candidate builds write only to a temporary directory.
