# Phase 3 · Governance and Windows acceptance

## Current baseline

The maintainer accepted all work through `13b80d9de`, including 3.275, D501 and the worker startup repair. [Milestone labels](08-roadmap.md#phase-3--memory-and-relationships-final-review) describe their original review dates. The [task register](tasks/README.md) links to the accepted versions in Git. The archive and planning revisions are `5fc5b6d6e` and `7701c0ad6`. The maintainer authorized publication to main.

[D502–D504](10-decisions.md#active-decisions-d501-onward) govern this work. Proceed with independent checks while the maintainer considers product choices. The next decision is D505.

| Work | Evidence |
|---|---|
| [R114–R118](tasks/round9.md#acceptance-review) | Verified enabled and disabled workers, snapshot media and forced-import recovery. Reproduced stale memo writes and pruning on reads. |
| [R119–R123](tasks/round10.md#acceptance-review) | 173 Heartbeat bindings including 47 public ones, 87-line result collector and 770-line navigation. The combined replay passed 1,225 and the QQ selection passed 333. J07 late withdrawal repaired in `c63aeb06c`. |
| [R124–R128](tasks/round11.md#acceptance-review) | 235 operations, 202 paths, 94 request components and 199 revised responses. People entrance and assets followed at `f415e7e62` and `1ca40e7e9`. |
| [R129–R132](tasks/round12.md#acceptance-review) | D504 supports reviewed public submodules. Eleven contracts, zero D312 findings and empty allowances. Test observations now follow actual D500 dispatch at `df34c8ee7`. |
| [R133–R137](tasks/round13.md) | Reconciled both READMEs, design pages and handbook with real callers. Independent selection passed 622. See `640ab6f97`. |
| [R138–R143](tasks/round14.md) | Use one identified clean Windows candidate for J01–J12, release checks, a 120-second trial and the 86,400-second run. Keep candidate and acceptance commits distinct. |

## Next steps

The daily replay passed 8,664 with three platform skips. The J07 repair passed 260 with the fixed interoperability source and four timing probes. The register now matches 613 files and 115 dependency pairs. Freeze a clean candidate, run R138–R143 and retain the commit, strict reports, installed origins and any failures. Use a new work directory for each load attempt.

## Maintainer decisions

- [Round 9](tasks/round9.md#open-design-questions) covers disabled scheduler evidence, stale memo compatibility and capacity enforcement. D501 governs current behavior.
- [Round 11](tasks/round11.md#open-design-questions) covers the Overview warning before the first successful read. [Round 13](tasks/round13.md#open-design-questions) records the QQ support policy question.
- Confirm deployed worker observations, distribution method and release disposition separately. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after Phase 3 acceptance under D89.

## Pitfalls

- Preserve `findings.open_loop_id` through schema `0032_memos` with foreign keys active. D500 places state in different messages for Planner and Replyer. Keep the tool results and role order when checking sources.
- Use synthetic homes and offline providers. The maintainer owns live restarts. A synthetic host cannot attest to deployment health.
- Keep decision log 10 in CRLF. The roadmap has 419 of 420 lines. Use the [developer guide](11-dev-guide.md) for release prerequisites and candidate isolation.
