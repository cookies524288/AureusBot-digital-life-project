# 13 · Reference Projects and MaiBot Data Migration

> Added 2026-11-15. Records reference projects and license conclusions for future use.

---

## 1. Reference Projects

Licenses were verified on 2026-11-15 by reading each repository's LICENSE file or package.json. Maintenance status could not be verified at that time (the GitHub API was rate-limited); check again before use. See sections 1.3 and 1.4 of [11-dev-guide.md](11-dev-guide.md) for the three usage models (dependency, port, reference).

| What to learn from | Project | License | How to use |
|---|---|---|---|
| Expression, slang, human-like speech | [MaiBot](https://github.com/Mai-with-u/MaiBot) | GPL-3.0 | Reply segmentation and memory citation formats have been ported; see the [third-party code inventory](../THIRD_PARTY.md) |
| Memory | A_Memorix | AGPL-3.0 | Port retrieval and organization algorithms; compatible data migration. Runtime uses Aureus local storage and does not load the upstream service. Per-file sources are listed in the [third-party code inventory](../THIRD_PARTY.md) |
| Autonomous action | OpenClaw | MIT | Porting is permitted; it is a TypeScript project, so in practice only its design is referenced |
| Autonomous action (alternative) | VCPToolBox | CC BY-NC-SA 4.0 | Its non-commercial restriction is incompatible with AGPL-3.0: use ideas only; do not copy code |
| Self-evolution | Hermes Agent (Nous Research) | MIT | Porting is permitted; its skills are compatible with the agentskills.io standard and may be referenced in Phase 5 |
| Hormones, emotion | digital-life-core | package.json says MIT; the repository has no LICENSE file | TypeScript project; reference its design only and do not copy code |

Design ideas worth learning from digital-life-core: declare each hormone's baseline, half-life, minimum, and maximum in `genome.json`; hormones then decay back to baseline over time. A few "temperament" knobs adjust sensitivity and recovery speed globally. Our hormones (`hormones`, D20) follow the same idea: declare values in configuration rather than hard-coding them, which also makes switches and ablation experiments easier.

---

## 2. Migrating MaiBot Data

### 2.1 Source and Authorization

- Version compatibility is determined by the target source code and actual database structure. The authorization granted on 2026-11-22 applies only to migration of data from the Phase 3 designated test instance; it does not extend to routine development. Continuous integration and code review use synthetic data.
- The import command may be run by a maintainer or in an authorized, separate target directory on the local machine. Source data is read-only; the public repository must not contain original data, chat excerpts, or accounts. Secrets follow the separate configuration process.
- The `content_list` field for expressions contains real chat excerpts; users must be informed of this before migration.

### 2.2 MaiBot Data Format (from Public Source, 2026-11-15)

| Content | Location | Details |
|---|---|---|
| Expressions | Main database table `expressions` | `situation`, `style`, `content_list` (JSON string array containing real chat excerpts), `count`, `last_active_time`, `create_time`, `session_id` (empty means global), `checked` (whether manually reviewed), and `modified_by`. There is also a vector index file, which is derived data: rebuild it after import rather than migrating it |
| Slang | Main database table `jargons` | `content`, `meaning`, `evidence_messages` (JSON references to evidence messages), `session_id_dict` (JSON counts per chat stream), `count`, `is_jargon`, `is_complete`, `is_global`, `last_inference_count`, `created_by` (AI or MANUAL), and creation/update times |
| Long-term memory | A_Memorix: configuration `config/a_memorix.toml`, data `data/a-memorix/` | This is a migration source, not an Aureus runtime backend; the verified version is listed in section 2.5 |
| Persona | Public persona import protocol v1 (`format` is `maibot.personality`) | Fields include `personality`, `behavior_style`, `reply_style`, and group/private chat prompts |

### 2.3 Mapping to AureusBot

#### MaiBot 1.4.8 images and stickers

The public implementation saves ordinary image descriptions in `images`. Its sticker manager can write a comma-separated list of emotions to the same column. The optional semantic index has grouped labels, with no guarantee of a factual scene. See the [source comparison](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-sticker-scenes.md#source-comparison). This describes the format, leaving the completeness of a particular installation unverified.

The live visual path is separate from migration. In 1.4.8, `src/maisaka/visual/mode_utils.py` enables visual planning only when all configured Planner candidates are known and visual. With that mode enabled, `context/messages.py` can attach a sticker thumbnail even when the component has text. The reply tool supplies `chat_anlyze`. The generator checks the selected Replyer model, refreshes text placeholders when needed and includes ordinary images and stickers in visual history. See `src/chat/replyer/maisaka_generator_base.py` and `src/chat/replyer/reply_prompt.py`. Aureus preserves configured model order and supports [unresolved stickers for both roles](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-replyer-and-image-threshold.md). It reuses available evidence without waiting for the background recognizer.

Use the normal export, preview, import and `publish-memory` sequence with the authorized media roots. This publishes ordinary descriptions and attachment evidence into history. Historical rows do not grant permission to insert private material into live QQ captions. The optional catalog step uses the same staging file, instance, source timezone and existing target.

```text
aureus migrate-maibot publish-emoji STAGING --instance INSTANCE --source-timezone ZONE --target-home HOME [--emoji-index INDEX]
```

The maintainer supplies the optional `emoji_semantic_index.sqlite3` explicitly. The command reads only grouped labels from its `emoji_tags` table. It checks the snapshot, staged source and archived original before attaching tags. Existing tag sets, edits, excluded items and missing or mismatched media receive no imported tags. The report counts published sources, verified and unavailable originals, newly tagged assets and invalid tag rows. Repeat publication can add missing labels without repeating source counts. No vectors, automatic disk search or model requests are involved.

#### Other data

- **Personality and expression**: the target uses the configured Aureus identity and persona. Migration takes only learned expressions and slang from the database; MaiBot's full configuration, including personality text and multiple reply styles, is out of scope.
- **Expressions and slang**: the storage location in AureusBot has not yet been designed, so use an intermediate format first (see section 2.4).
- **Unified memory store**: retain group chats, private chats, and historical data missing a session ID. Import and runtime organize these by content, speaker, time, and source evidence; preserve the missing state when speaker or time was absent in the source. The original chat-stream ID may be archived with the source record.

### 2.4 Import Tool Behavior

- Use two stages: first read the data and convert it to an AureusBot-defined intermediate format (versioned JSON Lines); then write through the corresponding subsystem interface, because state writes must go through subsystem interfaces. The first stage can be implemented now; connect the second once the subsystem exists.
- Open the MaiBot database read-only (SQLite `mode=ro`) and advise users to stop MaiBot first or operate on a copy.
- Preview first (record counts and source distribution); write only after user confirmation. Repeated runs are allowed and deduplicate by source ID; mark each record with source `maibot-import`.
- Put the migration tool in `aureus/tools/migrate/`. After installing Aureus, it can be run as `aureus migrate-maibot inspect <SQLite file>`.

### 2.5 Phase 3 Target Deployment Baseline (2026-11-22)

The maintainer confirmed a single test bot instance. Only its active MaiBot main database, active A_Memorix database, and related data are in scope; old MaiBotData is out of scope. The active main database uses WAL, so statistics and exports must include committed WAL records. The main database is marked version 45 and the A_Memorix migration is marked 27; these are independent of software release versions.

Deployment versions: MaiBot 1.3.15, A_Memorix 2.0.0, snowluma-adapter 1.1.8, and SnowLuma 2.1.1. Some runtime files have local modifications. Use installed versions as the behavioral reference; check each file's source and license before porting. The group-chat adapter uses a local WebSocket and an existing client is actively sending and receiving. The test group and cutover window for final takeover must be decided separately.

| Feature | Active deployment call path | What to compare |
|---|---|---|
| Planning and replies | `maisaka/reasoning_engine.py::run_loop` → `chat_loop_service.py::chat_loop_step` → `builtin_tool/reply.py::handle_tool` → `get_replyer` → `MaisakaReplyGenerator.generate_reply_with_context` | Currently selects an explicit reply; preserve the target message, reply_reference, and expression_intent; test silence and interruptions by multiple speakers |
| Memory | Both Planner heuristic `build_injection_message` and explicit `query_memory.handle_tool` access A_Memorix through `MemoryService.search` | Verify proactive injection, on-demand queries, and citations visible to Replyer separately; paragraphs, facts, and episodes in the memory store retain source and evidence chains |
| Slang | `_refresh_jargon_reference_message` → `jargon_context_matcher.build_jargon_reference_message` → `match_jargons_for_context` | Combine jargons, frequent session terms, and recent messages; select terms by scope for Planner. The learning entry point is jargon_learner |
| Expressions | While constructing context, Replyer calls `maisaka_expression_selector.select_for_reply`, `expression_vector_index.select_candidates`, and the expression selector | Restrict by session first, retrieve by expression intent, then select and add to reply context; the learning entry point is expression_learner |

The current deployment disables retro prompt; Replyer's immediate message history does not directly include all Planner tool output. Feature verification must inspect the evidence actually received by Replyer. Core tables also include person_info, chat_sessions, and mai_messages. Person recognition preserves the original platform and account, and original session records remain available for message tracing. Separately verify related-person state, relationship edges, image memories, and plugin effects. Aureus recalls by person, time, and context from the unified memory store; the channel handles the current delivery address.

### 2.6 QQ Channel and Web Access

In `config/aureus.toml` in the production runtime directory, `[qq].allowed_group_id` is absent by default, meaning receipt and replies are allowed in all groups and private chats (D136). To allow only one group and ordinary private chats from a bound maintainer, set it to a quoted group ID; this setting limits both receipt and sending and persists across restarts. After changing the endpoint, enter `/restart` in the Aureus chat terminal to reload. If SnowLuma reports `listen EACCES` on Windows, first check the TCP exclusion range, then configure the bridge and Aureus to use the same available loopback port.

Set `[qq]` in `aureus.toml` under Aureus's data root. It is disabled by default; during deployment explicitly set `enabled`, SnowLuma's forward WebSocket `endpoint`, and the bot's `account_id`. If the endpoint uses a token, enter it with `aureus keys set AUREUS_KEY_QQ_ONEBOT` and set `token_key = "AUREUS_KEY_QQ_ONEBOT"`. The token is read through the existing secrets interface; the handshake submits both a Bearer header and a OneBot query parameter. The deployer provides the endpoint and account; connections outside loopback use WSS. After connecting, verify the bot account with `get_login_info` before accepting messages or sending replies. See the [third-party inventory](../THIRD_PARTY.md) for protocol references.

The web setting "QQ account binding" requires logging in and changing the default password first. Enter the QQ number to bind, send the command generated by the website to the bot from that account's ordinary QQ private chat, then return to the same web session to confirm. The verification code is valid for five minutes, single-use, can be revoked on the website, and is invalidated on logout. Numbers already associated with another person profile are handled by people consolidation. Verification-code commands do not enter the conversation or organ context. Ordinary private messages from verified accounts are handled as user messages; group chats and temporary private chats are handled as external conversations. Messages still enter the same timeline and memory chain.

The web backend binds to loopback by default and requires login with a custom password. For external access, consider these options; all retain application login and same-origin checks.

- For single-user remote access, use an authenticated private tunnel to forward a client loopback port to the backend loopback address. Verify that the website and WebSocket use the same entry point.
- For multi-device access, use an HTTPS reverse proxy with access control. Keep the backend bound to loopback; the proxy validates TLS certificates and forwards the original Host, HTTPS protocol header, and WebSocket upgrade. Restrict trusted forwarded-header sources, set `Secure` on HTTPS session cookies, and validate login, cookies, same-origin checks, and WebSocket behavior using the deployment address.
- `[web] allow_remote` exposes plain HTTP. Direct public access to that port does not meet TLS requirements. The loopback acceptance in section 3.6 does not cover public deployment or switching a live QQ connection.

## 3. Reference for Web Resource Management

Refer to MaiBot's public desktop management UI for search, pagination, detail views, and evidence presentation. Its expression and slang pages provide search, scope filtering, pagination, and detail actions; the long-term memory text-record page provides queries, filters, and evidence details. Aureus uses its existing language library and memory index; authenticated users can read-only query local experiences and migrated source records.

- [Expression page source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/expression/index.tsx)
- [Slang page source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/jargon/index.tsx)
- [Long-term memory query source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/knowledge-base/tabs/MemoryRecordsTab.tsx)
- [MaiBot memory management handbook](https://docs.maibot.chat/manual/webui/memory-management)
