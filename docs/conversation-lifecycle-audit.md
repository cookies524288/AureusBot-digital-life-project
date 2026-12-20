# Round 3 audit · Complete conversation lifecycle

[Repair tracker](conversation-lifecycle-tracker.md) · [Open decisions](conversation-lifecycle-questions.md) · [Phase 3](08-roadmap.md) · [Decision log](10-decisions.md)

## Scope

Static review of main at `b5ae91c3` on 2026-12-20. Three parallel reviews covered intake and attention, planning and tools, and review through delivery. The main review followed context, ownership and cancellation across these boundaries. Evidence links use the baseline line numbers. Reopen that revision if files move. Only code, documentation and test sources were inspected. No execution, live models, platform traffic, personal data or timing measurements. Acceptance cases below are proposed. A reachable race does not establish its frequency.

The ledger contains 27 findings. P1 covers eight paths with lost input, wrong attribution, stale material or a contact slot that may remain occupied. P2 covers 16 conditional behavior and scheduling failures. P3 covers three evidence and interruption defects. Two policy questions remain outside these counts. CL02 also includes the maintainer's subsequent D452 requirement for compact forwards. The historical intake defect and the new rendering requirement share one repair.

## System path

[Heartbeat orchestration](../aureus/heartbeat/main_loop.py#L789-L858) admits priority and pending input, processes follow-ups and due sends, collects completed thoughts and judgments, then schedules rechecks, new work and idle actions. A single main thought slot coexists with channel queues, worker threads, media, delegated tasks and timers. A task can leave the slot before the final externally visible effect.

| Phase | Actual handoff | Findings |
|---|---|---|
| Reception and perception | QQ parsing, Web input, inbox and timeline originals | CL02, CL03, CL27 |
| Attention and interruption | Residence, debounce, batch admission and restoration | CL01, CL04, DQ16 |
| Prompt assembly | Working memory, paged chat, target rebuild and instructions | CL05, CL14–CL16, CL24, DQ17 |
| Planning and tools | Tool dispatch, background callback, accumulated time and outcomes | CL06, CL17, CL22, CL23, CL25, CL26 |
| Review and navigation | Veto, revised action, continuation and room changes | CL09, CL13, CL21 |
| Delivery and withdrawal | Segments, Web handoff, QQ actions, contact and corrections | CL07, CL08, CL10–CL12 |
| Deferred work | Durable reminders, rechecks, window release and next wake | CL18–CL20 |

Repeated failure modes are missing source identities after copying material, losing the executable decision while retaining its audit description, and failing to settle work once it leaves its original queue. Verify the actual model inputs, delivery receipts and subsequent behavior in the [joint scenarios](conversation-lifecycle-tracker.md#joint-acceptance).

## Findings

### CL01

**P1 · Web owner input can wait behind renewable QQ residence** · [R33](tasks/R33.md)

Web input receives USER priority but has no platform inbox ID. Handoff requires a platform key and the ordinary selector filters on the resident route. Fresh QQ traffic can keep renewing the default five-minute window, delaying an authenticated owner indefinitely.

**Evidence** — [channels/web.py 118–126](../aureus/channels/web.py#L118-L126) · [heartbeat/heartbeat_routing.py 41–46](../aureus/heartbeat/heartbeat_routing.py#L41-L46) · [heartbeat/heartbeat_routing.py 69–75](../aureus/heartbeat/heartbeat_routing.py#L69-L75) · [heartbeat/heartbeat_inbox.py 355–360](../aureus/heartbeat/heartbeat_inbox.py#L355-L360) · [heartbeat/heartbeat_rounds.py 174–213](../aureus/heartbeat/heartbeat_rounds.py#L174-L213) · [heartbeat/heartbeat_inbox.py 636–657](../aureus/heartbeat/heartbeat_inbox.py#L636-L657) · [heartbeat/inbox_attention.py 194–205](../aureus/heartbeat/inbox_attention.py#L194-L205) · [heartbeat/inbox_attention.py 504–520](../aureus/heartbeat/inbox_attention.py#L504-L520)

**Repair direction** — Let an eligible local owner batch compete at the D378 reply boundary. Preserve the original deadline and revalidate residence on return.

- **CL01.1** Keep a QQ group active across renewals. Submit Web owner input during a split reply. Finish the last confirmed part, then select Web before further group chatter and resume the valid group.
- **CL01.2** Expire or revoke the suspended group while Web is active. Do not restore it. Retain the handoff switch and prevent ordinary unverified input from acquiring owner priority.

### CL02

**P1 · Merged forwards can arrive late, disappear or cross a clear** · [R32](tasks/R32.md)

A resource-only forward A starts an asynchronous fetch before insertion. A later question B and a clear can commit first. A then gets a newer ID outside the clear boundary. A socket swap can drop the entire original, including adjacent text. Inline nodes also expose long text and attachments to ordinary context. Early recall already has a tombstone.

**Evidence** — [channels/onebot_transport.py 288–294](../aureus/channels/onebot_transport.py#L288-L294) · [channels/onebot.py 291–292](../aureus/channels/onebot.py#L291-L292) · [channels/onebot.py 357–370](../aureus/channels/onebot.py#L357-L370) · [channels/qq_rich.py 203–261](../aureus/channels/qq_rich.py#L203-L261) · [channels/qq.py 273–291](../aureus/channels/qq.py#L273-L291) · [channels/qq.py 318–360](../aureus/channels/qq.py#L318-L360) · [heartbeat/inbox_store.py 136–150](../aureus/heartbeat/inbox_store.py#L136-L150) · [heartbeat/inbox_store.py 216–232](../aureus/heartbeat/inbox_store.py#L216-L232)

**Repair direction** — Persist the authorized envelope in arrival order. Apply D452 to both inline and remote forwards. Preserve the outer message and keep forwarded material folded until an explicit, bounded tool read.

- **CL02.1** Hold A’s resource fetch, admit B and clear the room. Verify A precedes B, B can proceed immediately and late completion cannot restore A. Repeat with disconnect, duplicate delivery and recall before completion.
- **CL02.2** Inspect actual prompts for several long forwards. Each card has only the marker, up to five characters of node one and an ellipsis. Expand one by tool and verify source boundaries, author order, pagination and exclusion of all other bodies.

### CL03

**P1 · Inbox and timeline IDs can select the wrong speaker** · [R34](tasks/R34.md)

Group pokes and reactions can enter via the timeline while regular texts use inbox IDs. Deduplication respects the source, but sort order and later target lookup use bare integers. Equal IDs can select the first speaker or retain two rows. Unequal IDs from separate sequences can invert arrival order.

**Evidence** — [channels/qq.py 423–456](../aureus/channels/qq.py#L423-L456) · [heartbeat/heartbeat_social.py 60–77](../aureus/heartbeat/heartbeat_social.py#L60-L77) · [heartbeat/heartbeat_inbox.py 461–476](../aureus/heartbeat/heartbeat_inbox.py#L461-L476) · [heartbeat/heartbeat_inbox.py 619–657](../aureus/heartbeat/heartbeat_inbox.py#L619-L657) · [heartbeat/heartbeat_rounds.py 217–220](../aureus/heartbeat/heartbeat_rounds.py#L217-L220) · [heartbeat/conversation_round.py 795–799](../aureus/heartbeat/conversation_round.py#L795-L799) · [heartbeat/conversation_planning.py 435](../aureus/heartbeat/conversation_planning.py#L435) · [heartbeat/planner_tool_catalog.py 582–605](../aureus/heartbeat/planner_tool_catalog.py#L582-L605) · [heartbeat/conversation_context.py 681–731](../aureus/heartbeat/conversation_context.py#L681-L731) · [heartbeat/heartbeat_outcomes.py 329–339](../aureus/heartbeat/heartbeat_outcomes.py#L329-L339)

**Repair direction** — Carry an unambiguous candidate identity to the selected original, separate from common arrival order. Keep durable source IDs in their own namespaces.

- **CL03.1** Combine a text and a poke from different people with equal numeric IDs, then repeat for a reaction. Select each legal candidate separately. Check addressee, quote eligibility, profile, judgment and receipt attribution.
- **CL03.2** Reverse the numeric order relative to arrival. Verify ordering across requeue, distinct candidates, correct audit source keys and rejection of an unknown selection.

### CL04

**P1 · One withdrawn candidate can discard valid siblings** · [R33](tasks/R33.md)

A and B wait in a debounce batch. A is recalled before planning. The queue removes both and the all-candidates check declines the entire job. B loses its opportunity to be considered.

**Evidence** — [heartbeat/heartbeat_inbox.py 636–657](../aureus/heartbeat/heartbeat_inbox.py#L636-L657) · [heartbeat/heartbeat_rounds.py 217–220](../aureus/heartbeat/heartbeat_rounds.py#L217-L220) · [heartbeat/heartbeat_rounds.py 310–338](../aureus/heartbeat/heartbeat_rounds.py#L310-L338) · [heartbeat/conversation_round.py 792–840](../aureus/heartbeat/conversation_round.py#L792-L840) · [heartbeat/conversation.py 425–427](../aureus/heartbeat/conversation.py#L425-L427) · [heartbeat/heartbeat_outcomes.py 329–360](../aureus/heartbeat/heartbeat_outcomes.py#L329-L360) · [heartbeat/heartbeat_outcomes.py 428–443](../aureus/heartbeat/heartbeat_outcomes.py#L428-L443)

**Repair direction** — Filter invalid inputs before the first use of batch material and rebuild the surviving batch. Keep whole-draft invalidation after evidence was used.

- **CL04.1** Recall A during debounce, retain B and inspect the first actual Planner input. B receives exactly one planning opportunity. A is absent from context, attachments and target selection.
- **CL04.2** Cover an empty surviving batch, loss during preparation and recall after planning begins. Drop stale drafts without replaying already executed tools.

### CL05

**P1 · A stale page can be paired with a newer revision** · [R35](tasks/R35.md)

A page is read before the route revision is captured. During an intervening await a historical row is withdrawn. Sampling afterward can bless the older page with the newer revision, especially with working memory off or empty. The row need not be a target.

**Evidence** — [heartbeat/heartbeat_rounds.py 509–540](../aureus/heartbeat/heartbeat_rounds.py#L509-L540) · [heartbeat/conversation_context.py 594–612](../aureus/heartbeat/conversation_context.py#L594-L612) · [heartbeat/conversation.py 413–427](../aureus/heartbeat/conversation.py#L413-L427) · [heartbeat/pseudo_cli.py 45–58](../aureus/heartbeat/pseudo_cli.py#L45-L58) · [heartbeat/conversation_planning.py 575–581](../aureus/heartbeat/conversation_planning.py#L575-L581) · [heartbeat/conversation_context.py 831–840](../aureus/heartbeat/conversation_context.py#L831-L840)

**Repair direction** — Capture the relevant revision before reading material and verify the snapshot before model use. Retain independent page evidence where needed.

- **CL05.1** Withdraw a non-target row between page read and first model call. Verify the old text never reaches Planner or Replyer with working memory on, off and empty.
- **CL05.2** Repeat on initial entry and ordinary replies. A stable page remains usable. Changes after the first call invalidate affected drafts before adoption.

### CL06

**P1 · Delegated results can restore cleared input** · [R36](tasks/R36.md)

Explicit history tools register their IDs. A task formulated directly from the incoming message or visible page may retain neither source. D433 can archive a row without changing the global exclusion cursor. Both callback and status can then feed a derived conclusion to a later turn.

**Evidence** — [heartbeat/conversation_planning.py 747–754](../aureus/heartbeat/conversation_planning.py#L747-L754) · [heartbeat/conversation_planning.py 835–917](../aureus/heartbeat/conversation_planning.py#L835-L917) · [heartbeat/conversation_round.py 158–186](../aureus/heartbeat/conversation_round.py#L158-L186) · [heartbeat/subagent.py 218–225](../aureus/heartbeat/subagent.py#L218-L225) · [heartbeat/subagent_callbacks.py 85–165](../aureus/heartbeat/subagent_callbacks.py#L85-L165) · [heartbeat/memory_clear.py 50–87](../aureus/heartbeat/memory_clear.py#L50-L87) · [heartbeat/conversation_recall.py 911–917](../aureus/heartbeat/conversation_recall.py#L911-L917)

**Repair direction** — Carry the actual input and page dependencies through delegation, status, callback and further delegation. Keep valid independent work available.

- **CL06.1** Delegate a restatement of a synthetic message without querying history. Clear soft and hard while running and again after completion before callback. Inspect status, callback and child requests for the unique old text.
- **CL06.2** Repeat for a local original and a QQ page, an explicit history tool, a mixed callback group and unrelated tasks. Valid results survive and original private audit remains intact.

### CL07

**P1 · A Web reply handed to the socket queue can outlive a clear** · [R37](tasks/R37.md)

After handoff the Web queue can still hold an unsent reply. Clearing the heartbeat queue cannot reach it. The socket checks eligibility, but the local source path accepts records without consulting the local hidden IDs.

**Evidence** — [heartbeat/memory_clear.py 60–87](../aureus/heartbeat/memory_clear.py#L60-L87) · [heartbeat/reply_outbox.py 301–306](../aureus/heartbeat/reply_outbox.py#L301-L306) · [heartbeat/reply_outbox.py 385–411](../aureus/heartbeat/reply_outbox.py#L385-L411) · [heartbeat/heartbeat_outcomes.py 606–626](../aureus/heartbeat/heartbeat_outcomes.py#L606-L626) · [heartbeat/conversation_context.py 790–802](../aureus/heartbeat/conversation_context.py#L790-L802) · [heartbeat/chat_history.py 47–56](../aureus/heartbeat/chat_history.py#L47-L56) · [web/chat_socket.py 247–268](../aureus/web/chat_socket.py#L247-L268)

**Repair direction** — Carry a source-conversation clear boundary through channel handoff and verify immediately before a still-preventable send.

- **CL07.1** Pause the Web sender after enqueue and before its delivery check. Execute each clear command. Resume and verify no old frame or success receipt, with exactly one failure settlement.
- **CL07.2** Verify another room and a new post-clear reply can send. A genuinely completed send keeps its receipt. Exercise multiple Web subscribers.

### CL08

**P1 · Empty cleaned text with an @ can strand the global contact slot** · [R38](tasks/R38.md)

An @ is attached before final text cleanup. A split marker alone or blocked style can remove the body while leaving the action. A single-source turn can reserve a contact receipt before the queue refuses the invalid pair without settlement. The outstanding global flag can block subsequent proactive contact.

**Evidence** — [heartbeat/planner_tool_catalog.py 558–569](../aureus/heartbeat/planner_tool_catalog.py#L558-L569) · [heartbeat/conversation.py 646–669](../aureus/heartbeat/conversation.py#L646-L669) · [heartbeat/conversation.py 560–565](../aureus/heartbeat/conversation.py#L560-L565) · [heartbeat/conversation_delivery.py 305–339](../aureus/heartbeat/conversation_delivery.py#L305-L339) · [heartbeat/heartbeat_outcomes.py 444–477](../aureus/heartbeat/heartbeat_outcomes.py#L444-L477) · [heartbeat/heartbeat_outcomes.py 568–588](../aureus/heartbeat/heartbeat_outcomes.py#L568-L588) · [heartbeat/reply_outbox.py 235–239](../aureus/heartbeat/reply_outbox.py#L235-L239) · [heartbeat/initiative_runner.py 79–81](../aureus/heartbeat/initiative_runner.py#L79-L81) · [heartbeat/initiative_runner.py 316–344](../aureus/heartbeat/initiative_runner.py#L316-L344)

**Repair direction** — Drop dependent actions with rejected text. Validate before reservation and settle any queue rejection exactly once.

- **CL08.1** With all proactive group permissions and silence conditions met, return only /// for an @ reply. Verify no send, no successful allowance consumed and a different eligible contact can proceed without restart.
- **CL08.2** Exercise style blocking, passive single-source @, valid multipart @ and direct queue rejection. Verify no residual sticker, false success, stuck window or duplicate settlement.

### CL09

**P2 · Page history can return through a saved lobby continuation** · [R35](tasks/R35.md)

Scrolling retains full page text in tool history without adding its visible source IDs. A normal clear retires foreground work, but an exploration or Qzone task can carry a separate continuation and restore it afterward. Withdrawal also lacks the global guard when working memory is off.

**Evidence** — [heartbeat/conversation_planning.py 919–928](../aureus/heartbeat/conversation_planning.py#L919-L928) · [heartbeat/planner_tools.py 660–674](../aureus/heartbeat/planner_tools.py#L660-L674) · [heartbeat/planner_tools.py 765–781](../aureus/heartbeat/planner_tools.py#L765-L781) · [heartbeat/conversation_round.py 240–249](../aureus/heartbeat/conversation_round.py#L240-L249) · [heartbeat/memory_clear.py 75–87](../aureus/heartbeat/memory_clear.py#L75-L87) · [heartbeat/thought_slot.py 123–129](../aureus/heartbeat/thought_slot.py#L123-L129) · [heartbeat/heartbeat_outcomes.py 317–322](../aureus/heartbeat/heartbeat_outcomes.py#L317-L322) · [heartbeat/heartbeat_navigation.py 965–979](../aureus/heartbeat/heartbeat_navigation.py#L965-L979)

**Repair direction** — Track visible originals across scrolling, saved actions and resumed screens. Invalidate affected material on clear or withdrawal without changing shared-memory policy.

- **CL09.1** Scroll, leave, begin exploration or Qzone, then clear the source private chat while the action owns the continuation. Keep the page within the cleared range. Resume and inspect actual tool history for both clear modes.
- **CL09.2** Disable working memory and withdraw a displayed original after switching rooms. Verify no stale page is reused. Unchanged navigation still resumes within its existing budget.

### CL10

**P2 · Legacy outreach can finish with pre-clear material** · [R37](tasks/R37.md)

With unified lobby wake-up off and initiative enabled, traditional outreach owns a thought without replying_to. Foreground clear can miss it. Delivery rechecks contact policy but does not establish that the material survived the clear.

**Evidence** — [heartbeat/heartbeat_rounds.py 119–122](../aureus/heartbeat/heartbeat_rounds.py#L119-L122) · [heartbeat/impulse_runtime.py 125–132](../aureus/heartbeat/impulse_runtime.py#L125-L132) · [heartbeat/impulse_runtime.py 159–166](../aureus/heartbeat/impulse_runtime.py#L159-L166) · [heartbeat/impulse_runtime.py 203–208](../aureus/heartbeat/impulse_runtime.py#L203-L208) · [heartbeat/heartbeat_idle_tasks.py 107–120](../aureus/heartbeat/heartbeat_idle_tasks.py#L107-L120) · [heartbeat/memory_clear.py 75–87](../aureus/heartbeat/memory_clear.py#L75-L87) · [heartbeat/heartbeat_delivery.py 742–765](../aureus/heartbeat/heartbeat_delivery.py#L742-L765) · [heartbeat/heartbeat_delivery.py 850–857](../aureus/heartbeat/heartbeat_delivery.py#L850-L857)

**Repair direction** — Bind legacy initiative preparation and handoff to the applicable clear boundary and settle abandoned work normally.

- **CL10.1** Pause traditional outreach generation, run both clear variants in its destination and resume. Verify no stale send or contact charge. Repeat during the pre-send handoff.
- **CL10.2** Check enabled and disabled impulse arbitration, a valid unaffected destination, subsequent fresh outreach and unchanged D443 memory-edit behavior.

### CL11

**P2 · Delayed typo corrections can survive clear or withdrawal** · [R37](tasks/R37.md)

Optional QQ typo corrections run from a separate due list after a receipt. The captured guard checks the route but omits the normal original check. A clear does not retire those callbacks. A correction or resend can surface after its basis disappears.

**Evidence** — [heartbeat/heartbeat_outcomes.py 606–626](../aureus/heartbeat/heartbeat_outcomes.py#L606-L626) · [heartbeat/heartbeat_outcomes.py 669](../aureus/heartbeat/heartbeat_outcomes.py#L669) · [heartbeat/heartbeat_delivery.py 429–540](../aureus/heartbeat/heartbeat_delivery.py#L429-L540) · [heartbeat/memory_clear.py 60–87](../aureus/heartbeat/memory_clear.py#L60-L87)

**Repair direction** — Retain the applicable clear and original checks until each delayed operation, including resend after a successful recall.

- **CL11.1** Enable typo simulation. Clear or recall the source between receipt and direct, quoted or recall correction. Verify no stale follow-up and no effect on another room.
- **CL11.2** Pause after a successful recall but before resend. Verify a clear prevents resend. Preserve valid immediate resend after successful recall and the disabled default.

### CL12

**P2 · Independent proactive mentions can collide in QQ deduplication** · [R38](tasks/R38.md)

An eligible group opened without fresh input uses an empty message ID. Repeating an @ of the same member in another legitimate turn can reuse the same conversation, empty source and action key. A prior success can suppress the new draft and its later parts.

**Evidence** — [heartbeat/navigation_enter.py 127–135](../aureus/heartbeat/navigation_enter.py#L127-L135) · [heartbeat/navigation_enter.py 193–205](../aureus/heartbeat/navigation_enter.py#L193-L205) · [heartbeat/conversation_round.py 830–834](../aureus/heartbeat/conversation_round.py#L830-L834) · [heartbeat/conversation_planning.py 458–478](../aureus/heartbeat/conversation_planning.py#L458-L478) · [heartbeat/conversation_delivery.py 203–211](../aureus/heartbeat/conversation_delivery.py#L203-L211) · [channels/qq.py 637–646](../aureus/channels/qq.py#L637-L646) · [channels/qq.py 830–854](../aureus/channels/qq.py#L830-L854) · [channels/qq.py 1009–1014](../aureus/channels/qq.py#L1009-L1014)

**Repair direction** — Scope synthetic actions to the actual draft or turn. Preserve real-source and in-flight replay protection.

- **CL12.1** Open an authorized group with old history twice after each required cooldown. Mention the same verified member with different text and verify both deliveries.
- **CL12.2** Replay the same draft while pending and after success. Reject duplicates. Preserve real-source deduplication, membership checks and ordinary split delivery.

### CL13

**P2 · A veto can swallow a revised wait or leave decision** · [R39](tasks/R39.md)

The initial silent decision populates plan. After a Replyer veto the same decision can be stored only as reference_plan. That field feeds the audit while the scheduler and navigation consume plan. A recorded wait can have no timer.

**Evidence** — [heartbeat/conversation_planning.py 496–516](../aureus/heartbeat/conversation_planning.py#L496-L516) · [heartbeat/planner_tool_catalog.py 680–688](../aureus/heartbeat/planner_tool_catalog.py#L680-L688) · [heartbeat/conversation.py 539–544](../aureus/heartbeat/conversation.py#L539-L544) · [heartbeat/conversation.py 693–702](../aureus/heartbeat/conversation.py#L693-L702) · [heartbeat/heartbeat_outcomes.py 234–246](../aureus/heartbeat/heartbeat_outcomes.py#L234-L246) · [heartbeat/heartbeat_outcomes.py 426–442](../aureus/heartbeat/heartbeat_outcomes.py#L426-L442) · [heartbeat/heartbeat_delivery.py 703–739](../aureus/heartbeat/heartbeat_delivery.py#L703-L739)

**Repair direction** — Use the same final decision semantics for a valid revision and an initial choice. Preserve genuine failure and veto limits.

- **CL13.1** Issue a valid veto then select wait, leave with lobby, leave without lobby and stop separately. Compare actual timers, navigation and silence against first-pass choices.
- **CL13.2** Exercise a revised reply, an invalid veto and a rejected model call. Deliver only an approved body and never apply the abandoned plan twice.

### CL14

**P2 · Review can reset the displayed page while retaining an older cursor** · [R39](tasks/R39.md)

A scroll updates the mutable viewport and navigation anchor. A second planning pass renders the initial page over the mutable viewport without resetting the navigation cursor. Subsequent scrolling can skip a page and review can lose its evidence.

**Evidence** — [heartbeat/conversation_planning.py 575–581](../aureus/heartbeat/conversation_planning.py#L575-L581) · [heartbeat/conversation_planning.py 919–928](../aureus/heartbeat/conversation_planning.py#L919-L928) · [heartbeat/heartbeat_navigation.py 457–486](../aureus/heartbeat/heartbeat_navigation.py#L457-L486) · [heartbeat/conversation.py 686–706](../aureus/heartbeat/conversation.py#L686-L706) · [heartbeat/conversation_delivery.py 562–577](../aureus/heartbeat/conversation_delivery.py#L562-L577)

**Repair direction** — Keep the active snapshot, anchor, page index and displayed model context consistent through review. Preserve the locked reply target.

- **CL14.1** Load three distinguishable pages, scroll older, trigger a veto and inspect the revised Planner, Replyer and monitor. They agree on page and target.
- **CL14.2** Scroll one page farther, then newer and latest. Check no skips, no duplicate page hops and no reinstatement of a withdrawn row.

### CL15

**P2 · Reply candidate guidance depends on emotional judgment** · [R34](tasks/R34.md)

In viewport mode the new-message block is already a string, bypassing normal candidate formatting. The list of current IDs is added only with judgment instructions. History and legal targets then look alike even though the validator accepts only a subset.

**Evidence** — [heartbeat/conversation_planning.py 519](../aureus/heartbeat/conversation_planning.py#L519) · [heartbeat/conversation_planning.py 605–607](../aureus/heartbeat/conversation_planning.py#L605-L607) · [heartbeat/conversation_planning.py 631–657](../aureus/heartbeat/conversation_planning.py#L631-L657) · [heartbeat/context.py 807–823](../aureus/heartbeat/context.py#L807-L823) · [heartbeat/pseudo_cli.py 132–147](../aureus/heartbeat/pseudo_cli.py#L132-L147) · [heartbeat/planner_tool_catalog.py 582–605](../aureus/heartbeat/planner_tool_catalog.py#L582-L605)

**Repair direction** — Identify legal current candidates independently of judgment and keep dynamic IDs outside the static tool schema.

- **CL15.1** Disable judgment, then make it ineligible by energy tier. Present historical rows plus new messages from several speakers. Inspect the actual Planner request for the exact legal set.
- **CL15.2** Enable judgment and repeat during review. Reject an old row even if visible and verify stable tool schema bytes across changing candidate IDs.

### CL16

**P2 · Mixed-sender target rebuilding loses pending intentions** · [R39](tasks/R39.md)

Open-loop context is appended after the common job and its frozen builder are created. Rebuilding for a selected group speaker copies many fields but omits open_loops_prompt. Planner can choose to pursue a thought whose background is absent from Replyer.

**Evidence** — [heartbeat/heartbeat_rounds.py 542–574](../aureus/heartbeat/heartbeat_rounds.py#L542-L574) · [heartbeat/conversation_round.py 814–840](../aureus/heartbeat/conversation_round.py#L814-L840) · [heartbeat/conversation_context.py 710–740](../aureus/heartbeat/conversation_context.py#L710-L740) · [heartbeat/conversation_delivery.py 651–656](../aureus/heartbeat/conversation_delivery.py#L651-L656) · [heartbeat/heartbeat_outcomes.py 748–755](../aureus/heartbeat/heartbeat_outcomes.py#L748-L755)

**Repair direction** — Preserve the eligible frozen intention context during target selection and keep completion tied to actual delivery.

- **CL16.1** Select each of two senders in separate synthetic runs. Compare Planner and Replyer for the relevant pending thought and correct target-specific context.
- **CL16.2** Veto and change target, then simulate partial failure. Prevent unrelated completion and settle the selected open loop once only after all required text receipts.

### CL17

**P2 · Autonomous task callbacks can use the user-reply energy exemption** · [R36](tasks/R36.md)

An unsolicited task is labeled at dispatch. Rebuilding its callback drops the navigation and timed context used by call_purpose. The callback can become USER_REPLY and bypass the optional energy gate. Monthly limits and final contact policy still apply.

**Evidence** — [heartbeat/conversation_planning.py 861–876](../aureus/heartbeat/conversation_planning.py#L861-L876) · [heartbeat/subagent_callbacks.py 125–149](../aureus/heartbeat/subagent_callbacks.py#L125-L149) · [heartbeat/conversation_round.py 505–511](../aureus/heartbeat/conversation_round.py#L505-L511) · [heartbeat/conversation_round.py 847–875](../aureus/heartbeat/conversation_round.py#L847-L875) · [heartbeat/conversation_delivery.py 676](../aureus/heartbeat/conversation_delivery.py#L676) · [heartbeat/subagent.py 218–225](../aureus/heartbeat/subagent.py#L218-L225) · [safety/gateway.py 264–286](../aureus/safety/gateway.py#L264-L286)

**Repair direction** — Carry call purpose through callbacks and child dispatch. Keep independent purposes separate when batching.

- **CL17.1** Exhaust optional energy after unsolicited dispatch. Verify no optional model call proceeds for the callback, Replyer or another delegation.
- **CL17.2** A real incoming user task retains its permitted reply treatment. Exercise overlapping callbacks, normal monthly limits and final contact authorization.

### CL18

**P2 · A committed reminder can be absent from the wake schedule** · [R40](tasks/R40.md)

Reminder creation awaits a worker-thread SQLite write, then advances the in-memory deadline. Cancelling the waiter cannot stop an already running write. With no other deadlines, the row may remain invisible until restart or another scheduled item.

**Evidence** — [heartbeat/chat_plugins.py 99–122](../aureus/heartbeat/chat_plugins.py#L99-L122) · [heartbeat/chat_plugins.py 312–320](../aureus/heartbeat/chat_plugins.py#L312-L320) · [heartbeat/chat_plugins.py 333–373](../aureus/heartbeat/chat_plugins.py#L333-L373) · [heartbeat/chat_plugins.py 439–445](../aureus/heartbeat/chat_plugins.py#L439-L445) · [heartbeat/heartbeat_inbox.py 694–715](../aureus/heartbeat/heartbeat_inbox.py#L694-L715) · [heartbeat/subagent_manager.py 193–200](../aureus/heartbeat/subagent_manager.py#L193-L200)

**Repair direction** — Coordinate commit and scheduler publication. Preserve cancellation while ensuring a committed item can wake the heartbeat.

- **CL18.1** Begin with an empty schedule. Pause an already started write, cancel the task, release the worker and advance the fake clock. Observe rollback or a scheduled, consumable reminder without restarting.
- **CL18.2** Repeat with an earlier and later existing deadline, duplicate creation, failure and reopen. Preserve the earliest valid deadline and at most one due consumption.

### CL19

**P2 · An invalidated recheck can retain an idle window** · [R40](tasks/R40.md)

A due recheck saves the generation before building the job. observe increments it during construction. If the recheck then fails, release uses its old generation and preserves the very window it just opened. Natural lobby wake-up can remain suppressed.

**Evidence** — [heartbeat/heartbeat_inbox.py 709–755](../aureus/heartbeat/heartbeat_inbox.py#L709-L755) · [heartbeat/heartbeat_rounds.py 495–501](../aureus/heartbeat/heartbeat_rounds.py#L495-L501) · [heartbeat/heartbeat_navigation.py 196–214](../aureus/heartbeat/heartbeat_navigation.py#L196-L214) · [heartbeat/heartbeat_navigation.py 740–761](../aureus/heartbeat/heartbeat_navigation.py#L740-L761) · [heartbeat/navigation_refresh.py 109–119](../aureus/heartbeat/navigation_refresh.py#L109-L119)

**Repair direction** — Release only the generation acquired by this attempt, preserving a real newer owner.

- **CL19.1** Invalidate a due QQ recheck during preparation by withdrawal, permission loss or a newer arrival. When no other owner exists, verify the window closes and natural wake-up can resume.
- **CL19.2** Start a newer turn on the same key and on a different key. An obsolete release must not close either newer window or an active wait.

### CL20

**P2 · A due recheck can cause repeated zero-delay beats** · [R40](tasks/R40.md)

The scheduler takes a due timer’s zero delay even when the recheck refuses to run while a resident delivery awaits confirmation. With no other work the next beat can repeat immediately. CPU and database impact have not been measured.

**Evidence** — [heartbeat/heartbeat_inbox.py 694–705](../aureus/heartbeat/heartbeat_inbox.py#L694-L705) · [heartbeat/heartbeat_inbox.py 769–775](../aureus/heartbeat/heartbeat_inbox.py#L769-L775) · [heartbeat/heartbeat_rounds.py 405–440](../aureus/heartbeat/heartbeat_rounds.py#L405-L440) · [heartbeat/heartbeat_lifecycle.py 385–399](../aureus/heartbeat/heartbeat_lifecycle.py#L385-L399) · [heartbeat/chat_plugins.py 116–122](../aureus/heartbeat/chat_plugins.py#L116-L122)

**Repair direction** — Align wake eligibility with execution eligibility. Use the receipt wake-up and keep independent deadlines effective.

- **CL20.1** Hold a resident receipt while another timer becomes due. With no other ready work, assert positive remaining delay and bounded beat and query counts.
- **CL20.2** Release or fail the receipt and verify timely reconsideration. An earlier independent send or stop still wakes immediately.

### CL21

**P2 · A continuation can override an explicit lobby exit** · [R39](tasks/R39.md)

A leave request may explicitly decline the lobby or be forced to do so at the hop limit. A resumable continuation can override both checks in apply, increment hops and start an extra lobby call.

**Evidence** — [heartbeat/planner_navigation.py 30–34](../aureus/heartbeat/planner_navigation.py#L30-L34) · [heartbeat/heartbeat_navigation.py 339–342](../aureus/heartbeat/heartbeat_navigation.py#L339-L342) · [heartbeat/heartbeat_navigation.py 693–708](../aureus/heartbeat/heartbeat_navigation.py#L693-L708) · [heartbeat/conversation_planning.py 363–365](../aureus/heartbeat/conversation_planning.py#L363-L365) · [heartbeat/planner_tools.py 765–781](../aureus/heartbeat/planner_tools.py#L765-L781) · [heartbeat/heartbeat_outcomes.py 234–245](../aureus/heartbeat/heartbeat_outcomes.py#L234-L245)

**Repair direction** — Treat explicit rest and the hop limit as authoritative even when history remains resumable.

- **CL21.1** Use a real dispatch with spare tool rounds and open_lobby false. Verify rest, zero extra lobby calls and no stale continuation.
- **CL21.2** Repeat at the hop limit and below it with open_lobby true. Only the latter may resume. Preserve terminal waits.

### CL22

**P2 · Tool time resets when a plan changes windows** · [R41](tasks/R41.md)

A continuation restores rounds, calls and retries, but each dispatcher starts tool_time_used at zero. A continuous plan can receive a fresh time budget on each screen.

**Evidence** — [heartbeat/planner_tools.py 303–333](../aureus/heartbeat/planner_tools.py#L303-L333) · [heartbeat/planner_tools.py 765–781](../aureus/heartbeat/planner_tools.py#L765-L781) · [heartbeat/planner_continuation.py 30–49](../aureus/heartbeat/planner_continuation.py#L30-L49) · [heartbeat/navigation_enter.py 127–135](../aureus/heartbeat/navigation_enter.py#L127-L135) · [heartbeat/conversation_planning.py 944–981](../aureus/heartbeat/conversation_planning.py#L944-L981)

**Repair direction** — Carry cumulative handler time through the same plan, including the transition action. Exclude model thinking per D361.

- **CL22.1** Use a controlled timer. Spend 15 of 20 seconds in the lobby and attempt a ten-second query in the room. Enforce the remaining five seconds and the allowed final decision.
- **CL22.2** Exercise return to lobby, a fresh independent turn, a slow model and disabled budget zero. Preserve existing count and retry limits.

### CL23

**P2 · Disabling delegation removes independent lobby exploration** · [R41](tasks/R41.md)

The lobby computes exploration availability independently. Its tool declaration sits inside the subagent condition although Heartbeat starts exploration itself. Other exploration paths may still operate.

**Evidence** — [heartbeat/main_loop.py 596–600](../aureus/heartbeat/main_loop.py#L596-L600) · [heartbeat/conversation_planning.py 216–237](../aureus/heartbeat/conversation_planning.py#L216-L237) · [heartbeat/planner_tool_catalog.py 785–836](../aureus/heartbeat/planner_tool_catalog.py#L785-L836) · [heartbeat/heartbeat_navigation.py 940–960](../aureus/heartbeat/heartbeat_navigation.py#L940-L960)

**Repair direction** — Gate lobby exploration by its own prerequisites and retain live authorization.

- **CL23.1** With exploration permitted and dispatch disabled, inspect the actual lobby tool definitions and select start_exploration. Verify the existing authorized entry is reached.
- **CL23.2** Disable exploration, remove its organ or search capability, or enable roleplay. Verify the tool is unavailable and delegation and Qzone retain their own controls.

### CL24

**P2 · Legacy proactive private speech omits configured instructions** · [R39](tasks/R39.md)

With unified wake-up off, legacy private outreach uses a separate reply builder. It omits applicable speech rules and the private fact-boundary reminder. Later anomaly logging does not supply the missing instructions.

**Evidence** — [heartbeat/heartbeat_rounds.py 119–122](../aureus/heartbeat/heartbeat_rounds.py#L119-L122) · [heartbeat/proactive_coordinator.py 331–361](../aureus/heartbeat/proactive_coordinator.py#L331-L361) · [heartbeat/context.py 202–205](../aureus/heartbeat/context.py#L202-L205) · [heartbeat/context.py 935–953](../aureus/heartbeat/context.py#L935-L953) · [heartbeat/conversation_delivery.py 299–324](../aureus/heartbeat/conversation_delivery.py#L299-L324) · [heartbeat/conversation_delivery.py 636–646](../aureus/heartbeat/conversation_delivery.py#L636-L646)

**Repair direction** — Reuse shared applicable instructions while preserving the initiative opening, role and optional purpose.

- **CL24.1** Compare normal and traditional proactive requests for the same private recipient. Verify the selected session rules and enabled fact reminder appear once in each.
- **CL24.2** Exercise global rules, overrides and disabled settings. Preserve the non-owner suffix and avoid fabricating new input or adding a model call.

### CL25

**P3 · A rejected background dispatch is recorded as completed** · [R36](tasks/R36.md)

A capacity error becomes a nonempty JSON rejection. Generic tool completion treats that string as success even though the model sees a rejection and no task exists.

**Evidence** — [heartbeat/subagent_manager.py 115–119](../aureus/heartbeat/subagent_manager.py#L115-L119) · [heartbeat/conversation_planning.py 878–882](../aureus/heartbeat/conversation_planning.py#L878-L882) · [heartbeat/planner_tools.py 817–820](../aureus/heartbeat/planner_tools.py#L817-L820) · [heartbeat/planner_tools.py 951–987](../aureus/heartbeat/planner_tools.py#L951-L987) · [heartbeat/planner_tools.py 188–203](../aureus/heartbeat/planner_tools.py#L188-L203)

**Repair direction** — Propagate the real dispatch outcome into timing, evidence and later safe activity projections.

- **CL25.1** Set concurrency to one and hold task one. Attempt task two. Verify one launch and consistent rejected status in the response, timing, monitor and activity.
- **CL25.2** Release capacity and dispatch again. Verify genuine success is recorded once and no rejected task produces a callback or exposes free text.

### CL26

**P3 · Mid-tool timeout omits unexecuted sibling actions** · [R41](tasks/R41.md)

Budget exhaustion between tools marks remaining calls not_run. An actual timeout inside a handler marks that call failed and breaks, leaving later proposed actions unaccounted for.

**Evidence** — [heartbeat/planner_tools.py 525–528](../aureus/heartbeat/planner_tools.py#L525-L528) · [heartbeat/planner_tools.py 938–950](../aureus/heartbeat/planner_tools.py#L938-L950) · [heartbeat/planner_tools.py 989–1008](../aureus/heartbeat/planner_tools.py#L989-L1008)

**Repair direction** — Record each skipped sibling once with the budget reason. Keep the allowed terminal call separate from the aborted batch.

- **CL26.1** Block a real asynchronous handler until its tool timeout with another query and reply queued. Verify one failed handler, both skipped actions and only the allowed final decision.
- **CL26.2** Distinguish cancellation, ordinary completion and timeout during activity persistence. Never repeat an already settled side effect.

### CL27

**P3 · Archive-only QQ input can preempt background work** · [R32](tasks/R32.md)

A bare quote from a bound user can be decoded and archived with no actionable message. The priority branch outside the incoming check may still cancel background work.

**Evidence** — [channels/onebot.py 89–105](../aureus/channels/onebot.py#L89-L105) · [channels/qq_inbox.py 50–57](../aureus/channels/qq_inbox.py#L50-L57) · [channels/qq.py 267–272](../aureus/channels/qq.py#L267-L272) · [channels/qq.py 546–551](../aureus/channels/qq.py#L546-L551) · [heartbeat/heartbeat_channels.py 432–459](../aureus/heartbeat/heartbeat_channels.py#L432-L459) · [heartbeat/inbox_attention.py 282–289](../aureus/heartbeat/inbox_attention.py#L282-L289) · [heartbeat/heartbeat_inbox.py 191–204](../aureus/heartbeat/heartbeat_inbox.py#L191-L204)

**Repair direction** — Limit ordinary preemption to actionable arrivals. Preserve dedicated command handling and authorized social notices.

- **CL27.1** Archive a bare quote from the bound owner during cancellable background work. Confirm no interruption, no reply candidate and preserved audit.
- **CL27.2** Send real owner text and a permitted command as controls. Verify the intended preemption or command path still occurs exactly once.

## Design boundaries and existing protections

- The main slot keeps completed tasks until collection and uses task identity for cancellation. Main-slot ownership alone cannot settle separate delivery queues or workers.
- D378 normally lets a split reply finish before handoff. The default steering interruption limit is zero despite streaming being enabled. Preserve both choices.
- D145 deliberately skips older ordinary unread rows. D146 keeps the newest working batch. [DQ16](conversation-lifecycle-questions.md#dq16) concerns excess priority traffic only. [DQ17](conversation-lifecycle-questions.md#dq17) concerns request sizing beyond history trimming.
- D432 keeps shared memory with a non-disclosure reminder. D433 hides selected chat originals and preserves local audit. D443 permits an adopted reply to survive a later memory edit. D444 protects previously acquired memories across later permission changes. Preserve clear, withdrawal and current platform controls separately.
- Explicit history-query IDs and selected language evidence already receive checks. Mixed-group target rebuilding already replaces speaker-specific context. Preserve these safeguards while closing the missing paths.
- Ordinary QQ sends recheck permissions and source. A confirmed text receipt settles speech separately from optional stickers. Existing split-failure policy, proactive authorization and recheck classification remain in force.
- D361 excludes model thinking from handler time. Existing per-dispatch timing is useful. Verify cumulative behavior across navigation.
- These observations describe baseline code paths only. No acceptance or performance result is implied.
