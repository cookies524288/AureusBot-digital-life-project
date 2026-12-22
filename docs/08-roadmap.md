# 08 · Roadmap
> Progress in two parts across multiple phases. Each phase delivers something runnable; move to the next only after acceptance. There is no fixed schedule; acceptance determines progress.
### Part One: Cognitive Core
| Phase | Name | Summary |
|---|---|---|
| Phase 0 | Foundation | A minimal core with one persistent instance that does not forget across restarts, with built-in experiment capability and four persona layers |
| Phase 1 | Self-Monitoring | Bodily signals go live and genuinely regulate behavior; planner and replyer are separated; web channel and monitor |
| Phase 2 | Feedback-Driven | Predictions are compared with outcomes; confidence, hormones, mood, and autonomous behavior are feedback-driven; persona begins to grow |
| Deferred | Core Validation | Reconsider at the end of Phase 3; may be deferred until after Phase 4. Finalize v1.0 after E1–E7 pass |
### Part Two: Expansion
| Phase | Name | Summary |
|---|---|---|
| Phase 3 | Memory and Relationships | Shared memory across four time scales, QQ integration, cross-platform identity and information boundaries |
| Phase 4 | Hands | Act on its own computer |
| Phase 5 | Delegation and Growth | Delegate specialist work to other agents; write its own skills |
| Phase 6 | Online Life | Play games together; its own accounts; its own projects |
**MVP = Part One**: an independent, continuous, unique cognitive core that acts autonomously and has real bodily sensations, can interact with people through terminal and web, and has reproducible experiments demonstrating that its mechanisms work.

---

## Working Method
- Before each phase begins, specify its work and acceptance method.
- AI writes most code; the maintainer is responsible for ideas, design trade-offs, and acceptance (see D27).
- Commit each runnable increment to git so it can be reverted.
- Follow the development rules in [11-dev-guide.md](11-dev-guide.md); record new decisions in [10-decisions.md](10-decisions.md).

---

## Part One: Cognitive Core
### Phase 0 · Foundation
**Goal**: A minimal core with one persistent instance that does not forget across restarts, with experiment capability and four persona layers from the start.

**Deliverables**:

- Project initialization: git repository, uv environment, directory structure, `.gitignore`, `.env` template.
- Development tools: ruff, pyright, import-linter, pytest; run all checks with one command.
- Injectable clock; organ interface and fake organ; configuration framework for mechanism switches.
- Identity: identity facts and four persona layers (templates in the repository; user's personal settings in a local file excluded from git); single-instance lock.
- Timeline: append-only SQLite table; every record carries a sequence number, source, and visibility scope.
- Heartbeat loop: tick immediately on events, otherwise tick on a timer.
- Terminal channel: chat with it from the command line.
- One real organ: call one cloud model for both planning and replies, injecting all four persona layers.
- Ledger: record tokens and cost for every call; hard monthly budget limit.
- Command-line monitoring: inspect timeline and today's spend.

**Steps**:

| Step | Scope | Status |
|---|---|---|
| 0.1 | Environment and skeleton: install uv; git repository; project configuration; development tools and one-command checks; identity configuration template | Complete (2026-11-15) |
| 0.2 | Shared foundation `common`: clock (real and accelerated), data root and configuration loading (see document 14), logging | Complete (2026-11-15) |
| 0.3 | Identity `identity`: load identity facts and four persona layers; single-instance lock | Complete (2026-11-16) |
| 0.4 | Timeline `timeline`: append-only table (database forbids updates and deletes); append and query interfaces | Complete (2026-11-16) |
| 0.5 | Biochemical model `core/biomodel`: hormones, energy, emotions, and homeostatic overload model | Complete (2026-11-16) |
| 0.6 | Cognitive transparency layer `core/cognitive_layer`: `CognitiveState`, `CognitiveObserver`; implement “I think, therefore I am” (see D34) | Complete (2026-11-16) |
| 0.7 | Organs `organs`: organ interface, fake organ, one real organ (litellm adapter for multiple LLM providers) | Complete (2026-11-16): interface, fake organ, and real `LLMOrgan` (litellm); costs calculated from configured prices. Ledger and budget limit are in 0.8 |
| 0.7a | Encrypted secret storage (D36; design in §7 of document 15): `common/vault.py`, a vault encrypted with a master-key file; `organs/api_keys.py` supports three sources (environment variables, encrypted file, `.env`); log filtering covers secrets from every source; minimal `keys` commands (`set` / `list` / `remove` / `migrate`). Acceptance: all boundary tests in §7.8 of document 15 pass; all checks green | Complete (2026-11-16, `34d022d`); add the secret-free export test when the export command exists |
| 0.8 | Safety gateway `safety` (D39; design in §12 of document 06): ledger (record tokens for every model request, D37); hard monthly token budget; runaway-call interception per organ; conservative usage estimates when usage is unknown. Permission checks moved to Phase 1. Acceptance: reject calls when over budget, runaway, or ledger unreadable; record failed and estimated usage; record rejections and failures in timeline | Complete (2026-11-16): `aureus/safety/` (ledger, runaway interception, gateway); dependency direction in D40; core assembly in 0.10 connects the gateway to heartbeat |
| 0.9 | Heartbeat `heartbeat` and terminal channel: main loop; terminal chat; calculate downtime at startup; broadcast cognitive state on every heartbeat (design in D41) | Complete (2026-11-17): `aureus/heartbeat/` (main loop, downtime, organ context), `aureus/channels/terminal.py`; timeline metadata changed to JSON. `aureus chat` becomes available when assembled in 0.10 |
| 0.9a | Fix biochemical model `core/biomodel` (D41 item 2): energy recovers; results do not depend on heartbeat rate (make circadian modulation step-size independent); social need rises over time (document 04). Acceptance: simulations over the same interval with different heartbeat intervals agree; one day of continuous operation does not get stuck at an extreme; enable `advance_biomodel` by default after the fix | Complete (2026-11-17, D42): `core/biomodel` uses short steps and an exact solution; circadian baseline modulation is based on local time; energy recovers toward 1; social need and novelty rise over time and fall after conversation (`on_conversation()` called after heartbeat delivers a reply); `advance_biomodel` enabled by default. Parameters are configurable under `[biomodel]` in `aureus.toml` (D43) |
| 0.10 | Core assembly and command-line monitoring: `core` startup and shutdown; commands to inspect timeline and spending; portability commands (D38, §6 of document 14): initialization (source checkout defaults to project-root `aureus_home/`; installed version prompts user to choose a location when falling back to the system directory), `export` / `import`; retention periods and size limits for logs and snapshots | Complete (2026-11-17): startup and shutdown in `open_core` in `aureus/core/runtime.py`; `aureus chat` (`--fake` uses a fake organ); standard-library logs forwarded to loguru, centralized to files and filtered for secrets. `aureus timeline`, read-only `aureus usage` (timeline and current-month usage), and `aureus export` / `import` (D45) also complete. `aureus init` (prompts to confirm default location or choose a location if none specified); snapshot total-size limit `[snapshots] max_total_megabytes` (delete oldest at startup, always retain newest); add `aureus/cli` to import-linter (D46); logs rotate at 10 MB and are retained for 14 days |
| 0.11 | Acceptance: run each of the seven acceptance checks below and fill test gaps | Complete (2026-11-18): added `tests/test_acceptance.py`, exercising the full `open_core` assembly path for checks 1, 3, 4, 5, and 7; check 2 covered by `tests/core/test_runtime.py`; portability portions of check 7 (move, write scope, hard-coded drive letters) covered by `tests/test_portability.py`; check 6 fixed `scripts/check.py` to invoke pyright, pytest, and import-linter with `python -m`, avoiding a Windows uv trampoline error; one command passed all checks (pytest: 629 passed, 1 skipped) |
**Acceptance**:

1. Chat in the terminal, quit, restart, and have it recall the conversation and downtime.
2. Starting a second instance is rejected.
3. Inspect token use for every call; lower the budget limit and verify calls are rejected when over budget.
4. Every timeline record has a sequence number, source, and visibility scope.
5. Use an accelerated clock and fake organ to run a simulation at no cost; timeline timestamps reflect accelerated time.
6. One command runs all checks and tests successfully.
7. Portable (D38): after moving the entire data root, it remains readable; files exported and imported at the new location continue to work; all writes stay within the data root (`tests/test_portability.py` covers moving, write scope, and hard-coded drive letters; export/import is covered by `tests/core/test_export_import.py`).

**Technologies involved**: Python fundamentals, asyncio, SQLite, git, large-model API calls, code-checking tools.

### Phase 1 · Self-Monitoring
**Goal**: Bodily signals go live and genuinely regulate behavior; planner and replyer are separated; web channel and monitor are available.

**Deliverables**:

- Bodily signals: energy, fatigue, stress, sleep, their effects on behavior, and individual switches (social need moved to Phase 2 to be implemented with proactive social activity, D53).
- Organs: planner and replyer; compose prompts according to persona-injection rules; automatically select a tier based on energy (judge organ moved to Phase 2, D53).
- State presentation: put a factual summary of bodily state in context so it can report it accurately.
- Speaking style: draw on MaiBot's human-like expression (colloquial language, short sentences, lists).
- Attention: inbox, priorities, context assembly (complete memories, not filtered by visibility scope, D218).
- People: create profiles by account; identify the user.
- Web channel: user's primary channel, requires login; localhost-only by default, manually enable LAN access for phones; persona settings page (D63).
- Monitor (web app, Streamlit): bodily-signal charts, focus, inbox, spending, persona history.
- Safety: permission-level checking framework; emergency stop.
- Roleplay mode (experimental control group).

**Steps** (first complete the self-monitoring loop in the terminal, then build the UI, D53):

| Step | Scope | Acceptance | Status |
|---|---|---|---|
| 1.1 | Safety: permission-level checking framework and emergency stop (§§2 and 7 of document 06). Register a level for each action and have code check it; reject all L3 actions until the approval flow launches in Phase 2; L4 is always rejected; treat check errors as disallowed. Emergency stop uses a marker file in the data root: `aureus halt` / `aureus resume` and terminal `/halt` can set it; check on every heartbeat. During emergency stop, still record incoming messages, but do not call organs or reply; send only one system notice | After stopping, send a message: timeline records it, ledger gains no new entry, and “Emergency stop active” notice is received; replies resume after release. Actions without a registered level are rejected | Complete (D54) |
| 1.2 | “Day” and “month” (D53): add time-zone configuration, defaulting to the computer's zone; day starts at 4 a.m. local time and a new month starts at 4 a.m. on the first; change monthly limit from D39's UTC calendar month to this boundary | Boundary tests for day/month changes, daylight saving time, and time-zone changes; old ledgers remain readable | Complete (D55) |
| 1.3 | Body `body` and energy (§4 of document 04): daily allowance = monthly remaining ÷ days left in the month; reserve 15% for the user; energy tiers (normal, conserve, low power, overdraw protection); if no monthly limit is configured, energy is “unlimited” and always normal. Remove simulated energy, social need, novelty, and 90-minute rhythm from the biochemical model (D53); cognitive transparency reads body signals; leave the four neurotransmitters unchanged | Simulate a month with accelerated clock and fake organ: with energy signal on, do not overspend or run out; with it off, spending is front-loaded and later runs dry. Tier thresholds are configurable | Complete (2026-11-18, D56): `aureus/body/` calculates daily allowance and tiers from ledger; optional calls stop at 85% of allowance, user replies are unrestricted; safety gateway adds energy gate; simulated energy, social need, novelty, and 90-minute rhythm removed from biochemical model; cognitive transparency reads body signals. Fake-organ month simulation tests confirm monthly spend stays within limit and daily allowance remains available when enabled, and runs dry near month-end when disabled |
| 1.4 | Fatigue, stress, and sleep (§5 of document 04): fatigue comes from call count in the last 30 minutes; at high fatigue, batch queued messages before replying. Stress comes from recent failure rate, timeout rate, and backlog; at high stress, use conserve tier and send one self-check notice. Sleep uses downtime plus night-period configuration; slow scheduled beats at night | Turn each signal off independently and verify its corresponding behavior disappears (table in §7 of document 04) | Complete (2026-11-18, D57): `Body` reads fatigue, stress, and sleep; at high fatigue wait 20 seconds before replying to batch messages; at high stress send one self-check notice (recorded in timeline); slow scheduled beats at night. Each signal has its own switch in `[body]`, with tests confirming behavior disappears when switched off. Stress does not change energy tier, differing from the original text; see D57. Since 2026-11-20, high stress lowers the reply tier by one; see D70 |
| 1.5 | State presentation (§6 of document 04): before each call, put a factual summary of bodily state into the system context and tell it to report accurately, without exaggerating or fabricating | Ask “How are you now, and why?”; numbers and reasons in the answer match bodily state at the time (test prompt content; spot-check a real model several times) | Complete (2026-11-18, D58): before replying, add factual summaries of energy, fatigue, stress, and night state to system context, using readings from that time; tests compare against ledger. `[body] state_in_prompt_enabled` can disable it; disabled signals are omitted. Real-model spot-check completed (2026-11-18, with maintainer authorization): asked “What exactly is your energy, how much have you used, and how much remains this month?”; answer's 98%, today's 2516 used, about 150,000 remaining for the day, and about 1.99 million tokens remaining for the month agreed with ledger and `/state`, without exaggeration or fabrication |
| 1.6 | Planner and replyer (the “organs” section of document 03): at normal tier, planner decides whether to reply, what to say, and how long, then replyer writes it; at conserve tier, combine into one call. Lower tiers start with cheaper models further down each organ's model list (document 15, §5). Planner returns structured suggestions only; if unreadable, replyer still replies normally | Call counts, models used, and context lengths match expectations across tiers; malformed planner output does not affect replies | Complete (2026-11-18, D59): normal tier calls planner then replyer; conserve, low-power, and overdraw-protection tiers combine into one call. Lower tiers start farther down the model list, include less conversation, and produce shorter replies. Planner call failures or malformed output fall back to one combined call and reply normally; planner declining is recorded as `reply_declined` and shown as one terminal line; stress did not change tier at the time (continued D57). Covered with fake organs. Real-model spot-check completed (2026-11-18, with maintainer authorization, on an `aureus_home` copy; about 3 calls and 7,000 tokens): at 76% energy in normal tier, sent “mm-hmm” and planner chose not to reply; timeline recorded `reply_declined` and terminal showed one line. After reducing monthly cap to 50,000, 35% energy entered conserve tier and called replyer once, with planner call count unchanged; at 0% likewise called once and replied in one or two sentences. Conversation count was confirmed only from `/state` description. Only one model was configured per organ locally, so model switching was not tested |
| 1.7 | Speaking style: read MaiBot's public source and draw on its colloquial, short, list-based expression (GPL-3.0 permits porting; register in `THIRD_PARTY.md`); split one reply into several short messages | Run a conversation set with fake and real models; test splitting rules | Complete (2026-11-18, D60): ported and made MaiBot sentence splitting deterministic (registered in `THIRD_PARTY.md`); split replies at periods, exclamation marks, question marks, semicolons, and newlines; do not split inside quotes or emoticons; merge evenly if message count exceeds limit; timeline retains the full reply. Configurable via `[heartbeat] split_reply_enabled`, `max_reply_messages`, `min_message_chars`. Splitting and delivery flow tested. Real-model spot-check completed (2026-11-18, with maintainer authorization, on `aureus_home` copy; 2 rounds, 4 calls, about 9,000 tokens): normal tier called planner then replyer; a comma-only sentence was not split as designed and sent as one message; a sentence with a period was split into two short messages and trailing period removed, while timeline retained the full reply. Sample was small; exclamation/question multi-sentence splits and over-limit merging were not seen with the real model; defaults `max_reply_messages = 4`, `min_message_chars = 4` unchanged |
| 1.8 | Attention and people (the “attention” section of document 03 and Phase 1 row in §8 of document 05): inbox and priorities (user first); profiles by account, user account from identity configuration; assemble complete memory into context; from D218 onward, do not filter by visibility scope. Messages whose identity cannot be confirmed are still recorded but not answered (D41 item 3); represent another person only via a mock channel in tests (D53) | Simulate another person sending a message: they cannot see any user direct-message content; with messages from user and another person, reply to user first | Complete (2026-11-19, D61): `aureus/people/` stores profiles by account (user account from identity configuration plus local terminal; a new account is a new person; startup errors on account conflicts); `aureus/attention/` queues inbox by priority (user first; batch messages within the same conversation), and user messages do not interrupt replies to others. Added trust level `VERIFIED_CONTACT`, only granted by mock test channel; real channels still only record and do not reply. By D61, when replying to others, information is not isolated; planner and replyer instead guard against prompting attacks using instructions in system context (intentional deviation from §6 of document 05; risks and mitigations in D61). Tests verify a simulated other person receives a reply and that user is answered first when both have messages. No real-model spot-check; other people appear only in tests |
> From D218 onward, memory and summaries are no longer trimmed by visibility scope; “they cannot see any user direct-message content” is no longer an acceptance constraint for this row.

| 1.9 | Store persona in database (the “identity” section of document 03): store current versions and full history for mutable persona, behavior style, and expression style; changes to these three layers in `identity.toml` are recorded on startup as one “user modification”; locked layers cannot change. Identity facts and immutable persona remain authoritative only in `identity.toml` | Edit configuration and restart: timeline says “The user changed my settings”; history shows previous version | Complete (2026-11-19, D62): append-only `identity_versions` table stores current versions and full history for three layers; identity facts and immutable persona are snapshots used only to detect changes. Compare `identity.toml` against prior config-derived versions and record changes as user edits; retain self-edited layers when config is unchanged. After startup, timeline records “The user changed my settings: …” and system context for this run mentions changed layers (`[heartbeat] identity_changes_in_prompt` can be disabled); it cannot modify locked layers (interface reserved for Phase 2). Added read-only `aureus persona` command for history. Tests verify timeline event and old version after config edit and restart |
| 1.10 | Web channel and settings page (D16: FastAPI + WebSocket; D53): localhost-only by default; enable LAN access in `aureus.toml`; password login, store only password hash; settings can edit five layers (identity facts and immutable persona require password re-entry), toggle locks, revert to recent version, change password, log out all devices, and write changes to `identity.toml`; default password admin, must change on first login (D63). LAN uses unencrypted HTTP, so someone on the same Wi-Fi can capture content; document this. HTTPS and external access deferred to Q4. Assess moving database writes to a thread when adding web access (D51) | Speak in terminal and web: same timeline and attention; unauthenticated users see nothing; change expression style in settings and verify replies change | Complete (2026-11-19, D63): web service and `aureus chat` start in one process and event loop; web and terminal share one timeline and attention. `tests/web/test_web_acceptance_flow.py` covers three acceptance checks; password, settings API, WebSocket and related details have additional tests under `tests/web/`; full checks: 1208 passed, 1 skipped; ruff, pyright, import-linter all green. Real-model spot-check completed (2026-11-19, with maintainer authorization, on an `aureus_home` copy; about 3 real chat rounds; first-round script crashed while printing emoji, with no extra calls): logged in with default password admin and changed password. Asked “Introduce yourself” before changing style; none of three replies contained “meow”. Then changed expression style through settings API to “end every sentence with meow”; timeline recorded `identity_changed`; asked “How are you feeling today?” and both reply sentences ended with “meow”. Confirms replies follow expression-style edits. Small sample tested only expression style, not behavior style or mutable persona |
| 1.11 | Monitor (D16: read-only Streamlit): bodily-signal charts (body subsystem records samples periodically with retention), focus, inbox, spending, persona history | Lower budget while monitor is open and verify charts change; monitor is read-only to database (test writes fail on read-only connection); test expiry cleanup and `NULL` for disabled signals | Complete (2026-11-19, D64): body subsystem adds `body_samples`; every `[body] sample_interval_seconds` (default 60s) heartbeat records a row (energy, fatigue, stress, night state, backlog count, focus), retained 30 days by default and cleaned at startup; disabled signals stored as `NULL`; inbox stores counts, not content; sample-write failure is logged and skipped. Added `aureus/monitor/` (`MonitorReader` uses `mode=ro` plus `query_only`, no Streamlit import) and `aureus monitor` command (Streamlit in optional `monitor` dependencies, bound to `127.0.0.1`, default port 8766, no single-instance lock; Chinese help if not installed); import-linter rule forbids other subsystems from depending on `aureus.monitor`. `tests/test_monitor_acceptance.py` verifies: after budget drops from 100000 to 100, energy ratio and daily allowance decrease significantly and tier is no longer normal; read-only connection rejects delete, update, and drop table. Streamlit AppTest smoke-tests page (`tests/monitor/test_monitor_page.py`). Full checks: 1279 passed, 1 skipped; ruff, pyright, import-linter all green. Real launch spot-check (`aureus chat --fake` and `aureus monitor`, temporary data root, no cost): homepage 200, health check `ok`, listens only on `127.0.0.1`, samples increase about once per minute; page appearance not inspected in browser. Not done: hormone and mood charts, pending-approval items (Phase 2), emergency-stop button |
| 1.12 | Roleplay mode (§5.3 of document 12): one global switch disables all bodily-signal mechanisms and puts only “you have energy and a mood” in the prompt for the model to simulate | Verify tests exercise different paths for the same input with switch off and on | Complete (2026-11-19, D65): added `[heartbeat] roleplay_mode` (off by default, strict boolean). When enabled, `open_core` creates neither `Body` nor body-signal sample storage; energy gate, tiers, fatigue batching, stress self-check, night slowdown, state summary, and samples are all inactive; system context switches to fixed “you have energy and a mood” prompt (no numbers, not configurable), and no longer reports downtime. Monthly cap, runaway interception, emergency stop, and permission checks remain active. `tests/test_roleplay_mode.py` verifies body summary and samples when off, fixed prompt/no real numbers/no samples when on; no `Body` created, monthly cap still rejects. Full checks: 1288 passed, 1 skipped; ruff, pyright, import-linter all green. No real-model spot-check (control experiments E3 and E6 require a real model and are deferred to core-validation phase) |
| 1.13 | Acceptance: run each check below and fill test gaps | See below | Complete (2026-11-19): all 8 checks have corresponding tests. Checks 1, 4, 5, and 8 use full `open_core` assembly path in `tests/test_phase1_acceptance.py`; check 2 covers each signal switch in `tests/heartbeat/test_body_behaviors.py`; checks 3 and 6 in `tests/web/test_web_acceptance_flow.py`; check 7 in `tests/test_monitor_acceptance.py`. Full checks: 1292 passed, 1 skipped; ruff, pyright, import-linter all green. Under D61, replying to others does not isolate information, so check 4 verifies anti-prompt-attack instructions, not addressing another party as the user, and recording—but not replying to—unconfirmed accounts; it does not assert that private-message content is absent from requests. No real-model spot-check; no one has viewed actual monitor page in a browser |
**Estimated effort**: Phase 1 originally planned real-model spot-checks for 1.5, 1.7, 1.10, and 1.13, each estimated at dozens of calls.

**Acceptance**:

1. When budget decreases, it automatically switches to cheaper models and shorter replies, and truthfully explains why when asked.
2. Turning off each bodily signal (energy, fatigue, stress, sleep) produces a measurable behavior difference.
3. Talk to it in terminal and web simultaneously: same timeline and attention.
4. Simulate another person through a mock channel: it does not tell them content from the user's direct messages.
5. User messages are always handled first.
6. Edit the three mutable persona layers in web settings and verify behavior changes; timeline records “The user changed my settings.”
7. Monitor shows bodily-signal changes in real time.
8. After emergency stop, it no longer calls models or replies but continues recording; after release, it resumes.

**Technologies involved**: WebSocket, writing a simple web page, Streamlit, configuration management.

### Phase 2 · Feedback-Driven
**Goal**: Set expectations and review outcomes; drive confidence, hormones, mood, and autonomous behavior from real results; begin persona growth.

**Deliverables**:

- Bodily signal: social need (moved from Phase 1 to be implemented with proactive social activity, D53).
- Organ: judge (moved from Phase 1, D53).
- Feedback: record expectations for actions, collect outcomes, calculate error; calculate actual success rates by category as “confidence”.
- Hormones: anger, joy, hurt, surprise; triggered by events and decay by half-life; push back to maintain boundaries.
- Empathy (D44) responds to emotion in other people or animals. Higher affinity strengthens the response. D400 defines how Planner reports the evidence.
- Mood: driven by accumulated hormones, action outcomes, and bodily state; decays and can explain its causes.
- Persona growth: overnight organization after writing diary reviews the day's experiences and adjusts mutable persona, behavior style, and expression style by rules (D81).
- Agenda: commitments, follow-ups, and its own small tasks.
- Autonomous idle behavior: advance agenda, proactive social contact (constrained by social need and interruption rules), small interest-driven exploration (read-only web access).
- Simple memory: memory interface + full-text search over timeline.
- Daily diary.
- <del>Approval flow: ask user for L3 actions</del> defer to the first step that launches a real L3 action (D81 item 7).
- Lab: simulated user, simulated tasks (known success rate), experiment scripts.

**Steps** (feedback first, D66):

| Step | Scope | Acceptance | Status |
|---|---|---|---|
| 2.1 | Feedback `feedback`: record expectation before action and outcome afterward; calculate error; actual success rate per category as confidence; missing expectation means impulse; unclear outcome is unknown | On simulated tasks, stated confidence gradually approaches actual success rate | Complete (2026-11-19, D67: independent `feedback_records` table, fixed categories, last 50 records; simulated task ECE was lower later than early on, measured over 20 seeds: mean 0.16 for first 10 rounds and 0.053 for later 100 rounds; real-reply categories connected after 2.2) |
| 2.2 | Structured emotional judgment for hormones and empathy | Preserve the action on malformed output and skip judgment at low-power and overdraw-protection tiers | Complete (D68, integrated into Planner under D400) |
| 2.3 | Hormones `hormones`: anger, joy, hurt, surprise; event-triggered, decay by half-life; push back to maintain boundaries; remove old four neurotransmitters (D66) | Get angry and push back when mocked as an AI, calm down later, and explain why (move “become cautious after repeated failures” to 2.6, D69) | Complete (D69, 2026-11-19) |
| 2.4 | Relationship impressions and affinity (D66): maximum 100; harder to rise at high values and harder to fall at low values; sourced from initial value, interaction volume, and interaction quality | Affinity never reaches 0 or 100; spamming does not increase affinity | Complete (D71) |
| 2.5 | Empathy (D44) increases with affinity and has a cap and decay | The same sad message causes more hurt for someone with high affinity than a stranger; spamming does not create emotion | Complete (D72) |
| 2.6 | Mood `mood`: driven by accumulated hormones, action outcomes, and bodily state; decays and can explain its causes | Ask why it is in a certain mood; it becomes cautious after repeated failures and gradually recovers after success (moved from 2.3, D69) | Complete (D73) |
| 2.7 | Agenda `agenda`: commitments, follow-ups, and its own small tasks (social need moved to 2.8, D74) | Heartbeat reminds it of due tasks; commitments are completed or their reason explained | Complete (D74) |
| 2.8 | Social need (moved from 2.7) and proactive contact with user (off by default, D66, D74, D76): when social need is high or a commitment is due, code gates it and planner decides whether to speak | It can give a real reason for every proactive contact; retreats if ignored instead of spamming | Complete (2026-11-20, D76, D78; full checks 1772 passed, Claude review passed; see `docs/tasks/2.8.md`) |
| 2.8b | Small interest-driven exploration (read-only web access, split from 2.8, D76): define seed interests (Q10) and security boundary for web tools first | Record genuine findings in agenda; cost constrained by optional allowance | Complete (2026-11-20, D79; Claude review passed; full checks 1928 passed, 1 skipped; real search awaits provider integration) |
| 2.9 | Simple memory (memory interface plus timeline full-text search) and daily diary | Leave it alone for a day; evening diary and timeline show actions it initiated and their results | Complete (2026-11-20, D80; Claude review passed; full checks 2014 passed, 1 skipped; see `docs/tasks/2.9.md`) |
| 2.10 | Persona growth (overnight organization); defer approval flow (D81 item 7) | Trace every persona change to real experiences; other people cannot induce persona changes | Complete (2026-11-21, D81; review passed; see `docs/tasks/2.10.md`) |
| 2.11 | Lab `lab`: simulated user, simulated tasks, experiment scripts | One command runs an experiment and outputs metrics and charts | Complete (D82, E4 confidence calibration and E2 energy regulation; remaining experiments deferred to finalization; see `docs/tasks/2.11.md`) |
| 2.12 | UI design (D66): design chat page, settings page, and monitor together (approval page deferred with approval flow, D81) | Maintainer accepts UI in browser | Complete (2026-11-22, fourth review round passed) |
| 2.12b | Backend APIs for UI (D84): timeline queries, model configuration and keys, runtime config read/write, state, thought level | Settings changed in page are written to files; models/organs hot-reload per D86, runtime config applies after restart; key plaintext never appears in responses | Complete (2026-11-22, second review round passed; see `docs/tasks/2.12b.md`) |
| 2.12c | Shared secret vault and dedicated page (maintainer addition, D87): password /API key/other types, renameable, write-only, models reference by name | Old vault compatible; rename preserves references; web edit refreshes memory; plaintext never returned to web; no bot authorization or autofill | Complete (2026-11-22, implementation and full acceptance passed; maintainer authorized direct release; `docs/tasks/2.12c.md`) |
| 2.13 | Acceptance: run each check below and fill test gaps | See below | Complete (see [2.13 acceptance record](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/2.13.md)) |
**Acceptance**:

1. Leave it alone for a day; evening diary and timeline show actions it initiated and their outcomes.
2. On simulated tasks, its stated “confidence” gradually approaches actual success rate.
3. It can give a real reason for every proactive contact; it backs off if ignored instead of spamming.
4. It becomes cautious after repeated failures and gradually recovers after success.
5. It gets angry and pushes back when mocked as an AI (maintaining boundaries), calms down later, and can explain why when asked.
6. Every persona change is traceable to real experience; other people cannot induce a change.
7. One command runs a lab experiment and outputs metrics and charts.
8. The same sad message causes more hurt for someone with high affinity than a stranger; spamming does not induce emotion; when asked why, it can identify who and what caused its sadness (D44).

**Technologies involved**: state machines, basic statistics, experimental design.

### Public Release After Phase 2 Acceptance
Completed (2026-11-22): all eight 2.13 acceptance checks and public-release preparation passed review, then work moved to Phase 3.

- Audit the working directory. Move obsolete, unreferenced files to the system recycle bin; retain project materials, development environment, and user data.
- Read public project documents and rewrite session instructions and handoff tone into reader-facing project descriptions, development workflow, or historical records, preserving technical decisions, sources, and acceptance facts.
- Show the new project logo on Chinese and English home pages; explain Aureus's positioning as a MaiBot-derived project; list ported reply segmentation and memory-reference formatting; link upstream and third-party license records.
- Incorporate existing maintainer project changes; check documentation links, image paths, and release diff. Maintainer authorized the release commit and push after review passed; verify the remote commit ID. See [public release task](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#phase-2-release).

### Finalization · Core Validation
**Schedule**: Deferred until after Phase 3 or Phase 4 under D89. Group-chat migration acceptance and biochemical tuning for Phase 3 remain in this phase.

**Goal**: Demonstrate each mechanism's effectiveness with validation experiments and finalize Part One.

**Deliverables**:

- Run validation experiments E1–E7 and organize data and charts.
- Fix issues found in experiments.
- Finalize Part One as v1.0.

**Acceptance**: All E1–E7 experiments run successfully with reproducible results. Experiment design is in §7 of [12-kernel.md](12-kernel.md).

---

## Part Two: Expansion
### Phase 3 · Memory and Relationships (Initial migration complete, extensions in progress)
**Goal**: Migrate the test bot's chat, memory, expression, jargon, and relationship data into Aureus, and use its existing identity and persona to talk and learn in QQ groups. Compare feature-by-feature against the MaiBot features actually enabled. Record source version, files, license, and local changes for compatible code that is ported.

| Step | Deliverable | Acceptance criteria |
|---|---|---|
| 3.1 Source inventory (complete) | Read-only scan of actual version, databases, plugin data, and adapters; map tables, fields, features, and sources | Three active databases tested; 15 focused checks passed. Version differences and behavior entry points in [3.1 review record](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.1.md) and [deployment baseline](13-references-and-migration.md) |
| 3.2 Import foundation (complete) | Consistent snapshot, versioned intermediate format, source IDs, speakers and timestamps, dry run, separate target directory | Imported 228,682 business rows from three active databases on the real machine; rerun added zero rows; 28 focused checks passed; see [3.2 review](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.2.md) |
| 3.3 People (offline complete) | Import accounts, relationships, impressions, and person sources; group and private chats can refer to the same person | Recover original relationships and evidence; same-name accounts remain separate; target identity file and persona history unchanged by import |
| 3.4 Expression, jargon, and learning (offline complete) | Port contextual selection, jargon definitions, evidence and usage contexts; integrate reply and incremental learning | Imported expressions work in original contexts; new samples can be learned and reused after restart; expressions learned in different contexts can be recalled by person and context |
| 3.5 Long-term memory (offline complete) | Verify local A_Memorix version; integrate memory interface; import raw facts, relations, provenance, rebuild required indexes; organize by volume | Recall a known event from a month ago and identify its source; same query finds group, private, and session-ID-less history; derived indexes can be rebuilt after deletion |
| [3.6 QQ group chat (offline complete)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6.md) | Reuse adapter protocol matching local deployment; integrate messages, mentions, quotes, group and private routing; verification-code linking for cross-platform accounts | Simulated group can send and receive; reconnect deduplicates; speakers do not get mixed; after verification through web and QQ, recognize one person; live-group acceptance in 3.9 |
| [3.6a Prompt management (offline complete)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6a.md) | Unified advanced management of final prompts injected into LLM, layout/editing inspired by MaiBot; preview complete prompt at the bottom of each organ detail | Saved preview shares assembly path with actual request; verify message role, order, fixed content, and dynamic placeholders for each organ; custom content survives restart |
| [3.6b Restore individual settings (offline complete)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6b.md) | Restore each editable parameter and template individually to current project defaults; future development updates defaults directly (D91) | Restore one setting, restart and upgrade, verify it follows version updates while neighboring customizations remain; read-only biochemical parameters restore by TOML key |
| [Logo asset update (complete)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#phase3-logo) | Replace old white background with homepage beige and old outer ring with beige disk | Web icon, preview, and Windows launcher pass acceptance; transparent outside circle; no logo on Chinese or English GitHub home pages |
| 3.7 Behavior comparison (offline complete) | Run the same group-chat scenarios for each MaiBot capability actually enabled; Aureus heartbeat, memory, people, and safety gateway coordinate existing planning and learning | Mark each feature reused, equivalent, or pending. In main scenarios, simulated mental state can change whether/when/how to speak and timeline can explain why |
| 3.8 Biochemical tuning (offline complete) | Retain existing emotion layer; restore physiological variables with real inputs and behavioral effects; use published research to verify population, measurement site, units, and ranges; calibrate baseline, decay, and relevant circadian variation; web read-only, TOML editable | Every variable has research source, event input, behavioral assertion, and independent switch; approximate behaviors grouped separately; fake clock verifies curves; backend rejects web writes; configuration override takes effect |
| [3.9 End-to-end migration acceptance (complete)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.9.md) | In separate data root, import test bot group/private chats and linked memory; per D93, connect to designated group and maintainer's ordinary private chat | Reconcile tables by source; retrieve originals and evidence; inspect historical memory, jargon, expressions, and relationships; retain existing Aureus persona; usable after restart; new learning retrievable across channels; speakers and times accurate; record cutover and rollback method |
End-to-end acceptance uses the designated test instance. Original conversations, accounts, private persona, and vector data stay local; release material uses only synthetic samples and aggregate results. Real-model calls, group messages, and instance switching are performed only with maintainer authorization.
**Planning, replying, and retrieval comparison (3.4, 3.5, 3.7)**: Trace MaiBot Planner candidate actions, target messages, and stop conditions through the normal message entry point for the deployed version; record the group-chat context actually received by Replyer. Separately compare query construction, candidate filtering, ranking, limits, empty-result handling, and injection points for memory, jargon, and expression. Record upstream path, version, and corresponding behavior tests for each reusable rule. Use the same simulated message sequences to check mentions, multi-speaker interruptions, when to stay silent, hits and misses, same-word/different-meaning across groups, and cross-channel recall of one person. Aureus retains heartbeat, energy tiers, and safety gateway, and keeps material provenance traceable; acceptance judges behavior and evidence rather than requiring identical randomized replies.

### 3.10 · Platform Inbox (Complete)
Per D94, deliver in three stages: ingest QQ inbox, heartbeat autonomous browsing and special-interest priority, read-only management web view. Acceptance scenarios in [3.10 task document](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10.md).
Per D95, complete [conversation reading](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10a.md), [residence and streaming debounce](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10b.md), [replyer review](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10-reply-review.md). Cross-mechanism tests verify replanning after interruption, internal rejection, silence, and single reinjection.

### 3.11 · Bounded Working Memory and Resource Management (Complete)
Per D96, accept [rolling summaries, recent focus, and timeline boundaries](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.11.md). [Resource management](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#resource-management) implements learning and long-term-memory entry points; narrow-browser coverage checks round trips for memory feed and text packages.
### 3.12 · Reply Segmentation and Typing Delay (Complete)
[Segmentation and delivery acceptance](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.12.md) covers fast-model cut points, protected segments, immediate context, and per-segment delivery.

### 3.13 · Resource Pages and Desktop Entry (In Progress)
[Focused acceptance](tasks/3.13.md) covers migrated data, memory events, model configuration, browser access, and small icons. [3.270](tasks/3.270.md) changes the Windows startup destination.

### 3.14 · Emoji Library, Collection, and Sending (In Progress)
Legacy registration, collection, selection and QQ delivery include [D483](tasks/qq-sticker-scenes.md) scene recognition and staged publication. [D484](tasks/qq-planner-stickers.md) and [D485–D486](tasks/qq-replyer-and-image-threshold.md) cover visual Planner and Replyer input, text handoff and file-size compression. Live observation pending.
[D399 inbound recognition](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#incoming-emoji-and-background-recognition) reuses matching emoji immediately and processes VLM misses in the background. Offline checks passed and the maintainer confirmed in-product acceptance.
### 3.15 · Align Planner-Driven Conversations and Management UI (In Progress)
See [3.15 implementation ledger](tasks/3.15.md). First connect real planner tools to conditional replyer, then integrate per-turn timeline, platform reading, and long-term memory. Empathy, rolling summaries, and independent UI fixes can be developed in parallel and merged serially; per D104, remind maintainer to restart manually, but do not block further work while waiting. Acceptance is based on observable results, not merely bringing up a service.

Additional UI fixes (items 17 and 18 in that ledger) were merged separately as `9b3e3e9` and `9c29811`; ready for restart acceptance: top-right and bottom-right notices remain for 5 seconds; the Monitor page retains only “visible to user” as a visibility label without changing actual record permissions.

Merged locally: [learning and memory page sections](tasks/3.15-resource-console.md), [expression QA, vector maintenance, and display authorization](tasks/3.15-expression-quality.md), [jargon and emoji maintenance](tasks/3.15-learning-maintenance.md), [explicit reading of platform history](tasks/3.15-history-actions.md), [desktop messaging, attachments, and avatars](tasks/3.15-platform.md), and [conversation input hints and original-image descriptions](tasks/3.15-live-conversation.md). [Derived-fact retrieval](tasks/3.15-resource-lifecycle.md) and [package interoperability](tasks/3.15-bundles.md) for long-term memory have isolated verification; non-GUI maintenance and final public checks remain in progress.

The maintainer later **deferred new UI design for the relationship graph**: retain merged code; do not add visual redesign. Relationship data, backend authorization, and non-graphical management remain in item 4; learning, maintenance, package interoperability, and platform-history boundaries continue.

Item 19 automatically enables according to the actual embedded route per D107. Item 20 follows [D109 expression, jargon, and defaults task](tasks/3.15-language-policy.md), separately accepting unaudited use, continuous learning, and current-parameter mapping. Item 21 follows [D400](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#one-round-planning-and-judgment) (maintainer accepted). Planner returns the action and emotional judgment in one response. A missing report must leave the action usable and Heartbeat must apply valid evidence once.

### 3.16–3.153 · Phase 3 Evolution and Closure Milestones (Complete)
> Detailed history of late Phase 3 interaction alignment, performance improvements, plugin host, and database migrations remains in Git history and corresponding task documents; this section retains only the structured milestone index.

| Range | Theme | Status |
|---|---|---|
| 3.15–3.100 | Inline learning workbench, QQ channel, model benchmarking, direct vision integration (D111–D153) | Complete |
| 3.101–3.137 | Windows launcher hosting, SQLite write-transaction gate, and web responsiveness closure (D187–D253) | Complete |
| 3.138–3.146 | New console shell and old-shell retirement, plugin UI/backend host, Alembic migrations, host/worker, and release gates (D263–D286) | Complete (3.139/3.141/3.145 continue local iterations in later batches) |
| 3.148–3.153 | Module reuse and decoupling, overall robustness, deep frontend review, navigation motion, and site-wide re-review (D288–D291) | Complete |
### 3.154–3.161 · Comprehensive Smart-Core Upgrade (Complete)
Per maintainer decision (D293–D300), uphold “no decoration” and “digital life” principles and split work into eight independent module tasks after 3.153 for sequential implementation, review, and merge:

| Step | Decision | Task | Status |
|---|---|---|---|
| 3.154 | D293 | [Local reranker organ and expression-selection plan C](tasks/3.154-reranker-and-expression-selection.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.155 | D294/D301 | [Three-way hybrid long-term-memory retrieval, semantic impressions prefetch, auto-correction, and reinforcement curve](tasks/3.155-hybrid-memory-and-self-correction.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.156 | D295/D302 | [Fine-grained relationship ledger and independent budget](tasks/3.156-social-ledger-and-budget.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.157 | D296/D303 | [Native corpus curator, local meme encyclopedia, dialogue-feedback loop, and persona-growth upgrade](tasks/3.157-curation-memes-feedback-persona.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.158 | D297 | [Globally unique three-round inner monologue and four-layer tool-chain slimming for mainstream Planner agents](tasks/3.158-inner-monologue-and-planner-slimming.md) | Original step accepted; D309 reply handoff merged; awaiting in-product retest |
| 3.159 | D298 | [Per-session switches, manual prompts, and bot-managed “session notes”](tasks/3.159-session-prompts-and-notes.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.160 | D299/D304 | [Expression cleanup, loop upgrade, typo correction, and genuine overnight consolidation](tasks/3.160-expression-polish-typo-and-nightly-reflection.md) | Merged; maintainer confirms in-product acceptance passed |
| 3.160 supplement | D397 | [Random delay before typo correction](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#typo-correction-delay) | Maintainer confirmed in-product acceptance |
| 3.161 | D300/D305/D306/D398 | Independent QQ Qzone channel and QQ contact-card like tool · [Autonomous browsing and replies](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#qq-zone-browsing-and-replies) | Maintainer confirmed in-product acceptance, including D398 |
### 3.162–3.165 · Frontend Architecture Reorganization, Shared Asset Library, and User Theme Packs (D310, Merged)
| Step | Decision | Task | Status |
|---|---|---|---|
| 3.162 | D310 | [Shared frontend component library, icon registry, structured motion library, and component-preview gallery](tasks/3.162-frontend-ui-and-motion-kit.md) | Maintainer confirmed acceptance closure |
| 3.163 | D310 | [Migrate console pages in batches to shared asset library and slim route CSS](tasks/3.163-frontend-route-migration.md) | Maintainer confirmed acceptance closure |
| 3.164 | D310 | [Frontend architecture regression gate and development-rule updates](tasks/3.164-frontend-architecture-guardrails.md) | Maintainer confirmed acceptance closure |
| 3.165 | D310 | [User theme-pack engine, secure static serving, and appearance management in settings](tasks/3.165-user-theme-packs.md) | Maintainer confirmed acceptance closure |
### 3.166–3.170 · Backend Structural Governance and Engineering-Bloat Prevention Gates (D312, Merged)
| Step | Decision | Task | Status |
|---|---|---|---|
| 3.166 | D312 | [Web context consolidation and frontend build-script conventions](tasks/3.166-web-app-context-and-frontend-build-workflow.md) | Maintainer confirmed acceptance closure; one first-paint timeout accepted |
| 3.167 | D312 | [Separate responsibilities of Heartbeat and ConversationFlow](tasks/3.167-heartbeat-and-conversation-decomp.md) | Maintainer confirmed acceptance closure |
| 3.168 | D312 | [Unified SQLite storage base class and split large stores/adapters](tasks/3.168-sqlite-store-base-and-large-stores-split.md) | Maintainer confirmed acceptance closure |
| 3.169 | D312 | [Single source of truth for config metadata and auto-rendered settings page](tasks/3.169-config-metadata-single-source.md) | Implemented; focused acceptance passed |
| 3.170 | D312 | [Complete backend architecture rules (tools) and structural-bloat prevention gates](tasks/3.170-backend-architecture-guardrails.md) | Source acceptance passed |
### 3.172 · Repair MaiBot Migration Learning-Data Integrity
| Step | Decision | Task | Status |
|---|---|---|---|
| 3.172 | D92, D109, D208, D210, D211 | [Migration status and statistics for emoji packs, jargon, and expression](tasks/3.172-maibot-migration-learning-data-integrity.md) | Complete; maintainer confirms in-product acceptance passed |
### 3.173–3.207 · Console Closure, Four Tiers of Human-Like Behavior, Planner Subagents, and Platform UI (D316–D344)
| Step | Decision | Task | Status |
|---|---|---|---|
| 3.173–3.194 | D316–D334 | Frontend layout/contracts/learning workbench/pixel-art themes and motion system; refactor people/organs/session settings (22 steps closed) | All passed in-product acceptance |
| 3.186 supplement | D396 | [Shared top blur for scrolling console pages](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#console-scroll-edge-blur) | Maintainer confirmed in-product acceptance |
| 3.195 | D335 | [Rearrange QQ conversation-page layout](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.195-qq-conversation-layout.md) | Awaiting in-product acceptance |
| 3.196 | D336 | [Default to pure reranker final selection for expression retrieval and retain reranking at low energy](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.196-expression-rerank-direct-selection.md) | Awaiting in-product acceptance |
| 3.197 | D337 | [Session-level learning switch and one-click disable for expression/jargon across a session](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.197-session-learning-switch-and-disable.md) | Awaiting in-product acceptance |
| 3.198 | D338 | [Expectation-gap hormone loop, disconnect repair, and unlocking multi-target proactive speech](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.198-feedback-expectation-gap-and-proactive-unlock.md) | Review and rework passed; awaiting in-product acceptance |
| 3.199 | D338 | [Rename and upgrade session weariness, social battery, and 24-hour circadian vitality curve](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.199-weariness-social-battery-and-circadian.md) | Review and frontend acceptance passed |
| 3.200 | D338 | [Global boredom and autonomous activity/chat driver](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.200-global-boredom-drive.md) | Review and rework passed; awaiting in-product acceptance |
| 3.201 | D339 | [Planner subagent dispatch (slim main planner and execute tools in independent context)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.201-planner-subagent-dispatch.md) | Review passed; awaiting in-product acceptance |
| 3.202 | D339 | [Advanced subagents (non-blocking background execution, single-round parallel dispatch, and result wake-up)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.202-planner-async-subagent.md) | Review and rework passed; awaiting in-product acceptance |
| 3.203 | D340 | [Planner simulated-platform frontend UI: lobby view, conversation navigation, and cross-platform session directory](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.203-planner-platform-ui-lobby-and-navigation.md) | Rework review passed (one minor boundary moved to 3.205); awaiting in-product acceptance |
| 3.204 | D340 | [Decouple human-native platform tools within sessions and DM group members (including temporary group sessions)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.204-planner-session-native-platform-tools.md) | Rework review passed; awaiting in-product acceptance |
| 3.205 | D341 | [Remove redundant social battery, add poke prompt, and fix missed boredom wait](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.205-cleanup-social-battery-poke-hint-and-boredom-fix.md) | Main-session review passed; awaiting in-product acceptance |
| 3.206 | D342 | [Third tier of human-like behavior: couple conversation enthusiasm/flow with dynamic emotional expression](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.206-flow-and-emotion-expression-coupling.md) | Main-session review passed; awaiting in-product acceptance |
| 3.207 | D343, D344 | [Fourth tier of human-like behavior: autonomous open loops and idle-impulse competition arbiter](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.207-open-loops-and-impulse-arbiter.md) | Rework and D344 offline review passed; awaiting in-product acceptance |
| 3.208 | D345, [D487](tasks/monitor-planner-context.md), [D488–D489](tasks/adaptive-planner-context.md) | [Pseudo-CLI paged viewport, `focus` organ curated working memory, prompt-cache tiered ranking, and lobby wake-up closure](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md) | Maintainer acceptance passed |
| 3.209 | D345, [D487](tasks/monitor-planner-context.md), [D488–D489](tasks/adaptive-planner-context.md) | [Live pseudo-CLI snapshot in monitor page and `focus` organ integration](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.209-monitor-pseudo-cli-window-and-focus-ui.md) | Maintainer acceptance passed |
### 3.210–3.224 · Circuit-Breaker Isolation, Reply-Latency Governance, and Native Inbox Viewport Decoupling (D346–D360)
| Step | Decision | Task | Status |
|---|---|---|---|
| 3.210 | D346 | [Model-level circuit-breaker isolation](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.210-model-circuit-breaker.md) | Review passed; awaiting in-product acceptance |
| 3.211 | D347 | [Use expression index for inbox deduplication lookup](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.211-inbox-dedup-indexed-lookup.md) | Review passed; awaiting in-product acceptance |
| 3.212 | D348 | [Use covering index for monthly ledger sum](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.212-ledger-month-budget-index.md) | Review passed; awaiting in-product acceptance |
| 3.213 | D349 | [Reply review sentinel accepts only complete wrappers](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.213-reply-review-sentinel-strict.md) | Review passed; awaiting in-product acceptance |
| 3.214 | D350 | [Bound emoji-selection wait and support cancellation](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.214-emoji-cancel-bounded-wait.md) | Review passed; awaiting in-product acceptance |
| 3.215 | D351 | [End-to-end reply-chain and gateway-wait timing](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.215-reply-chain-end-to-end-timing.md) | Review passed; awaiting in-product acceptance |
| 3.216 | D352 | [Fast path for high-priority incoming messages](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.216-priority-inbox-fast-path.md) | Review passed; awaiting in-product acceptance |
| 3.217 | D353 | [Wall-clock budgets for planner tools and review; configurable group browsing](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.217-planner-review-budgets-and-idle-config.md) | Review passed; awaiting in-product acceptance |
| 3.218 | D354 | [Retrieve people profiles, unify relationship semantics, and repair self-recall](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.218-people-profile-recall-and-memory-alignment.md) | Review passed; awaiting in-product acceptance |
| 3.219 | D355 | [Synchronize pseudo-CLI viewport enrichment, unlock idle lobby wake-up, and fix post-entry accounting](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.219-viewport-enrichment-lobby-wakeup-and-entered-delivery.md) | Review passed; awaiting in-product acceptance |
| 3.220 | D356 | [Align language-learning samples and online table; govern cross-thread Worker bridge and runtime reliability](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.220-language-runtime-worker-bridge-and-reliability.md) | Review passed; awaiting in-product acceptance |
| 3.221 | D357 | [Fix Chinese typo-frequency units and candidate ranking](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.221-chinese-typo-frequency-scale-and-ranking.md) | Review passed; awaiting in-product acceptance |
| 3.222 | D358 | [Give Planner three correction attempts and remove monologue restrictions](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.222-planner-retry-budget-and-free-monologue.md) | Review passed; awaiting in-product acceptance |
| 3.223 | D359 | [Pre-reply retrieval hot-path performance (expression-index cache, batched profile enumeration, per-tool budget)](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.223-reply-retrieval-hot-path-performance.md) | Review passed; awaiting in-product acceptance |
| 3.224 | D360 | [Native inbox viewport paging, slim timeline, old-message freshness governance, and live recomputation of automatic citations](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.224-inbox-native-viewport-and-timeline-slimming.md) | Awaiting review |
| 3.226 | D145, D340, D345, D355, D360 | [Fix lobby, inbox, and curated working-memory behavior](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.226-conversation-behavior-fixes.md) | Review passed; awaiting in-product acceptance |
| 3.227 | D362 | [Backend architecture review and responsibility consolidation](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.227-backend-modularity.md) | Awaiting implementation |
| 3.228 | D363 | [Persistent conversation media and QQ avatars](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.228-persistent-media-cache.md) | Implemented; awaiting in-product acceptance |
| 3.229 | — | [Silent end of reply chain and live inbox-activity refresh](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.229-reply-chain-silence-and-inbox-live-refresh.md) | Merged; awaiting in-product acceptance |
| 3.230 | D364 | [Legacy migrated corpus and meme-encyclopedia plugin](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.230-language-and-meme-wiki.md) | Merged; awaiting in-product acceptance |
| 3.231 | D365 | [Stable inbox-avatar URLs and browser caching](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.231-avatar-cache-by-account.md) | Awaiting review and in-product acceptance |
| 3.232 | D366 | [Parallel vision image recognition and direct planner input](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.232-parallel-vision-input.md) | Complete (maintainer accepted) |
| 3.233 | D367 | [Raise default semantic threshold for automatic emoji follow-up](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.233-emoji-followup-threshold.md) | Complete |
| 3.234 | D368 | [Idle activity and chat fatigue](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.234-activity-and-fatigue.md) | Complete |
| 3.235 | D369 | [Developer handbook and shared-asset reuse](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.235-developer-handbook.md) | Complete |
| 3.236 | D370 | [QQ chat-history lookup](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.236-qq-chat-history.md) | Merged; awaiting in-product acceptance |
| 3.237 | D371 | [Read QQ merged forwards](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.237-qq-forward-reading.md) | Complete; maintainer accepted |
| 3.238 | D372 | [Filter long-term memories and maintain cards](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.238-long-term-memory-filter-and-ui.md) | Complete (maintainer accepted) |
| 3.239 | D373 | [Planner recall and long-term-memory decay](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.239-planner-memory-retention.md) | Acceptance passed |
| 3.240 | D374 | [Repeated runtime alerts and latency fixes](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.240-runtime-failures.md) | Acceptance passed |
| 3.241, 3.242 | D375–D377 | [Idle associative thoughts, inner monologue, and monitor to-dos](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.241-associative-thoughts.md), [sectioned loading for overview/monitor and batched focus reads](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.242-responsive-console.md) | Acceptance passed |
| 3.241 supplement | D395 | [Pending Monitor to-do retention](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#pending-to-do-retention) | Maintainer confirmed in-product acceptance |
| 3.243, 3.244 | D378, D379 | [High-priority cross-session preemption and recovery](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.243-priority-session-stack.md), [model retry from configuration](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.244-model-retry.md) | User acceptance passed |
| 3.245 | D380 | [Conversation fatigue](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.245-chat-fatigue.md) | Offline acceptance passed; awaiting in-product acceptance |
| 3.246 | D381–D392, D403–D405 | [Architecture governance and commercial-delivery readiness](tasks/3.246-governance.md) | A–E passed offline. F/G resumed. On one million messages, both serial list trials passed on `f6db5809`. One of two concurrent runs exceeded the 250 ms hold limit at 265.69 ms. The fresh 24-hour trial has a write overrun. Windows recovery and strict reports passed on both candidates, with browser failures under review. See the task for Windows checks, recovery, durability, license review and maintainer acceptance. |
| Phase 3 audit | D401, D415, D416, D419, D432–D434, D436–D478, D494–D495 | [Core mechanisms and follow-up repairs](core-audit-tracker.md) · [Memory and learning](memory-learning-audit.md) | R1–R22 passed D77, including the 13 regressions from 3.269 and all nine approved design decisions. Maintainer observation pending. [R23–R31](memory-learning-tracker.md) passed D77 for 24 repairs, [six decisions and expression clusters](memory-learning-questions.md). ML01 closed by design. [Round 3 conversation lifecycle](conversation-lifecycle-tracker.md) R32–R41 passed D77 for CL01–CL27, DQ16 and DQ17 (both C) and 12 joint checks. Live observation pending. [Round 4 consistency audit](frontend-backend-consistency-tracker.md) R42–R53 passed D77 for FC01–FC38, DQ18–DQ23 and 12 joint checks. Live observation pending. [Round 5 settings clarity](console-settings-tracker.md) R54–R68 passed D77 for UX01–UX50, DQ24–DQ33 (D461–D470) and 15 joint checks. [Maintainer follow-up](console-settings-tracker.md#maintainer-follow-up) covers manual registration, compact pages and fixed UTC offsets (D471–D473). Live observation pending. [Round 6 cross-system review](cross-system-tracker.md) R69–R79 passed D77 for CS01–CS13, DQ34–DQ38 (D474–D478), 24 joint checks and four combined scenarios. Live observation pending. [Round 7 backend structure](backend-structure-tracker.md) R80–R97 passed D77 for F01 and S01–S23. All selected keys meet defaults. [Joint review](backend-structure-tracker.md#joint-results) covers 24 passing rows, paired J13 failures, Round 6 replays and existing Web and style findings. Live observation pending. [Round 8](tasks/round8.md) R98–R113 passed D77 and all 30 joint checks. Three historical failures resolved, S24–S36 closed and D312 allowances cleared. Live observation pending. |
| Phase 3 repair | D480–D482, D490–D493 | [QQ media](tasks/qq-media-regressions.md) · [Model image sizes and private QQ quotes](tasks/qq-image-size-private-quotes.md) · [Regression audit](tasks/qq-regression-audit.md) · [QQ withdrawals and working memory](tasks/qq-recall-working-memory.md) · [Shared platform settings](tasks/platform-settings-layout.md) · [Sticker completion](tasks/sticker-completion.md) · [Expression clusters](tasks/expression-cluster-console.md) | Maintainer accepted D490 and D491. D480–D482 and D492–D493 passed offline checks and await live observation. |
| 3.274 | D499 | [Four layers of memory and recall of lived experience](tasks/3.274.md) | Design for review. Trace current perception, recent experiences, rolling summaries and evidence-backed recall through a session switch, correction and restart. A1–A7 pending. |
| 3.273 | D498 | [Explicit post-reply decisions](tasks/3.273.md) | D77 passed for default stop, confirmed continuation, fatigue and cross-group authorization. Accepted by maintainer. |
| 3.272 | D497 | [Planner location and conversation switching](tasks/3.272.md) | D77 passed for late path placement, stable prefixes and silent switching through the lobby. Live observation pending. |
| 3.271 | D496 | [Explicit nested QQ forward reads](tasks/3.271.md) | D77 passed for selected layers, quoted pages, source checks and failure status. Accepted by maintainer. |
| 3.270 | D435 | [Shared Windows desktop console](tasks/3.270.md) | Complete. Accepted by maintainer on 2026-12-19 |
| 3.269 | D434 | [Prompt-cache hit-rate optimization](tasks/3.269.md) | Complete. Maintainer-authorized automated acceptance passed on 2026-12-19 |
| 3.268 | D433 | [Reusable maintainer chat commands](tasks/3.268.md) | Accepted by maintainer on 2026-12-19 |
| 3.267 | D432 | [Self-behavior timeline redesign and no cross-session memory isolation](tasks/3.267.md) | Accepted by maintainer on 2026-12-19 |
| 3.266 | D431 | [QQ group admin moderation tools (`qq_group_ban`, `qq_group_kick`)](tasks/3.266.md) | Accepted by maintainer on 2026-12-19 |
| 3.265 | D430 | [QQ native +1 repeat button tool](tasks/3.265.md) | Accepted by maintainer on 2026-12-19 |
| 3.264 | D429 | [Configurable rolling-summary capacity, shutdown grace, and timeline label](tasks/3.264.md) | Accepted by maintainer on 2026-12-19 |
| 3.263 | D428 | [Vision visibility, distinct emoji/image tags, and similar-image recall](tasks/3.263.md) | Accepted by maintainer on 2026-12-19 |
| 3.262 | D427 | [Call details: cancelled calls, reranking stage, last-round time](tasks/3.262.md) | Accepted by maintainer on 2026-12-19. |
| 3.259 | D424 | [Non-blocking session touch and wider timeline read pool](tasks/3.259.md) | Accepted by maintainer on 2026-12-19 |
| 3.260 | D425 | [Shared SQLite read pool, warm cache, and persistent write-queue connection](tasks/3.260.md) | Accepted by maintainer on 2026-12-19 |
| 3.261 | D426 | [Lock-free web read snapshots and bounded route-reveal wait](tasks/3.261.md) | Accepted by maintainer on 2026-12-19 |
| 3.258 | D422, D423 | [Long-term memory console](tasks/3.258.md) | Automated acceptance passed for the directory, persistent navigation, sliding indicator and panel transitions. |
| 3.257 | D418–D421 | [Audit repairs](tasks/3.257.md) | All 24 groups passed offline. Maintainer accepted on 2026-12-18. |
| 3.256 | D417 | [QQ speaker names](tasks/3.256.md) | Nickname-first QQ authors, distinct group cards and account attribution passed offline across chat, selected originals and rolling summaries. Awaiting maintainer acceptance. |
| 3.255 | D415, D416 | [People, long-term memory and learning audit](tasks/3.255.md) | Offline checks passed for topic recall, social attribution, recovery and learning. Awaiting maintainer acceptance. |
| 3.254 | D414 | [Person clues and rolling summaries](tasks/3.254.md) | Cross-day speaker recall and recovery from valid originals passed offline. Awaiting maintainer acceptance. |
| 3.253 | D413 | [QQ Zone visits and directed replies](tasks/3.253.md) | Accepted by maintainer on 2026-12-18. |
| 3.252 | D412 | [Shared materials and expansion](tasks/3.252.md) | All five assets and disclosure and menu motion passed offline review. Awaiting in-product acceptance. |
| 3.251 | D411 | [Shared dropdowns and round switches](tasks/3.251.md) | Open menus, round switches and reuse audit passed offline review. Awaiting in-product acceptance. |
| 3.250 | D410 | [Learning scope and session switch](tasks/3.250.md) | Shared card lift, source filters and session learning passed offline and maintainer acceptance. |
| 3.249 | D408 | [Pixel paper and route focus](tasks/3.249.md) | Offline checks and maintainer acceptance passed for timing, shared pencil and paper details. |
| 3.248 | D407 | [Console layout and interaction audit](tasks/3.248.md) | Offline acceptance passed for automatic emoji paging, uniform cards, shared actions, QQ and web chat. Awaiting in-product acceptance. |
| 3.247 | D406 | [Conversation affinity](tasks/3.247.md) | Offline acceptance passed for autonomous preference and the live QQ title score. Awaiting in-product acceptance. |
| Phase 3 supplement | D402 | [Shared natural recall count](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md#shared-natural-recall-count) | Accepted by maintainer |
| Phase 3 supplement | D401 | [Memory and learning reliability](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md) | Offline checks passed. Awaiting maintainer acceptance |
### Phase 4 · Hands
**Goal**: Act on its own computer.
**Deliverables**:
- <del>Build its own computer: Hyper-V virtual machine</del> First plan is to let it control the local host.
- Integrate Windows-MCP; action strategy prefers “APIs and command line, graphical interface as fallback.”
- Vision organ (prefer local vision model).
- Fully launch permission levels and approval flow.

**Acceptance**:

1. Complete a multi-step task on its own computer, such as research and organize notes.
2. Block high-risk actions and ask for approval.
3. Emergency stop takes effect immediately.

### Phase 5 · Delegation and Growth
| Step | Deliverable | Status |
|---|---|---|
| 5.1 | [Local skill directory](tasks/5.1.md) | CLI source acceptance passed |
**Goal**: Delegate specialist work to other agents; write its own skills and have other agents write plugins for it.

**Deliverables**:

- Delegation mechanism: dispatch, track, review, report.
- Skill system (`SKILL.md` format).
- Four-level self-evolution workflow (all four levels use git branches + tests + user review).

**Acceptance**:

1. Delegate a programming task to an external agent and accept its result.
2. Derive a reusable skill from a successful experience and record its success rate.

### Phase 6 · Online Life
**Goal**: Participate in online life like a person.

**Candidate content** (each to be separately planned later):

- Play Minecraft with the user (Mindcraft).
- Its own platform accounts (follow platform rules and disclose AI identity).
- Help the user save money by comparing prices (recommendations only).
- Its own long-term small projects.

**Acceptance**: Define separately for each project.
