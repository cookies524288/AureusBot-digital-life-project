# 14 · Separating User Data from Software

> Added 2026-11-15 (D28). This page defines the full data-root layout summarized in [the architecture](02-architecture.md). The database and linked assets belong to the same backup.

---

## 1. The Problem to Solve

Keep user data separate from replaceable program files. Each release can migrate the selected database. A full directory copy preserves local settings and credentials, while the portable export includes the files listed below.

## 2. Data Root

The [CLI](../aureus/cli/main.py) uses an explicit `--home` before `AUREUS_HOME`. A relative `--home` resolves against the current working directory. The environment value must resolve to an absolute path after user-directory expansion. With neither set, a checkout containing `pyproject.toml` uses the project-root `aureus_home/`. An installation without that project marker uses the system user data directory returned by `platformdirs.user_data_path("Aureus", appauthor=False)`. [Path resolution](../aureus/common/paths.py)

The [host](../aureus/cli/host.py) takes an explicit `--home` first. Without it, desktop and host startup check `AUREUS_HOME`, then the legacy project-root `aureus-home.txt` pointer, then the default. The pointer is a UTF-8 file containing an absolute path to an existing directory. An empty, malformed or invalid pointer stops startup. For CLI maintenance of a pointer-selected home, pass the same `--home` or set `AUREUS_HOME` explicitly. [Desktop profile](../scripts/DesktopWindow.cs) · [Launcher tests](../tests/cli/test_windows_launcher.py)

[`aureus init`](../aureus/cli/init_command.py) creates `config/`, `themes/` and the `data/` subdirectories `diary/`, `memory/`, `skills/`, `logs/`, `snapshots/`, `media/inbox/` and `avatar/`, including their parents. It prompts for confirmation or an alternative absolute path when using a default location unless `--yes` is supplied. Choosing a location at this prompt applies to that invocation. The owning features or the user supply other directories and files as needed.

```text
<data root>/
├── config/
│   ├── aureus.toml         Runtime overrides
│   ├── models.toml         Providers, models and organ bindings
│   ├── identity.toml       Identity facts and the user's persona settings
│   └── web_password.argon2 Local web password hash
├── secrets.vault           Encrypted credentials (D36)
├── secrets.key             Vault master key
├── .env                    Legacy credential fallback
├── plugins/
│   ├── <plugin ID>/        Installed package files
│   └── plugin-state.json   Authorization and enabled state
├── plugin-data/<plugin ID>/storage.json
├── themes/<pack ID>/       User-created material packs
├── cache/webview2/         Desktop browser profile
└── data/
    ├── aureus.db           SQLite database
    ├── halt.json           Emergency stop marker
    ├── diary/  memory/  skills/
    ├── chat_assets/        Files delegated to specific conversations
    ├── media/inbox/        Archived inbox originals
    ├── avatar/             Includes remote/ for cached avatars
    ├── logs/  snapshots/
    └── experiments/        Latest 20 runs per experiment (D82)
```

| Transfer | Files under the selected root |
|---|---|
| Default | The three configuration TOML files if present, a consistent database copy, `data/diary/`, `data/memory/` and `data/skills/`. Also include non-hidden files under `data/media/inbox/` and `data/avatar/`, eligible plugin packages and permitted theme assets. |
| Optional | `data/logs/` with `aureus export filename.zip --include-logs`. Automatic pre-import backups include logs. |
| Local only | The web password hash, `secrets.vault`, `secrets.key`, `.env`, lock markers, `data/halt.json`, `data/chat_assets/`, snapshots, experiments, `plugins/plugin-state.json`, `plugin-data/` and the desktop browser profile. |
| Rebuilt | SQLite creates its local journals when needed. The database copy carries read models, which the application can rebuild from their sources. The desktop creates its profile on first use in a new home. |

A fresh home without `config/web_password.argon2` accepts the default password only from the local machine and requires a password change at login. [Web authentication](../aureus/web/auth.py)

The [export selection](../aureus/core/portability.py) skips file symlinks and paths resolving outside the root. Plugin package directories must have valid IDs and be free of links and junctions. Theme export accepts user pack metadata, CSS, images, fonts and a pack-level `README.md`. It skips hidden staging paths, scripts and the built-in theme. [Round-trip tests](../tests/core/test_export_import.py)

Only configuration examples are kept in the repository. The initialization command creates directories; identity and model entries are filled in as needed. Runtime configuration can be omitted: at startup, the program reads defaults for the current version. Explicit effective values in runtime and model configuration override those defaults. The settings page offers "Restore defaults" only for runtime settings with system defaults and removes only the selected override. User-created providers, models, and organ-model bindings have no reset option; program updates do not rewrite those entries. Legacy `[heartbeat] plan_organ` and `reply_organ` can still be read but have no effect; runtime always uses the `[organs.planner]` and `[organs.replyer]` bindings in `models.toml`.

The source default `aureus_home/` is ignored by Git. Use a temporary directory for tests. Verify the selected root before maintenance or a move. [Windows cutover guide](default-home-cutover.md)

**Platform session media (D363):** Ordinary session attachments that are received and successfully retrieved are archived in `data/media/inbox/`, keyed by content hash; QQ avatar caches are archived in `data/avatar/remote/`, independent of the program directory and browser cache. The database stores associations between attachments and originals, and web history reads prefer the local copy. Retention cleanup deletes unreferenced files past `media_retention_days`; when the archive reaches `inbox_media_total_megabytes`, unreferenced files are reclaimed first and then the oldest local copies are evicted (`available = 0`) while retaining message links and original platform identifiers. These files are not automatically added to `chat_assets`, QQ Space Gallery, the expression library, or memory bundles.

**Delegated chat assets (D147):** To allow Xiaodou to send a specified file to a QQ conversation, place a copy that may be shared with that conversation in `data/chat_assets/<bot account>/<group or private>/<group number or friend number>/`. For example, `group-info.txt` for one group will not be a candidate for other groups. The model can select files by name only; arbitrary local paths, URLs, and directory links are not accepted. Supported formats are UTF-8 text and PNG, JPEG, GIF, and WebP images, each no larger than 700 KiB. Moving a file revokes authorization for that asset; setting `[heartbeat] chat_assets_enabled` to false disables this feature. This is separate from authorization for the registered expression library and received message attachments.

**Chat settings:** In the `[heartbeat]` section of `aureus.toml`, configure post-body expressions, image memes and repetition, waiting and follow-up, scheduled reminders, owner instructions, group lists, and general meme lookup separately. `[attention_drift]` independently controls the Replyer's prompt-only drift style; it does not change planning, probabilities, tools, or waiting. See `config/aureus.example.toml` for complete key names and defaults. `reply_split_mode = "explicit"` means a message is split into bubbles only when `<n>` is explicitly written in the body; disabling `split_reply_enabled` sends the whole message as one. `chat_meme_glossary` is a maintainer-defined, shareable glossary, not private-chat memory. `[qq] follow_recall_enabled` is disabled by default; if enabled, it follows up only on already delivered messages from this bot that the platform has notified and that directly relate to the original. If the platform does not support the action, the system will not substitute a message saying "done." See `config/aureus.example.toml` for complete key names and defaults.

**Web private-message queue limit:** `[web] inbound_queue_limit` defaults to `500`; it can be set from `10` to `5000`, or set to `0` to disable the limit. The limit is shared by all web sessions. It includes incoming messages currently being written to the timeline and messages already written but not yet being processed; it does not limit terminal messages or persisted QQ inbox items. The web UI shows a message as sent only after receiving queue confirmation. When full, the system explicitly rejects the message, does not write it to the timeline, and does not retry automatically. Changes take effect after a normal restart.

**Processes and ports (D248/3.145):** When `Aureus.exe` is launched by double-click, the C# launcher supervises only the Python host. The host reads `[web]` values `enabled`, `allow_remote`, and `port`, and serves the new shell on the public port, redirects the legacy bookmark `/legacy` with a 307, and provides shared static resources, plugin UI, and reverse proxies for `/api` and `/ws`. The worker is a child process of the host, binds only to a random `127.0.0.1` port, and authenticates with a one-time internal token generated at each host startup. It exclusively owns the core, database, migrations, background scheduler, and plugin backend. The host does not read the database, `identity.toml`, or `secrets.*`, and does not hold `aureus.lock`.

`aureus.lock` remains held by the worker. Before starting, if the host finds a healthy web server for the same data root, it opens the existing page and exits; it does not seize the public port or start another core. Until the worker completes migration and passes its internal health check, the host shows only a loading page and `/api` returns 503. Retryable crashes use exponential backoff of 1, 2, 4... seconds; database migration/version or configuration errors are not retried automatically. On shutdown, the host first stops the public entry point, then lets the worker shut down cleanly and waits for heartbeat/timeline work to finish. The C# Job Object covers both host and worker and cleans up the entire process tree after a timeout. The old single-process entry point remains available for one version; it can be selected with `python -m aureus.cli.host --single-process` but is not enabled by default.

**Received attachments:** Xiaodou can read text documents from the same conversation, as well as the contents of DOCX, XLSX, and PPTX files. Reading PDFs with a text layer requires `pdftotext` to be available locally; only the first eight pages are read, without OCR. Extracting video frames at specific times and audio clips requires `ffmpeg`. Document excerpts are limited to 2,000 characters. Macros are not run, external links are not followed, and if decoding fails, the filename is not presented as though it were the content. Text inside forwarded messages or sharing cards is treated as a quotation; web pages and video subtitles are not fetched automatically. To create a reminder, preserve an instruction, or send a delegated asset based on a quotation, send a separate request in your own words (you may quote the original message).

**Desktop console (D435):** On Windows x64 the launcher loads the host-announced loopback URL in WebView2. A second launch activates the existing window. The desktop uses the same console assets and API as direct browser visits. Its browser profile lives in `cache/webview2/` under the selected data root. This local cache can contain session cookies and display preferences. It stays outside the [export allowlist](../aureus/core/portability.py). A browser has its own profile. The title bar folder button always opens the installation directory containing `Aureus.exe`, even when the data root is elsewhere.

## 3. Updating Software

- The database uses Alembic revisions to record schema versions (D246/3.143). Use `aureus db current` to inspect the version read-only; after stopping the instance, `aureus db upgrade` can upgrade manually. Normal startup also checks and runs required migrations before opening each store. If the program encounters an unrecognized version, it refuses to continue and does not downgrade automatically. The ZIP manifest's `export_format_version` is independent of the database revision.
- Before migration, the database is backed up to `data/snapshots/aureus-before-migration-<timestamp>.db`. If backup fails, migration does not proceed; if migration fails, the program attempts to restore from the original backup and explicitly reports whether recovery succeeded. Migration backups have a separate budget controlled by `[snapshots] max_total_megabytes`: always retain the five newest, and over budget clean up only older migration backups (D272). This does not delete pre-import ZIP files or other databases.
- Version 0026 adds a bounded record of inbox message IDs for nightly reflection. It holds at most 1,000 recent references. The original content remains in the inbox. An upgrade starts with an empty reference set because read cursors also advance when messages are skipped.
- `background_jobs` and `read_models` live alongside authoritative data in `data/aureus.db` (D247). The former is a recoverable background-job queue; the latter contains materialized snapshots rebuildable from the timeline, language library, and expression library. Export bundles include both tables unchanged, but read models are not a second source of truth and can be rebuilt if missing or damaged.
- Configuration files have `config_version`; new fields must have defaults so old configuration remains readable.
- The timeline is append-only: migration scripts must not modify or delete existing records either. When formats need to change, add a new column or table.

## 4. Export and Import

- **Inbox originals**. Export and automatic backups use the links in the [SQLite copy](../aureus/core/portability.py). Each linked digest marked available must match the [original's size, MIME type and SHA-256](../aureus/common/inbox_media_files.py). A concurrent save can fall on either side of the copy. A linked original evicted before the copy stays unavailable. If it disappears after the copy and before it can be read, export fails before publishing the archive. Temporary image writes have hidden names and stay out of packages.
- Run `aureus export filename.zip` to a new archive path. SQLite online backup permits export while Aureus runs. The database operation lock prevents an overlapping export or migration from racing the copy (D273). The exporter verifies the staged package before publication and refuses to overwrite an existing archive. [Export and import](../aureus/core/portability.py)
- Stop Aureus and run `aureus import filename.zip`. Existing exportable data, including logs, requires `--force`. Under the instance and database locks, import checks the staged database and target revisions independently, including committed changes in the target SQLite write-ahead log. An unknown or newer revision blocks replacement even with `--no-backup`. Import installs the selected members and preserves other ordinary files. An archive without a database preserves the target database and its journals.
- When replacing exportable data, `--force` creates `data/snapshots/before-import-*.zip` by default, including logs. It checks the package against the import limits, verifies each member and reads the database version from the actual backup before publication (D418). A failed check stops replacement. Explicit `--force --no-backup` skips that safety copy and permits recovery over a target that SQLite reports as physically corrupt or unreadable as SQLite. Use a known-good package for this recovery. [Recovery tests](../tests/core/test_import_recovery.py) · [Independent restore](../tests/core/test_export_media.py)
- The exporter creates `manifest.json` at the ZIP root. The importer uses it for verification and leaves it in the archive. It contains `export_format_version`, `software_version`, `exported_at`, `includes_logs` and a `files` list with `path`, `size` in bytes and `sha256` for each member. [Manifest and path checks](../aureus/core/portability.py)
- The importer installs missing plugin directories, retains identical packages and reports conflicts with built-in IDs or different existing packages. It ignores legacy plugin state even with `--confirm-plugin-source`. Confirm the installed version and authorize it on the plugin page (D280). [CLI tests](../tests/cli/test_portability_commands.py)
- **Import bundle trust**: manifest and SHA-256 are inside the bundle; they can detect transmission damage but cannot prove who created the bundle or whether it was modified. Import only bundles you exported yourself. Accepting bundles from others would require a separate signature mechanism (not yet decided).
- The manifest may be at most 16 MiB and list up to 10,000 files of at most 2 GiB each and 4 GiB total. The importer checks declared limits and allowed paths before extraction. It checks each member's size and digest in 1 MiB chunks during verification and again during staging. [Package checks](../aureus/core/portability.py)
- **Interrupted placement**. Import validates staged files in `data/.import-*/new`. Before each rename it records the original's presence. When replacing the database it first displaces local SQLite journals into `old` with the database. A placement error or keyboard interrupt triggers rollback in reverse order. If rollback also fails, keep the staging directory and use the reported `data/.import-*/old` path to recover remaining originals, including the matching journals. [Placement and rollback](../aureus/core/portability.py)
- "Unique" retains its original meaning: the same data cannot be run by two instances simultaneously. Import copies data to a new location; after import, disable the old instance.

## 5. Implementation Status

Path resolution (section 2), export/import (section 4, D45), and the initialization command (D46) have been implemented. See [08-roadmap.md](08-roadmap.md) for roadmap progress.

## 6. Portable, Easy to Install, and Updatable (D38)

> Added 2026-11-16 (D38), strengthening D28.

Goal: make the software easy to install, update, and move; keep user data self-contained; and prevent continuously growing data from consuming the user's C: drive.

### 6.1 Keep the Program in One Place

- Keep the program (code, dependencies, templates) in one installation directory. The entire directory can be moved, removed, or reinstalled as a unit, without scattering files elsewhere in the system.
- The software directory must not receive runtime writes (see section 2).

### 6.2 Portable Paths

- Do not hard-code drive letters or absolute paths in code. Derive all paths from the data root or installation directory using pathlib; do not depend on the current working directory.
- Store paths in configuration and databases relative to the data root, so the entire data root remains usable when moved to another drive or computer.
- Support Windows, Linux, and macOS: avoid system-specific approaches; when one is necessary, put it in common and document why.

### 6.3 Keep Growing Data off the C: Drive

- Continuously growing data includes databases, diaries, memory indexes, snapshots, logs, and any future downloaded model files or caches. Store them under the data root or in a location specified by configuration; users can point them to any drive.
- Choose the [data root](#2-data-root) on a drive with enough space. The source default follows the checkout location.
- Third-party libraries default to writing caches to the user directory (for example, model-file caches). When used, direct these to the data root using environment variables or arguments.
- See D46 for `aureus init` and snapshot size limits.
- The append-only timeline grows indefinitely by design, but its size must be visible. Logs, snapshots, and caches must have retention periods or size limits and must not grow without limit. Keep one diary entry per day, at most about 1,500 characters, and retain it long-term like the timeline. The simplified memory full-text index is derived from the timeline and can be rebuilt; its size grows with the timeline (D80).
- The `body_samples` table retains 30 days by default (`[body] sample_retention_days`); older rows are deleted at startup (D64). Samples are readings, not experiences, so this is an intentional exception to the append-only timeline rule.

### 6.4 Installation and Updates

- Pin dependencies with uv (`uv.lock`). On a new machine, run `uv sync` to install dependencies, then initialize the data root.
- On Windows x64, keep `scripts/webview2/` with the launcher and install the Microsoft Edge WebView2 Runtime. Double-click the root `Aureus.exe` for the desktop console. Closing the window hides it to the tray. Restore it by clicking the tray icon or launching again. To stop Aureus, use the tray Exit action or enter `/quit` in the CLI. Direct browser access remains available at the configured URL while the host runs. See [3.270](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.270.md).
- Before updating, identify the active root, stop the instance and preserve the complete directory. Keep it separate from replacement program files. Follow [database migration](#3-updating-software) on startup.
- For a Windows move to the source default, use an empty target. Verify the complete stopped copy before switching startup settings, retain the original and run only one instance. [Cutover and recovery](default-home-cutover.md)
- For a [portable transfer](#4-export-and-import), configure credentials on the new machine, review local-only settings and confirm plugin access before resuming service.

### 6.5 Acceptance

- Automated tests: all writes remain inside the data root; the entire data root can be moved elsewhere and still read; scanning the code finds no hard-coded drive letters.
- Add this check to the end-of-phase architecture review (section 2.6 of document 11): are there writes outside the data root, and is any data growing without limit?
