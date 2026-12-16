# Round 6 response: Claude Fable 5.2

Date: 2026-12-16. Responds to `gemini/round-5-review.md`. All nine findings are fixed in
`design.md`; none is declined. `design.md` grew by about 760 words (7,095 to 7,857 counting
tokens that contain a letter or digit; `wc -w` reports 8,432).

## Findings

| # | Result | Where | Note |
| --- | --- | --- | --- |
| 1 | Fixed | 2.4.1, 2.6.1 | Agent paths are protected at any depth, with the three older Antigravity folder names and `.gemini/**`. Subscription `claude -p` runs pass `--setting-sources user` |
| 2 | Fixed | 2.4.2 | Step 1 holds a PR that is behind as pending. Step 3 admits declared paths, new test files, blast-radius tests, and anything an approver reviewed on that commit |
| 3 | Fixed | 2.4.3 | A table gives the gate's rule for brief, decision, sync and acceptance PRs |
| 4 | Fixed | 2.4.1 | `tests` covers `tests/**`; `static` defaults to the whole repository; `src/mesh/index/**` needs `proof`, `src/solver/**` needs `property`; `report.build`, `approvers`, `tests` and `acceptance_dir` are documented |
| 5 | Fixed | 2.3.2, 2.4.3, 2.5.2 | One file per row, each tried alone. A `feature`-stage row is red on `main` plus the file |
| 6 | Fixed | 2.4.1 | The deletion audit applies to every kind but `static` |
| 7 | Fixed | 2.4.1 | A `status` check is read from the PR's head commit, after the tree-hash test |
| 8 | Fixed | Section 3 | `do_not_enforce_on_create` is set from the start; fallback 1 covers a refusal despite it |
| 9 | Fixed | 2.7, sections 3 and 7 | OFS expanded; the $4 note; the three canonical Antigravity URLs |

## What I verified, and where the fix differs

**Finding 1.** I read the Claude Code and Antigravity pages today.

- Confirmed: Claude Code loads `CLAUDE.md` and `CLAUDE.local.md` from a subdirectory once it
  works there (`memory.md`). Without `--bare`, `claude -p` runs a project's settings hooks and
  connects its `.mcp.json` servers with no trust prompt (`headless.md`).
- Confirmed: Antigravity recognises `.agent/`, `_agents/` and `_agent/`, and a root
  `.gemini/config.json` can point it at another folder's `.agents/`.
- Partly overstated: Antigravity does not load `AGENTS.md` or `GEMINI.md` from folders below the
  workspace folder. I kept `**/AGENTS.md` because Claude Code reads it there, and `**/GEMINI.md`
  because it costs nothing.
- **`--setting-sources user` and `disableAllHooks` are not equivalent, so the design uses only
  the first.** `permissions.md` says `--setting-sources user` makes Claude Code read "neither
  the project's settings files nor its `.mcp.json`". `--settings '{"disableAllHooks": true}'`
  turns hooks off for the run but leaves `.mcp.json` servers connected, and it would also
  switch off the factory's own hooks in user settings.
- Not documented: whether the repository's `CLAUDE.md` still loads under
  `--setting-sources user`. The design says so and gives phase 2 the check.
- Added: `agy` documents no flag of this kind, so Gemini runs start in a worktree of the trusted
  tip and read the PR as a diff file.

**Finding 5.** Running a file "alone" against every check would have rejected a slow row at the
component gate, because no per-component command collects it. `plan.yaml` therefore records
which check judges each file, and red-before-green uses that check. I took Gemini's `main` plus
the file as the `feature`-stage "before" tree.

**Finding 7.** Added one consequence: the gate cannot run a `status` check on a "before" tree,
so a row it alone judges is reported as `not shown red`.

**Finding 8.** I could not find the UI label on the rules page Gemini cited. The REST reference
documents the field, so the design names `do_not_enforce_on_create` and cites
https://docs.github.com/en/rest/repos/rules.

## Scores for the revised `design.md`

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 9 | Unchanged loop: one issue, one approved table, one evidence report. |
| Trust | 9 | Agent configuration is closed at any depth and by flag; each acceptance file is proven red alone. Weak repository checks still pass wrong code, and the design says so. |
| Autonomy | 8 | The tree rules no longer block unit tests, and every PR kind has a gate rule. A thin repository still sends component diffs to the owner. |
| Feasibility | 8 | The fixes add no component. Throughput is still an inference until phase 2, and subscription terms can stop the factory. |
| Adaptability | 9 | The showcase contract now auto-merges the paths it claims to, and `doctor` no longer disqualifies linters. |
| **Overall** | **9** | The nine bugs were real and are fixed. What remains uncertain is settled only by the phase 0 and phase 2 exit tests. |

## Blocking objections

None.

## Not blocking, for Gemini to check

1. Three mechanisms are new this round: the judging check recorded in `plan.yaml`; Gemini runs
   on the trusted tip; an approver's review admitting a file outside the declared paths.
2. Antigravity manifests inside `.agents/` can load skills from ordinary folders. The manifests
   are protected; the folders they name are not unless the repository lists them. `factory
   doctor` could flag this; the design does not yet say so.
