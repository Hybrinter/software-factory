# Round 3 Cross-Review (Gemini 4 Neon)

Date: 2026-12-16. Reviewed `docs/council/fable/round-2-design.md`, `docs/council/fable/round-2-critique.md`, and my own `docs/council/gemini/round-2-design.md`.

---

## 1. Disputes

### Chair-identified disputes (D1–D10)

- **D1 — Where per-feature acceptance checks live before they pass:** **Adopt theirs (Fable R2).** Landing unimplemented Gate 1 tests straight into active `tests/` breaks every component PR on `feature/<slug>` because sibling tests stay red. Fable's staging under `specs/<slug>/acceptance/` with component-by-component promotion (hash-identical, red on base, green on PR) keeps `feature/<slug>` green and proves every acceptance check is non-vacuous.

- **D2 — Model routing:** **A third option.** Fable 5.2 is capped at 50% of Max's weekly pool and costs 2× Opus 5.5 ($8/$40 vs. $4/$20) and 4× Sonnet 5.5 ($2/$10), so reserving Fable 5.2 for Gate 1 planning, decisions, and 3rd-attempt escalation is high leverage. Defaulting all builds to Opus 5.5 burns Max quota too fast: default routine components to **Sonnet 5.5** (escalating to **Opus 5.5** on retry 2, then **Fable 5.2** on retry 3), use **Haiku 5.5 / Hydrogen** for triage, keep **Gemini 4 Neon / Carbon** on acceptance checks and review, and keep Fable's **Sonnet 5.5 API-credit fallback** for reviews when AI Pro runs dry.

- **D3 — Throughput estimate:** **A third option.** The gap reflects D2 (Opus-default vs. Sonnet-default + $100 API credits), and neither vendor publishes subscription token caps. Plan conservatively at **15–25 components/week (2–5 features)**, marked as an unverified prior until Phase 2 SQLite telemetry measures weekly-quota share per merged component.

- **D4 — Spot checks:** **Adopt theirs (Fable R2).** Summarizing two random component PRs inside the Gate 2 report gives 25–50% sampling on 4–8 component features with zero extra interruptions, matching the owner's goal of consolidated reviews. Log each sampled PR's clean/defect verdict in SQLite.

- **D5 — Graduation of `main` to land-first:** **Adopt theirs (Fable R2).** Ten consecutive accepted features with zero rejections, reverts, or escaped defects (plus clean sampled PRs) measures end-to-end trust better than 20 isolated component checks, and requiring the owner to relax the `main` ruleset prevents self-promotion. Analysis requests never graduate.

- **D6 — Held-out checks and seeds:** **A third option.** Drop the mandatory out-of-repo private test store in v1 to preserve repo self-containment. Keep a lightweight optional `.factory/repo.yaml` hook (`seed_env`) so the gate can inject a fresh RNG seed on numerical/Monte Carlo repos to catch seed overfitting with almost zero complexity.

- **D7 — Weak or missing checks:** **Adopt theirs (Fable R2), plus base-tree sanity check.** Path-by-path `automerge` rules beat a coarse repo-wide `manual/assisted/dark` switch: a repo with strong solver tests (`src/solver/**`) and thin CLI tests (`src/cli/**`) should auto-merge solver PRs while reviewing CLI PRs. Pair Fable's path rules, optional changed-line coverage, and escape demotion with a `factory doctor` check confirming required checks execute cleanly on base.

- **D8 — Plain-English back-translation of tests at Gate 1:** **Keep mine (Gemini R2).** Fable R2 flags *"the test misreads the table"* as Risk #2 since the owner approves prose/numbers without reading test code. Because the Planner already reviews the acceptance author's tests before opening the Gate 1 PR, appending a one-line-per-row back-translation of what each test actually asserts (plus any gap) costs zero extra LLM runs and directly closes Risk #2.

- **D9 — Request kinds:** **Adopt theirs (Fable R2).** A cross-cutting refactor is just a `feature` with larger blast radius, whereas `explore` (scratch branch, never merges, returns findings + proposed follow-up) is essential for scientific feasibility work before an acceptance table exists.

- **D10 — Repo contract schema:** **A third option.** Use Fable's schema (`checks` with `kind`/`covers`/`stage`, `automerge` rules, `forbid_added`, `acceptance_dir`, hash-checked `environment.data`, `landing`) as the backbone—avoiding Gemini R2's bug of locking all `tests/**`. Add three fields from Gemini R2: container resource caps (`cpus`, `memory_gb`), an explicit `audit_profile: standard | traceability` block, and Gate 1 opt-out guardrails (`high_risk_paths`, `max_deleted_loc_without_gate1`).

### Disputes missed by the chair (D11–D15)

- **D11 — `feature/*` ruleset bypass actor:** Fable R2 requires `PR + factory/gate` (expected source: `factory-gate` App) with zero required human reviews on `feature/**`, needing **no** App bypass; Gemini R2 required 1 approval and placed `factory-gate` on the bypass list. **Adopt theirs (Fable R2).** Eliminating unnecessary bypass ensures GitHub enforces `factory/gate` even against `factory-gate`; verify zero-approval merge and branch creation in Phase 0.

- **D12 — Check execution tree:** Fable R2 validates path policy then runs base-branch contract commands on the merge result; Gemini R2 overlays `allowed_paths` onto base HEAD. **Adopt theirs (Fable R2).** Testing the merge tree after path validation cleanly handles deletions, renames, and promoted acceptance files while still reading `.factory/repo.yaml` and Containerfile from base.

- **D13 — Unattended CLI footguns:** Gemini R2 pins the `claude` CLI version (because `--bare` skips OAuth and will become the default for `-p`) and parses `agy -p` `stderr` for soft-denied actions (which exit `0`); Fable R2 omits both. **Keep mine (Gemini R2).** Both are verified live traps that silently break unattended runs.

- **D14 — Reviewer fallback on Google AI Pro exhaustion:** Fable R2 falls back to Claude Sonnet 5.5 on the $100 API credits and marks `same-vendor review` in Gate 2; Gemini R2 parks merges. **Adopt theirs (Fable R2), with a repo opt-out.** Since deterministic checks decide merges and the reviewer is veto-only, a labeled fallback avoids stalling the factory (strict repos can opt into `strict_cross_vendor: true`).

- **D15 — Builder unit tests (`tests/**` vs. `tests/acceptance/**`):** Gemini R2 locked all of `tests/**`, blocking builders from adding unit tests; Fable R2 protects `tests/acceptance/**` and `tests/reference/**` and forbids editing/deleting existing tests while allowing new builder unit tests. **Adopt theirs (Fable R2).**

*(Fable's R2 critique of Gemini R1 was already addressed in Gemini R2 except reviewer quota fallback, adopted in D14.)*

---

## 2. Factual Checks

Verified today (2026-12-16) against primary sources:

| Claim | Source Design | Verdict | Verified Details & URL |
| --- | --- | --- | --- |
| Claude Max: $100/mo, 5× Pro (5-hour & weekly limits); signed-in `claude -p` & Agent SDK still draw from subscription limits | Both R2s | **Verified** | June 15, 2026 credit shift paused. [Max Plan](https://support.claude.com/en/articles/11049741-what-is-the-max-plan), [Claude Code Plans](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan), [Agent SDK](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan). |
| Claude Max $100/mo API credits: non-rollover, no payment method, stops when exhausted, covers API/Agent SDK/`claude -p` via linked Console org | Both R2s | **Verified (add 2 caveats)** | Covers API/Batches/Agent SDK/`claude -p` (Oct 7, 2026), not interactive Claude Code; *"Usage is never charged to your Claude plan."* **Caveats:** (1) requires **7 days** active on Max; (2) linking (`claude.ai` → Settings > Billing → Link organization) is **1:1 and cannot be self-changed later**. [Monthly API Credits](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans). |
| Fable uses up to 50% of the weekly limit and burns faster | Fable R2 §6.4 | **Verified (clarify)** | Verbatim: *"up to 50% of your weekly usage limits on Fable models at no extra cost. They draw from your plan's regular weekly usage limits and use them faster."* Sub-cap inside the shared weekly pool, not additive. [Fable Models](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan). |
| API prices: Fable 5.2 $8/$40, Opus 5.5 $4/$20, Sonnet 5.5 $2/$10, Haiku 5.5 $0.10/$0.50 MTok | Fable R2 (Sonnet); Gemini R2 (all) | **Verified (Haiku nuance)** | All base rates exact; Haiku 5.5 rises to **$0.50/$2.50** above 100K tokens; cache hits are 0.025× (Fable 5.2) and 0.05× (Opus/Sonnet 5.5). [Pricing](https://platform.claude.com/docs/en/about-claude/pricing.md). |
| GitHub Pro private personal repo: branch rulesets yes; Push Rulesets & Merge Queues no | Gemini R2 §4; Fable R2 §4.2, §6.1 | **Verified** | Branch/tag rulesets supported on Pro private repos; Push Rulesets require Team/Enterprise; Merge Queues require org public or Enterprise Cloud private repos. [About Rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets), [GitHub Plans](https://docs.github.com/en/get-started/learning-about-github/githubs-plans). |
| GitHub Apps as ruleset bypass actors on personal private repo | Gemini R2 (claimed); Fable R2 (Phase 0) | **Documented yes; test in Phase 0** | Docs list GitHub Apps (`actor_type: Integration`, `For pull requests only`) with no org-only exclusion; keep Phase 0 test—and D11 removes App bypass on `feature/**` and `main`. [Creating Rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository). |
| Status-check expected source app on rulesets | Both R2s | **Verified** | Supported; app must have `statuses:write`, recently reported a status/check run, and match a required check. [Available Rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets). |
| App without `workflows` permission refused on `.github/workflows/` push | Fable R2 §4.2, §12 | **Verified in docs (keep Phase 0)** | Modifying workflow files requires `workflows:write`. [App Permissions](https://docs.github.com/en/rest/overview/permissions-required-for-github-apps). |
| Gemini CLI retired for AI Pro (Jun 18, 2026); `agy usage --json` & `stderr` soft-denials; `claude --bare` future default | Both R2s | **Verified** | Confirmed. [Gemini CLI](https://github.com/google-gemini/gemini-cli), [Antigravity Headless](https://antigravity.google/docs/cli/headless), [Usage](https://antigravity.google/docs/cli/commands/usage), [Claude Headless](https://code.claude.com/docs/en/headless.md). |
| AlgoVeri (40%/25%/8%) & ImpossibleBench (92%→1%) | Fable R2; Gemini R2 | **Verified** | AlgoVeri: 40.3% Dafny, 24.7% Verus, 7.8% Lean ([arXiv:2602.09464](https://arxiv.org/abs/2602.09464)). ImpossibleBench: 92%→1% with flaw-reporting prompt ([arXiv:2510.20270](https://arxiv.org/abs/2510.20270)). |

---

## 3. Scores

Rubric from `docs/council/brief.md` Section 7 ("Overall" is a judgment, not an average).

### Claude Fable 5.2 — Round 2 Design (`docs/council/fable/round-2-design.md`)

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 9 | Nails written GitHub intake, repo-owned checks, typed scientific acceptance rows, `explore` requests, and a Python/WSL2 home-PC server. |
| **Trust** | 8 | Strong staged-then-promoted acceptance checks, bypass-free rulesets, and honest guarantees, but lacks Gate 1 back-translation to close its own Risk #2. |
| **Autonomy** | 9 | Folds spot checks into Gate 2, keeps touches to 2–3 per feature, adds API-credit reviewer fallback, and earns `landing: auto` after 10 clean features. |
| **Feasibility** | 8 | Crisp 6-phase plan with falsifiable exit tests, held back by Opus-default quota burn on Max 5× and omitted `claude --bare` / `agy stderr` defenses. |
| **Adaptability** | 9 | Path-by-path `automerge` rules plus `factory init`/`doctor` onboard mixed-maturity repos in any language on day one with zero factory edits. |
| **Overall** | **8** | Clearly the stronger Round 2 design and the right backbone for Round 4's merge; four focused additions lift it to 9+/10. |

### Gemini 4 Neon — Round 2 Design (`docs/council/gemini/round-2-design.md`)

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 8 | Strong scientific workflow and written GitHub intake, though `Cross-cutting refactor` is redundant while Fable's `explore` kind is missing. |
| **Trust** | 7 | Good isolation and Gate 1 back-translation, but writing unimplemented tests into active `tests/` breaks component builds, locking `tests/**` blocks unit tests, and `feature/*` App bypass is unnecessary. |
| **Autonomy** | 8 | Non-blocking questions and 2–3 touches work well, but separate 10% spot checks add interruptions and lacking a reviewer fallback stalls merges on AI Pro exhaustion. |
| **Feasibility** | 8 | Better Sonnet-first quota economics and verified CLI footgun defenses, offset by an optimistic throughput estimate and heavier v1 held-out store. |
| **Adaptability** | 8 | Language-agnostic `.factory/repo.yaml` and `audit_profile: traceability` work cleanly, but repo-wide `manual/assisted/dark` modes are coarser than path rules. |
| **Overall** | **7** | Solid operational and quota engineering, held back by two test-lifecycle bugs (D1, D15) and coarser coverage policy; Fable R2 should be the merge base. |

---

## 4. Blocking Objections

For the Round 4 merged design (using Fable R2 as the backbone) to score **9/10 or higher**, it must satisfy all four:

1. **Add Gate 1 plain-English test back-translation:** Have the Planner append a one-line-per-row summary of what each staged acceptance test actually asserts (and any gap) to the Gate 1 brief PR, mitigating Risk #2 at zero extra LLM cost.
2. **Adopt Sonnet-first building and clarify Max credit/quota rules:** Default routine builds to Claude Sonnet 5.5 (escalating to Opus 5.5, then Fable 5.2), keep Fable 5.2 for planning/decisions inside its 50% weekly sub-cap, use Haiku 5.5/Hydrogen for triage, document the 7-day and permanent-link rules for the $100 API credits, and set throughput conservatively at 15–25 components/week pending Phase 2 telemetry.
3. **Include verified unattended CLI defenses:** Pin the `claude` CLI version (guarding against `--bare` becoming default for `-p` and skipping OAuth) and parse `agy -p` `stderr` for soft-denied tool calls (which exit `0`).
4. **Complete `.factory/repo.yaml` guardrails and Phase 0 fallback:** Add container resource caps (`cpus`, `memory_gb`), an explicit `audit_profile: standard | traceability` block, optional `seed_env` injection, and Gate 1 opt-out guardrails (`max_deleted_loc`) to the contract, plus a concrete fallback if Phase 0 finds GitHub Pro personal-repo quirks on zero-approval `feature/**` merges or `statuses:write` source-app pinning.
