# Round 3 · Conversation lifecycle design questions

[Audit](conversation-lifecycle-audit.md) · [Repair tracker](conversation-lifecycle-tracker.md) · [Decisions](10-decisions.md)

The maintainer approved C for both questions on 2026-12-20. Mechanism descriptions refer to `b5ae91c3`. D452 already establishes compact QQ merged forwards and explicit reading under [R32](tasks/R32.md). It is independent of these choices.

## DQ16

**How should priority overflow be handled?** · C approved · [R33](tasks/R33.md)

D145 intentionally takes the latest ordinary unread rows and advances the cursor to avoid endless backlog. [Priority selection](../aureus/heartbeat/inbox_attention.py#L342-L411) independently selects up to 20 priority rows, preferring bound accounts. [Intake](../aureus/heartbeat/heartbeat_inbox.py#L143-L175) combines these with the [latest unread window](../aureus/heartbeat/inbox_store.py#L654-L692) and advances the read cursor to the snapshot boundary. The [setting](handbook/config.md#L120) describes separate priority treatment.

**Example.** In one nonresident group, fresh messages 1–21 mention Aureus and 22–36 are ordinary. All senders are ordinary contacts. With the default limit of 15 and no competing routes, the priority query returns 1–20 and the recent query returns 22–36. The cursor reaches 36. Row 21 remains in history but loses its own unread admission opportunity.

| Choice | Policy | Trade-off |
|---|---|---|
| A | Keep bounded selection and allow priority overflow to be skipped. | Predictable work. A direct mention can be skipped silently. |
| B | Preserve every eligible priority message for later consideration. | Strongest coverage. Bursts can create a long queue of stale interactions. |
| C · Approved | Protect eligible bound-owner input. Select other mentions and special contacts using freshness and bounded capacity. | Retains selective attention. Specify the overflow order and owner behavior at capacity. |

**D453** — Retain each verified owner message until a planning opportunity while authorized, fresh, uncleared and unwithdrawn. Use bounded batches, combining consecutive input when appropriate. The Planner remains free to stay silent. Apply this across cursor advances, including residence, handoff and debounce. Trust in a group does not confer owner priority. Rotate remaining priority capacity across conversations, sampling newer direct mentions, replies and special contacts first, then display in chronological order. Other overflow stays in history without an unbounded queue. Preserve the ordinary recent window (default 15), current expiry (default 30 minutes) and final-receipt handoff without an added wait.

**Acceptance after decision** — Compare 20 and 21 mentions, the 36-row example, competing rooms, owner traffic, withdrawn rows and arrivals after the snapshot. Inspect the eligible batch, skipped identities, read cursor and next beat. Check no duplicate processing, starvation, unbounded scan or added fixed delay. Preserve D378 delivery boundaries.

Approved 2026-12-20 · [D453](10-decisions.md) · C.

## DQ17

**Which parts of a planning request should the context limit cover?** · C approved · [R41](tasks/R41.md)

The [configured default](handbook/config.md#L135) is 12,000 estimated tokens. [History trimming](../aureus/heartbeat/context.py#L854-L867) receives a budget after static system and tool estimates. [Planner assembly](../aureus/heartbeat/conversation_planning.py#L631-L679) passes empty ordinary history in viewport mode, then attaches the screen and dynamic state. [Profile briefs](../aureus/heartbeat/conversation_planning.py#L724-L742) and [subsequent tool exchanges](../aureus/heartbeat/planner_tools.py#L989-L998) can increase request size again. [The estimator](../aureus/heartbeat/planner_slimming.py#L116-L133) is approximate and preserves recent records. The current value cannot guarantee a full-request ceiling.

| Choice | Policy | Trade-off |
|---|---|---|
| A | Keep history-only trimming and label the setting accordingly. | Minimal processing. Large screens and tools can still dominate. |
| B | Enforce a ceiling on each fully assembled request. | Predictable bound. Specify how to handle mandatory material that exceeds it. |
| C · Approved | Allocate by priority across mandatory instructions, current input, selected targets and necessary tool evidence, then compress older or redundant material. | Preserves the immediate conversation. Requires explicit priorities and a rule for mandatory overflow. |

**D454** — Estimate the complete assembled input at each Planner dispatch, including tools, dynamic state, pages, briefs and prior exchanges. Apply the same per-request policy independently to delegated planning. Protect identity, rules, current input, legal targets and evidence needed for the decision. Deduplicate first, shorten older pages and low-relevance background, and provide marked, resumable previews of long tool results. Preserve D434 prefixes, coherent tool pairs, original evidence and D452 boundaries. Treat planner_context_max_tokens (default 12,000) as a target. Record the reason when essentials alone exceed it. Respect the actual available model input window after output reservation. Split oversized bodies into explicitly marked readable parts at that boundary. Never silently discard the question. Reuse estimates and avoid additional model calls on normal turns.

**Acceptance after decision** — Capture the final outgoing request for ordinary input, long pages, repeated forward cards, explicit expansion, profile briefs, multi-tool loops, review and resumed navigation. Compare before/after sizes and assembly times. Verify required identities and rules survive, sources remain checkable, and optional content is trimmed in the approved order. Avoid a new model call or repeated full-history scans.

Approved 2026-12-20 · [D454](10-decisions.md) · C.
