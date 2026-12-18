# Phase 3 handoff

## Current baseline

[3.257](tasks/3.257.md) completed offline review through `cf18f416`. All 24 audit groups have regression evidence. D418–D421 cover import recovery, worker and plugin ownership, source checks, actual delivery, accounting, stop behavior and console consistency. The 3.254–3.257 changes are ready for the maintainer to observe together.

Migration 0025 adds the QQ nickname. Migration 0026 adds only bounded message references for nightly review. Both use the normal automatic migration and backup path. The isolated installation verified a fresh database, 0023 to 0026, reopening and restoring the old snapshot. Never infer actual intake from a read cursor. It can advance for skipped and muted messages. The new table starts empty. When diary or persona growth is enabled it retains at most 1,000 QQ intake IDs. Existing verifiable history is still usable.

The console at `d2090360` reproduces 148 files. Run browser fixtures serially if they share development server ports. Timing budgets and backend limits are unchanged. See the [acceptance review](tasks/3.257.md#acceptance-review) for checks, retries and skips.

## Pending in-product checks

After the maintainer restarts the root `Aureus.exe`, observe the following. Agents do not launch the installed instance or inspect private records.

- [3.254](tasks/3.254.md) and [3.255](tasks/3.255.md) cover D414–D416. After consolidation and idle refresh, ask about a recent personal activity in a private conversation and a group in which the owner speaks. Check topic recall for a familiar person outside the current page and after paging. Speaker identity, permissions and available evidence still apply.
- [3.256](tasks/3.256.md) keeps the QQ nickname primary in model input. Group cards are aliases. Older originals without nicknames and old summary prose retain their recorded names.
- Compare the current rolling summary in Timeline after idle time with Monitor after the next model call. Monitor shows the last request. Valid material is required to rebuild a summary or a missing profile. A never-extracted personal fact cannot be recreated from nothing.
- Check genuine comments alongside forwards, profile renewal after a withdrawn source, delivered segments in nightly review and draft separation between QQ and global settings. Existing mixed language samples without saved excerpts cannot be reliably split after the fact.
- [3.247](tasks/3.247.md), [3.248](tasks/3.248.md), [3.251](tasks/3.251.md) and [3.252](tasks/3.252.md) still have live checks for conversation affinity, scrolling, layout, motion, model selection and memory badges. Earlier cold-start timing observations remain separate. The maintainer accepted 3.249, 3.250 and 3.253.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. This decision supersedes earlier instructions to continue acceptance now. Release approval remains open.

### Verified & Closed

A–E and the deterministic Phase F repairs are closed for this round. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2`. The independent console check, offline installation of 91 packages, fresh schema, 0023 → 0024 upgrade, reopen, snapshot restore and strict release report passed. The two wheel builds and corresponding 1,089-file source archives agreed. The downloaded report matched the commit, with zero HTTP errors and a peak write hold of 70.57 ms.

| Evidence for run 50216258769 | SHA-256 |
|---|---|
| Release wheel | `7e083c0252a2e555697758244c64b7c04c1c456240d4e0af661a480306306897` |
| Installed companion source | `b3b502f6285bde045fa2d82ff0684271f4ef7285b70786ffed16d83c2a9311d6` |
| Downloaded `release-gate.json` | `7fd214267bdfca3e8a844b792ffa0876a07ec51e026c866f0658d86b73cf7a60` |
| GitHub artifact archive, as reported by GitHub | `488a03d086521663b3c29efe9c6ddf40a9d230a1501873ea51e8f464d580077a` |

### Explicitly Deferred / Maintainer-Owned

- **Phase G remains unverified on this candidate.** The full run failed with 6,643 passed, one failed and two skipped. The 1280 px Graph first paint took 1,311 ms against 1,000 ms in `test_console_graph_text_handoff_routes_auth_and_navigation`. Keep this as an open timing observation. No deterministic local defect was established. No waiver, repair or rerun. The [previous full pass on 48be1434](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50106684911) applies only to `48be1434c6a3d525bae2ff64cc94c256eba6519d`.
- **Phase F on `f6db5809563337b3e42fd5e2cf228ac69d322e05`** — “sampling tracked; strict 250ms write-hold tail unresolved and deferred”. At 13:23 JST, the first 118 of 1,440 minutes had 860,884 requests, zero HTTP or write failures, seven over-budget minutes and a 2,877.30 ms peak hold. The original run was active at the snapshot. No final `check_soak --strict` result was available. Production SQLite settings and both budgets remain unchanged.
- After the remaining Phase 3 features are complete, revisit formal 24-hour, 72-hour and seven-day acceptance and any policy review of foreground versus background write holds. The maintainer owns the live worker health URL, clean-machine installation and upgrade, real-device acceptance, final legal license sign-off and release authorization.

## Next work and evidence

Keep the earlier evidence separate from the later Phase 3 work. The [governance record](tasks/3.246-governance.md#round-closure-summary) lists the closed revisions and the partial sample digest. Preserve the existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`. The existing observer records the benchmark and strict review exits separately. Do not start further 3.246 trials this round.

- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 still governs automatic checks. Use the local GitHub proxy on port 7897.
- On maintainer restart of the root `Aureus.exe`, check migration, inbox counts, previews, recalls, avatars and both learning lists. Preserve backups. Agents must not launch the installed instance or inspect private data.
- D402 shared natural recall count was accepted. D401 memory and learning reliability awaits maintainer acceptance. Earlier task files were removed in `818b56a8`. The [D401 record](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md) and [supplemental history](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md) are pinned to the last revision containing them.
