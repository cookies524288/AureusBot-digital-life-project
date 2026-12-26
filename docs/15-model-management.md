# 15 · Model Management

> Added 2026-11-16 (D30). Design reference: MaiBot model configuration (`src/config/model_configs.py`, GPL-3.0; structure only, no code copied).

---

## 1. Goals

- Choose providers and models by configuration, then assign them to organs by name.
- Keep model settings, prices and key references in the model file. Keep key values in the encrypted vault.
- Match each request to the provider protocol and capabilities supported by the selected route (D24).

## 2. Three-Layer Structure

| Layer | Responsibility | Main fields |
|---|---|---|
| Provider `providers` | Where and how to make requests | `name`, `base_url`, `protocol`, `api_key_ref` / `api_key_env`, `timeout_seconds` (120-second default, D135), `first_token_timeout_seconds`, `max_retry` |
| Model `models` | A named model at a provider | `name`, `identifier`, `provider`, `kind`, `enabled`, `vision`, `price_in`, `price_out`, `price_cache_in`, `price_periods`, `temperature`, `max_tokens`, `context_window_tokens`, `reasoning_levels`, `web_search`, `extra_params` |
| Organ `organs` | Ordered bindings and task-specific overrides | `models` (names), `strategy` (`sequential` only), `max_tokens`, `temperature`, `reasoning_effort` |

### Model kinds and routes

Each model has one `kind` and one provider. The accepted protocols are `openai`, `openai_responses`, `anthropic` and `gemini`. The [configuration validator](../aureus/organs/model_config.py) checks references and computes local eligibility. The [runtime](../aureus/core/model_runtime.py) then selects the enabled, eligible models in each organ's binding list.

| Model kind | Organ | Local routing rule |
|---|---|---|
| `llm` (default) | `planner`, `replyer`, `judge`, `summarizer` and other text organs | All four protocols. Native `web_search` adds a tool only on `openai_responses`. |
| `llm` with `vision = true` | `vlm` | Image descriptions require vision. The Planner and Replyer can independently send selected images on a visual attempt and use text on a text-only attempt. |
| `embedding` | `text_embedding` | `openai`, `openai_responses` or `gemini`. The runtime derives `local_expression_embedding` from the first eligible OpenAI-compatible loopback route with zero or omitted base prices. |
| `image_embedding` | `image_embedding` | All four protocol labels pass the local filter. The adapter posts to an embeddings endpoint using the [image input format](#image-embedding-input-format-360a). The service must accept that format. |
| `transcription` | `voice` | `openai` or `openai_responses` with an OpenAI-compatible audio transcription API. The inbox route expects MP3 audio. |
| `reranker` | `reranker` | `openai` or `openai_responses` with an explicit HTTP(S) `base_url` including a host. Both sides of an existing binding must be reranker entries, even when disabled. |

`vision` is an LLM capability, off by default. Reading legacy `kind = "vision"` yields `kind = "llm"` and `vision = true` in memory. When the editor changes either setting, it writes the separate fields. [TOML editing](../aureus/web/config_files.py) · [Chat and speech](../aureus/organs/llm_organ.py) · [Embeddings](../aureus/organs/embedding_organ.py) · [Local endpoints](../aureus/organs/http_transport.py)

[GET /api/models](handbook/http.md#models) lists candidates for each organ in `eligible_models`, including compatible models the user has yet to bind. `config.organs` shows the saved bindings. When a model runtime is attached, `applied_organs` reports available organs and `applied_vision_organs` identifies visual Planner and Replyer routes. These are local checks. Credentials and remote capabilities require separate verification.

### Context windows and input budgets

Use the [model editor](handbook/frontend.md#model-diagnostics) to specify `context_window_tokens` for an LLM when a deployment has its own total window. Clearing that override restores offline detection. The installed LiteLLM catalog supplies an estimate for recognized identifiers. A catalog input size alone is a conservative estimate of the total window. Provider aliases and local deployments may differ. Aureus sends no discovery request to measure a window.

The effective output reservation uses the organ's `max_tokens` before the model's value, then checks the model's extra parameters. In the absence of a declared output cap the estimate reserves one eighth of the window, up to 4,096 tokens. The same assembled planning request can reach multiple models. Use the smallest net allowance across eligible routes for the organ, preserving D59 order. A route without window metadata contributes a 12,000-token automatic target and no new hard ceiling.

In the heartbeat settings, `planner_context_max_tokens` defaults to zero for automatic sizing. Existing explicit targets remain manual. Positive values tune the whole request, including instructions, history, tool definitions and attachments. The file-only `planner_input_limit_tokens` still imposes a net input ceiling. A soft target can be exceeded to keep required input, the rolling summary and recent selections. Model settings follow existing hot reload. Heartbeat settings take effect after restart. See [D488–D489](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/adaptive-planner-context.md).

### Interaction context fitting

[3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md#5-fitting-and-evidence) revises the order of dynamic material while keeping D434's stable system prefix, speaker suffix, tool schemas and provider cache markers. Assemble optional sections by role. Include the final page, chosen media, brief, template overrides, native history and tools when estimating each request. Re-evaluate source references after fitting. A duplicate pointer is valid only if its destination survives or the role can read the indicated original.

Preserve the rolling summary, protected short-term groups, current question and legal targets through normal reduction. Mark any necessary fragments at the hard ceiling and reject explicitly if the required evidence cannot be supplied. A text-only route must retain the appropriate text handoff. The [monitor](02-architecture.md#shared-interaction-context) records the last attempted main Planner input, including which images were sent. Compare input estimates, stable prefix reuse and simulated calls on identical fixtures before and after the change. Only provider usage can establish real cache hits or charges.

### Timeouts, retries and model switching

If `timeout_seconds` is omitted for a provider, the default is 120 seconds (D135, replacing D132's 90 seconds); an explicit setting takes precedence. Conversation judgment uses the Planner request and shares its time limit. Older configurations may contain `[judge] timeout_seconds`. This setting no longer starts a separate deadline.

An ordinary streaming request waits at most `first_token_timeout_seconds` from request start until the first data chunk (D148). If omitted, it uses the lesser of 30 seconds and the provider's total timeout, so legacy configuration still loads even if its total timeout is only 5 seconds. An explicit value must be 0 (disable the first-token timeout) or 5–120 seconds, and a nonzero value must be strictly less than the total timeout. After the first token, the total request timeout still applies. Non-streaming requests use only the total timeout; manual benchmarks retain the existing 20-second streaming early-switch rule (D131, D135). A first-token timeout on an ordinary request records a real failure and follows existing retry/fallback rules; it does not send a partial reply or trigger the existing “empty stream to non-streaming” path.

For ordinary chat, vision and transcription calls through [LLMOrgan](../aureus/organs/llm_organ.py), `max_retry` is the number of retries beyond the initial request (D379). The default is 2. With a value of 3, an HTTP 5xx, connection interruption, or timeout can result in up to one initial request plus three retries, with a one-second wait before each retry. Setting it to 0 disables transient-failure retries. HTTP 4xx responses (including 429) are not retried on the same route. [Embedding](../aureus/organs/embedding_organ.py) and [reranking](../aureus/organs/reranker_organ.py) use separate request loops with one attempt per route. Switching an empty stream to non-streaming is a separate protocol transition. Each actual request is recorded separately, and the per-round deadline and cancellation can still end retries early. D134 and D420 use the request time for each attempt's price period. Missing provider usage requires a token estimate even if a streaming test succeeds. A missing price or unknown usage leaves the estimated currency cost unknown.

`[circuit_breaker]` is a top-level section in `models.toml`, with defaults `enabled = true`, `failure_threshold = 3`, and `cooldown_seconds = 60`. Business organs share circuit-breaker state by model name (D346): if several organs reference the same model, they share its consecutive-failure count and cooldown; different models remain independent even when they use the same provider. A large-model call counts one success or failure based on the final result of the whole request group. Once failures reach the threshold, that model is skipped; after cooldown, only one probe request is allowed. Success clears the failure count; failure starts a new cooldown. A circuit-breaker skip logs its reason but creates no usage-ledger entry; a round consisting only of circuit-breaker skips does not count as a consecutive failure for the safety gateway. Other models, budgets, emergency stop, and permissions continue to apply. Manual benchmarks are not affected by this breaker. After a hot configuration switch, new organs use the new breaker state while in-flight old organs retain their old state.

`aureus.toml` `[heartbeat] thought_deadline_seconds` defaults to 180 seconds; 0 disables it and the enabled range is 30–900 seconds. During assembly and model hot switching, an enabled per-round deadline must exceed the effective first-token timeout of every provider with a nonzero first-token timeout. Timing starts when planning/reply generation begins and also includes scheduled revisits. On expiry, only that generation round is cancelled and “thinking timed out” is recorded; no fake delivery record is created, and previously queued segments are not cleared.

To switch a binding, change the ordered model names under the corresponding organ. For a new provider, select a vault entry in the editor or configure the [name-based lookup](#74-resolution-order-and-code-structure).

Reasoning levels (D173): models declare supported levels through `reasoning_levels`, and common levels are selected through `extra_params.reasoning_effort`. If an organ does not select a level, it inherits the model configuration. A specific organ-level selection must be available on every eligible bound LLM and overrides each model's reasoning setting. “Model default” sends no reasoning parameter; an organ explicitly selects this behavior with `reasoning_effort = "default"`. “Off” (`none`) sends the provider's disabling parameter. This is available only for verified provider endpoints and specific models, and is not equivalent to omitting the parameter. Offline request bodies for each protocol are documented in [3.80](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1cd3b7ca37a99e7628a9bd35a0c3a91fd4350cc6/docs/tasks/3.80-model-config.md#d173-%E5%8D%8F%E8%AE%AE%E4%B8%8E%E8%BF%81%E7%A7%BB%E5%A4%8D%E9%AA%8C).

Explicit levels and native reasoning parameters in legacy configuration are preserved. If legacy `thinking = true` has no reasoning parameter, it is read as `medium`; if only `thinking = false` is present, model default is used. Reading does not modify the file. The legacy switch is removed on the next actual model-configuration change and save; the existing TOML structure is retained.

## 3. Storage Locations

- `<data root>/config/models.toml` holds providers, models and organ bindings. Start from the [example](../config/models.example.toml). Supply authentication through either `api_key_ref` or `api_key_env`. Leave both absent for a provider requiring no key.
- `<data root>/secrets.vault` stores encrypted entries. Its master key is beside it in `secrets.key` (D36, D87). See [resolution order](#74-resolution-order-and-code-structure) and [transfer](#77-export-import-and-moving-to-another-computer).

## 4. Validation and Security

- Provider and model names must be unique within their respective lists. Unknown providers and newer configuration versions fail validation. The web editor allows built-in organs and preserves existing legacy organs. It rejects deleting an organ or adding an unregistered name. Clear its model list to unbind it. [Registry](../aureus/organs/topology.py) · [Editor checks](../aureus/web/config_api.py)
- Empty lists, missing model references, `enabled = false` and incompatible capabilities normally keep the saved bindings and produce warnings. Without an eligible route, a real call to that organ sends no request. Real startup requires `models.toml` and registered Planner and Replyer organs. Ordinary text organs may register with empty routes. Embedding, `vlm`, `voice` and `reranker` registration requires an eligible route. Fake startup supplies its own Planner and Replyer. [Startup](../aureus/core/runtime.py) · [Route registration](../aureus/core/model_runtime.py)
- `vision = true` and a positive `context_window_tokens` override are LLM-only. With a declared window, the model's `max_tokens` and each eligible organ's output override must be smaller. A reranker provider or binding mismatch fails validation. Reranker models reject declared reasoning levels, web search and overrides for `query`, `documents` or `top_n`.
- `extra_params` must encode as JSON within 8,192 UTF-8 bytes and respect `EXTRA_PARAMS_CORE_KEYS`. Optional prices estimate costs per million tokens. Up to 12 ordered, non-overlapping daily periods can override them. Budgets use token counts. [Validation rules](../aureus/organs/model_config.py)
- A route with a missing or mistyped key reference fails locally before dispatch. A chat organ can try its next eligible route. The editor reads current key availability separately in `key_status`. Keep plaintext out of logs and errors even when [log filtering](#76-log-filtering) is active. [Credential lookup](../aureus/organs/http_transport.py)

## 5. Existing Capabilities and Future Extensions

- [Model preference](../aureus/organs/interface.py) uses binding order (D59). Put preferred models first and cheaper models later. The normal tier starts with the first eligible route, savings with the second when available and low energy with the last. Listed prices are for estimates. They do not sort routes.
- Model and organ changes support hot reload (D86). Web key changes refresh the running resolver (D87). See [saving and activation](#saving-and-activation) for the restart and reconnect boundaries.
- The web model catalog fetches available models from configured API providers, supports manual refresh, and allows entering model identifiers directly.
- D470 separates address reachability from model inference. A saved model lists the capability checks and possible charges before a click starts dispatch. Each requested step goes through the running safety gateway and is recorded in usage. Pause between steps or retry failures individually. In-flight calls can still incur charges. Show the time to first token for chat and the response time for vectors. Real benchmarks stay disabled in fake-organ mode. See [Model diagnostics](handbook/frontend.md#model-diagnostics).
- [Capability probes](../aureus/organs/model_probe.py) follow `probe_capabilities`. For LLMs, test text, vision when declared, tools and declared reasoning levels. Other kinds use their own text, image, audio or ranking input.
- The Phase 3 [MaiBot migration](13-references-and-migration.md) concerns user data. Configure providers, model identifiers and credentials separately for Aureus.

### Saving and activation

The [console](../aureus/web/assemble.py) attaches the running model service and its shared key resolver. An offline editor can also mount the [configuration routes](../aureus/web/config_api.py) without these consumers. A write receipt describes the operation that just finished.

| Operation | Saved and running state | Receipt |
|---|---|---|
| Changed `PUT /api/models` with a live model runtime | Validate the submission, prepare the new organs and atomically write the validated file, then switch the bus on its event loop. New calls see the new routes. In-flight calls retain their old routes, including further attempts. The gateway and ledger stay in place. | `changed=true`, `restart_required=false` |
| Changed model save without a model runtime | Store the validated file for startup. The read response omits the applied organ lists. | `changed=true`, `restart_required=true` |
| Unchanged model submission | Skip preparation, write and activation. | `changed=false`, `restart_required=false` in both modes |
| Web key write | Refresh the attached resolver for subsequent lookups. Without a resolver, save for startup. | `restart_required` is true only without a resolver. An effective change to the running QQ token adds `qq_reconnect_required=true`. |
| `PUT /api/config` or restore defaults | The running memo store adopts a confirmed [capacity](handbook/frontend.md#authorization-and-reset) immediately. Other pending runtime fields take effect on restart. A single reset removes the override and returns the effective saved value. | `restart_required` is true only if a field changed by this operation still differs from its running value. `changed` is a list of paths for edits and bulk resets, a boolean for single resets. |

The [model editor](../frontend/aureus-console/src/routes/models/models-data.ts) submits `expected_config`. A stale snapshot returns HTTP 409 under the write lock. Changing a provider URL or key reference, adding a keyed provider or switching its protocol with a key requires a matching `Origin` in the signed-in session (D98). Model or cross-file validation errors return HTTP 422. Failure during validation, preparation or file replacement preserves the previous file and running routes. [Save tests](../tests/web/test_models_api.py) · [In-flight calls](../tests/core/test_model_runtime.py)

[Cross-file checks](../aureus/web/config_files.py) compare runtime edits and resets with saved models. Model edits must satisfy both saved and running heartbeat settings. A named `planner_subagent_organ` must be registered even when dispatch is disabled. The deadline check above also applies. [Paired configuration tests](../tests/web/test_config_pairs.py)

[GET /api/config](handbook/http.md#config) returns saved `config` and maps each differing editable path to its **running** value in `pending_runtime`. For example, saving `DEBUG` while `INFO` is active gives `{"log_level":"INFO"}`. Restoring the default `INFO` clears that entry and returns `restart_required=false`. [GET /api/overview](handbook/http.md#overview) can still report true for a different pending field or an earlier offline write. File-only fields such as `qq.endpoint` require a restart outside this comparison. [Runtime fields](handbook/config.md) · [Receipt handling](handbook/frontend.md#requests-and-caching)

For one resettable override, use `POST /api/config/restore-default`. Protected resets require the expected value and current password. For a batch, preview the ordinary or protected scope, then confirm the same scope and snapshot with the password. A stale preview returns HTTP 409. Changes to the `safety` and `web` sections require password confirmation. [Reset flow](handbook/frontend.md#authorization-and-reset)

Changing a web key leaves the current QQ socket open. Only a change to the effective value of the enabled channel's running `qq.token_key` adds the reconnect flag. The next handshake reads the new value. An unrelated key, the same value or a higher-priority environment override leaves the flag absent. Web removal or rename that would lose the only credential for the running or saved QQ configuration is rejected. [QQ connection](03-subsystems.md#qq-connection-and-account-checks) · [Handshake and rotation tests](../tests/web/test_qq_key_activation.py)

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

**Historical implementation notes.** The following inventory records step 0.7 on 2026-11-16. Follow the [current routing rules](#model-kinds-and-routes) and [activation sequence](#saving-and-activation) for today’s modules and callers.

- `model_config.py`: reads and validates the three configuration layers. Since D86, empty organs and references to missing models produce warnings; other errors are still rejected.
- `api_keys.py`: reads keys by environment-variable name, with environment variables taking precedence over `.env`.
- `llm_usage.py`: reads token usage from litellm responses and calculates costs using prices in `models.toml`, not litellm's built-in price table.
- `llm_adapter.py`: real organ `LLMOrgan`; tries models in the organ's configured order, proceeds to the next model on failure, and raises `OrganCallError` if all fail.
- Added `config/models.example.toml` to the repository; `.env.example` now uses variable names beginning with `AUREUS_KEY_`.

Tests use fake call functions only; they do not access the network or spend money. A real call requires the user to enter a key and give consent. Budget limits and the ledger are part of step 0.8, not this step.

---

## 7. Encrypted Key Storage (D36)

> D36 (2026-11-16) replaced the early password proposal with a random master key stored beside the encrypted vault. D87 added stable references and immediate refresh for web-managed changes.

### 7.1 What It Protects and What It Does Not

- The vault encrypts values, names and types. Legacy plaintext entries can still exist in `.env` until the user removes them.
- Anyone with the entire data root has both the ciphertext and its master key. Protect access to the directory. The [export rules](#77-export-import-and-moving-to-another-computer) exclude both files.

### 7.2 The Two Files

- `<data root>/secrets.key`: master key (also called the “entry password”), generated randomly by the program when the first key is entered; the user does not need to remember it. It is JSON with `format_version`, `protection` (currently only `none`, reserved for §7.9), and `key` (a random Fernet-format key).
- `<data root>/secrets.vault`: encrypted key vault with a JSON wrapper (`format_version` and Fernet token). v1 ciphertext is `{key name: key}`; D87's v2 is a list of typed records (`id/name/kind/value/legacy_name`), with names and types encrypted as well. Reading v1 does not modify the file; the first successful modification upgrades it to v2 without changing the master key. After upgrade, older software that understands only v1 cannot read it.
- Encryption uses Fernet from the `cryptography` library (with integrity verification); do not assemble a custom algorithm. A wrong master key or modified file fails decryption and never returns corrupted content.
- Writes go to a temporary file and then replace the target, so a mid-write crash does not leave a partial file. On Unix-like systems, `secrets.key` is set to mode 0600. Windows does not tighten permissions separately; it relies on access control on the data root (D52: do not put the data root in a shared location readable by other accounts).
- Before modifying the vault (`set`, `remove`), acquire a file lock on `secrets.vault.lock` in the same directory, so simultaneous `keys` commands do not lose an update. If the lock is not acquired after 10 seconds, report an error rather than writing without it. Reads do not lock (D52).
- Vault without key (or with invalid key contents): refuse to read and explain why; do not regenerate automatically or fall back to `.env`. The user decides whether to recover the file or delete it and re-enter the keys. Key without vault: treat as no vault yet. If `format_version` is newer than the software, refuse to read (also D28).
- A lost master key cannot be recovered; there is no backdoor. The user can request replacement keys from providers.

### 7.3 Unlocking at Startup

The [core](../aureus/core/runtime.py) loads the vault into the shared resolver at startup. A web write refreshes that snapshot in a worker thread when the resolver is attached. Model requests read credentials from memory. The resolver keeps its startup snapshot of `.env`. Restart the running process after CLI or direct file edits. See [saving and activation](#saving-and-activation) for the QQ handshake and offline cases.

### 7.4 Resolution Order and Code Structure

- `api_key_ref` selects a vault API key by stable ID. The editor displays its name. A rename keeps the ID. A deleted entry or an entry of another type fails lookup even if the environment contains a matching name.
- `api_key_env` and `qq.token_key` use an `AUREUS_KEY_` name. The resolver takes the first nonempty value from the process environment, a vault API key's name or legacy alias, then the startup `.env` snapshot. A provider accepts at most one of `api_key_ref` and `api_key_env`.
- An absent vault contributes no entries. A vault that fails to unlock stops initialization. The key listing reports `vault="unreadable"` on a read failure. [Resolver](../aureus/organs/api_keys.py) · [Vault](../aureus/common/vault.py) · [Web service](../aureus/web/config_files.py)

### 7.5 The `keys` Command

Run `uv run python -m aureus --home <data root> keys <subcommand>` for the target data root. Enter secret values at the hidden prompt. Changes made by another process require a restart to refresh the running resolver. [CLI implementation](../aureus/cli/keys_command.py)

- `set <name>` creates or updates a named API key. Names must match `AUREUS_KEY_[A-Z0-9_]+`. The first write creates the vault and any missing master key.
- `list` prints names only.
- `remove <name>` removes a named entry.
- `migrate` copies eligible `AUREUS_KEY_` entries from `.env`, preserving existing values and aliases. The user controls removal of the plaintext file.

### 7.6 Log Filtering

At startup the [core](../aureus/core/runtime.py) passes `KeyResolver.all_secret_values()` to [log filtering](../aureus/common/logging_setup.py), then warns about legacy plaintext keys by name. The filter includes the master key and all vault entry types. Web writes add values before saving, and old values stay filtered until logging shuts down to cover in-flight requests. Filtering matches known plaintext. Keep credentials out of log arguments and error messages.

### 7.7 Export, Import, and Moving to Another Computer

- The [export selection](../aureus/core/portability.py) includes `config/models.toml` when present and excludes `secrets.vault`, `secrets.key` and `.env`. After [import](14-user-data.md), restore named credentials at the destination. If a provider uses `api_key_ref` and you create a replacement key, select the new entry in the provider editor to save its new ID.
- To move everything as-is, manually copy the entire data root with both files. It can be unlocked on the new computer without setup because all required material is in that directory.

### 7.8 Test Boundaries

Cover: master-key file missing, invalid, empty, or with surrounding whitespace/newlines; one-byte vault modification; newer `format_version`; empty vault; key without vault; original file intact after a failed mid-write; repeated `migrate`; key value with surrounding whitespace; no key or master key visible in logs (including tracebacks); export excludes all three files; `secrets.key` has mode 0600 on Unix-like systems. Use invented fake keys for every test.

### 7.9 Future Enhancement: Password Protection (Not Implemented; Reserved)

The `protection` field in `secrets.key` may later support `passphrase`: encrypt the master key using a password-derived key (scrypt), prompt for it at startup, and consult an environment variable only when unattended. The vault itself need not be re-encrypted; only the master key is rewrapped—“encrypt only the entry password.” System credential stores (keyring), hardware keys, key rotation, and remote key management are likewise out of scope for now.

### 7.10 New Dependency

`cryptography`. Before installation, verify the package spelling as described in §1.5 of [11-dev-guide.md](11-dev-guide.md). Only Fernet is used now; scrypt will be used if password protection is implemented.

### 7.11 Implementation (Step 0.7a, 2026-11-16)

**Historical snapshot.** The following list records step 0.7a before startup integration and export. See [current startup](#73-unlocking-at-startup) and [transfer](#77-export-import-and-moving-to-another-computer) for their implemented behavior.

- `aureus/common/vault.py`: master-key file and encrypted key vault (`SecretVault`), with writes staged to a temporary file and then replaced. `AureusPaths` adds `vault_file` and `master_key_file`.
- `aureus/organs/api_keys.py`: `KeySource` interface; `KeyResolver` resolves keys in order environment variable > vault > `.env`; vault unlocks once at startup and is held in memory, failing without fallback to `.env`; `all_secret_values()` collects keys and master key from all sources for log filtering; `warn_about_plaintext_keys()` warns by name only if `.env` still contains plaintext keys.
- `aureus/cli/` and `aureus/__main__.py`: minimal `keys` command. Invocation: `uv run python -m aureus --home <data root> keys set|list|remove|migrate`; `--home` may be a relative path and defaults to environment variable `AUREUS_HOME`.
- Optional prices (D37): `price_in` and `price_out` may be omitted and still pass validation; if no price is configured or the provider does not return usage, cost is `None` (unknown), not 0; same for `wasted_cost`.
- Tests cover most of §7.8. Two cases remain: “export excludes these three files” awaits implementation of the export command; the `secrets.key` mode-0600 test runs only on Unix-like systems and is skipped on Windows.
- Vault unlocking, logging setup, and plaintext-key warning are not yet connected to startup. Wire them into core startup in 0.10 in the §7.6 order: unlock, configure logging, then warn.

### 7.12 General Secrets and Web Management (D87, 2026-11-22)

- The [Keys page](../frontend/aureus-console/src/routes/keys/index.tsx) manages passwords, API keys and other values. Names allow up to 128 characters and exclude control characters. New entries require a unique name. Values allow up to 4,096 characters. API keys are trimmed. Other types preserve whitespace.
- [GET /api/keys](handbook/http.md#keys) returns `vault`, `names` and `entries`. Each entry contains only `id`, `name` and `kind`. `POST /api/keys` creates an entry and returns the new ID with its [write receipt](#saving-and-activation). `POST /api/keys/update` replaces a value by ID. `POST /api/keys/rename` changes the display name. `POST /api/keys/remove` accepts an ID or a legacy name. Legacy `PUT /api/keys` creates or updates a named API key.
- Writes require a loopback client, a signed-in session with the default password changed and current-password confirmation. Failed confirmations count toward the login limit. The [routes](../aureus/web/config_api.py) check the direct client address. [Vault tests](../tests/web/test_vault_api.py) · [Access tests](../tests/web/test_keys_api.py)

## Organ Topology Diagram (D88)

The web page generates nodes from the program registry and existing organ configuration; clicking an organ allows editing model order and parameters. Registering an organ's calls, returns, and downstream responsibilities in `ORGAN_DEFINITIONS` in `aureus/organs/topology.py` adds its module and directed edges to the diagram. CORE represents core scheduling; edges routed through CORE indicate workflow dependencies. The layout is stored only in the current browser.
