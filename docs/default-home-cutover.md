# Windows Default Data Directory Cutover Guide

Use this Windows procedure to move an existing external data root into the source checkout’s default `aureus_home/` directory. Section 1 rehearses the copy with synthetic data. Sections 2–5 describe a separate maintainer-authorized operation. For ordinary updates, keep the selected root and follow [Updating Software](14-user-data.md#3-updating-software).

## 1. Rehearse with Synthetic Data Only

Run the [synthetic tests](../tests/test_home_cutover.py) from the checkout root with a prepared Python environment. Set `$python` to another prepared interpreter if the checkout has no local `.venv`. The rehearsal uses temporary paths and simulated launcher interactions.

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Get-Location).Path
$python = (Resolve-Path -LiteralPath './.venv/Scripts/python.exe').Path
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('aureus-cutover-fixture-' + [Guid]::NewGuid())
if (Test-Path -LiteralPath $fixture) { throw 'Rehearsal directory already exists' }
& $python -m pytest -q tests/test_home_cutover.py tests/cli/test_windows_launcher.py --basetemp $fixture
if ($LASTEXITCODE -ne 0) { throw 'Rehearsal failed; do not proceed to the production cutover' }
Write-Output $fixture
```

Use a new `--basetemp` each time: pytest cleans existing content in the supplied location, so **never point it at any real data directory**. The main test, `test_copy_checks_latest_stopped_home_and_launcher_fallback`, creates a synthetic source and a separate project with an empty `aureus_home` beneath it. The test first holds a lock of the same kind used by the production kernel, writes a record that remains in SQLite WAL (write-ahead log), and verifies that copying is refused. Only after closing the database and releasing the lock does it copy with Windows' built-in Robocopy and check the latest record, integrity, hidden files, nested media, empty directories, actual `_launcher_home()` selection, and fallback. Other tests verify that no merge occurs, reparse points are not followed, and same-length corruption is detected.

## 2. Preconditions for the Production Cutover (Not Performed by This Rehearsal)

1. Obtain the maintainer’s authorization and schedule downtime. Use the **active data root** as the source, including any external directory selected by the launcher. The project root identifies the destination checkout. The maintainer must first verify the running instance's actual data root, web port, and QQ gateway connection status, recording only the necessary paths and state. Do not export identity, chats, configuration, or secret contents.
2. Confirm that the production project root is a controlled checkout containing `Aureus.exe` and `pyproject.toml`. The target is its direct child, `aureus_home`. Create it as an empty directory only if it does not exist; if it exists, it must already be empty and not be a reparse point. The source, target, their parents, and source contents must contain no junctions or symbolic links. Stop if the target contains any entries (including hidden files or empty subdirectories), paths overlap, or anything cannot be verified. Do not overwrite, clear, or merge. Confirm that the target filesystem can preserve files and attributes, has sufficient space, and grants no broader access than the original directory. If configuration or the gateway has dependencies outside the directory, verify them separately; a directory-wide check does not establish that external dependencies have migrated.
3. Record the original launch method and the actual source of `AUREUS_HOME` (for example, a launch script, current process, or user/system environment). The [host](../aureus/cli/host.py) honors an explicit `--home` first. With no explicit path, desktop and host startup check `AUREUS_HOME`, then the project-root `aureus-home.txt` pointer, then the default. The pointer must be UTF-8 and contain the absolute path of an existing directory. Plan an unused backup name beside the pointer for §4. CLI maintenance commands use `--home` or `AUREUS_HOME` to select an external root. Keep model, gateway and other settings intact during the cutover. [Path selection](../aureus/common/paths.py)
4. **Shut down normally** using the existing Aureus web page, terminal `/quit`, or tray “Exit”. Wait until the kernel and tray parent process have fully exited, the original port is no longer listening, and that instance's QQ session is disconnected. Do not “restart”; closing only the browser or terminal window is not enough. Pause external auto-start mechanisms and confirm that backups, maintenance, and other writers will not access either location. Until verification and cutover are complete, do not run a second tool window, start the old instance again, or let another program write to either location. The single-instance lock only protects Aureus instances using the same source directory; it does not replace these manual confirmations.

## 3. Copy While Stopped and Verify (Only After Authorization)

Run this from the reviewed checkout root containing the verification script. The example assumes that checkout has an available `.venv`; if not, `$python` may point to an adjacent checkout's interpreter with the same version and prepared dependencies, but `PYTHONPATH` must point to the checkout **whose verification script is being run**. The maintainer must enter verified absolute paths; do not substitute example or historical values. Do not separately run `aureus export/import` (the export package intentionally excludes secrets and some files) or Robocopy mirror, move, or cleanup options.

```powershell
$approvedSource = Read-Host 'Verified source data root, shut down normally (absolute path)'
$approvedProject = Read-Host 'Verified production project root (absolute path)'
$target = Join-Path $approvedProject 'aureus_home'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Get-Location).Path
$python = (Resolve-Path -LiteralPath './.venv/Scripts/python.exe').Path
& $python -m scripts.check_home_cutover $approvedSource $target --confirm-stopped
if ($LASTEXITCODE -ne 0) { throw 'Copy or verification failed; do not switch or clean up any directory' }
```

The [verification script](../scripts/check_home_cutover.py) requires the source `data/aureus.db` and an existing empty `aureus_home` destination. It holds the source directory's `aureus.lock` while it runs Robocopy; the lock marker may remain in the source, and this runtime file is not copied to the target. It checks relative paths of ordinary files, directory structure, and SHA-256 (content fingerprints for the ordinary file data streams), displaying only the result and total file count—not parsed or printed contents, file lists, or fingerprints. It does not check ACLs (access permissions) or dependencies outside the directory. Retain the source directory; even if Robocopy reports an error after copying, preserve the target as-is, do not rerun against the partial copy, and do not select it as the runtime directory. The tool does not change the Windows launch entry point or guarantee that nobody accesses the target throughout the operation; an exclusive maintenance window must be in place before authorization.

## 4. Switch and Verify After Successful Validation (Only After Authorization)

1. **Only after copy verification succeeds**, keep the original tray app stopped. If the project has an `aureus-home.txt` pointer, confirm the backup name is still unused and rename the pointer to that name in the same directory. Ensure that the new process does not inherit `AUREUS_HOME`: clear the variable in the PowerShell process that will launch it. If the maintainer expects future launches by double-clicking to work, also verify and, with authorization, revoke any persistent override actually inherited by Explorer. A valid environment variable takes precedence over the pointer; a present, valid pointer takes precedence over the default directory. An empty or invalid pointer file does not trigger default fallback; moving it aside cannot be replaced by emptying it.
2. From the **production project root**, open a launch terminal without the development tree's `PYTHONPATH`, then use the actual project's `.venv` to verify that `_launcher_home()` returns the production project's default directory. The [host](../aureus/cli/host.py) and launcher share this selector. The probe resolves the path without opening the database or starting services. Then use the original launcher to start once normally from **the same terminal environment**, preserving the production launch mode and original gateway and not adding `--fake`. Do not start if the probe fails.

   ```powershell
   Remove-Item Env:AUREUS_HOME -ErrorAction SilentlyContinue
   Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
   & ./.venv/Scripts/python.exe -c "from pathlib import Path; from aureus.cli.windows_launcher import _launcher_home; assert _launcher_home().resolve() == (Path.cwd() / 'aureus_home').resolve()"
   if ($LASTEXITCODE -ne 0) { throw 'The launcher did not select the production default directory' }
   ```

3. After startup, use the production default directory's web registration, listening port, and tray ownership to verify that the same production instance has been restored exactly once. In the production terminal, set `$approvedSource` to the original absolute data root again. The probe queries the two [local web registrations](../aureus/web/runner.py). The default directory should have a new launcher registration, and the original directory should have none. Compare the returned port and PID with the pre-cutover port and the launcher actually started this time. Also verify that the web UI logs in normally and that the existing QQ gateway has reconnected. Do not send test messages or expose chats or secrets. Opening the web page alone or merely completing the copy is not acceptance.

   ```powershell
   $approvedSource = Read-Host 'Original absolute data root from step 3'
   & ./.venv/Scripts/python.exe -c "import sys; from pathlib import Path; from aureus.web.runner import running_web_instance; print('default directory:', running_web_instance(Path.cwd() / 'aureus_home')); print('original directory:', running_web_instance(Path(sys.argv[1])))" $approvedSource
   ```

## 5. Roll Back Without Losing Data

- **If startup from the new directory has not been attempted**: If validation or path selection fails, stop. Keep or restore the original pointer and environment, verify that `_launcher_home()` points to the original directory again, and only then start once with the original launcher. Retain the original directory and any failed target; do not clean up or overwrite them.
- **If startup from the new directory has been attempted**: Treat the new database as possibly written, even if the web UI or QQ has not recovered. Shut down the new instance normally and confirm that its process and QQ session have ended; retain and back up the entire new directory. The original directory contains only the pre-cutover data and cannot be treated as if it contains writes made after cutover. The maintainer decides whether to repair and continue using the newest directory or retain both and restore the old pointer and environment to restore service. If restoring the old directory, explain that post-cutover writes remain only in the new directory and will not be merged automatically; handle those differences separately. Never overwrite, merge automatically, or start both directories at once.
