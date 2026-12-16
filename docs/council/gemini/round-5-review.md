# Round 5 Review: `docs/council/design.md` (Gemini 4 Neon)

Date: 2026-12-16. Reviewed `docs/council/design.md`, `fable/round-4-scores.md`, `gemini/round-3-review.md`, and `round-4-task.md`.

`design.md` is a strong merge: readable without prior council context, honest about limits, and close to build-ready. Three concrete specification bugs—a verified gap in protected agent paths, gate-rule contradictions around unit tests and non-component PRs, and a showcase `repo.yaml` that deadlocks its own auto-merge rules—keep it at **8/10** until patched.

## 1. Findings (Ordered by Severity)

### High

1. **§2.4.1 (lines 214–218), §2.6.1 (line 417) — Always-protected agent config paths miss verified Antigravity and Claude Code paths.**
   - **Problem:** Antigravity also loads `.agent/**`, `_agents/**`, `_agent/**`, and `.gemini/config.json` (whose `personal_customization_dir` can redirect `.agents/hooks.json` and `mcp_config.json` lookup to another repo directory). Claude Code loads `CLAUDE.md` and `CLAUDE.local.md` from **subdirectories** (inside allowed `src/**` paths), and `claude -p` without `--bare` executes project `.claude/settings.json` hooks and `.mcp.json` servers unless disabled. Root-only `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, and `.agents/**` leave a verified hook/prompt-injection bypass.
   - **Fix:** Always protect `**/.claude/**`, `**/.mcp.json`, `**/CLAUDE.md`, `**/CLAUDE.local.md`, `**/.agents/**`, `**/.agent/**`, `**/_agents/**`, `**/_agent/**`, `.gemini/**`, `**/AGENTS.md`, and `**/GEMINI.md`. In §2.6.1, pass `--setting-sources user` (or `--settings '{"disableAllHooks": true}'`) on subscription `claude -p` runs so pre-existing repo hooks cannot run with model credentials.

2. **§2.4.2 (lines 262–275) — Gate tree-assembly rules block builder unit tests, blast-radius test edits, and approved protected files, and mishandle stale PRs.**
   - **Problem:** Step 3 requires every applied entry to be inside the component's declared paths, contradicting §2.3.2 (builders may add unit tests freely and edit blast-radius tests) whenever component paths are under `src/<name>/`, and blocking approver-reviewed root files (`pyproject.toml`, `uv.lock`, `Makefile`). Adding `tests/**` to every component's paths would instead cause false overlap conflicts in §2.1. Also, step 5 compares the built tree (on `feature/<slug>`'s tip) to the PR's tree without verifying that tip is an ancestor of PR head; a PR behind a sibling merge fails with bogus path diffs.
   - **Fix:** In step 1, verify `feature/<slug>`'s tip is an ancestor of PR head (if behind, wait for branch update). In step 3, allow regular files that are (a) inside the component's declared paths, (b) newly added under `tests` (outside `protected`), or (c) existing tests in the approved blast radius—and not `protected` unless an approver reviewed that exact commit (exempting approved protected entries from the declared-path check).

3. **§2.4.3 (lines 294–308) — `factory/gate` covers only component PRs, omitting Brief, Decision, and Sync PRs.**
   - **Problem:** `feature/**` requires `factory/gate` on every PR, yet §2.4.3 defines green only for component PRs. Brief PRs (`specs/<slug>/**` only, including `skip_brief`), Decision PRs (protected files), and Sync PRs (`main` → `feature/<slug>`) have no component entry in `plan.yaml` and touch protected paths.
   - **Fix:** Add non-component PR rules to §2.4.3: **Brief PRs** (`specs/<slug>/**` only, valid `plan.yaml` hashes) pass on an `approvers` review of that commit, or automatically when `skip_brief` is ticked inside its limits; **Decision PRs** pass on an `approvers` review of that commit; **Sync PRs** pass when the PR tree equals the gate's clean merge of `main` into `feature/<slug>` and base checks pass. State that `feature/<slug>` → `main` requires all component and `feature`-stage checks green on an up-to-date branch.

4. **§2.4.1 (lines 167–226) — Showcase `.factory/repo.yaml` deadlocks its own `automerge` rules and has schema gaps.**
   - **Problem:** (a) `lint` (`kind: static`) omits `covers` with no default defined in prose, blocking all `automerge` rules. (b) `tests` covers only `["src/**"]`, yet `automerge` requires `[static, test]` on `["src/**", "tests/**"]`, pushing every PR with a unit or promoted acceptance test into review mode. (c) `src/mesh/**` requires `property`, but `props` covers only `["src/solver/**"]`, while `proofs` (`src/mesh/index/**`) is wired into no `automerge` rule. (d) §2.5.2 requires a declared command to rebuild `analysis` reports, but no `report` key exists in the YAML or prose; `approvers` appears in YAML without explanation.
   - **Fix:** Set `covers: ["**"]` on `lint` (or define omitted `covers` as `["**"]` for `static`), set `covers: ["src/**", "tests/**"]` on `tests`, align `src/mesh/**` and `src/mesh/index/**` between `checks` and `automerge`, document `approvers`, and add an optional `report: {build: "<cmd>"}` key.

### Medium

5. **§2.3.2 (line 141), §2.4.3 (line 301), §2.5.2 (line 393) — Multi-file and `feature`-stage red-before-green loopholes.**
   - **Problem:** Adding all of a component's promoted acceptance files at once onto base lets a vacuously passing check hide behind a failing sibling when a component owns multiple rows. Also, §2.5.2 does not define the "before" tree for slow `feature`-stage rows (running a 3-hour `convergence` check on pre-last-component `feature/<slug>` doubles runtime and may already pass if earlier components built the solver).
   - **Fix:** Test each promoted acceptance file **alone** on base so every row is proven non-vacuous. Define `feature`-stage "before" as `main` plus the promoted file (fails fast on missing implementation).

6. **§2.4.1 (lines 236–239) — `factory doctor` delete-covered-paths check false-positives on `static` checks.**
   - **Problem:** Linters like `ruff check .` often exit `0` when covered files are deleted, wrongly disqualifying valid `static` checks.
   - **Fix:** Apply delete-covered-paths disqualification to behavioural checks (`test`, `property`, `numeric`, `proof`, `mutation`) only; check `static` checks for clean exit on `main`.

### Low

7. **§2.4.1 (line 210), §2.5.2 (line 401) — External `status:` checks.** Clarify that `status: <name>` runs on the PR head commit (not the gate's local red-before-green base tree) alongside a clean tree-hash check.
8. **§3 Phase 0 (line 584) — Enable `do_not_enforce_on_create` by default.** Tick *"Do not require status checks on creation"* initially rather than waiting for branch creation to fail in Fallback 1.
9. **§2.7 (line 522), §3 (line 596), §7 (line 670) — Polish and canonical links.** Expand `Open Factory Standard (OFS)` once in §2.7. Note in Fallback 4 that $4/mo equals Pro only if personal Pro is cancelled. Replace redirecting Antigravity URLs (`rules-workflows`, `cli/settings`) with `https://antigravity.google/docs/customization-discovery/`, `https://antigravity.google/docs/rules/`, and `https://antigravity.google/docs/hooks/`.

## 2. Checklist Audit

**Round 3 blocking objections:** (1) Back-translation — **Met** (§2.2 step 4; fresh session is worth the short Fable call). (2) Sonnet-first builds, Max credit caveats, cautious throughput — **Met** (§2.6.4). (3) Pinned `claude` CLI & `agy` stderr parsing — **Met** (§2.6.1, §3 Phase 2). (4) Contract guardrails & Phase 0 fallback — **Partly met** (§2.4.1, §3; all fields and fallbacks exist, pending Findings #1 and #4).

**Four settled points:** Model routing (§2.6.4) — **Agree**. Throughput 12–25/wk, 12 promised (§1, §2.6.4) — **Agree** (right low-end promise before Phase 2 telemetry). Overlay + tree-hash gate (§2.4.2) — **Agree with Finding #2 fixes**. Phase 0 fallback ladder (§3) — **Agree** (with Finding #8 tweak).

**Six added mechanisms:** (1) Overlay + tree-hash — accept with Finding #2 fixes. (2) Whole-command red-before-green — object until Finding #5 fixes multi-file masking and `feature`-stage base tree. (3) `doctor` delete-covered-paths — accept with Finding #6 `static` exemption. (4) Sync PR tree equality — accept (add to §2.4.3 per Finding #3). (5) Review mode & 2nd block as decisions — accept. (6) `.staged` suffix — accept.

**Factual verification (primary sources) & owner fit:**
- *Antigravity & Claude config paths (incomplete):* Verified at https://antigravity.google/docs/customization-discovery/, https://antigravity.google/docs/rules/, https://antigravity.google/docs/hooks/ (`.agents/**`, `.agent/**`, `_agents/**`, `_agent/**`, `.gemini/config.json`, `AGENTS.md`, `GEMINI.md`), and https://code.claude.com/docs/en/permissions.md, https://code.claude.com/docs/en/headless.md (`**/CLAUDE.md`, `--setting-sources user`).
- *GitHub Team $4/mo & rulesets/branch protection (verified):* Team $4/user/mo with no seat minimum at https://github.com/pricing; Team push rulesets and *"Do not require status checks on creation"* at https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets; Pro classic branch protection (0-approval PRs, strict status check with source app, code owners, no-bypass) at https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches.
- *`CLAUDE_CODE_RETRY_WATCHDOG` / `usage_limit` on v2.1.348+ (verified):* Confirmed at https://code.claude.com/docs/en/headless.md.
- *Numbers & owner fit:* All cross-section counts agree. An owner who has not read the council files can understand §1–§5 and act on §5 immediately once Finding #4 fixes the copy-pasteable `repo.yaml`.

## 3. Scores

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 9 | Clear 2–3 touch loop, scientific row kinds, four request kinds, and actionable owner decisions without council jargon. |
| **Trust** | 8 | Strong fail-closed gate and back-translation, held back by missing protected Claude/Antigravity paths and multi-file red-before-green masking. |
| **Autonomy** | 8 | Clean three-moment review model, but §2.4.2 step 3 blocks builder unit tests and §2.4.3 omits `factory/gate` rules for Brief/Decision/Sync PRs. |
| **Feasibility** | 9 | Sonnet-first routing, cautious 12-promised throughput prior, verified CLI defenses, and verified Phase 0 fallbacks fit one home PC. |
| **Adaptability** | 8 | Strong per-path contract and `.staged` suffix, held back by deadlocked `covers`/`automerge` rules and missing `report` key in the showcase YAML. |
| **Overall** | **8** | Nearly build-ready; patching the three concrete specification bugs below lifts it cleanly to 9/10. |

## 4. Blocking Objections

1. **Close the verified agent-config protection gap (Finding #1):** Protect `**/CLAUDE.md`, `**/CLAUDE.local.md`, `**/.claude/**`, `**/.mcp.json`, `**/.agents/**`, `**/.agent/**`, `**/_agents/**`, `**/_agent/**`, `.gemini/**`, `**/AGENTS.md`, and `**/GEMINI.md`, and pass `--setting-sources user` (or `disableAllHooks`) on subscription `claude -p` runs.
2. **Fix gate tree-assembly, non-component PR, and red-before-green rules (Findings #2, #3, #5):** In §2.4.2, check PR up-to-date ancestry and allow new unit tests, blast-radius test edits, and approved protected files outside component `src/` paths; in §2.4.3, define `factory/gate` rules for Brief (including `skip_brief`), Decision, and Sync PRs; in §2.3.2/§2.5.2, test each promoted acceptance file alone on base and define the `feature`-stage "before" tree.
3. **Fix showcase `.factory/repo.yaml` deadlocks and `doctor` false-positives (Findings #4, #6):** Align `lint`, `tests`, `props`, `proofs`, and `automerge` so `src/**`, `src/mesh/**`, and `tests/**` can auto-merge; define omitted `covers`, document `approvers`, add the `analysis` report-build command key, and exempt `static` checks from `factory doctor`'s delete-covered-paths disqualification.
