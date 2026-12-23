# 15 · Model Management

> Added 2026-11-16 (D30). Design reference: MaiBot model configuration (`src/config/model_configs.py`, GPL-3.0; structure only, no code copied).

---

## 1. Goals

- Users can freely choose models and providers; no specific model name is hard-coded in the project.
- Providers, keys, models, and prices are stored in one place. Switching models requires configuration changes, not code changes.
- Supports the four protocols specified by D24: OpenAI, OpenAI Responses, Anthropic, and Gemini (using litellm underneath).

## 2. Three-Layer Structure

| Layer | Responsibility | Main fields |
|---|---|---|
| Provider `providers` | Where and how to make requests | `name`, `base_url`, `protocol`, `api_key_ref` / `api_key_env`, `timeout_seconds` (120-second default, D135), `first_token_timeout_seconds`, `max_retry` |
| Model `models` | A specific model provided by an API provider | `name` (user-defined), `identifier` (provider's model identifier), `provider`, `kind` (`llm` / `embedding`), `vision` (can only be enabled for `llm`, disabled by default), `price_in`, `price_out`, `price_cache_in` (currency per million tokens, optional, used only to display estimated cost, D37), `temperature`, `max_tokens`, `context_window_tokens`, `reasoning_levels` (levels supported by the model) |
| Organ `organs` | Which models each organ uses | Organ name (`planner`, `replyer`, `judge`, `summarizer`, `vision`, etc.), `models` (ordered references by name), `strategy` (`sequential` / `balance` / `random`), `max_tokens`, `temperature`, `reasoning_effort` (optional reasoning level) |

Legacy configuration with `kind = "vision"` is read as `kind = "llm"` plus `vision = true`. The vision field records model capability; current benchmarks always send plain text.

### Context windows and input budgets

Use the [model editor](handbook/frontend.md#model-diagnostics) to specify `context_window_tokens` for an LLM when a deployment has its own total window. Clearing that override restores offline detection. The installed LiteLLM catalog supplies an estimate for recognized identifiers. A catalog input size alone is a conservative estimate of the total window. Provider aliases and local deployments may differ. Aureus sends no discovery request to measure a window.

The effective output reservation uses the organ's `max_tokens` before the model's value, then checks the model's extra parameters. In the absence of a declared output cap the estimate reserves one eighth of the window, up to 4,096 tokens. The same assembled planning request can reach multiple models. Use the smallest net allowance across eligible routes for the organ, preserving D59 order. A route without window metadata contributes a 12,000-token automatic target and no new hard ceiling.

In the heartbeat settings, `planner_context_max_tokens` defaults to zero for automatic sizing. Existing explicit targets remain manual. Positive values tune the whole request, including instructions, history, tool definitions and attachments. The file-only `planner_input_limit_tokens` still imposes a net input ceiling. A soft target can be exceeded to keep required input, the rolling summary and recent selections. Model settings follow existing hot reload. Heartbeat settings take effect after restart. See [D488–D489](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/adaptive-planner-context.md).

### Interaction context fitting

[3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#5-fitting-and-evidence) revises the order of dynamic material while keeping D434's stable system prefix, speaker suffix, tool schemas and provider cache markers. Assemble optional sections by role. Include the final page, chosen media, brief, template overrides, native history and tools when estimating each request. Re-evaluate source references after fitting. A duplicate pointer is valid only if its destination survives or the role can read the indicated original.

Preserve the rolling summary, protected short-term groups, current question and legal targets through normal reduction. Mark any necessary fragments at the hard ceiling and reject explicitly if the required evidence cannot be supplied. A text-only route must retain the appropriate text handoff. The planned monitor records the actual attempted route's input, including which images were sent. Compare input estimates, stable prefix reuse and simulated calls on identical fixtures before and after the change. Only provider usage can establish real cache hits or charges.

### Timeouts, retries and model switching

If `timeout_seconds` is omitted for a provider, the default is 120 seconds (D135, replacing D132's 90 seconds); an explicit setting takes precedence. Conversation judgment uses the Planner request and shares its time limit. Older configurations may contain `[judge] timeout_seconds`. This setting no longer starts a separate deadline.

An ordinary streaming request waits at most `first_token_timeout_seconds` from request start until the first data chunk (D148). If omitted, it uses the lesser of 30 seconds and the provider's total timeout, so legacy configuration still loads even if its total timeout is only 5 seconds. An explicit value must be 0 (disable the first-token timeout) or 5–120 seconds, and a nonzero value must be strictly less than the total timeout. After the first token, the total request timeout still applies. Non-streaming requests use only the total timeout; manual benchmarks retain the existing 20-second streaming early-switch rule (D131, D135). A first-token timeout on an ordinary request records a real failure and follows existing retry/fallback rules; it does not send a partial reply or trigger the existing “empty stream to non-streaming” path.

For business model calls, `max_retry` is the number of retries beyond the initial request (D379). The default is 2; if set to 3, an HTTP 5xx, connection interruption, or timeout can result in up to one initial request plus three retries, with a one-second wait before each retry. Setting it to 0 disables transient-failure retries. HTTP 4xx responses (including 429) are not retried on the same route. Switching an empty stream to non-streaming is a separate protocol transition. Each actual request is recorded separately, and the per-round deadline and cancellation can still end retries early. D134 and D420 use the request time for each attempt's price period. Missing provider usage requires a token estimate even if a streaming test succeeds. A missing price or unknown usage leaves the estimated currency cost unknown.

`[circuit_breaker]` is a top-level section in `models.toml`, with defaults `enabled = true`, `failure_threshold = 3`, and `cooldown_seconds = 60`. Business organs share circuit-breaker state by model name (D346): if several organs reference the same model, they share its consecutive-failure count and cooldown; different models remain independent even when they use the same provider. A large-model call counts one success or failure based on the final result of the whole request group. Once failures reach the threshold, that model is skipped; after cooldown, only one probe request is allowed. Success clears the failure count; failure starts a new cooldown. A circuit-breaker skip logs its reason but creates no usage-ledger entry; a round consisting only of circuit-breaker skips does not count as a consecutive failure for the safety gateway. Other models, budgets, emergency stop, and permissions continue to apply. Manual benchmarks are not affected by this breaker. After a hot configuration switch, new organs use the new breaker state while in-flight old organs retain their old state.

`aureus.toml` `[heartbeat] thought_deadline_seconds` defaults to 180 seconds; 0 disables it and the enabled range is 30–900 seconds. During assembly and model hot switching, an enabled per-round deadline must exceed the effective first-token timeout of every enabled provider. Timing starts when planning/reply generation begins and also includes scheduled revisits. On expiry, only that generation round is cancelled and “thinking timed out” is recorded; no fake delivery record is created, and previously queued segments are not cleared.

To switch models, change only the referenced names under `organs`. To add a provider, add an entry under `providers` and use `aureus keys set` to enter its key (D36).

Reasoning levels (D173): models declare supported levels through `reasoning_levels`, and common levels are selected through `extra_params.reasoning_effort`. If an organ does not select a level, it inherits the model configuration. A specific organ-level selection must be available on every enabled referenced model and overrides each model's reasoning setting. “Model default” sends no reasoning parameter; an organ explicitly selects this behavior with `reasoning_effort = "default"`. “Off” (`none`) sends the provider's disabling parameter. This is available only for verified provider endpoints and specific models, and is not equivalent to omitting the parameter. Offline request bodies for each protocol are documented in [3.80](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1cd3b7ca37a99e7628a9bd35a0c3a91fd4350cc6/docs/tasks/3.80-model-config.md#d173-%E5%8D%8F%E8%AE%AE%E4%B8%8E%E8%BF%81%E7%A7%BB%E5%A4%8D%E9%AA%8C).

Explicit levels and native reasoning parameters in legacy configuration are preserved. If legacy `thinking = true` has no reasoning parameter, it is read as `medium`; if only `thinking = false` is present, model default is used. Reading does not modify the file. The legacy switch is removed on the next actual model-configuration change and save; the existing TOML structure is retained.

## 3. Storage Locations

- `<data root>/config/models.toml`: providers, models, and organs; contains no keys and is safe to export and share. The template is `config/models.example.toml` in the repository (created in step 0.5).
- `<data root>/secrets.vault`: encrypted general-purpose key vault; its master key is stored beside it in `secrets.key` (D36, D87; see §7). The web interface selects an API key by name, while `providers` stores `api_key_ref = "stable id in vault"`; renaming does not break references. Legacy `api_key_env = "AUREUS_KEY_..."` remains supported with precedence environment variable > `secrets.vault` > `.env`. The two fields are mutually exclusive and neither stores the key plaintext.
- Difference from MaiBot: MaiBot writes keys directly in configuration files. We store only key references there and keep the keys themselves in an encrypted vault (D36), so exported configuration does not expose keys.

## 4. Validation and Security

- If a model references a nonexistent provider, saving and startup are rejected with a Chinese-language error. Since D86, an organ may have no models or retain the name of a deleted model; the web interface clearly reports “xx has no configured model” or “xx references a nonexistent model.” Actual calls use only models that still exist; no request is sent if no route is available.
- Prices are optional (D37): the ledger and budgets operate on token counts, not prices. Configured prices are used only to show estimated cost in the ledger and do not affect limit checks.
- If a provider's key is missing, its models are marked unavailable and rejected before calling; no empty request is sent. If the organ's list contains another available model, processing continues with it; if none are available, an error is raised.
- Keys must not appear in logs or errors (using the `common` secret filter). This filter only catches plaintext key values known at startup; it cannot catch URL-encoded, truncated, or split/recombined forms. Therefore code must never write keys to logs; filtering is only a safeguard.

## 5. Existing Capabilities and Future Extensions

- Budget tiers (Phase 1): organ model lists are ordered from most expensive to least expensive, and lower energy selects a later model; no new mechanism is needed. Implemented in 1.6: normal tier starts with the first model, savings tier with the second, and low-energy/overdraft-protection tiers with the last. If a model is unavailable, try cheaper models first, then more expensive ones (D59).
- Model and organ configuration hot reload was implemented under D86: after the web interface auto-saves, subsequent calls immediately use the new route; in-flight calls retain the old organ, and the safety gateway and ledger are not rebuilt. Hot reload validates, constructs, and loads in a worker thread, then switches only after the file write succeeds; on failure it retains the original file and organ. Since D87, web key changes also refresh memory without a restart; runtime configuration and cross-process CLI key changes still require a restart.
- The web model catalog fetches available models from configured API providers, supports manual refresh, and allows entering model identifiers directly.
- D470 separates address reachability from model inference. A saved model lists the capability checks and possible charges before a click starts dispatch. Each requested step goes through the running safety gateway and is recorded in usage. Pause between steps or retry failures individually. In-flight calls can still incur charges. Show the time to first token for chat and the response time for vectors. Real benchmarks stay disabled in fake-organ mode. See [Model diagnostics](handbook/frontend.md#model-diagnostics).
- MaiBot model configuration import: `tools/migrate/` provides a conversion command for the user to run. The user enters keys themselves with `aureus keys set`; the conversion tool does not transfer keys.
- Public template source code in the MaiBot console contains third-party preset keys; we neither copy nor use them.

### Reply Pipeline Measurements (3.66)

- The round detail in the monitor page's “Recent Records” displays `stage_timings` in milliseconds: queue wait, debounce, context assembly, planning, reply generation, segmentation, and time from queueing to first/all delivery confirmations. Debounce is part of queue wait; do not add the two. Planning/reply timing includes each stage's preparation and waiting, and repeated reviews in the same round accumulate. Do not populate total delivery time until every segment is confirmed. A model stage that did not occur is omitted, not set to 0; a stage that occurred but took less than 1 ms may show 0. Subsequent standalone platform reactions are not included in main reply-text delivery.
- `channel_wait_ms` measures from channel receipt to timeline write; for downtime of an old process, the interval is truncated to the current wake-up time. `total_end_to_end_ms` is channel-receipt wait plus time from queueing to first delivery, and appears only after first-delivery confirmation. `gateway_wait_ms` (concurrency permit and safety checks) and `bookkeeping_ms` (ledger/audit finalization) are subsets of organ timing; do not add them to planning/reply timing.
- `expression_recall_ms` is expression retrieval time within reply generation; `memory_recall_ms` is memory retrieval time within context assembly or planning. These substage times accumulate actual waits and are observational only; total timing keeps its existing calculation. Old records without these fields do not display them.
- HTTP clients keep separate shared connection pools for loopback and remote destinations; consecutive requests to the same provider reuse the pool, which maintains sockets by address. Non-OpenAI-compatible protocols continue to have their own connections managed by litellm. The `DEBUG` `model_http_client` log records client reuse by provider; it does not prove that an individual socket was reused. `model_prompt_measurement` records the byte count of the start of the system message, a random key fingerprint comparable only within the current process, and input/cache token counts actually reported. `None` means not reported, not 0. Logs do not include prompts, keys, request bodies, or reply text.
- `[heartbeat] short_reply_skip_split_max_chars = 0` means no skipping by default. When set to a positive number (up to 500), visible text at or below that character count is sent as one piece without asking the fast model to suggest split points. `typing_speed_multiplier = 2.0` is the default (halving the wait); `1.0` preserves the original speed, and values from 0.1 to 10 apply only when existing per-segment typing delays are enabled. The settings are independent and take effect after saving runtime configuration and restarting.
- Real comparisons require separate maintainer authorization. Use isolated data, the same provider, model, and synthetic material; run one set of cold requests and then ordered warm requests for each version. Record model/configuration, cache-hit field availability, and all timeout/rejection counts. Calculate p50/p90 stage durations and first/last segment arrival times; distinguish request retries from typing delay. Change only one switch at a time. Do not claim an improvement without paired samples.

### Image Embedding Input Format (3.60a)

Image embeddings use Jina's multimodal format `{"image": "<base64>"}` by default. For an OpenAI-compatible local image embedding service (for example, local LocalEmbed/chinese-clip), set this on the model:

```toml
[models.extra_params]
image_embedding_input = "{data_uri}"
```

The outgoing format becomes `input: ["data:image/<mime>;base64,..."]`, using MaiBot's configuration key. This key is allowed only for models with `kind = "image_embedding"`, and its only allowed value is `"{data_uri}"`; model benchmarks display the input in the actual format used. GIF/WebP are still converted from their first frame to PNG (D143).

## 6. Implementation

Step 0.7 (2026-11-16) is implemented in `aureus/organs/`:

- `model_config.py`: reads and validates the three configuration layers. Since D86, empty organs and references to missing models produce warnings; other errors are still rejected.
- `api_keys.py`: reads keys by environment-variable name, with environment variables taking precedence over `.env`.
- `llm_usage.py`: reads token usage from litellm responses and calculates costs using prices in `models.toml`, not litellm's built-in price table.
- `llm_adapter.py`: real organ `LLMOrgan`; tries models in the organ's configured order, proceeds to the next model on failure, and raises `OrganCallError` if all fail.
- Added `config/models.example.toml` to the repository; `.env.example` now uses variable names beginning with `AUREUS_KEY_`.

Tests use fake call functions only; they do not access the network or spend money. A real call requires the user to enter a key and give consent. Budget limits and the ledger are part of step 0.8, not this step.

---

## 7. Encrypted Key Storage (D36)

> Added 2026-11-16 and revised the same day: the password scheme was changed to a key file (environment variables do not travel with the data directory and are not portable). This replaces the §3 approach of storing keys only in `.env`; `.env` is now the lowest-priority fallback.

### 7.1 What It Protects and What It Does Not

- Protects: keys are no longer stored in plaintext in `.env`. `secrets.vault` is ciphertext, and even key names are hidden; disclosure of this file alone (for example, by sharing, screenshot, or accidental transfer) does not reveal keys.
- Does not protect: theft of the entire data root. `secrets.key` and `secrets.vault` are in the same directory, so the entire directory can be decrypted. This is the initial implementation; it may be strengthened later (§7.9).
- Neither file is included in Git or export packages (§7.7).

### 7.2 The Two Files

- `<data root>/secrets.key`: master key (also called the “entry password”), generated randomly by the program when the first key is entered; the user does not need to remember it. It is JSON with `format_version`, `protection` (currently only `none`, reserved for §7.9), and `key` (a random Fernet-format key).
- `<data root>/secrets.vault`: encrypted key vault with a JSON wrapper (`format_version` and Fernet token). v1 ciphertext is `{key name: key}`; D87's v2 is a list of typed records (`id/name/kind/value/legacy_name`), with names and types encrypted as well. Reading v1 does not modify the file; the first successful modification upgrades it to v2 without changing the master key. After upgrade, older software that understands only v1 cannot read it.
- Encryption uses Fernet from the `cryptography` library (with integrity verification); do not assemble a custom algorithm. A wrong master key or modified file fails decryption and never returns corrupted content.
- Writes go to a temporary file and then replace the target, so a mid-write crash does not leave a partial file. On Unix-like systems, `secrets.key` is set to mode 0600. Windows does not tighten permissions separately; it relies on access control on the data root (D52: do not put the data root in a shared location readable by other accounts).
- Before modifying the vault (`set`, `remove`), acquire a file lock on `secrets.vault.lock` in the same directory, so simultaneous `keys` commands do not lose an update. If the lock is not acquired after 10 seconds, report an error rather than writing without it. Reads do not lock (D52).
- Vault without key (or with invalid key contents): refuse to read and explain why; do not regenerate automatically or fall back to `.env`. The user decides whether to recover the file or delete it and re-enter the keys. Key without vault: treat as no vault yet. If `format_version` is newer than the software, refuse to read (also D28).
- A lost master key cannot be recovered; there is no backdoor. The user can request replacement keys from providers.

### 7.3 Unlocking at Startup

At startup, automatically read `secrets.key` and use it to unlock `secrets.vault`. No user input is needed, so the application can start unattended and restart after a crash. This happens once at startup. Decrypted keys are kept only in memory as `SecretStr`; this does not run in the heartbeat loop (D41, rule 3: the heartbeat must not be blocked by slow operations).

Since D87, after a successful web-managed write, a worker thread unlocks the vault again and replaces the shared resolver's in-memory snapshot; model calls read memory only. The user explicitly chose to keep using the existing master key, not encrypt with the web login password, and not store plaintext web login credentials.

### 7.4 Resolution Order and Code Structure

- Resolution order: environment variable > `secrets.vault` > `.env`. Environment variables remain for temporary overrides and tests, each supplying one key; they no longer perform “unlocking,” so portability is not a concern.
- Encryption/decryption and file format live in `aureus/common/vault.py`, which handles files only and knows nothing about organs. The source chain lives in `aureus/organs/api_keys.py`.
- Add a `KeySource` interface (`get(name)`, `names()`) for three sources: environment variables, vault, and `.env`. `KeyResolver` queries them in order and takes the first nonempty value. Its public `get`, `secret_values`, and existing construction pattern remain unchanged, so adapters, `models.toml`, and existing tests need no changes.
- If the vault exists but cannot be opened, fail rather than falling back to `.env`; otherwise a lost master key could silently cause old plaintext values to be used. If the vault does not exist, skip that source.
- If `.env` still contains keys beginning with `AUREUS_KEY_` at startup, log a warning containing variable names only and recommend migration.

### 7.5 The `keys` Command

For 0.7a, use the standard-library `argparse` to provide a minimal entry point containing only the `keys` subcommand: `uv run python -m aureus keys <subcommand>` (otherwise keys cannot be entered before 0.10); merge it into the full command line in 0.10. Prompt for key values without echoing them; do not pass them as command-line arguments or put them in shell history.

- `set <name>`: enter a key; automatically create the master key and vault if no vault exists.
- `list`: list names only, never values.
- `remove <name>`: delete one key.
- `migrate`: move keys beginning with `AUREUS_KEY_` from `.env` into the vault. Do not overwrite an existing same-name key; repeated runs produce the same result. Do not print keys. **Do not delete `.env`**; the user decides whether to delete it (confirm before deleting data). No password is required.

### 7.6 Log Filtering

Closes a previous gap: log filtering currently receives only `Secrets.llm_api_key`, not `AUREUS_KEY_*`, so `AUREUS_KEY_STAIN` is not currently hidden from logs. New rule: pass all keys from every source to the logging module (each vault entry, plus `.env` and environment-variable entries beginning with `AUREUS_KEY_`) as well as the master key itself, whether or not `models.toml` references them. Startup order: unlock first, then configure logging; unlocking must not log. (Since D52, `Secrets.llm_api_key` and the entire `Secrets` class have been removed; all keys for log filtering come from `KeyResolver.all_secret_values()`.)

### 7.7 Export, Import, and Moving to Another Computer

- Exports never include `secrets.vault`, `secrets.key`, or `.env` (replacing the statement in §4 of [14-user-data.md](14-user-data.md) that users may choose to include `.env`). After import, re-enter keys with `keys set` or `keys migrate`.
- To move everything as-is, manually copy the entire data root with both files. It can be unlocked on the new computer without setup because all required material is in that directory.

### 7.8 Test Boundaries

Cover: master-key file missing, invalid, empty, or with surrounding whitespace/newlines; one-byte vault modification; newer `format_version`; empty vault; key without vault; original file intact after a failed mid-write; repeated `migrate`; key value with surrounding whitespace; no key or master key visible in logs (including tracebacks); export excludes all three files; `secrets.key` has mode 0600 on Unix-like systems. Use invented fake keys for every test.

### 7.9 Future Enhancement: Password Protection (Not Implemented; Reserved)

The `protection` field in `secrets.key` may later support `passphrase`: encrypt the master key using a password-derived key (scrypt), prompt for it at startup, and consult an environment variable only when unattended. The vault itself need not be re-encrypted; only the master key is rewrapped—“encrypt only the entry password.” System credential stores (keyring), hardware keys, key rotation, and remote key management are likewise out of scope for now.

### 7.10 New Dependency

`cryptography`. Before installation, verify the package spelling as described in §1.5 of [11-dev-guide.md](11-dev-guide.md). Only Fernet is used now; scrypt will be used if password protection is implemented.

### 7.11 Implementation (Step 0.7a, 2026-11-16)

- `aureus/common/vault.py`: master-key file and encrypted key vault (`SecretVault`), with writes staged to a temporary file and then replaced; `AureusPaths` adds `vault_file` and `master_key_file`.
- `aureus/organs/api_keys.py`: `KeySource` interface; `KeyResolver` resolves keys in order environment variable > vault > `.env`; vault unlocks once at startup and is held in memory, failing without fallback to `.env`; `all_secret_values()` collects keys and master key from all sources for log filtering; `warn_about_plaintext_keys()` warns by name only if `.env` still contains plaintext keys.
- `aureus/cli/` and `aureus/__main__.py`: minimal `keys` command. Invocation: `uv run python -m aureus --home <data root> keys set|list|remove|migrate`; `--home` may be a relative path and defaults to environment variable `AUREUS_HOME`.
- Optional prices (D37): `price_in` and `price_out` may be omitted and still pass validation; if no price is configured or the provider does not return usage, cost is `None` (unknown), not 0; same for `wasted_cost`.
- Tests cover most of §7.8. Two cases remain: “export excludes these three files” awaits implementation of the export command; the `secrets.key` mode-0600 test runs only on Unix-like systems and is skipped on Windows.
- Vault unlocking, logging setup, and plaintext-key warning are not yet connected to startup. Wire them into core startup in 0.10 in the §7.6 order: unlock, configure logging, then warn.

### 7.12 General Secrets and Web Management (D87, 2026-11-22)

- “Keys” is a standalone page in the left navigation, supporting passwords, API keys, and other values. It accepts a name, type, plaintext value, and current web login password. Names may be Chinese, up to 128 characters, with no control characters; duplicate names are rejected rather than overwritten. Values are limited to 4096 characters. API keys are trimmed; passwords and other values are preserved exactly, and other values support multiple lines.
- After save, only the id, name, and type are returned; there is no endpoint or button to view plaintext. Entries can be renamed or deleted; renaming does not change id, type, or value. The web UI clears secret-input fields on submit, close, or switching edit dialogs.
- The model-provider editor selects a vault API key by name but writes the stable id; it lists only API key types. Legacy environment-variable references remain editable, and renaming a legacy key preserves its compatibility name. CLI `migrate` checks that compatibility name and does not overwrite a renamed value with an old `.env` value.
- Explicit `api_key_ref` resolves only to a vault API key in memory; it does not fall back to environment variables, `.env`, or other key types. If a referenced key is deleted, the provider editor shows that the reference is deleted; subsequent calls fail locally without sending an empty authentication request. In-flight requests may finish normally.
- GET `/api/keys` returns `{vault,names,entries}`, where entries contain only `{id,name,kind}`. POST `/api/keys` creates; POST `/api/keys/rename` renames by id; POST `/api/keys/remove` deletes by id. Legacy PUT and delete-by-name endpoints remain. Writes still require a local request, valid login, a changed default password, and confirmation by entering the current password again (failures count toward rate limits).
- Add new plaintext to dynamic log filtering before writing; synchronize memory after successful writes. After deletion, keep the old value filtered until logging shuts down to protect in-flight requests. Startup filtering covers all types, not only API keys used by models. The master key remains filtered; a corrupt vault is neither bypassed nor overwritten.
- Do not implement a tool, permission, or autofill mechanism for Bots to obtain secrets. The existing export exclusion for key files remains; disclosure of the entire data directory still permits decryption (see §7.1).

## Organ Topology Diagram (D88)

The web page generates nodes from the program registry and existing organ configuration; clicking an organ allows editing model order and parameters. Registering an organ's calls, returns, and downstream responsibilities in `ORGAN_DEFINITIONS` in `aureus/organs/topology.py` adds its module and directed edges to the diagram. CORE represents core scheduling; edges routed through CORE indicate workflow dependencies. The layout is stored only in the current browser.
