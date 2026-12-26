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

Sections 2.2 and 2.5 record separate source reviews. Section 2.3 compares the public MaiBot 1.4.8 media format with the Aureus import path. Section 2.4 describes the current CLI. Use the [task register](tasks/README.md) to trace earlier migration evidence.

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

#### MaiBot 1.4.8 long-term memory

[3.276](tasks/3.276.md#source-and-port-map) uses the supplied 1.4.8 source tree and its embedded A_Memorix 2.0.0 for new memory work. The [inventory](tasks/evidence/3.276-maibot.md) pins file bytes because this copy has no Git revision. The earlier migration and deployment baseline remains the provenance for already imported data and older ports. Check each upstream file and its notices. Record copied functions, prompts and tests in [THIRD_PARTY.md](../THIRD_PARTY.md) when they enter the project.

Use MaiBot's independent sent-message and summary paths, identity formatting and heuristic context. Compare A_Memorix normalization, fact reuse, sparse retrieval, graph and episode ranking, profiles and lifecycle policy with current code before porting. Keep Aureus source checks, identity links, clocks, budget, writer, indexes and management contracts. No new dependency on an installed reference host or automatic import of its data follows from this design.

#### MaiBot 1.4.8 images and stickers

The public implementation saves ordinary image descriptions in `images`. Its sticker manager can write a comma-separated list of emotions to the same column. The optional semantic index has grouped labels, with no guarantee of a factual scene. See the [source comparison](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-sticker-scenes.md#source-comparison). This comparison concerns public MaiBot 1.4.8. The local Phase 3 inventory in §2.5 examined MaiBot 1.3.15. Check the actual source schema and available originals before publication.

The live visual path is separate from migration. In 1.4.8, `src/maisaka/visual/mode_utils.py` enables visual planning only when all configured Planner candidates are known and visual. With that mode enabled, `context/messages.py` can attach a sticker thumbnail even when the component has text. The reply tool supplies `chat_anlyze`. The generator checks the selected Replyer model, refreshes text placeholders when needed and includes ordinary images and stickers in visual history. See `src/chat/replyer/maisaka_generator_base.py` and `src/chat/replyer/reply_prompt.py`. Aureus preserves configured model order and supports [unresolved stickers for both roles](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/qq-replyer-and-image-threshold.md). At `5dc8afa64` it reuses available evidence without waiting for the background recognizer.

[3.277](tasks/3.277.md) implements live media handling. The supplied 1.4.8 host retains sent sticker content and its binary hash, refreshes unresolved components from cache, and tracks background work by hash. The [verified adaptations](tasks/evidence/3.277-maibot.md#verified-adaptations) link those behaviors to [offline replays](tasks/evidence/3.277-replay.md). D520–D523 preserve verified Inbox identity, separate similar references from exact captions and bound waits on actual text attempts. Keep the current sticker scene and grouped labels, ordered GIF samples, original file thresholds, visibility and mixed model routing. This step excludes long-term image memory and historical imports.

For the current Aureus workflow, follow [§2.4](#24-import-tool-behavior) through `publish-memory` with the authorized media roots. This publishes ordinary descriptions and attachment evidence into history. Historical rows do not grant permission to insert private material into live QQ captions. The optional catalog step uses the same staging file, instance, source timezone and existing target.

```text
aureus migrate-maibot publish-emoji STAGING --instance INSTANCE --source-timezone ZONE --target-home HOME [--emoji-index INDEX]
```

The maintainer supplies the optional `emoji_semantic_index.sqlite3` explicitly. The command reads only grouped labels from its `emoji_tags` table. It checks the snapshot, staged source and archived original before attaching tags. Existing tag sets, edits, excluded items and missing or mismatched media receive no imported tags. The report counts published sources, verified and unavailable originals, newly tagged assets and invalid tag rows. Repeat publication can add missing labels without repeating source counts. No vectors, automatic disk search or model requests are involved.

#### MaiBot 1.4.8 long-term image memory

[3.278](tasks/3.278.md) extends the approved 3.277 source contracts and the existing 3.276 evidence path. The [port map](tasks/evidence/3.278-maibot.md#port-map) pins MaiBot 1.4.8 and its embedded A_Memorix 2.0.0. Reuse the upstream image component keys, observation and link lifecycle, job claims, description compensation, vector fingerprints, retrieval, tool contract and tests. Preserve Aureus storage, budgets, privacy, verified human assertions and actual Planner and Replyer inputs.

Map `image_assets`, `image_occurrences`, `image_observations` and `image_memory_links` through the existing staging and package owners. Maintain active status, corrections, original provenance, installation ownership and verified targets. An identical digest cannot turn an imported occurrence into a QQ original. Require full vector compatibility. Historical acquisition is a separately confirmed operation under [D528](10-decisions.md#d528--separate-image-history-and-removal-from-original-ownership-2026-12-26). The design does not run or change migration commands.

#### Other data

- **Identity and personality**. Keep the configured Aureus identity and persona. The Phase 3 migration excluded MaiBot configuration, including personality and reply styles. [D89](decisions-archive-d1-d200.md)
- **Learned language**. The [language publisher](../aureus/tools/migrate/maibot_language.py) reads staged expressions, jargon and high-frequency terms from the `main` source. `LanguageStore.publish` writes the target database and reports per-table counts and pending reasons.
- **Unified memory store**: retain group chats, private chats, and historical data missing a session ID. Import and runtime organize these by content, speaker, time, and source evidence; preserve the missing state when speaker or time was absent in the source. The original chat-stream ID may be archived with the source record.

### 2.4 Import Tool Behavior

Use a stable `INSTANCE` name for the same logical installation. Choose the matching `ROLE` for each source database (`main`, `memory` or `people`). Use one new private ZIP per source and one separate SQLite `STAGING` file for the set. These commands take explicit paths. Their explicit paths take precedence over the ordinary CLI home selection. [CLI dispatch](../aureus/cli/main.py) · [Subcommands](../aureus/cli/maibot_command.py) · [Source tables](../aureus/tools/migrate/maibot_catalog.py)

1. Stop source writers or use consistent copies. `inspect` reports the schema and counts. `export` reads one database in a read-only transaction, including committed WAL records. The ZIP contains `source.sqlite3`, `records.jsonl` and `manifest.json`. Keep the snapshot and staging database private. [Package format](../aureus/tools/migrate/maibot_package.py)

```text
aureus migrate-maibot inspect SOURCE
aureus migrate-maibot export SOURCE PACKAGE --instance INSTANCE --role ROLE
aureus migrate-maibot preview PACKAGE --instance INSTANCE --role ROLE
```

2. Review the preview counts before authorizing the write. `import` verifies the package and writes to staging. For an existing instance and role, the command compares the saved manifest and rechecks the incoming package records before reporting the duplicate. A changed manifest raises `snapshot_conflict`. The optional `restore` writes the verified source snapshot to a new SQLite file. [Staging and restore](../aureus/tools/migrate/maibot_staging.py)

```text
aureus migrate-maibot import PACKAGE STAGING --instance INSTANCE --role ROLE
aureus migrate-maibot restore STAGING NEW_SQLITE --instance INSTANCE --role ROLE
```

3. Publish only the selected material to a separate, stopped Aureus target. `publish-people` takes an existing `HOME` with configured identity. `publish-language` takes `DATABASE`, the existing `HOME/data/aureus.db` file. `publish-memory` requires both `main` and `memory` in staging and the source's IANA time zone. Supply authorized attachment roots outside the target home when available. [People](../aureus/tools/migrate/maibot_people.py) · [Memory sources](../aureus/tools/migrate/maibot_memory_rows.py)

```text
aureus migrate-maibot publish-people STAGING HOME --instance INSTANCE
aureus migrate-maibot publish-language STAGING DATABASE --instance INSTANCE
aureus migrate-maibot publish-memory STAGING --instance INSTANCE --source-timezone ZONE --target-home HOME [--main-media-root MAIN_MEDIA] [--memory-media-root MEMORY_MEDIA]
```

4. After memory publication, use the same snapshot, instance, time zone and target for the optional [memory event backfill](../aureus/tools/migrate/maibot_memory_events.py) and [sticker catalog](#maibot-148-images-and-stickers). Review the reports before any deployment switch.

```text
aureus migrate-maibot publish-memory-events STAGING --instance INSTANCE --source-timezone ZONE --target-home HOME
```

### 2.5 Phase 3 Target Deployment Baseline (2026-11-22)

**Historical deployment record.** Versions, “current” behavior and pending cutover decisions below refer to the 2026-11-22 inventory of one installation. D93 later authorized the initial test deployment on 2026-11-23. The [Phase 3 roadmap](08-roadmap.md#phase-3--memory-and-relationships-final-review) records migration acceptance at 3.9. Establish the source, scope and downtime separately for each new deployment.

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

The current QQ channel uses a OneBot WebSocket endpoint. The original D93 test group was a deployment choice. D136 made `[qq].allowed_group_id` optional. D340 added group temporary chats. With the field omitted, this setting allows all groups, ordinary private chats and temporary chats. With a quoted group ID, it allows that group, temporary chats from that group and ordinary private chats with the bound owner. Receipt and sending also require a matching bot account. The additional `chat --qq-test-group` filter admits only that group and temporary chats from it, excluding ordinary private chats even for the owner. [QQ settings](handbook/config.md#qq) · [Route check](../aureus/channels/qq_native.py) · [Scope tests](../tests/channels/test_qq_components.py)

Set `[qq]` in `config/aureus.toml` under the active Aureus data root. The channel is disabled by default. Set `enabled`, the forward WebSocket `endpoint` and the bot account `account_id` locally, then restart Aureus. The historical deployment used SnowLuma. Check the [bridge compatibility list](03-subsystems.md#qq-bridge-compatibility) for build-specific evidence before selecting a version. For a Windows `listen EACCES` error, check the TCP exclusion range and configure both ends to use the same available loopback port. For a token-protected endpoint, use `aureus --home HOME keys set AUREUS_KEY_QQ_ONEBOT` for that data root and set `token_key = "AUREUS_KEY_QQ_ONEBOT"`. The handshake reads the token through the secrets interface and supplies both a Bearer header and a OneBot query parameter. Use WSS outside loopback. After connecting, the [transport](../aureus/channels/onebot_transport.py) verifies the bot account with `get_login_info` before accepting messages or sending replies. See the [third-party inventory](../THIRD_PARTY.md) for protocol references.

The web setting "QQ account binding" requires logging in and changing the default password first. Enter the QQ number to bind, send the command generated by the website to the bot from that account's ordinary QQ private chat, then return to the same web session to confirm. The verification code is valid for five minutes, single-use, can be revoked on the website, and is invalidated on logout. For an existing contact, review the proposed transfer. [Confirmation](../aureus/people/account_link.py) checks the contact and grant sources again before writing the binding. Verification-code commands do not enter the conversation or organ context. Ordinary private messages from verified accounts are handled as user messages; group chats and temporary private chats are handled as external conversations. The inbox stores QQ message originals. Significant events and selected experiences follow the [shared memory architecture](02-architecture.md#memory-across-four-time-scales).

The web backend binds to loopback by default. The first local login requires changing the default password. The following remote access options are deployment proposals. Each requires application login and same-origin checks.

- For single-user remote access, use an authenticated private tunnel to forward a client loopback port to the backend loopback address. Verify that the website and WebSocket use the same entry point.
- For multi-device access, use an HTTPS reverse proxy with access control. Keep the backend bound to loopback; the proxy validates TLS certificates and forwards the original Host, HTTPS protocol header, and WebSocket upgrade. Restrict trusted forwarded-header sources, set `Secure` on HTTPS session cookies, and validate login, cookies, same-origin checks, and WebSocket behavior using the deployment address.
- `[web] allow_remote` exposes plain HTTP. Direct public access to that port does not meet TLS requirements. The loopback acceptance at [roadmap step 3.6](08-roadmap.md#phase-3--memory-and-relationships-final-review) does not cover public deployment or switching a live QQ connection.

## 3. Reference for Web Resource Management

Refer to MaiBot's public desktop management UI for search, pagination, detail views, and evidence presentation. Its expression and slang pages provide search, scope filtering, pagination, and detail actions; the long-term memory text-record page provides queries, filters, and evidence details. Aureus uses its local language library and memory index. See the [console handbook](handbook/frontend.md#memory-and-learning) for current queries, editing and source inspection.

- [Expression page source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/expression/index.tsx)
- [Slang page source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/jargon/index.tsx)
- [Long-term memory query source](https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/dashboard/src/routes/resource/knowledge-base/tabs/MemoryRecordsTab.tsx)
- [MaiBot memory management handbook](https://docs.maibot.chat/manual/webui/memory-management)
