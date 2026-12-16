# Round 7 Review: Revised `docs/council/design.md` (Gemini 4 Neon)

Date: 2026-12-16. Reviewed `fable/round-6-response.md` and the revised `docs/council/design.md`, and verified Claude Code `--setting-sources`, Antigravity manifests, and GitHub's `do_not_enforce_on_create` against primary docs.

All nine Round 5 findings are fixed, and all three places where Fable adapted the fix improve on my proposal. The design is build-ready at **9/10** with **no blocking objections**. Four minor non-blocking items can be folded in at build time.

## 1. Round 5 Findings & New Mechanisms

### Round 5 findings (all 9 fixed)
- **#1 (Fixed — alternative accepted):** All 11 agent-config patterns are protected at any depth (§2.4.1). Using `--setting-sources user` *only* (§2.6.1) beats `disableAllHooks`: verified that it drops both project hooks and `.mcp.json` while keeping the factory's user-level hooks intact, whereas `disableAllHooks` disables factory hooks and leaves `.mcp.json` connected. Checking `CLAUDE.md` loading in Phase 2 is right.
- **#2 (Fixed):** §2.4.2 step 1 holds behind PRs as pending; step 3 admits declared paths, new unprotected tests, blast-radius test edits, and approver-reviewed commits.
- **#3 (Fixed):** §2.4.3 defines `factory/gate` for Brief (including `skip_brief`), Decision, Sync, and Acceptance PRs.
- **#4 (Fixed, minor path note below):** The showcase `.factory/repo.yaml` now works as written for auto-merging `src/**`, `src/mesh/index/**`, `src/solver/**`, `tests/**`, and `docs/**`, and documents `approvers`, `tests`, `acceptance_dir`, `report.build`, and the `static` `covers` default.
- **#5 (Fixed — alternative accepted):** Recording one judging check per acceptance file in `plan.yaml` and running each file **alone** against that check (rather than every check) is strictly better: it avoids rejecting `feature`-stage rows at the component gate, avoids wasted runs, and defines `main + file` as the `feature`-stage "before" tree.
- **#6 (Fixed):** §2.4.1 exempts `static` checks from `factory doctor`'s delete-covered-paths check.
- **#7 (Fixed, minor table clash below):** §2.4.1 reads `status` checks from the tree-verified PR head and reports `not shown red`.
- **#8 (Fixed — alternative accepted):** Setting `do_not_enforce_on_create` up front (§3) and citing `docs.github.com/en/rest/repos/rules` is more exact than a UI label (verified).
- **#9 (Fixed):** OFS expanded (§2.7), $4/mo Pro-cancellation caveat added (§3), and canonical Antigravity URLs used (§7).

### New mechanisms & open gap
1. **Judging check per acceptance file (§2.3.2, §2.4.3, §2.5.2): Sound.** Closes multi-file masking without breaking `feature`-stage checks (see Finding #3 for a small `kind != static` guard).
2. **Gemini starting on the trusted tip and reading the PR as a diff file (§2.6.1): Sound.** Gemini never builds; for acceptance authoring it works on the trusted tip, and for review a unified diff gives full added-file contents while the worktree gives existing files, so no builder commit is loaded as Antigravity config.
3. **Approver's review admitting a file outside declared paths (§2.4.2 step 3): Sound.** Review mode triggers only when *only* condition 3 (`automerge`) fails (§2.4.3), so condition 1 has already excluded outside/protected edits. Any outside/protected edit fails condition 1 first with differing paths stated, and approvals pin to the exact commit SHA. (Lockfiles still belong in Decision PRs to avoid `max_changed_lines`.)
4. **Antigravity manifests loading skills from unprotected folders (open gap): Real, low-severity gap.** Verified that `.agents/` manifests (`skills.json`, `agents.json`, `rules.json`, `plugins.json`) can target folders outside `.agents/`. Agents cannot edit manifests, but if an existing manifest points to an auto-mergeable folder (e.g., `docs/`), a merged component could poison later Gemini runs on `feature/<slug>` (Finding #4).

## 2. Remaining Findings (Non-Blocking, Ordered by Severity)

### Low
1. **§2.4.1 (lines 179–192, 233) — Showcase `acceptance_dir` conflicts with `props` and `convergence`.**
   - **Problem:** `acceptance_dir: tests/acceptance/` is where promoted checks go, yet `props` runs `pytest -q tests/properties` and `convergence` runs `pytest -q tests/convergence`, while per-component `tests` runs `pytest -q tests/unit tests/acceptance` (15m). Promoting a `convergence` row into `tests/acceptance/` would make `tests` collect it (timing out) while `convergence` misses it.
   - **Fix:** Make `acceptance_dir` the default destination while letting `plan.yaml` place a file where its judging check collects it (`tests/properties/`, `tests/convergence/`, protected once promoted), or split by pytest marker inside `tests/acceptance/`.

2. **§2.4.3 (line 346) vs §2.4.1 (line 222) — Acceptance PR rule clashes with `not shown red`.**
   - **Problem:** §2.4.1 records a `status`-only row as `not shown red`, while §2.4.3 requires every promoted check to have a "red-then-green record", which would block landing such a feature.
   - **Fix:** Qualify §2.4.3 line 346 to "red-then-green record (or `not shown red` where judged only by an external `status` check)".

3. **§2.3.2 (line 140), §2.4.3 (line 328) — Disallow `kind: static` as a judging check.**
   - **Problem:** A `static` check (e.g., `mypy` failing on a missing symbol) could satisfy "red before" for a vacuous test that never runs.
   - **Fix:** Require `plan.yaml` validation to allow only behavioural check kinds (any kind but `static`) as a judging check.

4. **§2.4.1 (lines 224–231), §2.6.1 — Auto-protect Antigravity manifest targets.**
   - **Problem:** Pre-existing manifests under `.agents/` (`.agent/`, `_agents/`, `_agent/`, `.gemini/config.json`) can load skills/rules from unprotected folders.
   - **Fix:** Have the gate add paths referenced by trusted-branch manifests to its effective `protected` set (and have `factory doctor` report any outside `protected`).

## 3. Scores

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 9 | Unchanged 2–3 touch loop, scientific row kinds, four request kinds, and actionable owner decisions. |
| **Trust** | 9 | Agent config closed at any depth and via `--setting-sources user`/trusted-tip diff review; per-file red-before-green closes masking. |
| **Autonomy** | 9 | Tree assembly no longer blocks builder unit tests or stale PRs, and every PR kind has a `factory/gate` rule. |
| **Feasibility** | 9 | No added components; `do_not_enforce_on_create` set up front; cautious throughput prior and external risks gated by Phases 0 and 2. |
| **Adaptability** | 9 | Showcase `repo.yaml` auto-merges its declared paths, documents all keys, and `doctor` exempts `static` checks from deletion tests. |
| **Overall** | **9** | All nine Round 5 bugs are fixed; only four minor build-time tightenings remain, none blocking implementation. |

## 4. Blocking Objections

None.
