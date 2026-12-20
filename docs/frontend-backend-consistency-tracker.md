# Round 4 · Frontend and backend consistency repair tracker

[Audit](frontend-backend-consistency-audit.md) · [Approved decisions](frontend-backend-consistency-questions.md) · [Phase 3](08-roadmap.md#L350) · [Handoff](handoff.md)

Baseline `8814e399` · Integrated and approved offline. **12/12 tasks integrated, 38/38 findings accepted, 12/12 joint checks run, 6/6 decisions approved.** Offline results are recorded below. Live observation is separate. Priority counts are 2 P0, 14 P1, 18 P2 and 4 P3.

## Task register

Each packet owns its listed findings. Work is isolated by packet. Reconcile shared generated output after serial integration. D455–D460 govern the eight affected findings.

| Task | Wave | Scope | P0 / P1 / P2 / P3 | Policy | Owner | Status | Implementation / integration | D77 | Live |
|---|---:|---|---|---|---|---|---|---|---|
| [R42](tasks/R42.md) | 1 | Owner grants and consistent identity edits | 2 / 0 / 0 / 0 | [DQ18](frontend-backend-consistency-questions.md#dq18) | R42 agent | Integrated | 37012a70 / b4932599 · 7a01e5c0 / 2ba783f7 | Approved | Pending |
| [R43](tasks/R43.md) | 1 | Startup compatibility and QQ credential activation | 0 / 2 / 0 / 0 | — | R43 agent | Integrated | a8f8d409 + dccdc5ba / 98f5499e | Approved | Pending |
| [R44](tasks/R44.md) | 1 | Plugin startup and disable ordering | 0 / 1 / 0 / 0 | — | R44 agent | Integrated | 0ebd946c / 8225cc3d | Approved | Pending |
| [R45](tasks/R45.md) | 1 | Runtime field policy, structured values and defaults | 0 / 3 / 1 / 0 | — | R45 agent | Integrated | 0181939b + 7240394b / d5b93e76 | Approved | Pending |
| [R46](tasks/R46.md) | 2 | Settings forms and truthful activation receipts | 0 / 1 / 2 / 0 | — | R46 agent | Integrated | 235e79b1 / 5f5b61fa | Approved | Pending |
| [R47](tasks/R47.md) | 2 | Working memory, public drafts and learning intake | 0 / 2 / 0 / 0 | [DQ19](frontend-backend-consistency-questions.md#dq19) | R47 agent | Integrated | 5b6ab780 + 3a817867 / 87fd4bc1 | Approved | Pending |
| [R48](tasks/R48.md) | 2 | Memory removal semantics and retrieval limits | 0 / 0 / 2 / 0 | [DQ20](frontend-backend-consistency-questions.md#dq20), [DQ21](frontend-backend-consistency-questions.md#dq21) | R48 agent | Integrated | da3d9524 + b400c309 / dd3bf996 · 6790d334 / 456305cf · 9aec8f08b / c4bdc92d6 | Approved | Pending |
| [R49](tasks/R49.md) | 2 | Incoming sticker matching, cooldowns and index pacing | 0 / 1 / 2 / 0 | [DQ22](frontend-backend-consistency-questions.md#dq22) | R49 agent | Integrated | 080de69a / 065bb72d | Approved | Pending |
| [R50](tasks/R50.md) | 2 | Initiative response windows and configuration guidance | 0 / 0 / 1 / 1 | [DQ23](frontend-backend-consistency-questions.md#dq23) | R50 agent | Integrated | 254ad7a2 + aa7760a4 / d499e9fc | Approved | Pending |
| [R51](tasks/R51.md) | 3 | Applied model capabilities, tools and vector coverage | 0 / 1 / 4 / 0 | — | R51 agent | Integrated | 5cea7420 + a9aceed8 / e2302f54 | Approved | Pending |
| [R52](tasks/R52.md) | 3 | Concurrent editing and live console synchronization | 0 / 2 / 4 / 2 | — | R52 agent | Integrated | 2044b585 + 082868ab + 57e1dd27 / 588ff0fc · c5ceee7e / 6e6ad908 | Approved | Pending |
| [R53](tasks/R53.md) | 3 | Delivery receipts, model input and recovery visibility | 0 / 1 / 2 / 1 | — | R53 agent | Integrated | a32ba7cc + 2039f661 + c80e6bf6 + 8ac4fdbe + b81f2ed4 / 55419ec4 | Approved | Pending |

## Finding ledger

Use the linked acceptance section for case names, observed results and revision-specific notes. Update each row separately. An open question is a design dependency, not a completed fix.

| ID | Grade | Finding | Packet check | Policy | State | Revision / evidence | D77 |
|---|---|---|---|---|---|---|---|
| [FC01](frontend-backend-consistency-audit.md#fc01) | P0 | Owner recognition survives removal of a manual account | [R42](tasks/R42.md#fc01-acceptance) | [DQ18](frontend-backend-consistency-questions.md#dq18) | Accepted | [37012a70](tasks/R42.md#acceptance-review) | Approved |
| [FC02](frontend-backend-consistency-audit.md#fc02) | P0 | A contact conflict can leave an unbootable identity | [R42](tasks/R42.md#fc02-acceptance) | [DQ18](frontend-backend-consistency-questions.md#dq18) | Accepted | [37012a70](tasks/R42.md#acceptance-review) | Approved |
| [FC03](frontend-backend-consistency-audit.md#fc03) | P1 | Separate validators admit a pair of files that fails at startup | [R43](tasks/R43.md#fc03-acceptance) | — | Accepted | [a8f8d409 + dccdc5ba](tasks/R43.md#acceptance-review) | Approved |
| [FC04](frontend-backend-consistency-audit.md#fc04) | P1 | QQ reconnect can reuse a superseded credential | [R43](tasks/R43.md#fc04-acceptance) | — | Accepted | [a8f8d409 + dccdc5ba](tasks/R43.md#acceptance-review) | Approved |
| [FC05](frontend-backend-consistency-audit.md#fc05) | P1 | A stale discovery list can start a disabled plugin | [R44](tasks/R44.md#fc05-acceptance) | — | Accepted | [0ebd946c](tasks/R44.md#acceptance-review) | Approved |
| [FC06](frontend-backend-consistency-audit.md#fc06) | P1 | Reset-all can erase file-only overrides | [R45](tasks/R45.md#fc06-acceptance) | — | Accepted | [0181939b + 7240394b](tasks/R45.md#acceptance-review) | Approved |
| [FC07](frontend-backend-consistency-audit.md#fc07) | P1 | Qzone drafts can still read working memory with the main switch off | [R47](tasks/R47.md#fc07-acceptance) | [DQ19](frontend-backend-consistency-questions.md#dq19) | Accepted | [5b6ab780 + 3a817867](tasks/R47.md#acceptance-review) | Approved |
| [FC08](frontend-backend-consistency-audit.md#fc08) | P2 | The removal switch describes a permission but gates history | [R48](tasks/R48.md#fc08-acceptance) | [DQ20](frontend-backend-consistency-questions.md#dq20) | Accepted | [da3d9524 + b400c309](tasks/R48.md#acceptance-review) | Approved |
| [FC09](frontend-backend-consistency-audit.md#fc09) | P1 | Local learning can starve with both memory switches off | [R47](tasks/R47.md#fc09-acceptance) | [DQ19](frontend-backend-consistency-questions.md#dq19) | Accepted | [5b6ab780 + 3a817867](tasks/R47.md#acceptance-review) | Approved |
| [FC10](frontend-backend-consistency-audit.md#fc10) | P1 | Five editable rule fields are rejected on save | [R45](tasks/R45.md#fc10-acceptance) | — | Accepted | [0181939b + 7240394b](tasks/R45.md#acceptance-review) | Approved |
| [FC11](frontend-backend-consistency-audit.md#fc11) | P1 | Rule bindings can survive a reset and invalidate the remaining file | [R45](tasks/R45.md#fc11-acceptance) | — | Accepted | [0181939b + 7240394b](tasks/R45.md#acceptance-review) | Approved |
| [FC12](frontend-backend-consistency-audit.md#fc12) | P1 | Single-field reset can send an empty password | [R46](tasks/R46.md#fc12-acceptance) | — | Accepted | [235e79b1](tasks/R46.md#acceptance-review) | Approved |
| [FC13](frontend-backend-consistency-audit.md#fc13) | P2 | Legacy debounce settings can reappear after reset | [R45](tasks/R45.md#fc13-acceptance) | — | Accepted | [0181939b + 7240394b](tasks/R45.md#acceptance-review) | Approved |
| [FC14](frontend-backend-consistency-audit.md#fc14) | P2 | Clearing an optional input can restore its previous value | [R46](tasks/R46.md#fc14-acceptance) | — | Accepted | [235e79b1](tasks/R46.md#acceptance-review) | Approved |
| [FC15](frontend-backend-consistency-audit.md#fc15) | P2 | A sticky global restart flag misstates activation | [R46](tasks/R46.md#fc15-acceptance) | — | Accepted | [235e79b1](tasks/R46.md#acceptance-review) | Approved |
| [FC16](frontend-backend-consistency-audit.md#fc16) | P1 | A stale organ drawer can overwrite a newer model binding | [R52](tasks/R52.md#fc16-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC17](frontend-backend-consistency-audit.md#fc17) | P2 | Lock-only persona edits miss cross-window notifications | [R52](tasks/R52.md#fc17-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC18](frontend-backend-consistency-audit.md#fc18) | P2 | The memory result cap has no identified live reader | [R48](tasks/R48.md#fc18-acceptance) | [DQ21](frontend-backend-consistency-questions.md#dq21) | Accepted | [da3d9524 + b400c309](tasks/R48.md#acceptance-review) | Approved |
| [FC19](frontend-backend-consistency-audit.md#fc19) | P1 | Inbound sticker matching depends on outgoing selection | [R49](tasks/R49.md#fc19-acceptance) | — | Accepted | [080de69a](tasks/R49.md#acceptance-review) | Approved |
| [FC20](frontend-backend-consistency-audit.md#fc20) | P2 | Sticker cooldown changes weights rather than enforcing the advertised minimum | [R49](tasks/R49.md#fc20-acceptance) | [DQ22](frontend-backend-consistency-questions.md#dq22) | Accepted | [080de69a](tasks/R49.md#acceptance-review) | Approved |
| [FC21](frontend-backend-consistency-audit.md#fc21) | P2 | The response window excludes group contacts | [R50](tasks/R50.md#fc21-acceptance) | [DQ23](frontend-backend-consistency-questions.md#dq23) | Accepted | [254ad7a2 + aa7760a4](tasks/R50.md#acceptance-review) | Approved |
| [FC22](frontend-backend-consistency-audit.md#fc22) | P2 | Index scheduling can exceed the advertised batch and spacing | [R49](tasks/R49.md#fc22-acceptance) | — | Accepted | [080de69a](tasks/R49.md#acceptance-review) | Approved |
| [FC23](frontend-backend-consistency-audit.md#fc23) | P1 | A bound organ may have no usable route | [R51](tasks/R51.md#fc23-acceptance) | — | Accepted | [5cea7420 + a9aceed8](tasks/R51.md#acceptance-review) | Approved |
| [FC24](frontend-backend-consistency-audit.md#fc24) | P2 | Editors offer parameters ignored by non-chat adapters | [R51](tasks/R51.md#fc24-acceptance) | — | Accepted | [5cea7420 + a9aceed8](tasks/R51.md#acceptance-review) | Approved |
| [FC25](frontend-backend-consistency-audit.md#fc25) | P2 | The Planner tool directory omits conditional tools | [R51](tasks/R51.md#fc25-acceptance) | — | Accepted | [5cea7420 + a9aceed8](tasks/R51.md#acceptance-review) | Approved |
| [FC26](frontend-backend-consistency-audit.md#fc26) | P2 | The memory reranking indicator uses the wrong capability | [R51](tasks/R51.md#fc26-acceptance) | — | Accepted | [5cea7420 + a9aceed8](tasks/R51.md#acceptance-review) | Approved |
| [FC27](frontend-backend-consistency-audit.md#fc27) | P2 | Sticker coverage can report completion for a partial persistent index | [R51](tasks/R51.md#fc27-acceptance) | — | Accepted | [5cea7420 + a9aceed8](tasks/R51.md#acceptance-review) | Approved |
| [FC28](frontend-backend-consistency-audit.md#fc28) | P1 | The incremental update switch changes only part of synchronization | [R52](tasks/R52.md#fc28-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC29](frontend-backend-consistency-audit.md#fc29) | P2 | QQ and Qzone panels can retain an outdated snapshot | [R52](tasks/R52.md#fc29-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC30](frontend-backend-consistency-audit.md#fc30) | P2 | Resync can leave typing stuck after a lost round event | [R52](tasks/R52.md#fc30-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC31](frontend-backend-consistency-audit.md#fc31) | P2 | A large timeline backlog can stop short of the newest record | [R52](tasks/R52.md#fc31-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC32](frontend-backend-consistency-audit.md#fc32) | P1 | A segment receipt can incorrectly finalize the entire reply | [R53](tasks/R53.md#fc32-acceptance) | — | Accepted | [a32ba7cc + 2039f661 + c80e6bf6 + 8ac4fdbe + b81f2ed4](tasks/R53.md#acceptance-review) | Approved |
| [FC33](frontend-backend-consistency-audit.md#fc33) | P2 | The pseudo CLI can show an unsent request or a mismatched timestamp | [R53](tasks/R53.md#fc33-acceptance) | — | Accepted | [a32ba7cc + 2039f661 + c80e6bf6 + 8ac4fdbe + b81f2ed4](tasks/R53.md#acceptance-review) | Approved |
| [FC34](frontend-backend-consistency-audit.md#fc34) | P3 | Maintenance pause can leave a cancelled task labeled current | [R53](tasks/R53.md#fc34-acceptance) | — | Accepted | [a32ba7cc + 2039f661 + c80e6bf6 + 8ac4fdbe + b81f2ed4](tasks/R53.md#acceptance-review) | Approved |
| [FC35](frontend-backend-consistency-audit.md#fc35) | P2 | Crash recovery is invisible on the Web home page | [R53](tasks/R53.md#fc35-acceptance) | — | Accepted | [a32ba7cc + 2039f661 + c80e6bf6 + 8ac4fdbe + b81f2ed4](tasks/R53.md#acceptance-review) | Approved |
| [FC36](frontend-backend-consistency-audit.md#fc36) | P3 | Prompt groups can lag a model reassignment | [R52](tasks/R52.md#fc36-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC37](frontend-backend-consistency-audit.md#fc37) | P3 | Shared appearance and pronoun changes can be missed | [R52](tasks/R52.md#fc37-acceptance) | — | Accepted | [2044b585 + 082868ab + 57e1dd27](tasks/R52.md#acceptance-review) | Approved |
| [FC38](frontend-backend-consistency-audit.md#fc38) | P3 | Generated scope guidance contradicts QQ routing | [R50](tasks/R50.md#fc38-acceptance) | — | Accepted | [254ad7a2 + aa7760a4](tasks/R50.md#acceptance-review) | Approved |

## Design dependencies

| Question | Owner | Affected findings | Status | Decision reference |
|---|---|---|---|---|
| [DQ18](frontend-backend-consistency-questions.md#dq18) · Source-specific owner grants | [R42](tasks/R42.md) | [FC01](frontend-backend-consistency-audit.md#fc01), [FC02](frontend-backend-consistency-audit.md#fc02) | Approved | D455 |
| [DQ19](frontend-backend-consistency-questions.md#dq19) · Always-on working memory | [R47](tasks/R47.md) | [FC07](frontend-backend-consistency-audit.md#fc07), [FC09](frontend-backend-consistency-audit.md#fc09) | Approved | D456 |
| [DQ20](frontend-backend-consistency-questions.md#dq20) · Disable or permanently remove selected memories | [R48](tasks/R48.md) | [FC08](frontend-backend-consistency-audit.md#fc08) | Approved | D457 |
| [DQ21](frontend-backend-consistency-questions.md#dq21) · Retire memory.max_results | [R48](tasks/R48.md) | [FC18](frontend-backend-consistency-audit.md#fc18) | Approved | D458 |
| [DQ22](frontend-backend-consistency-questions.md#dq22) · Time-based sticker repeat suppression | [R49](tasks/R49.md) | [FC20](frontend-backend-consistency-audit.md#fc20) | Approved | D459 |
| [DQ23](frontend-backend-consistency-questions.md#dq23) · Separate private and group response windows | [R50](tasks/R50.md) | [FC21](frontend-backend-consistency-audit.md#fc21) | Approved | D460 |

D455–D460 apply to the affected findings. Verify changes together before final integration.

## Integration order

1. **Wave 1, R42–R45.** Address authority, startup and write integrity. R43 owns candidate compatibility and R45 field policy. Reconcile their changes to the same configuration service and routes before accepting either interaction. R44 isolates plugin lifecycle work.
2. **Wave 2, R46–R50.** R46 consumes R43 and R45 results. R47 and R48 cover independent memory concerns. R49 owns sticker behavior and pacing. R50 coordinates handbook wording with R48 and R49.
3. **Wave 3, R51–R53.** R51 owns capabilities and index definitions. R52 owns concurrent editing, session refresh and event reconciliation. R53 owns display of recorded evidence. Coordinate changes to organ editors, status projections, overview and live events. Integrate serially and rebuild shared generated output from the combined source when required.

Keep a finding open until its individual criteria and relevant joint checks have evidence. Record implementation commits, review revisions, change requests, integration commits and maintainer observations separately. Update counts after each review. Keep the audit as a historical baseline.

## Shared checks

- Follow [the task process](tasks/README.md). During authorized implementation, record focused offline case names, observed state and failures. Use temporary synthetic roots, fake clocks, organs and transports. No private data, live providers, account actions or launcher restarts.
- Compare form submission, validation, file or database state, immediate consumer behavior, readback and fresh reconstruction where applicable. A write receipt alone cannot establish activation. Include invalid input and interrupted or superseded operations.
- Preserve shared memory, source checks, original records, explicit clearing, adopted delivery, D452 folded forwards, D453 owner priority and D454 request limits. Verify current scope on every sensitive read.
- For affected paths, compare representative synthetic intake-to-planning and confirmation work with the baseline. Record model calls, extra reads and timing conditions. No added chat call, blocking heartbeat work or per-turn full scan. Bound background and hidden-view refresh work.
- Follow the handbook and generated contract rules for public interface changes. Review behavior, API compatibility, failure atomicity, unnecessary work and user-visible Chinese wording under D77.

## Joint acceptance

Joint checks use synthetic fixtures and complementary subsystem tests. Each review identifies the covered boundaries.

### J01

**Owner deletion, independent grant and competing contact claim** · [R42](tasks/R42.md) · Coordinate with R52

Start with manual A and B plus a separately verified link. Remove B, change a lock in a second tab and attempt a conflicting reassignment. Compare directory authority, profile, versions, both views and a fresh reconstruction. Preserve Web and terminal grants.

Status: Reviewed · [b4932599](tasks/R42.md#acceptance-review) · Main session · Private trust and contact selection reflect manual removal and independent verification after reopen. Concurrent and cold conflicts keep the original version and authority. Lock event delivery is covered separately in J11. The [structure re-review](tasks/R42.md#integrated-re-review) passed 273 cases.

### J02

**Pending deadline, hot model save and transport rotation** · [R43](tasks/R43.md) · Coordinate with R45, R46

Change pending timeout, provider timeout and delegated route in both orders. Rotate a synthetic named transport credential. Compare validation, hot state, next connection, cold load and the precise activation receipts after each operation.

Status: Reviewed · [98f5499e](tasks/R43.md#acceptance-review) · Main session · Cold and hot timeout conflicts fail before file replacement. Mock handshakes use the effective new credential without disrupting an existing socket. A pending runtime change does not mislabel the key operation.

### J03

**Disable between discovery and first backend record** · [R44](tasks/R44.md) · Coordinate with R52

Hold discovery after it reads enabled state. Disable or replace the package through the controller, then release discovery. Check the displayed state, active records, processes and scheduled work before and after reopening.

Status: Reviewed · [8225cc3d](tasks/R44.md#acceptance-review) · Main session · Cold reopen, disabled or removed grants, uninstall during discovery, same-version replacement and explicit re-enable preserve the correct process and timer counts. The separate asset symlink case requires Windows privileges unavailable here.

### J04

**Reset hidden overrides, grouped speech rules and old debounce aliases** · [R45](tasks/R45.md) · Coordinate with R43, R46

Combine a D454 ceiling and hidden switches with valid rules, bindings and legacy keys. Try one invalid mixed edit, a protected reset, then a full reset. Compare the effective file and cold values and verify the actual rule behavior.

Status: Reviewed · [d5b93e76](tasks/R45.md#acceptance-review) · Main session · Independent combined run passed 526 cases including hidden values, D454, structured rule effects, single and global resets, factory bindings, old debounce siblings and hot/cold pair validation.

### J05

**Protected reset, explicit blank and pending state after a hot write** · [R46](tasks/R46.md) · Coordinate with R43, R45, R52

Begin with no draft. Confirm or cancel a protected reset, clear optional fields, change a pending value back, then hot-edit an unrelated model. Reopen views and compare saved, applied and pending state without retaining passwords.

Status: Reviewed · [5f5b61fa](tasks/R46.md#acceptance-review) · Main session · Empty or cancelled reset sends nothing. A valid reset preserves unrelated drafts. Clearing restores inheritance where applicable. Reverting a saved value clears its pending flag, and a hot model save does not mask other outstanding values.

### J06

**Always-on working memory across Web, terminal, QQ and public drafts** · [R47](tasks/R47.md) · Coordinate with R52

Load all four legacy combinations with new permitted and denied samples across Web, terminal and QQ. Compare chat, lobby, public Qzone drafts, withdrawal, learner intake and UI. Check old acquired material survives.

Status: Reviewed · [87fd4bc1](tasks/R47.md#acceptance-review) · Main session · All four obsolete switch combinations preserve authorized learning across restart. Chat, lobby and Qzone use the active path. Withdrawal cancels the stale draft. Web batches of 50 then 10 retain their actual bodies even on ten-row pages. Re-reviewed after f8a610ee kept supplemental text off explicitly selected older pages. All 61 targeted checks passed.

### J07

**Removal, restoration and independent retrieval budgets after reopen** · [R48](tasks/R48.md) · Coordinate with R50

Apply the two approved policies independently. Change retrieval limits, disable and restore a synthetic entry, permanently remove it, rebuild indexes and reopen. Compare history, automatic recall, tool results, protected rows and UI labels.

Status: Reviewed · [dd3bf996](tasks/R48.md#acceptance-review) · Main session · Verified migration 0029, disable and restore across reopen, original chat retention, exclusion of deleted sources after index rebuild, stale work and independent budgets at obsolete limits 1 and 20. Reviewed the narrow and wide Chromium checks, including the last recoverable entry and revoked access. The [compatibility re-review](tasks/R48.md#integrated-re-review) retains the original four-row list.

### J08

**Fresh library, separate match and send switches, bounded mixed work** · [R49](tasks/R49.md) · Coordinate with R50, R51

Use a cold library and only incoming matching, then enable outgoing selection. Build mixed indexes while a message arrives. Compare batch sizes and times, cooldown behavior and the two coverage views before and after route replacement.

Status: Reviewed · [065bb72d](tasks/R49.md#acceptance-review) · Main session · Cold image matching works without enabling outgoing selection. Deterministic weight tests cover one or multiple choices and zero seconds. Five productive batches ran at 0, 5, 10, 15 and 20 seconds with conversation work during the pause. Coverage comparison continues in J10.

### J09

**Private and group thresholds with feedback and route documentation** · [R50](tasks/R50.md) · Coordinate with R48, R49

Set a private override, recover pending group and private contacts and settle at the exact boundaries. Review generated scope guidance against actual group and owner checks. Verify no effect on the separate D437 cooldown.

Status: Reviewed · [d499e9fc](tasks/R50.md#acceptance-review) · Main session · Verified 48 boundary variants with one and six hours, before, exactly at and after expiry, delayed observation and recovery. Older pending group records keep six hours and private records use the private setting. Checked routing guidance separately.

### J10

**Route swaps, tool modes and partial multi-axis coverage** · [R51](tasks/R51.md) · Coordinate with R49, R52

Disable the only route, change capability and swap the vector space during a read. Compare the picker, runtime routing, fake requests, tool lists and learning and organ coverage. An old response cannot overwrite new state.

Status: Reviewed · [e2302f54](tasks/R51.md#acceptance-review) · Main session · Reviewed mixed and lost routes, retained inactive values, direct and delegated tools, independent reranking, capped selection and per-axis persistent coverage with QQ off. Delayed responses from a replaced space were discarded. The final console build passed all 436 Vitest cases including both pages and inactive views.

### J11

**Two-client edits, event loss, backlog and reconnect** · [R52](tasks/R52.md) · Coordinate with R42, R46, R51, R53

Keep two clients editing and reading. Interleave a binding and temperature edit, lock change, lost round events, QQ reconnect, shared appearance change and a 2,001-row gap. Check both update modes, a scope change and convergence after idle.

Status: Reviewed · [588ff0fc](tasks/R52.md#acceptance-review) · Main session · Reviewed two-client conflicts and lock-only edits, both cursor modes, 2,000/2,001 rows, resync without disconnect and reconnect with shared appearance. Chromium verified prompt draft preservation. The literal focus scene changes route in preview, with no matching template in the editable catalog. [Rechecked the D426 entry deadline](tasks/R52.md#integrated-re-review).

### J12

**Segment aggregation, denied dispatch, pause and recovery** · [R53](tasks/R53.md) · Coordinate with R52

Dispatch A, deny B and change the current view. Deliver two of three segments, fail the third, then pause. Check both pages and the matching request origin. Simulate a sanitized recovery summary and failed then successful confirmation.

Status: Reviewed · [55419ec4](tasks/R53.md#acceptance-review) · Main session · Both views distinguished 1/3 in progress, 2/3 plus failure, pending stickers and incomplete history. Denial preserved the previous dispatch origin until clearing. Combined Chromium and component evidence covered pause, independent shutdown, sanitized recovery and a failed then successful acknowledgement.

## Integrated review

The main session reviewed FC01–FC38 against `8814e399`, including the shared paths in J01–J12. The task links above contain the source evidence, self-checks and reviewer decisions. All tests used isolated fixtures, fake organs and local transports. No live connector, real model, maintainer data or installed launcher was used.

#### Re-review and reproduction

- An earlier 51-file combined run caught a Web paging regression in R47. Patch `f8a610ee` retained the first-page overflow guarantee and excluded its supplement after an explicit scroll. See [R47](tasks/R47.md#integrated-re-review).
- R42 split account operations out of the directory without changing caller transactions. R53 added mixed text and sticker receipt evidence. R51 and R52 now discard old coverage results on either model event and leave unopened reports idle.
- The final selection covered all Python test files changed since the audit, grouped by subsystem. At `66df0faf`, 1,125 service and model cases passed in 23 files. Of 1,125 cases in 42 other files, the legacy memory read failed. At `6c57bdd3`, 62 of 63 cases in ten browser files passed. The remaining test also failed with the original bundle on `8814e399`. R48 and R52 were reopened. The extended knowledge-index read race also passed in a separate 172-case selection.
- R48 `6790d334` restored the full old-client list including the expired entry. The new editor requests `recoverable_only=true` for the three valid entries. The unchanged four-entry assertion and the new three-entry assertion both passed in the 242-case memory rerun. An additional home-page suite initially counted R52's two global GETs as memory reads. Revision `9aec8f08b` checks the exact two requests and rejects all other traffic. All six cases passed.
- R52 `c5ceee7e` checks the existing D426 deadline at 450 ms separately from the three-second busy indicator. No production timer changed. All 63 cases across the original ten browser files passed again against the rebuilt package `73bc51184`.
- **D77 approved at `c4bdc92d6`** after corrections. All 2,319 selected pytest cases across 76 files have passing results across the grouped runs and targeted reruns. Overlapping reruns are counted once. This was a changed-file selection. To reproduce, use `git diff --name-only 8814e399 c4bdc92d6 -- tests`, select the Python test files and run `uv run python -m pytest -q --tb=short` with those paths. Keep the eleven console and browser files serial on the rebuilt bundle. Additional platform checks outside this selection were limited by Windows symlink privileges, a POSIX-only permission check and an unavailable external bundle fixture.
- All 166 changed Python files passed Ruff checks, formatting and Pyright. All 11 import contracts held. Handbook and OpenAPI export checks passed. The production build passed TypeScript, UI guardrails and all 436 Vitest cases in 81 files. `uv run python scripts/build_console.py --check` rebuilt and compared all 147 release files and the manifest.
- The separate repository-wide `scripts/check_backend_guardrails.py` check remains red. Its 22 baseline size violations fell to 20 after the account split. No new file crossed a limit. Four already oversized files grew, namely `qq.py` (+5 lines), `conversation_planning.py` (+19), `conversation_recall.py` (+11) and `conversation_round.py` (+1). The navigation class shrank by one method and its file by four lines. No limits were relaxed.

### Timing comparison

Compared `8814e399` (A) with `319734eb` (B) on the same Windows host. The later recovery-filter change affects a console resource query outside this path. Run order ABBA then BAAB. Each run used a cold warm-up followed by six samples per channel, each on a fresh temporary SQLite database. The table gives median / nearest-rank p95 milliseconds for 24 measured samples per version and channel. SQL reads are the observed SELECT and WITH statements over the entire exchange, including the next beat. Values show A → B.

| Input | Admission to first Planner call | Post-thought beat to first send | Confirmation through next beat | SQL reads, range |
|---|---|---|---|---|
| Web owner | 37.80 / 111.02 → 35.03 / 60.53 | 11.10 / 25.46 → 10.56 / 19.81 | 33.00 / 130.07 → 32.74 / 59.12 | 51–52 → 48–50 |
| QQ private | 74.93 / 182.37 → 79.17 / 167.18 | 28.23 / 55.70 → 26.62 / 50.94 | 60.72 / 131.50 → 58.05 / 122.79 | 138–139 → 138–139 |
| QQ group, 15 mentions | 598.14 / 806.84 → 574.30 / 886.74 | 28.27 / 51.03 → 26.81 / 40.83 | 323.60 / 708.19 → 327.39 / 442.07 | 1,983 → 1,982–1,983 |

The probe used the busy-group fixture with a manual clock, debounce and split replies off, scripted organs, a local channel sink and immediate delivery confirmation. All measured exchanges made two simulated organ calls and sent one reply. Admission includes inserting QQ messages. Group p95 admission increased by about 80 ms and private median admission increased by 4.24 ms. The host was shared with other checks and the small sample has variable tails. These measurements support unchanged call counts and no increase in observed reads. They cannot establish live provider latency or a stable speedup. The high group read count remains an optimization candidate from Round 3.

## Maintainer observation

After an ordinary maintainer-controlled restart of the root `Aureus.exe`, observe the following with disposable examples. Keep in-product acceptance separate from offline review.

- Check owner grants by source and any legacy links needing verification. Check settings marked effective immediately versus pending restart in two tabs. No credential change or global reset is necessary.
- Confirm ordinary and curated working memory remain active. Disable and restore a disposable entry. Review the permanent removal warning and original-chat guarantee without deleting valuable records.
- Observe the separate private and group initiative windows, sticker repeat weighting and visible connection indicators. Compare index coverage in both views after a model change.
- Observe a normal reconnect, timeline catch-up and mixed delivery receipts. Check the request origin against the current viewport. Do not induce an outage or crash.

Round 5 starts with settings clarity and plain Chinese tooltips. Remove redundant choices and expose scope, timing and irreversible consequences directly. Check pointer, keyboard and touch use.
