# Software Factory Design — Round 2 (Gemini 4 Neon)

Date: 2026-12-16. Revised after `docs/council/owner-answers-round-1.md` and Claude Fable 5.2's Round 1 position. Load-bearing vendor/platform claims were verified against primary sources today; inferences are marked explicitly.

## Thesis

This design defines a **repo-agnostic, language-agnostic software factory** written primarily in **Python** that runs 24/7 inside WSL2 on one Windows 11 PC using **Claude Max ($100/mo, 5× Pro + $100/mo included API credits)** and **Google AI Pro ($19.99/mo via Antigravity CLI)**. **The factory does not own verification:** every target repository declares its checks, protected paths, and container environment in `.factory/repo.yaml`, and the factory discovers, runs, and respects them. Intake is **written-only in GitHub**. An engineer files a coarse Feature Issue; agents reply with non-blocking defaulted questions and a **Gate 1 Brief PR** containing a ≤2-page design, blast radius, and new per-feature tests authored in the repo's native check framework by the opposite provider from the builder. After Gate 1 approval, builders implement components darkly in isolated worktrees while a separate-user deterministic **Gate** (`factory-gate`) verifies each PR in a clean-room `--network=none` container and auto-merges into `feature/<slug>`. The human returns at **Gate 2** to accept the assembled feature (including rendered plots, tolerances, and convergence tables for scientific/engineering work) from a high-level **Decision Brief**, never reading component diffs.

---

## 1. Intake

### Shape of a feature request in GitHub

All human intake lives in **GitHub Issues** via `.github/ISSUE_TEMPLATE/factory-request.yml`, which auto-applies `factory:intake`:
- **Bold Goal** (required): Plain-English description of what should exist or change and why.
- **Constraints & Non-Goals** (optional): Hard physical, interface, compatibility, or scope limits.
- **Work Type** (dropdown): `Software feature` | `Scientific / engineering analysis` | `Cross-cutting refactor`.
- **Plan Gate Override** (checkbox, default off): `Skip Gate 1 if low-risk and unambiguous` (honors the two-gate default with per-request opt-out).

| Lifecycle Step | GitHub Object | Author | Approver / Merger |
| --- | --- | --- | --- |
| Request | Issue (form + `factory:intake`) | Human | — |
| Questions + Brief | Issue comment (≤5 defaulted questions) + PR opening `feature/<slug>` (`specs/<slug>/brief.md`, `plan.yaml`, new repo tests) | Planner (Claude) + Test Author (Gemini) | **Human** (PR Approving Review; skippable only if opt-out + low risk) |
| Component tasks | Native GitHub **Sub-Issues** of parent Issue; one PR per component into `feature/<slug>` | Builder (Claude; Gemini fallback) | **Deterministic Gate (`factory-gate`)** |
| Mid-flight escalation | Issue comment + label `decision-needed` | Foreman (`factoryd`) | **Human** (only on contract flaw, overlap, or exhausted retries) |
| Feature acceptance | PR `feature/<slug> -> main` whose body is the **Decision Brief** | Integrator + `factoryd` | **Human** (default `approve_first`; optional `land_first`) |
| Status view | Optional read-only GitHub Project (`Status` set by `factoryd`) | `factoryd` | — |

**Rejected alternatives:** *GitHub Discussions* (no sub-issue linkage or commit-pinned sign-off); *human-authored spec PRs* (too much friction to pitch an idea); *live local `/design` skill* (dropped per the owner's *"I'll write the design features in github"*); *Projects as control plane* (recreates ticket-board micromanagement).

### Multi-engineer coexistence and conflict detection

Every request gets an isolated branch `feature/<issue-num>-<slug>` and `specs/<slug>/plan.yaml` listing its touched path globs and interface seams. Before drafting a brief, the Planner inspects every open `feature/*` branch's `plan.yaml`. On path or schema overlap, `factoryd` posts a single `decision-needed` comment on both issues recommending one of three choices: serialize behind the earlier feature, extract the shared seam into a prerequisite request, or merge the requests. Non-overlapping features run concurrently.

### Concrete walkthrough (scientific/engineering feature)

- **Human files Issue #18 (`Scientific / engineering analysis`):** *"Replace our fixed-step RK4 orbital propagator with an adaptive Dormand-Prince (RK45) integrator supporting J2+drag perturbations, and run a 500-case Monte Carlo altitude-decay dispersion study for 400 km LEO. Keep the `Propagator` input schema unchanged."*
- **Agents reply (~25 min, non-blocking):** Planner posts 3 numbered defaulted questions (*1. `rtol/atol`: `1e-9 / 1e-12`; 2. Atmosphere: existing `data/atmo.csv` table vs. NRLMSISE; 3. Output: Markdown + PNG plots in `reports/leo-decay/`*) and **simultaneously opens Gate 1 PR #19** on `feature/18-rk45-leo-dispersion` built on those defaults. PR #19 adds `specs/18-rk45-leo-dispersion/brief.md`, `plan.yaml`, and new tests in the repo's `tests/` (two-body energy conservation within `1e-10`, $O(h^5)$/$O(h^4)$ convergence on a manufactured solution, regression match against the pinned reference ephemeris, and Monte Carlo schema/bounds checks), plus a Gemini back-translation of every assertion.
- **Human Touch 1 (5 min):** Reads `brief.md` and back-translation on PR #19, comments *"Use `rtol=1e-10`, rest looks good"*, and approves the updated commit. `factory-gate` merges PR #19, locks the new test hashes, and opens 4 Sub-Issues (`#20` `rk45-stepper`, `#21` `j2-drag-forces`, `#22` `propagator-adapter`, `#23` `leo-dispersion-study`).
- **Dark run (overnight):** `#20` and `#21` build on Claude Sonnet 5.5, pass the repo's own checks (`ruff`, `mypy`, `pytest` including convergence/conservation tests) in `factory-gate`'s clean-room container, pass Gemini 4 Neon veto-only audit, and auto-merge into `feature/18-rk45-leo-dispersion`. `#22` wires the adapter and auto-merges. `#23` runs the deterministic seeded 500-case study and commits plots/tables.
- **Human Touch 2 (Gate 2, next morning, 10 min):** Reviews the Decision Brief on PR #24 (`feature/18-rk45-leo-dispersion -> main`)—energy residual `2.3e-12`, convergence slope `4.98`, reference match `0.4 m` over 10 orbits, embedded decay-envelope plots—and merges to `main`. Zero component diffs read.

---

## 2. From Idea to Plan

**Can a simple description be enough?** Enough to trigger; not enough to skip Gate 1 for bold changes by default. Repo checks only verify conformance to explicit assertions, not unstated intent. The minimum human input is therefore the Issue plus one Gate 1 approval (with an explicit opt-out for small, low-risk changes).

1. **Triage & Repo Health Check (`factoryd`):** Validates `.factory/repo.yaml`, checks active `feature/*` overlaps, and confirms repo trust mode (`dark` vs. `assisted`).
2. **Design & Non-Blocking Questions (`Planner` — Claude Opus 5.5, or Fable 5.2 on hard designs):** Reads the repo, `.factory/repo.yaml`, and open `plan.yaml` files. Adopting Fable's improvement, the Planner posts ≤5 numbered defaulted questions on the Issue *and immediately opens the Gate 1 Brief PR* built on those defaults (listed under **Assumptions**), removing one full human round-trip. It pauses before drafting only if a prerequisite is genuinely un-defaultable (e.g., missing external dataset).
3. **Per-Feature Test Authoring & Back-Translation (`Test Author` — Gemini 4 Neon / Carbon):** Writes the feature's new tests/properties inside the repo's native test directories and appends a **plain-English back-translation** to PR #19 mapping `AC-1..N` to what the tests actually assert—flagging anything not mechanically checked.
4. **Gate 1 Brief (`specs/<slug>/brief.md`, ≤2 pages):**
   - **Acceptance Criteria (`AC-1..N`):** Plain-English outcomes linked to repo checks, new Gate 1 tests, or Gate 2 analysis artifacts.
   - **Decisions & Rejected Alternatives** (3–5 bullets) and **Assumptions** (defaulted questions).
   - **Blast Radius:** Deleted/rewritten modules, migrations, new dependencies, and any touched `risk_hints` paths.
   - **Component DAG:** Table of components (`allowed_paths`, dependencies, estimated LOC, checks).
   - **Expected Human Decisions:** High-risk escalation points.
5. **Approval & Opt-out:** Human submits an **Approving Review** on the Gate 1 PR (binding approval to that exact commit SHA). If `Skip Gate 1` was checked *and* `plan.yaml` touches zero `risk_hints` paths, adds zero dependencies, deletes ≤50 LOC, and has ≤3 components, `factoryd` auto-advances and notes it on the Issue.

---

## 3. Decomposition into Trusted Components, Per-Feature Contracts, and Scientific Work

### What a component is

A **component** is the smallest coherent slice mapping to explicit `allowed_paths`, exposing a narrow typed/schema interface in `plan.yaml`, fitting in one builder session (~150–500 non-test LOC), and checkable independently by the repo's component-scope checks plus its Gate 1 tests. Pure algorithmic/numerical cores are split from I/O, CLI glue, and plotting scripts so core logic runs fast and deterministically.

### Per-feature contracts: who writes them and how they join repo checks

Moving verification to the target repository does **not** eliminate per-feature tests—existing repo checks prevent regressions, whereas new features need new checks:
- **Author:** The **Test/Contract Author** on the **opposite provider** from the Builder (default: **Gemini 4 Neon** writes tests; **Claude Sonnet 5.5** writes code; always keeping `author != builder`).
- **Native integration:** Tests, properties, or formal specs are written directly in the repo's own check directories using its native framework (`pytest`/Hypothesis, `cargo test`/Kani, Julia `Test.jl`, Catch2, etc.).
- **Locking & permanence:** They land in the Gate 1 Brief PR, are hash-locked by `factory-gate` during component builds so builders cannot weaken them, and remain permanently in the repo's test suite once the feature merges to `main`.
- **`CONTRACT_FLAW` escape hatch:** Following ImpossibleBench ([arXiv:2510.20270](https://arxiv.org/abs/2510.20270)), builders have a first-class, non-penalized `CONTRACT_FLAW` exit status when a Gate 1 test contradicts the brief or is mathematically impossible. Non-behavioral test bugs route to the Test Author via a Gate-checked amendment PR; behavioral changes escalate to the human (`decision-needed`).

### Scientific and engineering work

Because the primary workload is scientific and engineering analysis, the factory separates two non-trivial classes:

1. **Numerical, simulation, and data-pipeline code:**
   - Gate 1 tests express **quantitative, physics-grounded predicates** in the repo's native test runner: human-approved `rtol`/`atol` tolerances, **conservation & structural invariants** (energy/mass/probability conservation, monotonicity, symmetry, dimensional/unit consistency, NaN/Inf freedom), **convergence & analytical benchmarks** (Method of Manufactured Solutions asserting order-of-convergence slopes under step/grid refinement), **pinned golden datasets** under `protected_paths` (SHA-256 verified—builders can never regenerate baselines or relax tolerances), and **deterministic RNG seeds** for Monte Carlo reproducibility.
2. **Engineering analyses, parameter sweeps, notebooks, and reports:**
   - Passing checks certify **reproducibility and sanity**, not engineering judgment. Component PRs auto-merge only the **reproducible pipeline code and automated guards** (input schema/hash checks, finite-value assertions, physical bounds, clean-container execution).
   - Feature integration executes the sweep/analysis (overnight for heavy runs) and commits lightweight rendered artifacts (Markdown report, summary CSV/JSON, PNG/SVG figures) onto `feature/<slug>`.
   - **`land_first` is prohibited for `Work Type: Scientific / engineering analysis`:** the human always reviews the rendered figures, convergence tables, sensitivity bounds, and caveats in the Gate 2 Decision Brief before accepting into `main`.

---

## 4. Repository Contract, Respecting Checks, and the Auto-Merge Rule

### The repository contract (`.factory/repo.yaml`)

Each target repository opts in via `.factory/repo.yaml`, keeping the factory strictly language-agnostic:

```yaml
schema_version: 1
runtime:
  dockerfile: .factory/Dockerfile.check   # or digest-pinned image: ghcr.io/...
  workdir: /workspace
  resources: { cpus: 4, memory_gb: 8 }

checks:
  - name: lint-and-types
    cmd: ["uv", "run", "ruff", "check", "."]
    scope: component            # component | feature | nightly
    required: true
    timeout_s: 120
  - name: unit-and-physics
    cmd: ["uv", "run", "pytest", "-q", "tests/unit", "tests/physics"]
    scope: component
    required: true
    timeout_s: 600
  - name: integration-and-convergence
    cmd: ["uv", "run", "pytest", "-q", "tests/integration"]
    scope: feature
    required: true
    timeout_s: 1800
  - name: ci-parity             # Optional GitHub Actions check required on PR
    github_check_name: "ci / verify"
    scope: feature
    required: true

protected_paths:
  - ".factory/**"
  - ".github/**"
  - "CODEOWNERS"
  - "pyproject.toml"
  - "uv.lock"
  - "tests/**"                  # Locked during component builds; editable at Gate 1
  - "data/reference/**"         # Pinned golden datasets & checksums

components:                     # Optional; if omitted, Planner proposes paths in plan.yaml
  - name: integrators
    paths: ["src/sim/integrators/**"]
    extra_checks: ["unit-and-physics"]
  - name: forces
    paths: ["src/sim/forces/**"]
  - name: analysis
    paths: ["src/analysis/**", "reports/**"]

anti_cheat:                     # Optional repo-specific added-line blocklist
  banned_added_patterns:
    - "pytest\\.mark\\.(skip|xfail)"
    - "#\\s*(type:\\s*ignore|noqa)"
    - "rtol\\s*=\\s*1e-[0-3]\\b"

risk_hints:
  high_risk_paths: ["src/sim/schemas/**", "data/reference/**"]
  max_component_loc: 500
  max_deleted_loc_without_gate1: 50

policy:
  auto_merge_components: true
  main_mode: approve_first      # approve_first | land_first
  spot_check_rate: 0.10
  audit_profile: standard       # standard | traceability
```

**Local execution:** `factory-gate` runs each `cmd` inside the repo's container image with `--network=none`, strict `timeout_s`, and cgroup CPU/RAM caps over a clean-room overlay.

**When a repository's checks are missing or weak:**
`factory repo add` and pre-intake triage run a language-agnostic **Repo Health Audit**:
- **Missing `.factory/repo.yaml` or zero `required: true` checks:** Auto-merge is **disabled** (`manual` mode—every PR awaits human review); the factory offers a one-time bootstrap PR proposing `.factory/repo.yaml`.
- **Weak checks** (language-agnostic signals: only lint/format checks with no behavioral/test check at `scope: component`, clean-tree check fails/no-ops, or historical spot-check/revert defect rate >5% over the last 20 PRs): The factory neither silently trusts weak checks nor forces an alien toolchain. It downgrades the repo to `assisted` mode, puts a prominent warning atop the Gate 1 Brief, and requires either human-approved Gate 1 tests covering every `AC-1..N` or human review on every component PR.

### Respecting checks: who enforces what

Enforcement is split explicitly across **GitHub**, **`factory-gate`**, and **Human Process**—accounting honestly for GitHub Pro's limits:

| Guarantee | Enforced By | Exact Mechanism |
| --- | --- | --- |
| Builders cannot push to `main` or `feature/*` | **GitHub** | Branch Ruleset (`Restrict updates`, `Block force pushes`, `Restrict deletions`). `factory-worker` App is **not** on any bypass list. |
| Builders cannot merge their own PRs | **GitHub** | Ruleset requires PR + 1 approving review + required status check `factory/gate` (pinned to `factory-gate` App ID). `factory-worker` cannot forge `factory/gate` and has no bypass. |
| Nothing lands on `main` unapproved (`approve_first`) | **GitHub** | `main` Ruleset requires 1 approving review (`CODEOWNERS`, dismiss stale reviews) + `factory/gate` + repo CI checks. **Neither App is on `main`'s bypass list.** |
| Component PRs cannot edit `.factory/repo.yaml`, CI, locked tests, or golden data | **`factory-gate`** | *GitHub Pro note:* Push Rulesets (`Restrict file paths`) require GitHub Team/Enterprise, **not** GitHub Pro ([GitHub Docs](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)). Thus `factory-gate` (separate Linux user) rejects any PR touching `protected_paths` or Gate 1 locked hashes unless the GitHub Reviews API shows an `APPROVED` review from the owner on that exact head SHA. |
| Checks run untampered code and definitions | **`factory-gate`** | Clean-room overlay: checks out trusted `feature/<slug>` HEAD, overlays *only* the PR's `allowed_paths`, runs checks in `--network=none` container. |
| No skipped tests, suppressions, or loosened tolerances | **`factory-gate`** | Deterministic diff scanner enforces generic + `anti_cheat.banned_added_patterns`, deleted-test guards, and LOC cap. |
| No input special-casing against visible tests | **`factory-gate`** | Optional **held-out checks / fresh RNG seeds** stored in `factory-gate`'s private directory (`chmod 0700`, unreadable by builders), injected only inside the clean-room container. |
| Semantic reward hacking caught | **Auditor (veto-only)** | Opposite-provider model audits diff vs. Gate 1 brief. Can only **veto** and escalate; **never approves or merges**. |
| Intent alignment & trust calibration | **Human Process** | Gate 1 brief/back-translation review + 10% async **spot checks**. |

*GitHub Pro note (verified):* GitHub Pro ($4/mo on personal private repos) supports Branch Rulesets, GitHub Apps on bypass lists, App-pinned required status checks, `CODEOWNERS`, and Auto-merge, but lacks Push Rulesets (Team/Enterprise) and Merge Queues (Enterprise Cloud). Placing `factory-gate` on `feature/*`'s PR bypass list lets it auto-merge verified components while GitHub blocks `factory-worker` everywhere and blocks both Apps on `main`.

### Auto-merge rule and escalation ladder

`factory-gate` merges a component PR into `feature/<slug>` **iff** all seven conditions pass:
1. Target matches `feature/*` (never `main` unless repo graduated to `land_first`).
2. Diff touches *only* the Sub-Issue's `allowed_paths` and **zero** `protected_paths` or locked Gate 1 hashes.
3. Net changed non-test LOC ≤ `risk_hints.max_component_loc` (default 500).
4. Clean-room overlay passes every `required: true` component check (plus `extra_checks` and held-out checks/seeds) with zero `anti_cheat` violations.
5. Opposite-provider Auditor does **not** veto.
6. Rebased cleanly onto `feature/<slug>` HEAD via `factory-gate`'s local serialized merge queue and passes checks on the merged tree (including dependent components).
7. Any declared `github_check_name` is green on that exact commit SHA.

**Escalation ladder:** Builder retries ≤2 times with logs → swap Builder to opposite provider for 1 attempt (Auditor stays inverted) → `CONTRACT_FLAW` routes to Test Author/amendment → exhausted retries trigger Planner split or `decision-needed` with options and a recommendation.

---

## 5. Human Review

Human attention stays strictly on high-level decisions (zero component diff reviews):
1. **Gate 1 (Brief Approval):** 5–15 min review of `brief.md`, blast radius, and back-translation (skippable on opted-out low-risk requests).
2. **Mid-flight `decision-needed`:** Only for behavioral contract amendments, active-feature collisions, or exhausted retries; always numbered options + one recommendation.
3. **Gate 2 (Feature Acceptance, `feature/<slug> -> main`):** Default `approve_first` waits for human merge. Non-analysis repos may graduate to `land_first` (auto-merge to `main` + post-merge review issue with one-click revert) after **20 consecutive clean spot checks** (0% silent defects). Analysis repos always remain `approve_first`.
4. **Spot Checks (adopted from Fable):** `factoryd` flags 10% of auto-merged component PRs for a 2-minute async check; defect rate is the primary trust calibration metric.

**Gate 2 Decision Brief contents:** Executive summary & Gate 1 deltas; Acceptance Ledger (`AC-1..N` → check/metric → measured value); rendered scientific plots, convergence slopes, conservation residuals, dataset SHA-256s, and caveats; blast radius & dependency diff; provider provenance & retry history. When `audit_profile: traceability` is enabled in `.factory/repo.yaml`, `factory-gate` also commits `evidence/<slug>-bundle.json` pinning container digests, tool versions, commit SHAs, requirement IDs, and check logs for external reviewers.

---

## 6. Orchestration on a Home Server, Throughput, and the Fact in Dispute

### Host, process model, and isolation

- **Host:** **WSL2 (Ubuntu + `systemd`)** on the daily-driver Windows 11 PC, launched at boot via Task Scheduler (native Windows rejected because Claude Code's sandbox does not support it: [Sandbox Docs](https://code.claude.com/docs/en/sandbox-environments)). `.wslconfig` caps daytime CPU/RAM (e.g., 50% RAM, half cores), sleep is disabled, and Windows Update restarts are deferred.
- **Two-process Python architecture (OS privilege separation):**
  1. **`factoryd` (user `factory-orch`, Python 3.12+ `asyncio` + SQLite WAL):** Deterministic orchestrator polling GitHub every 30–60 s via conditional `ETag` requests (zero open router ports). Reconciles SQLite against GitHub after any crash/reboot (GitHub is source of truth; worktrees are disposable).
  2. **`factory-gate` (separate user `factory-gate`, Python 3.12+):** Holds the `factory-gate` GitHub App key and private held-out test store (`chmod 0700`). Independently fetches PR refs, runs clean-room rootless Docker/Podman containers (`--network=none`, cgroup caps, non-root UID, read-only rootfs), posts `factory/gate` Check Runs, and executes serialized merges.
- **Agent & secret isolation:** Unmodified `claude -p` and `agy -p` run in an agent container whose egress allowlist permits **only** Anthropic or Google Antigravity endpoints (no GitHub, no arbitrary hosts). Git fetch/push and PR operations happen outside the container in `factoryd` using short-lived `factory-worker` App tokens. Credentials are stored keyed by `github_login` so future engineers plug in their own accounts cleanly.

### What the factory can never do

1. Merge to `main` without human approval in `approve_first` (GitHub).
2. Push directly to `main`/`feature/*`, force-push, or delete protected branches (GitHub).
3. Auto-merge edits to `protected_paths` or locked Gate 1 tests/golden data (`factory-gate`).
4. Spend extra money above flat subscriptions (paid overages off; Console org hard-capped at included $100/mo credit).
5. Run untrusted repo code with network access or secrets (`--network=none` containers).
6. Let any LLM verdict grant merge authority (Auditor is veto-only).
7. Pool one person's subscription across multiple GitHub authors (per-actor credential routing).

### The fact in dispute: Gemini CLI vs. Antigravity CLI

**Verified answer:** **Antigravity CLI (`agy`) is now the only official CLI subscription path for Google AI Pro and Google AI Ultra subscribers.** On **June 18, 2026**, legacy **Gemini CLI (`gemini`)** stopped serving free personal accounts, Google AI Pro, and Google AI Ultra, transitioning individual subscribers to **Antigravity CLI (`agy`)**. Gemini CLI now serves only Gemini Code Assist Standard/Enterprise (Google Cloud/Workspace) and paid Gemini API / Vertex AI keys.

- Primary sources:
  - `https://github.com/google-gemini/gemini-cli` (`README.md`, `docs/resources/quota-and-pricing.md`)
  - `https://antigravity.google/docs/plans/`
  - `https://antigravity.google/docs/cli/headless/`
  - `https://antigravity.google/docs/learn/permissions-and-unattended-runs/`

**Design consequence:** Legacy `gemini` CLI is removed. The factory invokes `agy -p --output-format json` with cached Google AI Pro credentials, pre-grants allowlist rules in `~/.gemini/antigravity-cli/settings.json`, checks `agy usage --json` pre-flight, and parses `stderr` after every run because headless Antigravity soft-denies unapproved actions on `stderr` while still exiting `0`.

### Throughput on Claude Max (5×) and Google AI Pro

**Verified limits & terms (checked 2026-12-16):**
- **Claude Max ($100/mo, formerly Max 5×):** **5× Pro usage** on both a **5-hour rolling window** and a **fixed weekly window** (shared across Claude Code, web, desktop, mobile; exact token counts unpublished; Fable 5.2 carries a tighter weekly sub-cap and costs ~4× Sonnet 5.5). Since **October 7, 2026**, Claude Max also includes **$100/month in non-rollover API credits** covering the Claude Agent SDK and `claude -p` via a linked Console API key, while signed-in `claude -p` (`CLAUDE_CODE_OAUTH_TOKEN`) still draws from subscription limits after Anthropic paused its June 15 credit move ([Pricing](https://claude.com/pricing), [Article 15036540](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), [Headless](https://code.claude.com/docs/en/headless), [Legal](https://code.claude.com/docs/en/legal-and-compliance)). Because `--bare` skips OAuth and *"will become the default for `-p` in a future release,"* we pin the `claude` CLI version and support dual-mode execution: OAuth mode for the 5× subscription pool plus `--bare` + Console API key mode consuming the included $100/mo credits (Console hard cap = $100, i.e., $0 overage).
- **Google AI Pro ($19.99/mo via Antigravity CLI):** 5-hour rolling quota inside a weekly cap (unpublished, subject to change) covering **Gemini 4 Neon** (primary coding/reasoning), **Gemini 4 Carbon** (deep reasoning, shared quota), and **Gemini 4 Hydrogen** (fast/lightweight). Paid AI credit overages stay off ([Antigravity Plans](https://antigravity.google/docs/plans/)).

**Model routing (preserving cross-provider separation):**

| Role | Primary Model | Fallback / Escalation | Quota Pool |
| --- | --- | --- | --- |
| Triage, log condensation, brief formatting | **Claude Haiku 5.5** ($0.10/$0.50 MTok) or **Gemini 4 Hydrogen** | Swap | Max included API credits / AI Pro |
| Planning & Decomposition (Gate 1) | **Claude Opus 5.5** ($4/$20 MTok) | **Claude Fable 5.2** ($8/$40 MTok) only for hardest designs | Max 5× subscription |
| Test / Contract Author & Back-Translator | **Gemini 4 Neon** (high thinking) | **Gemini 4 Carbon** for hard math/numerical specs | Google AI Pro |
| Component Builder | **Claude Sonnet 5.5** ($2/$10 MTok) | **Claude Opus 5.5** → swap to **Gemini 4 Neon** | Max 5× subscription + $100/mo API credits |
| Adversarial Auditor (veto-only) | **Gemini 4 Neon** (audits Claude) | **Claude Sonnet 5.5 / Opus 5.5** (audits Gemini) | Opposite of Builder |

**Honest weekly throughput estimate (inferred; calibrate via SQLite telemetry in Phase 2):**
- An average component (~300 LOC: 1–2 build passes + test-author pass + audit pass) burns ~400K–800K prompt-cached input tokens and ~15K–35K output tokens.
- **Claude Max (100% available):** Sonnet 5.5 for routine builds + selective Opus 5.5 planning sustains roughly **25–45 component builds/week** on the 5× pool, plus **~10–15 extra Sonnet 5.5 builds/week** (and abundant Haiku utility runs) from the included $100/mo (~$25/week) API credits.
- **Google AI Pro (100% available):** Smaller weekly cap than Max; keeping Antigravity on **low-turn, high-leverage roles** (test authoring, back-translation, single-pass audits, rare fallback builds) avoids multi-turn debug burn and sustains roughly **35–60 short sessions/week**, matching Claude's build pace.
- **Net realistic throughput:** **~4–8 medium features/week** (**~20–40 auto-merged components/week**, ~3–6/day) at **1–2 concurrent sessions per provider**; deterministic checks and overnight numerical sweeps run freely on local CPU.

**When a window runs out:**
- Pre-flight: check `agy usage --json`; parse Claude `usage_limit` events (`resets_at`) from `stream-json` ([Errors](https://code.claude.com/docs/en/errors)).
- **5-hour cap hit:** Park that provider until `resets_at + 60s`. Keep running local Docker checks, GitHub polling, and eligible tasks on the other provider—**never** relaxing `builder != auditor` or `test_author != builder`. (Claude builds may spill onto `--bare` Console API key mode within the weekly pacing budget of the included $100/mo credit.)
- **Weekly cap hit:** Park that provider until weekly reset, post one status comment on stalled Feature Issues with resume timestamp, log `hours_blocked_by_quota`, and wait (zero paid overage).

---

## 7. Mapping to OFS (v0.2.0)

| OFS Concept | Disposition | Rationale |
| --- | --- | --- |
| `factory.yaml` | **Keep** | Root config (`schemaVersion: "0.2.0"`), repo list, worker defaults, `x-local:` quota/polling settings. |
| `workers/<name>/worker.md` & `skills/` | **Keep** | Role prompts (`planner`, `test-author`, `builder`, `auditor`, `integrator`) and reusable `SKILL.md` playbooks (numerical testing, Decision Brief). |
| `runners/<name>.yaml` | **Keep** | Agent egress-allowlist containers and `networkPolicy: {}` clean-room check sandboxes. |
| `hooks` & `gates` | **Keep** | Strictest-verdict-wins (`deny > ask > allow`) guardrails inside `factory-gate`; Gate 1, `decision-needed`, Gate 2 pause points. |
| `blueprint` & `stages/` | **Change** | Deterministic Python two-level fan-out/fan-in graph replacing linear stages and LLM-evaluated `when` strings. |
| `automations/` & `scorers/` | **Change** | GitHub-only polling triggers; `scorers/` restricted to veto-only cross-provider Auditor. |
| Verification stack | **Move out** | Owned by each target repository's `.factory/repo.yaml`, not `factory.yaml`. |
| `webhooks/`, Factory API/MCP, `extends: warp/...`, `benchmarks/` | **Drop (v1)** | No home-PC inbound webhooks, Warp runtime, live `/design` MCP, or quota-burning replay benchmarks. |

---

## 8. Adapting to Related Projects

- **Generic (`software-factory` repo):** Python daemon (`factoryd`, `factory-gate`, `factory` CLI), SQLite state, quota governor, GitHub poller/merge queue, OFS `factory.yaml`, generic `workers/` and `skills/`, and container helpers.
- **Per-project surface (≤15-minute setup):** `.factory/repo.yaml`, optional `.factory/Dockerfile.check` (or pinned image), `.github/ISSUE_TEMPLATE/factory-request.yml`, `CODEOWNERS`, GitHub Pro Rulesets (`main`, `feature/*`) with both Apps installed, and optional domain `skills/`.
- **Onboarding:** `factory repo add owner/repo` validates `.factory/repo.yaml`, checks Rulesets/Apps via API, runs the Repo Health Audit in a clean-room container, reports `dark` vs. `assisted`, and registers the repo—zero factory code edits for any new language.

---

## 9. Measurement

All metrics log deterministically to SQLite (`factory stats` CLI + optional weekly digest issue), spending zero LLM quota:
- **Trust:** Spot-check pass rate (20 clean consecutive gates `land_first`), post-merge revert rate on `main`, `factory-gate` rejections by cause, `CONTRACT_FLAW` rate.
- **Autonomy:** Human touches per feature (target ≤2.5), first-pass vs. eventual component auto-merge rate, escalation breakdown.
- **Throughput & Quota:** Features/components merged per week, retries/component, `hours_blocked_by_quota` (5h vs. weekly), included $100 API credit burn rate.
- **Cycle Time:** Intake → Gate 1, Gate 1 → Gate 2 dark time, human wait vs. local compute time.

---

## 10. Risks (Most Serious First)

1. **Weak or uncalibrated repo checks (false confidence):** Shallow tests or loose tolerances can go green on broken code. *Mitigation:* Repo Health Audit downgrades thin repos to `assisted`; Gate 1 opposite-provider tests + back-translation; 10% spot checks.
2. **Spec-to-intent gap & scientific misinterpretation:** Code can satisfy tolerances while answering the wrong engineering question. *Mitigation:* Gate 1 tolerance/assumption approval, visual/tabular Gate 2 briefs, `land_first` banned on analysis work.
3. **Subscription policy & CLI churn:** Both vendors changed headless rules in 2026 (`gemini` retired for AI Pro; Anthropic `--bare` warning and credit shifts). *Mitigation:* Pinned CLI versions, thin adapter layer, dual OAuth + included $100/mo Console API key path.
4. **GitHub Pro ruleset & single-owner edge cases:** GitHub Pro lacks Push Rulesets and Merge Queues, and single-owner review rules have subtle admin behaviors. *Mitigation:* Two Apps, `factory-gate` excluded from `main`'s bypass list, deterministic path checks in `factory-gate`, empirical Phase 0 test.
5. **Single-PC fragility & credential boundary:** Windows reboots, WSL2 RAM spikes, or container escapes. *Mitigation:* Two-user OS isolation, `--network=none` check containers, egress-restricted agent containers, `.wslconfig` caps, GitHub-reconciled SQLite state.
6. **Cross-component numerical or architectural drift:** Passing components can fail when composed. *Mitigation:* Dependent-component re-checks on every `feature/*` merge, `scope: feature` integration checks before Gate 2, intake overlap detection.

---

## 11. Phased Build Plan

Implemented in Python (`asyncio`, `pydantic`, `httpx`, `sqlite3`, `typer`), each phase gated by an executable **exit test**:

- **Phase 0 — GitHub Governance & WSL2 Sandbox (Week 1):** Create `factory-worker` and `factory-gate` Apps, configure GitHub Pro Rulesets on a private test repo, provision WSL2 Ubuntu `systemd`, Linux users `factory-orch`/`factory-gate`, and rootless Docker/Podman.
  - *Exit test:* Automated script confirms on the live private GitHub Pro repo that `factory-worker` cannot push to `main`/`feature/test` or merge its own PR, `factory-gate` cannot merge to `main` unapproved, and `factory-gate` can post `factory/gate` and merge to `feature/test`.
- **Phase 1 — Repo Contract & Clean-Room Gate (Weeks 2–3):** Implement `.factory/repo.yaml` schema, Repo Health Audit, protected-path/hash lock verifier, anti-cheat diff scanner, `--network=none` overlay runner, and serialized merge queue.
  - *Exit test:* On a scientific Python test repo, `factory-gate` auto-merges a valid component PR into `feature/p1` and deterministically rejects 5 adversarial PRs (editing `.factory/repo.yaml`, modifying a locked test, loosening `rtol`, adding `pytest.mark.skip`, editing an out-of-scope file).
- **Phase 2 — `factoryd`, CLI Adapters & Quota Governor (Weeks 3–4):** Build SQLite WAL state machine, conditional GitHub poller, worktree manager, egress-restricted runners for pinned `claude -p` (OAuth + `--bare` Console key) and `agy -p` (`agy usage --json` + `stderr` soft-denial check), and quota parking.
  - *Exit test:* Run a mock multi-step job across both CLIs; `kill -9 factoryd` mid-run and confirm clean restart recovery with zero duplicate PRs; simulate `usage_limit` (`resets_at`) and Antigravity soft-denial `stderr` and verify clean parking and failure detection.
- **Phase 3 — Full Two-Gate Loop & Cross-Provider Pipeline (Weeks 5–6):** Implement OFS loader, Planner + non-blocking questions, opposite-provider Test Author + back-translation, Builder + `CONTRACT_FLAW`, veto-only Auditor, and Decision Brief generator (with plot/table rendering).
  - *Exit test:* Execute one real bold scientific/engineering Feature Issue end-to-end: Intake → Gate 1 → human approval → ≥3 dark auto-merged components → Gate 2 Decision Brief → human merge to `main` with ≤3 human touches and zero component diff reviews.
- **Phase 4 — Multi-Repo Onboarding, Spot Checks & Audit Profile (Weeks 7–8):** Build `factory repo add`, 10% spot-check sampler, `land_first` graduation check, `factory stats`, and `audit_profile: traceability` bundle export.
  - *Exit test:* Onboard a second repo in a different language (e.g., Rust or C++) in <15 min via `.factory/repo.yaml` alone (zero factory code edits); confirm Repo Health Audit blocks auto-merge on a check-less repo; verify `factory stats` and exported traceability bundle.

---

## 12. Sources

- Warp Open Factory Spec (v0.2.0): `https://github.com/warpdotdev/open-factory-spec` (`README.md`, `SPEC.md`)
- Gemini CLI June 18, 2026 transition: `https://github.com/google-gemini/gemini-cli` (`README.md`, `docs/resources/quota-and-pricing.md`)
- Google Antigravity Plans, Headless CLI & Permissions: `https://antigravity.google/docs/plans/`, `https://antigravity.google/docs/cli/headless/`, `https://antigravity.google/docs/learn/permissions-and-unattended-runs/`
- Claude Plans, Agent SDK & Headless Docs: `https://claude.com/pricing`, `https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan`, `https://code.claude.com/docs/en/headless`, `https://code.claude.com/docs/en/legal-and-compliance`, `https://code.claude.com/docs/en/errors`, `https://code.claude.com/docs/en/sandbox-environments`
- GitHub Rulesets, Push Rulesets & Merge Queues: `https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets`, `https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets`, `https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue`
- ImpossibleBench (Test Gaming & Escape Prompts): `https://arxiv.org/abs/2510.20270`
