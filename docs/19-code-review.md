# 19 · Phase 0 Code Review Record

**Historical review.** Sections 1–6 and 9 describe the Phase 0 review and its limits. Sections 7–8 record fixes and decisions, including D52. Section 10 records a later 3.66 follow-up. For current checks and acceptance use the [developer guide](11-dev-guide.md) and [roadmap](08-roadmap.md).

> Review date: 2026-11-18
> Review scope: all Phase 0 code (`aureus/`, `scripts/check.py`), key tests, and commitments in design documents
> Review method: **read-only** line-by-line review + 5 reproducible verification experiments; **no code was modified in this review**
> Test baseline: `uv run python -m pytest -q` → 629 passed, 1 skipped (20.6 seconds)
> Follow-up fixes: Section 7; design decisions: Section 8.

---

## 1. Executive Summary

Overall code quality is higher than that of typical AI-generated projects: clear layering, complete type annotations, comments explain “why,” and the test count is genuine.
However, there are **3 issues that can invalidate security commitments**; 2 were reproduced with scripts, not merely hypothesized:

| ID | Issue | Severity | Status |
|---|---|---|---|
| S1 | Concurrent calls can bypass the monthly token “hard limit” | Critical | Reproduced (limit 100, actual usage 290) |
| S2 | A provider usage field of `None` is recorded as 0 and marked “known” | Critical | Reproduced |
| S3 | `INSERT OR REPLACE` bypasses the “database layer prohibits updates and deletes” rule | Critical | Reproduced |

There are also 5 high-priority issues (imports have no size limits, multi-file import is not atomic, usage is not recorded on cancellation, successful internal litellm retries are omitted from the ledger, and the master key is stored in plaintext with a read-modify-write race), plus 8 medium-priority issues and 7 quality issues.

**In one sentence**: the direction of the security mechanisms is sound, but **boundaries and concurrency** are the weakest points—classic shortcomings of AI-generated code.

---

## 2. Critical Issues

### S1. Concurrent Calls Can Bypass the Monthly Budget “Hard Limit”

- **Location**: `aureus/safety/gateway.py:93` (comment), `:124` (read ledger), `:133` (compare limit), `:150` (record usage)
- **Code facts**:

```python
# gateway.py:93
# There is no await between here and the organ call, so concurrent calls cannot both pass the check above and go unrecorded.

# gateway.py:124-134
used = self._ledger.tokens_used_in_month(self._clock.now())
limit = self._config.monthly_token_limit
if limit is not None and used >= limit:
    raise BudgetExceededError(...)
```

An `await self._bus.send(request)` separates the check (line 124) from the ledger write (line 150). During that time, another call reads the same “used” value, so both pass the check and send requests, then both get recorded—**the ledger is complete, but spending has exceeded the limit**.

- **Reproduced**: limit 100, first record 90 tokens, then concurrently start two calls consuming 100 tokens each. Both returned successfully; the ledger totaled **290 tokens**, exceeding the limit by 190.
- **Impact**: `monthly_token_limit` is currently `None` (unlimited) on this machine, but a user setting the documented limit would expect calls to stop at the limit; they do not.
- **AI failure mode**: concurrency blind spot + a comment confusing “not missing records” with “not overspending.”
- **Confidence**: certain (reproduced).
- **Fix direction**: **reserve** quota based on `max_tokens` before the call, then settle actual usage and release the difference; or ensure there is no `await` between “check” and “reserve.” See task F1.

### S2. `None` Usage Fields Are Recorded as 0 and Marked “Known”

- **Location**: `aureus/organs/llm_usage.py:44-52` (`extract_usage`), `:30-32` (`_as_count`); `aureus/organs/llm_adapter.py:307` (`nothing_used`), `:317` (cost)
- **Code facts**:

```python
# llm_usage.py:44-52
usage = getattr(response, "usage", None)
if usage is None:
    return TokenUsage(known=False)      # Only a completely missing usage object is considered unknown
prompt = _as_count(getattr(usage, "prompt_tokens", 0))
completion = _as_count(getattr(usage, "completion_tokens", 0))
```

```python
# llm_usage.py:30-32
def _as_count(value: object) -> int:
    # Provider fields may be missing, None, or negative: treat all as 0
    return value if isinstance(value, int) and value > 0 else 0
```

If a provider returns `usage = {"prompt_tokens": None, "completion_tokens": None}`, all three counts become 0 while `known` remains `True`. Thus **conservative estimation is skipped**, the budget is charged 0, and the cost is 0 (`nothing_used` → `cost=0.0`). The request did cost money.

Also: `_as_count(12.0)` returns 0 (reproduced); usage returned as floating-point by some providers is silently discarded.

- **AI failure mode**: missed edge case + a comment claiming “bad data cannot pollute the ledger” when the actual effect is “bad data becomes free.”
- **Confidence**: certain (reproduced).
- **Fix direction**: if the `usage` object exists but fields are missing, all `None`, or not integers, treat it as `known=False` and use conservative estimation. See task F2.

### S3. `INSERT OR REPLACE` Bypasses the Immutability Rule

- **Location**: `aureus/safety/ledger.py:128-141`, `aureus/timeline/database.py:117-132`; violated commitment in `docs/06-safety.md:142`
- **Code facts**: only `BEFORE UPDATE` and `BEFORE DELETE` triggers were created:

```sql
CREATE TRIGGER IF NOT EXISTS no_update_ledger
BEFORE UPDATE ON ledger BEGIN
    SELECT RAISE(ABORT, 'Ledger records are immutable: UPDATE is not allowed');
END
```

SQLite `INSERT OR REPLACE` deletes a conflicting row before inserting a replacement, and **REPLACE does not fire DELETE triggers under the default configuration** (it does only when `recursive_triggers` is enabled). Ordinary SQL can therefore modify an audit record.

- **Reproduced**: `UPDATE` / `DELETE` were correctly blocked (error `no`); `INSERT OR REPLACE` replaced the original row with a new value.
- **AI failure mode**: documentation and implementation disagree + false assumption that “adding triggers makes it immutable.”
- **Confidence**: certain (reproduced).
- **Fix direction**: add a `BEFORE INSERT` trigger rejecting an existing primary key; also revise document 06 to state this accurately. See task F3.

---

## 3. High-Priority Issues

### H1. Import Bundles Have No Size / Entry Limits; In-Bundle Manifest Is Not Tamper-Proof

- **Location**: `aureus/core/portability.py:185-234`
- **Facts**:
  1. The manifest is in the same zip; someone modifying the bundle can also change the manifest and SHA-256. It detects **transmission corruption**, not **trusted origin**. The current error says “the bundle may be damaged or modified,” and the latter phrase creates a false sense of security.
  2. Validation accepts the size declared in the manifest (`getinfo(name).file_size != size`) and then reads the entire file into memory with `bundle.read(name)`—**there are no per-file, total-size, or entry-count limits**. A malicious zip can declare a 5 GB `data/aureus.db` and exhaust memory (zip bomb).
- **AI failure mode**: confusing a checksum with authentication + missing resource limits.
- **Confidence**: certain (code facts); no zip bomb was actually constructed.
- **Fix direction**: add per-file / total-size / entry-count limits; change the error text to “used to detect corruption, not to verify origin.” See task F4.

### H2. Multi-File Import Is Not Atomic

- **Location**: `aureus/core/portability.py:237-270`
- **Facts**: files are first written to a staging directory `data/.import-*/` (correct), but the final step does **one `replace` at a time**:

```python
for name in files:
    destination = paths.home / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    (staging / name).replace(destination)
```

Power loss or a locked file on the third item leaves the first two in place, producing a “mixed old and new” state that is harder to diagnose than a wholly failed import.
The backup name has only second-level precision (`before-import-%Y%m%d-%H%M%S.zip`), so two `--force` imports in the same second overwrite the earlier backup.
- **Confidence**: certain.
- **Fix direction**: rename all existing files to `.bak`, replace everything, then delete backups; roll back on failure; add milliseconds or a sequence number to backup names. See task F4.

### H3. Cancelled Organ Calls Are Not Recorded in Usage

- **Location**: `aureus/heartbeat/main_loop.py:508-544` (cancellation during shutdown), `aureus/safety/gateway.py:94-108` (recorded only on return / exception)
- **Facts**: `_record_abandoned` itself says “tokens possibly consumed by this call are not recorded.” This is an intentional trade-off (first ensure shutdown works), but repeated Ctrl+C or shutdown timeouts can make the budget stay too low. Combined with S1, actual spend may significantly exceed the ledger.
- **Confidence**: certain (behavior is certain; impact depends on usage).
- **Fix direction**: at minimum, show “N calls abandoned; cost unknown” in `aureus usage` so the ledger's incompleteness is visible. See task F5.

### H4. Successful Internal litellm Retries Probably Report Only the Final Attempt's Usage

- **Location**: `aureus/organs/llm_adapter.py:328-330` (`num_retries`), `:343-356` (failure path), `:357-367` (success path)
- **Facts**: the failure path estimates `1 + max_retry`, which is **conservative**; the success path reads only the final response's `usage`. If litellm retried internally, earlier billable attempts are absent from the ledger.
- **AI failure mode**: “if retries are invisible, charge the maximum” was only implemented on one path.
- **Confidence**: likely (no actual retry was constructed).
- **Fix direction**: disable litellm internal retries and retry in the organ layer (each attempt gets a `CallAttempt` record); or add worst-case usage on the success path too. See task F6.

### H5. Master Key Stored in Plaintext + Vault Read-Modify-Write Race

- **Location**: `aureus/common/vault.py:110-116` (plaintext master key JSON), `:35-51` (atomic-write comment), `:155-167` (`_save`)
- **Facts**:
  1. `secrets.key` contains the plaintext master key. This follows D36 (no passphrase), but the `_write_atomically` comment acknowledges that `mkstemp` permissions of 0600 **only apply on Unix-like systems**; Windows does not further restrict permissions and relies on the data-root ACL. If the data root is on a shared drive or under `C:\`, another local account could read both the master key and vault.
  2. `_save` is a read-modify-write operation; two concurrent `aureus keys set` processes can lose one update.
- **Confidence**: certain (platform difference) / likely (race).
- **Fix direction**: explicitly set ACLs on Windows (or protect the master key with DPAPI); lock `_save`. See task F7.

---

## 4. Medium-Priority Issues

| ID | Issue | Location | Description |
|---|---|---|---|
| M1 | Log redaction is an “exact-string denylist” | `aureus/common/logging_setup.py:95-105` | Blocks only known secret strings at startup; modified, URL-encoded, or strings assembled by third-party libraries can pass through. Direction is right, capability is overstated. |
| M2 | Synchronous SQLite writes in heartbeat | `aureus/heartbeat/main_loop.py:283-295`, `:369-379`, `:438-444` | Directly violates the project rule “no blocking operations in the heartbeat loop.” SQLite's default lock wait was measured at **5.5 seconds**, enough to overrun a 60-second tick. The document acknowledges “move to a thread if it stalls later,” which conflicts with the rule. |
| M3 | `_as_count` discards floats and accepts bool | `aureus/organs/llm_usage.py:30-32` | `12.0 → 0` (reproduced); `_estimate_usage` rejects bool, but this helper does not. |
| M4 | Timeline timestamps are not normalized to UTC | `aureus/timeline/database.py:164-183` | Stores raw `isoformat()`. All current clocks return UTC, so there is no current issue; future local-time inputs would break month comparisons by string. The ledger calls `ensure_aware` (`ledger.py:70-71`), so behavior is inconsistent. |
| M5 | User content is interpolated directly into dialogue lines | `aureus/heartbeat/context.py:123-126` | A user can send `\nYou: …` to forge a speaker line. Currently only the terminal has a trusted user; this becomes a real issue when the web interface arrives in Phase 1. |
| M6 | Lock-file message says “it can be deleted” | `aureus/identity/service.py:129-131` | `filelock` is advisory; deleting the file does not release the lock and may mislead the user. |
| M7 | `SnapshotsConfig` lacks `strict=True` | `aureus/common/config.py:102-108` | Inconsistent with three other config classes; `max_total_megabytes = "1024"` is silently coerced, contrary to the intent that “invalid safety settings should fail.” |
| M8 | Snapshot cleanup does not catch `stat()` exceptions | `aureus/core/snapshots.py:30-51` | Startup raises if a file is deleted or inaccessible; the comment says “failed deletion only warns,” but only `unlink` is covered. |

---

## 5. Low-Priority Issues (Quality and “AI Hallucination” Traces)

1. **Many states are not connected to real sources** (violates “nothing decorative”): `on_positive_social_interaction`, `on_social_rejection`, `on_error_or_failure`, `on_goal_achieved`, `consume_energy_for_*`, `generate_behavioral_constraints`, `priority_modifiers`, `risk_aversion`, `social_motivation`, `working_memory_items`, `planning_depth`, `energy_baseline`, `energy_recovery_rate_sleep` have no callers. `sleep_debt_hours` is always 0, yet accounts for **20% of allostatic-load weight** (`aureus/core/biomodel.py:371`).
2. **Comments disagree with implementation**: `fatigue_from_phase` says “1 = end (rest needed),” but `sin(π·1) = 0` (`biomodel.py:128-134`); melatonin / alertness claim a 0–2 range but are actually `[-0.6, 1.0]` and `[0.3, 0.9]` (`:77-88`); `_interpolate`'s wraparound branch is unreachable (`:90-111`); `reason` in `trigger_*` is ignored (`:377-399`).
3. `AllostasisModel.burnout_risk` returns English strings and an unsupported number like `days_until_collapse` (“days until collapse”) (`biomodel.py:669-706`); `emotion_label` / `mood_text` have no callers.
4. `Secrets.llm_api_key` is a legacy field, now used only for log redaction (`aureus/common/config.py:151`).
5. Handoff document says `aureus_home/config/model_config.toml`, while code reads `models.toml` (`aureus/common/paths.py:107`): either the document is stale or the local filename is wrong; confirm.
6. ~~README claimed planned AGPL-3.0 but repository had no `LICENSE`~~: the full AGPL-3.0 text was subsequently added and GitHub recognized it.
7. Hormone baselines `0.5/0.4` are hard-coded in `CognitiveObserver`, duplicating biomodel defaults (`aureus/core/cognitive_layer.py:125-128`, `:167-172`); changing one and not the other can cause silent drift.

---

## 6. Areas Confirmed to Be Sound

- **Exports exclude secrets**: `exportable_paths` is an explicit allowlist, excludes vault / key / `.env`, and skips symlinks and files outside the data root (`aureus/core/portability.py:60-78`).
- **Import path-traversal protection is in place**: rejects `..`, backslashes, drive letters / colons, absolute paths, paths outside the allowlist, and duplicate entries; validates before writing (`:172-182`, `:185-211`).
- **UPDATE / DELETE triggers work** (reproduced); CHECK constraints reject negative values.
- **Vault**: Fernet provides integrity checks; missing master key or tampered vault raises an error, **without falling back to plaintext `.env`** (`aureus/common/vault.py:180-195`, `aureus/organs/api_keys.py:83-86`).
- **Single-instance lock is acquired before startup**, and timeline / ledger are opened afterward (`aureus/core/runtime.py:104-121`).
- **litellm parameters are real**: `num_retries`, `api_base`, `openai/responses/` prefix, and `token_counter(model="")` were verified to exist (`llm_adapter.py:39-44`, `:324-342`).
- **Test baseline is genuine**: 629 passed / 1 skipped.

---

## 7. Fix Tasks (Suggested Order)

> Add focused tests for each fix; submit after `uv run python scripts/check.py` passes.
> Section 8 records the three design decisions involved in these tasks.

### F1. Concurrent Budget Overspend (S1) — Highest Priority

- Goal: concurrent calls must not exceed `monthly_token_limit` in actual usage (allow the bounded overshoot caused by the final call, and document it).
- Two approaches were proposed in review; D48 chose option B:
  - A: reserve quota in `_admit` based on `route.max_tokens` (or per-call configured limit), record it before the call; `_finish` settles actual usage and releases the difference.
  - B: add an `asyncio.Lock` to the gateway and serialize “read ledger → decide → record”; simple implementation, but only one organ call at a time (acceptable because Phase 0 heartbeat is serial).
- Acceptance: add a test with limit 100, an initial 90-token record, and two concurrent 100-token calls; assert “at most one succeeds” and final usage ≤ 100 + allowed amount; all existing 629 tests also pass.
- Files: `aureus/safety/gateway.py`, `aureus/safety/ledger.py` (possibly a new reservation table or in-memory ledger), `tests/safety/test_gateway.py`.

### F2. Determine Unknown Usage (S2 / M3)

- Goal: whenever reliable integer usage is unavailable, use conservative estimated accounting, never 0.
- Approach: if `usage` exists but all three fields are not positive integers, `extract_usage` returns `known=False`; make `_as_count` reject bool (for floats, choose rounding or unknown and document the choice).
- Acceptance: test `usage=None`, fields `None`, `12.0`, `True`, and negative values; assert `known=False` and estimate > 0; `aureus usage` shows “estimated.”
- Files: `aureus/organs/llm_usage.py`, `aureus/organs/llm_adapter.py`, `tests/organs/test_llm_usage.py`.

### F3. Immutability Semantics (S3)

- Goal: timeline and ledger cannot be modified through normal SQL paths.
- Approach: add a `BEFORE INSERT` trigger that raises `ABORT` if the primary key already exists; verify `INSERT OR REPLACE` is rejected. Update wording in `docs/06-safety.md:142` to say “triggers prevent ordinary rewrites; anyone who can directly modify the database file can still change it, so auditing relies on exported backups.”
- Acceptance: add a test asserting `INSERT OR REPLACE` with the same ID raises; existing append-only tests still pass.
- Files: `aureus/timeline/database.py`, `aureus/safety/ledger.py`, `tests/test_timeline.py`, `tests/safety/test_ledger.py`, `docs/06-safety.md`.

### F4. Harden Imports (H1 / H2)

- Goal: a malicious or damaged zip cannot exhaust memory or leave a partial dataset.
- Approach:
  1. Add constant limits for per-file size, total uncompressed size, and entry count; reject over-limit bundles immediately with a clear reason.
  2. Change error text to “used to detect corruption; origin cannot be verified, import only your own bundles.”
  3. Use a two-phase install: write all files to temporary names in the target directory, then replace all; roll back the list already replaced on failure.
  4. Add milliseconds or an increasing sequence number to backup filenames.
- Acceptance: reject a bundle declaring an over-limit size; simulate failure on the second file and assert the target directory is unchanged; two imports in the same second do not overwrite backups.
- Files: `aureus/core/portability.py`, `tests/core/test_export_import.py`, Section 4 of `docs/14-user-data.md`.

### F5. Make Ledger Incompleteness Visible (H3)

- Goal: users can see how many calls were not recorded.
- Approach: add a line to `aureus usage`: “N calls were abandoned/cancelled; cost unknown.” The source could be `organ_call_abandoned` timeline events filtered to the current month.
- Acceptance: after writing an abandoned event, assert usage output includes the notice.
- Files: `aureus/cli/inspect_commands.py`, `tests/cli/test_inspect_commands.py`.

### F6. Retries and Accounting (H4)

- Goal: every real request made during retries is recorded, or at least not omitted.
- Two approaches were proposed. Option 1: disable litellm `num_retries` and retry in the adapter under `provider.max_retry`, with a separate `CallAttempt` per request. Option 2: add estimated usage on the success path up to `max_retry`, marked `estimated=True`. D50 chose option 1.
- Acceptance: add a test where the first attempt fails and the second succeeds; ledger contains two records (one failed, one successful).
- Files: `aureus/organs/llm_adapter.py`, `tests/organs/test_llm_adapter.py`.

### F7. Key-File Permissions and Race (H5)

- Goal: on Windows, only the current user can read the master key; concurrent `keys set` calls do not lose data.
- Review suggested using `icacls` or `pywin32` on Windows to restrict key access to the current user, warn if permission changes fail, and lock `_save`. In D52 the maintainer confirmed using existing access control and adding a write lock.
- Acceptance: test two concurrent sets and verify both names are present; on Windows, assert ACLs (if skipped, document why).
- Files: `aureus/common/vault.py`, `tests/common/test_vault.py`, Section 7 of `docs/15-model-management.md`.

### F8. Heartbeat Blocking (M2)

- Goal: no heartbeat tick stalls on disk locks.
- Approach: move timeline / ledger writes to `asyncio.to_thread`, or set a short explicit SQLite `timeout` and handle lock conflict as a retryable failure (queue the write and retry next tick).
- Acceptance: simulate another connection holding a lock for a long time and assert an upper bound on actual heartbeat tick duration (fake clock / short timeout).
- Files: `aureus/heartbeat/main_loop.py`, `aureus/timeline/database.py`, `aureus/safety/ledger.py`.

### F9. Batch Medium- and Low-Priority Items (M1, M4–M8, Section 5)

- M1: describe log redaction accurately (“blocks known raw secret strings”), or add one-time post-startup handler filtering for third-party loggers.
- M4: add `ensure_aware(timestamp)` to `TimelineDatabase.append`, consistent with the ledger.
- M5: escape / prefix dialogue lines (e.g., replace newlines in user content with literal `\n`) to prevent forged speakers.
- M6: revise the lock-file message (deleting the file does not release the lock; advise checking the process).
- M7: add `strict=True` to `SnapshotsConfig`.
- M8: wrap `stat()` in `prune_snapshots` with `try/except OSError`.
- Section 5: remove or connect unused state under the “nothing decorative” principle; fix comments; translate `burnout_risk` to Chinese or remove it; decide whether to retain `llm_api_key`; confirm `models.toml` filename.

> **Completion status (2026-11-18)**: F1–F8 completed. For F9, M1 and M4–M8 completed with tests; Section 5 items 2 (comment/implementation mismatch), 5 (`model_config.toml` is an old local user file; code correctly reads `models.toml`, no change needed), and 7 (hormone baselines centralized as constants) completed.
> **Section 5 items 1, 3, and 4 completed per maintainer confirmation in D52 (2026-11-18)**: `Secrets.llm_api_key` and the entire `Secrets` class were removed; uncalled biological-model APIs and state were removed, and allostatic load was renormalized after removing sleep debt, with tests. During review, the team discussed whether to remove biological-model APIs without real sources (`on_*`, `consume_energy_for_*`, `burnout_risk`, `emotion_label`, `mood_text`, `circadian_factor_for_melatonin/alertness`, then called only by tests) and whether to keep `Secrets.llm_api_key`. Also found that `circadian_factor_for_alertness` actually peaks at midnight and reaches its minimum at noon, opposite its original “high in the morning” description; since no code used it, behavior was not changed, only the description.

---

## 8. Three Design Trade-Offs Raised by the Review

See subsequent decisions [D48 and D52](decisions-archive-d1-d200.md).

1. **How to handle budget overspend**:
   - A: allow a single-call overshoot (simple; semantics are “do not start new calls after reaching the limit”).
   - B: strict reservation (reliable, but introduces the concept of reserved quota and requires a table or in-memory structure).
2. **Should import bundles be treated as trusted sources?**
   - Import only your own bundles → downgrade the “authenticity” part of H1 to a documentation note.
   - Accept bundles from others → signatures are needed, or at least an explicit CLI warning.
3. **Should the master key require a passphrase?** (would change D36)
   - No: `secrets.key` and `secrets.vault` sit together, like “keeping the lock and key in the same drawer.”
   - Yes: require a passphrase at startup; command-line and resident-process workflows need additional design.

---

## 9. Method and Limitations

- Read every module under `aureus/` line by line, reviewed `scripts/check.py`, and checked key security, export/import, and key-management commitments in `docs/`.
- Ran 5 reproducible experiments: concurrent budget checks, bypass via `INSERT OR REPLACE`, usage-field parsing, existence of litellm parameters, and SQLite lock wait (measured 5.5 seconds).
- **Did not** call real models, fuzz, or perform penetration testing; most of 6 parallel review subtasks failed partway, so conclusions are based on this manual review.
- Items labeled “likely” are inferred from code and library behavior without constructing a real scenario; the rest are “certain” (including reproduced cases).
- This review **did not modify any code or tests**.

## 10. Follow-Up Record for the 3.66 Model Pipeline

The following observations apply to the 3.66 pipeline. The [current model guide](15-model-management.md) covers provider configuration and measurements.

- Continuing F6: the SDK does not retry; the adapter records actual requests according to existing rules (including streaming first-byte timeout, non-streaming deadline, and conservative estimates on cancellation). Circuit-breaker skips make no network request and are not written to the usage ledger; rounds that make no request cannot accrue consecutive failures in the safety gateway.
- A single-round timeout reuses `planning_interrupted` and records `reason=deadline`; it is not a reply or delivery failure event. Phase timing and real delivery confirmation use monotonic time and are not inferred from wall-clock log times. Previously queued messages must still be delivered; timeout handling must not clean up already generated content.
- Focused offline verification covers first-byte deadline extension, non-streaming total deadline, shared circuit breaking after three real failures for the same model, a half-open probe, hot configuration changes, single-round cancellation, and real receipt timing. It does not prove that real providers or real QQ replies are faster. See [Reply Pipeline Measurement](15-model-management.md) for re-verification steps.
