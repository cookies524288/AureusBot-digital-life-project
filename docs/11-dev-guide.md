# 11 · Developer Guide

> Notes for the development process. Read this before writing code or changing a design.

First check the relevant mechanisms and source entry points in the [Developer Handbook](handbook/README.md), then decide whether to add a dependency or create a component. When changing a shared contract, update the handbook and generated pages as well.

---

## Project Language (D409)

Follow the [project language rule](../AGENTS.md#project-language-d409). Use Chinese for conversations, progress updates, issues, pull requests, reviews, and commit messages. Write project documentation in English, including progress logs, handoffs, code comments, and docstrings. Keep the root `README.md` and user-facing UI text in Chinese.

## Three Primary Principles

| Principle | In one sentence |
|---|---|
| **Prefer mature open-source projects and code** | Check for existing solutions first; use a mature one rather than writing from scratch |
| **Keep the overall architecture clear at all times** | Directories correspond to subsystems, dependencies flow in one direction, and documentation changes come before code changes |
| **Keep code readable at all times** | Use clear names, short functions, complete types, and comments that explain “why” |

---

## 1. Prefer Mature Open-Source Projects and Code

### 1.1 Research Before Implementation

Before implementing a feature, search in this order:

1. Is it available in the **Python standard library**? For example, use `tomllib` to read TOML.
2. Is it available in a **mature third-party library**? For example, use `filelock` for file locks.
3. Is there a similar approach in a **mature open-source project**? For example, refer to MaiBot for human-like conversation. Learn from its approach and prefer porting code.
4. Write it ourselves only if none of the above is suitable.

**Exception:** Core parts of this project—body-signal calculations, feedback update rules, and attention strategies—are our own designs and must be implemented here. Still, research how others do it (papers and projects) before writing code.

### 1.2 How to Judge Maturity

| Consideration | Standard |
|---|---|
| Activity | Updated within the last few months; do not use archived or long-unmaintained projects |
| License | Compatible with ours; see §1.4 |
| Documentation and community | Good documentation, broad usage, and answers that can be found when problems arise |
| Platform support | Supports Windows |
| Dependencies | Does not bring in a large number of unrelated packages |

### 1.3 Three Ways to Use Code, Three Sets of Requirements

| Use | Meaning | Requirements |
|---|---|---|
| Dependency | Install with uv and preserve upstream source | Pin the version and wrap it in a replaceable interface. See [the technology stack](07-tech-stack.md) for the distinction between dependencies and ported code |
| Port | Copy and modify someone else's code | At the top of the file, state the source link, original license, and modifications; register it in the third-party inventory `THIRD_PARTY.md` (create it when porting for the first time) |
| Reference | Learn only from the approach and write our own code | State the reference in a comment or document |

### 1.4 License Quick Reference

There are no restrictions for private use. If the project is publicly released later, the overall project uses AGPL-3.0 (see D12). Therefore, incorporated material must be compatible:

| License | Usable? |
|---|---|
| MIT, BSD, Apache-2.0 | Yes |
| GPL-3.0, AGPL-3.0 | Yes |
| LGPL, MPL-2.0 | Generally yes; confirm before use |
| GPL-2.0-only | No; incompatible with GPL-3.0 and AGPL-3.0 |
| No license, or custom restrictive license | No |

### 1.5 Understand External Code Too

- Do not copy code you do not understand.
- Before installing a dependency, verify the package name spelling to avoid installing a malicious package with a lookalike name.
- Explain why each new dependency is needed.

---

## 2. Keep the Overall Architecture Clear at All Times

### 2.1 Directories Correspond to Subsystems

The [README](../README.md) names the subsystems. The tree also includes the entry points, integration packages and development assets that support them.

```text
AureusBot Project/
├── aureus/                 Python package
│   ├── core/               Runtime assembly, startup and shutdown
│   ├── common/             Clock, configuration, logging and shared utilities
│   ├── cli/                CLI commands, desktop launch, host and worker entry points
│   ├── host/               Public static assets, reverse proxy and worker supervision
│   ├── web/                Console routes, application assembly and static package
│   ├── background/         Background jobs and read models
│   ├── identity/           Identity and persona history
│   ├── body/               Bodily signals
│   ├── hormones/           Hormones
│   ├── mood/               Mood
│   ├── timeline/           Timeline
│   ├── memory/             Memory
│   ├── people/             People
│   ├── heartbeat/          Heartbeat
│   ├── attention/          Attention
│   ├── agenda/             Agenda and memos
│   ├── organs/             Organs
│   ├── actions/            Actions
│   ├── feedback/           Feedback
│   ├── channels/           Channel adapters including terminal.py, web.py and qq.py
│   ├── safety/             Safety and usage accounting
│   ├── skills/             Skills
│   ├── plugins/            Plugin runtime
│   ├── builtin_plugins/    Bundled plugins
│   ├── monitor/            Standalone read-only Monitor (D64)
│   ├── lab/                Lab (D82)
│   └── tools/migrate/      External data inventory and migration (document 13)
├── frontend/
│   ├── aureus-console/     Console source and frontend tests
│   └── maibot-learning/    Learning workbench
├── migrations/             Alembic database revisions
├── assets/                 Project assets
├── tests/                  Python tests and integration fixtures
├── scripts/                Development, build and verification tools
├── config/                 Configuration templates
├── aureus_home/            Default source data root, ignored by Git
└── docs/                   Design documents and developer handbook
```

Create a directory only when implementing that subsystem; do not create empty directories in advance.

### 2.2 Dependencies Flow in One Direction

The eleven [import-linter contracts](../pyproject.toml) enforce specific forbidden paths. Run `uv run --no-sync lint-imports`. Inspect each contract's source list when adding a package. Review public symbol use and write ownership separately under [D504](10-decisions.md#d504--document-supported-imports-and-review-bound-functions-2026-12-23).

| Boundary | Allowed use and enforcement |
|---|---|
| Common, Organs, Actions | Common stays independent. Safety wraps Organs and records to Timeline. Organs cannot depend on Safety or Timeline. Actions return material and cannot depend on Heartbeat, Organs or Timeline. |
| Channels and Heartbeat | Channel adapters consume Heartbeat perception and inbox interfaces. The reverse path fails import-linter. Core builds Heartbeat. Its only reverse import uses the cognitive pair from `aureus.core`. Keep assembly in `aureus.core.runtime`. |
| Web, Monitor, Lab | Separate contracts keep the listed source packages independent of these entry points. The standalone monitor observes state. Console commands use authorized owner interfaces, including [memos](handbook/backend.md#state-ownership-and-imports). |
| Host, Plugins, Memory, Tools | Each has a separate forbidden list. Host serves assets, supervises the worker and proxies traffic. Plugins use host capabilities. Memory has no dependency on Heartbeat, Agenda, People or Organs. Tools call the supported owner APIs for their job. |

Use a package export or an explicit supported submodule such as `aureus.agenda.memos`. Consult the [caller and owner register](tasks/evidence/round12-dependencies.md) for the reviewed baseline and the [handbook](handbook/README.md) for subsequent additions. Record new paths, consumers and failure behavior in the owner's handbook entry and index. An existing named import supports that use only. Review new consumers, private symbols, wildcard imports, dynamic loading and re-exports explicitly. Preserve supported callers during migration and test the replacement before retiring an alias.

D312 checks 900 lines per file, 40 directly defined methods per class and 12 arguments per function. Use `uv run --no-sync python scripts/check_backend_guardrails.py --report-bindings` to review imported functions assigned in class bodies alongside direct definitions. Check both declaration and definition for each alias. Dynamic assignment, runtime branches and wildcard imports require manual inspection. The report adds no blocking threshold.

### 2.3 Each Piece of Data Has One Owner

Each database table belongs to one subsystem. Other subsystems that need to write to it must call that subsystem's interface. For example, all subsystems append records through the timeline interface; none inserts directly into a timeline table.

### 2.4 Change Documentation Before Code

- Before changing subsystem boundaries, data flow, or adding a subsystem, document it in `docs`, record it in [10-decisions.md](10-decisions.md), and only then write code.
- If code and documentation disagree, first discuss which is correct, then update both together.

### 2.5 Do Not Design for “Maybe We Will Need This Later”

- Start with the simplest working version.
- Consider a general abstraction only after the same thing appears a second or third time.
- Exception: experimental capabilities for Part One (clock, fake organs, switches) are required from Phase 0; see §6 of [12-kernel.md](12-kernel.md).

### 2.6 Perform an Architecture Review at the End of Each Phase

- [ ] Do directories still correspond one-to-one with subsystems?
- [ ] Does import-linter pass completely?
- [ ] Is any subsystem secretly reading or writing another subsystem's data?
- [ ] Are any organs writing state directly?
- [ ] Does the documentation match the code?
- [ ] Is anything written outside the data root? Is any data growing without a limit? (See §6 of document 14 and D38.)

---

### 2.7 Console Frontend Style Boundaries (D310)

- All platform settings pages must reuse the [console settings template](handbook/frontend.md#platform-settings-template) (D491). Supply platform-specific sections and actions through the shared layout. Reuse existing icons and controls. Reject independent headers, navigation, save bars, field grids and responsive rules in review.
- Define design variables in `frontend/aureus-console/src/ui/tokens.css` and surface-material slots in `surfaces.css`. Shared components use these slots; routes reuse components or public class names from `src/ui/`.
- Route CSS handles layout and responsive behavior. For new colors, first choose a semantic variable or material slot. For new motion, use presets in `src/ui/motion/` and verify behavior when the system's reduced-motion preference is enabled.
- Styles for dropdown arrows, popup backgrounds, raised buttons, and internal component nodes belong in shared components. Shared components may depend on utility libraries, but must not import business routes, the plugin layer, or `Shell.tsx`.
- Run `npm run check` in `frontend/aureus-console` for type checking, style and dependency-boundary checks, and frontend unit tests. Any gate exception must identify the exact file, rule, and reason.

### 2.8 Console Release Package (D312)

- Commit frontend source and tests during development. For device acceptance or release, run `uv run --no-sync python scripts/build_console.py` with no arguments. It checks the frontend, builds in staging, writes compressed assets and a manifest, verifies the result and replaces `aureus/web/static/console/`. Commit the regenerated package separately.
- Use `--verify-only` for internal consistency and `--check` for an independent rebuild comparison. Both preserve the existing package. See [Console verification](#38-use-the-tools) for manifest requirements. [Build script](../scripts/build_console.py)
- Web assembly receives dependencies via `WebAppContext`, grouped by core infrastructure, storage, services, and feature switches. Add new dependencies to the appropriate group; route registration must continue to declare its dependencies explicitly.

## 3. Keep Code Readable at All Times

### 3.1 Names

- Use complete English words consistent with the [glossary](09-glossary.md): write `energy`, not `e` or `eng`.
- Start function names with verbs: `compute_energy()`, `append_event()`.
- Start Boolean names with `is_` or `has_`: `is_asleep`, `has_budget`.
- Write constants in uppercase: `DAILY_RESET_HOUR`.

### 3.2 Keep Things Small

- A function should do one thing. Consider splitting it when it exceeds roughly 50 lines.
- A file should contain one kind of thing. Consider splitting it when it exceeds roughly 400 lines.

### 3.3 Complete Type Annotations

Annotate all function parameters and return values. Python does not require this, but pyright can detect type errors before runtime, and readers can immediately see what to pass and what will be returned.

### 3.4 Writing Comments

**Write:**

- **At the top of each file:** which subsystem it belongs to and what it does.
- **For each public function and class:** a docstring describing behavior, parameters, return value, and possible errors.
- **“Why”:** why a formula, threshold, or approach is used. Cite the design principle or decision where relevant, such as “see D6” or “see §4 of 04-body-signals.md.”
- **For ported code:** the source, original license, and modifications.

**Do not write:**

- Comments that merely repeat the code, such as `i += 1  # increment i`.
- Outdated comments. Update them when changing code; a comment that disagrees with code is worse than no comment.

**Language:** write comments, docstrings, and variable and function names in English.

### 3.5 Example

```python
def compute_energy(today_budget: Decimal, today_spent: Decimal) -> float:
    """Calculate energy as today's remaining budget divided by today's budget.

    See §4 of docs/04-body-signals.md for the rule.

    Args:
        today_budget: Today's budget, in currency units.
        today_spent: Amount spent today, in currency units.

    Returns:
        An energy value between 0.0 and 1.0.
    """
    if today_budget <= 0:
        # If the budget is zero (for example, the monthly budget is spent),
        # treat energy as zero rather than raising a division error.
        # This corresponds to the “overdraft protection” tier.
        return 0.0
    # Use Decimal rather than float for money: float rounding errors can skew the ledger over time.
    remaining = max(today_budget - today_spent, Decimal("0"))
    return float(remaining / today_budget)
```

### 3.6 No “Magic Numbers”

Do not put thresholds, intervals, ratios, and similar numbers directly in code. Put them in configuration or define named constants, and document their meaning and source:

```python
# Hour when the daily budget is recalculated (“sleep restores energy”); see §4 of 04-body-signals.md.
DAILY_RESET_HOUR = 4
```

### 3.7 On Errors: Expose Problems and Fail Safely

- Do not swallow errors with `except Exception: pass`.
- On an error, do three things: log it, record it on the timeline so the “stress” signal can observe it, and choose the safe behavior.
- Do not invent defaults to hide problems. For example, if budget data cannot be read, do not assume “there is money”; treat it as “no money.”

### 3.8 Use the Tools

| Tool | Purpose |
|---|---|
| ruff | Consistent formatting and common-error detection |
| pyright | Type checking |
| import-linter | Architecture rules |
| pytest | Testing |

Repository-wide type checking covers the experiment and monitoring modules. In a candidate copy, first run `uv sync --locked --all-extras` and `uv pip check`; add `--offline` if the complete cache is available. Then use `uv run --no-sync` to retain that environment. Installing only default development dependencies omits imports such as matplotlib, pandas, and streamlit. The unified check validates core documentation, backend structure, API snapshots, and the developer handbook before formatting, code style, types, architecture, and tests. Drift in generated handbook pages or broken handbook links causes failure. For a complete release, use `uv run --no-sync python scripts/check.py --all --release`; do not treat the default daily suite as complete acceptance (D174, D381).

**Candidate isolation (D388):** Do not copy a `.venv` from another directory. Editable installs retain absolute source paths; being able to import the current package with `python -m pytest` from the repository root does not mean scripts under `scripts/` can find it when run directly. `--all --release` checks the source path resolved by `find_spec("aureus")` and fails early if installed incorrectly; this does not establish that script environments outside the candidate are clean. On failure, inspect `PYTHONPATH`, `UV_PROJECT_ENVIRONMENT`, and the current candidate path. Install from the lock file in a new candidate copy; do not temporarily insert a path into the import search order. During repair, prioritize the failing test and affected slice, and preserve the original failure result.

| Command | Scope |
|---|---|
| `uv run --no-sync python scripts/check.py` / `--daily` | Daily entry point: static checks plus deterministic tests that do not depend on a real browser, local loopback service, or separate system subprocess |
| `uv run --no-sync python scripts/check.py --all` | Full gate: same static checks plus every pytest test; run before release. Includes browser tests, synthetic loopback OneBot, and CLI/system-tool subprocesses |
| `uv run --no-sync python scripts/check.py --integration` | Same static checks plus only tests marked as supplementary |
| `uv run --no-sync python scripts/check.py --release` | Adds an independent console rebuild comparison, offline package check, companion-source verification, and strict release gate to the selected suite: clean commit, synthetic-data backend load test, serial single-user list, new-shell browser refresh/navigation/clicks, and migration of a temporary empty database. The default daily entry point remains unchanged |

`browser`, `qq_integration`, and `cli_integration` mark only tests that actually require a browser, loopback service, or separate process. Tests using pytest DOM simulation, FastAPI `TestClient`, `httpx.MockTransport`, and similar tools stay in the daily suite when they do not cross these boundaries. For deployed QQ verification, record the exact release, platform, account checks and exercised routes in the [bridge compatibility list](03-subsystems.md#qq-bridge-compatibility) under D511. Integration tests use a local browser and synthetic loopback OneBot; no real QQ, external network, or credentials are needed. The full suite is not filtered by pytest markers. Each of the three suite entry points accepts `--collect-only`, which lists test IDs without running static checks or tests; do not combine `--collect-only` with `--release`.

**Browser prerequisites:** In a clean candidate copy, enter both `frontend/aureus-console` and `frontend/maibot-learning` and run `npm ci` using each lock file (add `--offline` if the full cache is available). The latter supplies the synthetic workbench entry point; installing only the former is insufficient. Set `AUREUS_PLUGIN_TEST_CONSOLE` to the absolute path of an independently built console directory for the same version. Before running checks or automatic fixes, `--all --release` rejects a missing or relative directory, or one pointing to the current package; it then read-only compares both asset sets and the bytes in `build-manifest.json`. This preflight does not replace source rebuilding or browser testing. Ordinary integration runs still skip plugin browser tests if this variable is not set, and cannot be treated as release evidence.

**Release preflight:** Before starting, verify `git rev-parse --show-toplevel` and `git rev-parse HEAD` to confirm the intended copy and commit. `--all --release` requires a verifiable HEAD, a clean worktree (including untracked files), and the required dependency `package.json` files under each frontend's `node_modules`: vite, typescript, and vitest for the console; vite and @tailwindcss/vite for the workbench. A failed Git status check or missing package exits before time-consuming checks. Preflight does not determine whether a clean copy is the intended version, and does not install dependencies or clean changes automatically.

**Windows continuous integration (D387, D403).** [Windows quality](../.github/workflows/quality.yml) installs from locks, rebuilds the console, and checks committed assets on an independent GitHub Actions machine. Agents have standing approval to dispatch or rerun this workflow manually without asking. Use `gh workflow run quality.yml --ref main` for the current main branch through the local GitHub proxy. Manual runs execute `--all --release` independently of the automatic CI setting.

For manual candidates the runner also builds a verified release wheel and creates a separate, default-only Python environment from the locked cache. It installs the wheel offline, runs `python -I scripts/check_installed.py <environment-directory>` with that environment's interpreter, then checks the installed source archive against the same commit. The smoke test checks package origin, fresh migration, upgrade from 0023 including the 0024 inbox index and 0025 sender nickname, reopen and restoration into a new synthetic home. This exercises an installed package without launching an instance. Retain the separate no-cache installation test when preparing an offline distribution.

For automatic runs, after the maintainer confirms the run budget, set repository variable `AUREUS_CI_ENABLED` to `true` to run the daily suite on pushes to `main` and pull requests, and the full suite every Sunday at 17:17 UTC. When disabled, scheduled jobs skip; this is not a pass. Verify the run's commit hash, exit code for every step, skip reasons, and strict report `release-gate-<commit-hash>` (retained for 14 days). Missing reports or interrupted jobs cannot be approved. The workflow does not deploy, release, or restart an instance.

**Console verification (D381).** Run these commands from the repository root. The two flags are mutually exclusive. [Build implementation](../scripts/build_console.py) · [Legacy and candidate tests](../tests/test_build_console.py)

| Command | Evidence |
|---|---|
| `uv run --no-sync python scripts/build_console.py --verify-only` | Check JS and CSS entries, referenced chunks, asset filenames, available gzip sidecars and unreferenced assets. A legacy package may omit `build-manifest.json`. When present, its parsed version and file hashes must match the verified files. This mode needs neither source dependencies nor a rebuild. |
| `uv run --no-sync python scripts/build_console.py --check` | Check third-party notices, run TypeScript, UI checks, Vitest and Vite in an independent build, then compare the staged and current packages. Both must have matching asset hashes and byte-identical manifests, with only `index.html`, `assets/` and `build-manifest.json` at the root. A missing manifest or a line-ending difference fails this comparison. |

The [full release preflight](../scripts/check.py) uses the same strict package comparison for `AUREUS_PLUGIN_TEST_CONSOLE` before the suite starts. It also verifies that Python resolves `aureus` to the candidate checkout. The later `--check` rebuild supplies the source comparison.

**Development package verification (D381):** In a clean candidate commit, run `uv run --no-sync python scripts/check_wheel.py`; build dependencies must be cached locally. It builds a Python wheel offline in a temporary directory and checks runtime code, static assets, database migrations, the main license, and the third-party inventory. A path to an ordinary development `.whl` can also be supplied at the end of the command to check that file only. This check compares against the checked-out bytes and is not for a release wheel containing companion source.

**Companion source delivery (D384):** Confirm that `uv run --no-sync python scripts/console_notices.py` passes. When dependencies change, review the full license and copyright texts before running with `--write`, then commit the result. Generate standalone source from the current commit with `uv run --no-sync python scripts/release_source.py --output source.zip`; use `--check source.zip` for read-only verification. This uses original Git bytes, ignores uncommitted content, and does not use floating branch URLs. For a formal package, use `uv run --no-sync python scripts/release_source.py --wheel dist-candidate`, specifying a new directory that does not exist. Save the commit hash and SHA-256 for the package and source. After installation, download the source from the console and verify its contents with `--check` against the same candidate. Ordinary installations lack companion source and are not release installations. An offline build passing does not mean the target machine has runtime dependencies installed.

**Release approval:** In a clean Windows environment, install the release candidate with the dependencies actually delivered, and verify the loaded paths from outside the source directory. With synthetic data, verify fresh creation, upgrade from supported old versions, recovery after interruption, reopening, and console asset loading. Review [project license](../LICENSE), [third-party inventory](../THIRD_PARTY.md), and dependency and asset licenses for the delivery method; meet applicable source-access and notice obligations. A license file inside the package does not replace compliance review. Keep each step's results and the strict report for the same candidate; any failure or missing evidence blocks release.

#### Round 16 short write checks

Use [R158](tasks/round16.md#r158--short-performance-acceptance-only) for the active Phase 3 follow-up. D505 ended the day runs. The D382 instructions below document older reports and the release procedure. Do not schedule an endurance run for this round.

Run `uv run --offline --no-sync python -m scripts.bench_web_load` with a new synthetic `--workdir` and a new report path. The default `--wiring standalone` retains transient writers. Select `--wiring runtime` to wire the shared writer and eight-reader pool like Core. Match the seed, scale, writers and workload across revisions and compare within each mode. Reuse only the just-verified runtime home for its serial list pass. The serial pass stops admitting requests after 120 seconds. An incomplete pass cannot satisfy the list gate.

Use `--expect-wiring runtime` with `scripts.check_soak --strict` to require labelled windows. Check JSON reports with the matching `expected_wiring` in the backend and serial evaluators. Keep process receipts, source, exits and hashes separately from the threshold verdict. A missing method, missing writer, changed source or failed request invalidates the comparison. Keep the 250 ms hold check, 500 ms concurrent non-list P95 and 150 ms serial list P95.

Compare [gate and caller measurements](handbook/backend.md#web-and-observability) with completed work, connection reuse, pending age, loop delay and memory. The longest gate occupancy and longest caller wait can refer to different submissions. Each distribution retains up to 4,096 uniformly sampled durations per operation and window. Percentiles use linear interpolation on the sorted sample. Counts, overruns and first maximum ties are exact. A missing distribution means the interval was unavailable. Avoid combining window percentiles.

For bounded attribution use `uv run --offline --no-sync python -m scripts.bench_write_contention MODE --workdir NEW`. Give `memory` and `phases` the verified, closed synthetic B home via `--source HOME`. These modes read that generated database into RAM and never write to the source. Use `trace` for one pair of fresh disk fixtures. Select a read operation from that trace for `compare --endpoint NAME`. Inspect `report.json` for equal completed work and outputs before interpreting differences. Tracing observes this process only. It cannot identify scheduler waits, per-file I/O or checkpoint progress. Follow the [R153 limits](tasks/round16.md#r153--locate-the-delay-before-choosing-a-fix).

**Backend windowed soak validation (D382):** In a new isolated directory, run `uv run python -m scripts.bench_web_load --workdir .bench/soak-day1 --duration 86400 --window-seconds 60 --jsonl-report .bench/soak-day1.jsonl`. First conduct a trial with `--duration 120` and a different new path. Window duration must divide total duration evenly. The report writes one window per line and does not overwrite old reports; check disk space before a long run. Missing endpoints or non-2xx responses fail. Check the exit code, `ok` for every window, contiguous window numbers, and that the last window equals `expected_windows`. An incomplete report left by interruption cannot be accepted.

**Read-only review:** After the load test, run `uv run python -m scripts.check_soak .bench/soak-day1.jsonl --duration 86400 --window-seconds 60`. Use the originally planned durations; do not infer them from the number of written lines. Passing only means the report is complete; still preserve the load-test process exit code and candidate commit. Per-endpoint worst-window P95/P99 is not a runtime-wide percentile. For each operation, inspect the number of windows with held time over 250ms and the slowest sample. Do not sum over-limit window counts across operations as if they were total windows.

For write acceptance, add `--strict` to the same review command. A complete report still prints its summary if the write check fails. Exit zero requires every observed operation in every window to have a valid failure count of zero and a maximum hold of at most 250 ms. `write_performance_passed` is false on a known violation or null when incomplete failure counts prevent a conclusion. The default command still accepts structurally complete historical data. Inspect `resources` for changes across windows and check the actual workload, scale, candidate hash and exit code before comparing runs. The last sample includes task shutdown.

Inspect `database_bytes`, `wal_bytes` and `shm_bytes` together for disk use. The main database can stay small while its write-ahead log grows. A missing companion file at sampling time counts as zero. Older reports omit the two companion measurements. Check each trend's sample count and peak window before comparing results. The sum of three independent maxima can exceed actual simultaneous disk use.

**Worker evidence.** Supply `--health-url` to `scripts/release_gate.py` only for an isolated candidate host. Require HTTP 200 from a host with ready state, status and worker, a null error, the migration target schema and a nonnegative integer restart count. D509 accepts `scheduler=ready` and explicit `scheduler=disabled` for `background.enabled=false`. Preserve the reported mode. Verify startup of the enabled scheduler separately. Missing or unhealthy schedulers fail. Strict mode additionally requires zero restarts. The report redacts the URL. Without this argument the worker stays unverified. A synthetic supervisor check cannot establish the health of a deployment.

**Synthetic data (D388):** Choose a new directory for each candidate, scale, and seed. `bench-state.json` records the initial scale, not the live row count after background writes. If an old marker lacks provenance or its parameters do not match, use a new `--workdir`; do not edit the marker or clear the old directory. Rotate emoji-review targets and change the judgment after every round. Counts are request counts, not the number of actual database changes. When comparing with older results that repeat approvals for one emoji, state the workload difference.

**Investigating simultaneous slowdowns across multiple endpoints:** In the original windowed report, compare request intervals in `peak_requests` with the maximum-lateness interval in `loop_delay` (see [Web and Observability](handbook/backend.md#web-and-observability)). An overlap proves only that the events occurred at the same time; it does not determine whether the cause was the database, thread scheduling, or something else. Each window retains only its peak; lack of overlap does not exclude overlap with other samples. Older reports lack these fields and cannot be analyzed retroactively.

Compare per-window request volume, P95/P99, active tasks, Python heap, and database-file size. The final window is sampled after requests finish; do not infer resource release from a lower task count in the last window. Python heap is not process resident memory, and database-file size does not include WAL. Windowing includes allocation-tracing overhead and is not directly comparable with ordinary release load tests; it also does not replace validation with a real heartbeat, channel, or long-running instance.

---

## 4. Other Considerations

### 4.1 Small Steps

- Make every step runnable and verifiable; change one thing at a time.
- Get it working first, then optimize.

### 4.2 Testing

- Every design rule should have a test, such as “the timeline is append-only,” “spending cannot exceed the limit,” or “organs cannot write state.”
- Express phase acceptance criteria as automated tests wherever possible. Tests are “living documentation.”

### 4.3 Git

- Commit, review, and merge each runnable small step separately to local `main`. Only remind the maintainer that the original launcher can be restarted for acceptance; development does not wait for restart or feedback (D104).
- Write commit messages in Chinese and clearly state what changed.
- Use a branch for experimental changes.
- Never commit `.env`, `secrets.vault`, `secrets.key`, or `data/`.

When pushing to GitHub from this machine, always use proxy `http://127.0.0.1:7897`. Once acceptance passes and push authorization is granted, run `git -c http.proxy=http://127.0.0.1:7897 push origin main`. After pushing, use the same proxy to run `git -c http.proxy=http://127.0.0.1:7897 ls-remote --exit-code origin refs/heads/main` and compare the returned commit hash to the intended release commit. `-c` applies only to that command and does not require changing global configuration. If the proxy is unavailable, do not switch to a direct connection.

### 4.4 Save Money

- During development and debugging, prefer fake organs and inexpensive models.
- Set a lower token limit specifically for the development environment (D37).

### 4.5 Reproducible Experiments

Save the experiment configuration, random seed, and results together so the same configuration can reproduce the same result.

### 4.6 Memory Integrity Comes First

For [3.275](https://github.com/cookies524288/AureusBot-digital-life-project/blob/09d4d246ec7a45d5b125ef5aec3ef711325c723e/docs/tasks/3.275.md), trace each typed source through the shared renderer, budget changes, the actual dispatched messages and the independent monitor view. Test regular, compact and fragmented representations. A platform adapter supplies its page, target sets and status. Preserve the common reading order and leave the source owner in charge of eligibility.

- For a memory change, identify the [time scale and owner](02-architecture.md#memory-across-four-time-scales). Trace the original through admission, display, compression, retrieval, correction and clearing. Verify the actual dispatched input independently of the live monitor.
- Preserve the store, record ID, speaker, time and outcome. Test both an eligible case and its counterexample. Keep a proposed action distinct from confirmed delivery, reflection separate from evidence and access to old knowledge separate from permission for new acquisitions. See [source contracts](handbook/backend.md#state-and-source-records).
- Stop before making a change that crops, masks, or filters memories, summaries, working memory, or context “to prevent leaks”: visibility scope is provenance metadata, not a filtering condition (D218).
- Do not tell one person's secrets to another; rely on persona, prompt, and planner judgment, not memory modification. This does not apply to protecting keys, passwords, or API credentials.
