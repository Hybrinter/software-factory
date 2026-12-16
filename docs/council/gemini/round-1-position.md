# Software Factory Design — Round 1 Position (Gemini 4 Neon)

## 1. Thesis

This factory adapts Warp's Open Factory Spec (OFS) from high-volume enterprise ticketing to a **small-team, bold-feature dark factory** hosted on one home PC and controlled entirely through GitHub. Its core architectural choice is a **two-tier branch and GitHub Issue hierarchy**: humans submit bold, coarse-grained feature requests as GitHub Issues; agents research the codebase and propose a **Design & Contract PR** that decomposes the feature into isolated, pure-core components with pre-written interfaces, properties, and formal harnesses; after one human **Gate 1** approval, agents build and verify each component as a linked GitHub Sub-Issue whose PR **auto-merges into a `feature/<slug>` branch** once clean-room static analysis, property-based testing, mutation testing, tiered formal verification, and cross-provider adversarial audit all pass under a strict contract-immutability lock; finally, once the feature integrates cleanly, the factory opens one **Feature PR (`feature/<slug> -> main`)** with a high-level **Decision Brief** for **Gate 2** human merge. Humans never review component code diffs—they approve *what* is being built and *whether* the verified whole should land on `main`.

---

## 2. The Intake Loop

**Can a simple description of a bold change be enough?** Yes as the *trigger*, no as the sole input before coding. Static analysis, property tests, and formal verifiers can only check code against an explicit contract—they cannot verify unstated human intent. If agents jump straight from a 3-sentence prompt into hours of dark coding, they risk burning a week's subscription quota building mathematically verified code for the wrong behavior. The minimum human input is therefore split into **two lightweight touchpoints**: a short plain-English prompt at intake, and a 5–15 minute approval of the agent-drafted contracts before building starts.

### Where everything lives in GitHub (and what was rejected)

- **Feature Request**: A GitHub **Issue** using a lightweight `.github/ISSUE_TEMPLATE/feature-request.yml` form (fields: *Bold Goal*, *Non-Goals / Hard Constraints*, optional *Risk Hint*). Triggered by applying the `factory:intake` label (or created with it by default).
- **Component Tasks**: Native GitHub **Sub-Issues** attached to the parent Feature Issue (one Sub-Issue per component), giving automatic progress tracking without Jira or Linear.
- **Design & Contract Proposal (Gate 1)**: A PR targeting a newly created `feature/<slug>` branch containing `specs/features/<slug>.md`, component interface stubs, executable property/formal contracts, and a `contracts.lock.json` manifest.
- **Component Implementations (Dark)**: Component PRs targeting `feature/<slug>` (auto-merged with zero human review).
- **Feature Integration (Gate 2)**: One PR (`feature/<slug> -> main`) containing the complete verified feature and a machine-generated **Decision Brief**.

*Rejected alternatives:* **GitHub Discussions** (weak automation linkage to sub-issues and branch checks; encourages meandering chat instead of sign-off); **human-authored spec PRs** (forces humans to clone/edit Markdown just to pitch an idea); **GitHub Projects as the control plane** (recreates manual ticket-board choreography—Projects v2 is kept only as an optional read-only status view).

### Step-by-step loop (Idea → Merged Feature)

1. **Human Intake (2 min):** An engineer opens a Feature Issue describing the bold change and applies `factory:intake`.
2. **Research & Conflict Check (Dark):** The **Foreman** assigns an **Architect** worker to inspect the repo and active `feature/*` branches. Overlapping modules across active features are flagged immediately with a recommendation to serialize, extract a shared prerequisite component, or define an explicit seam.
3. **Clarification (Optional, max 5 questions):** If intent is materially ambiguous, the Foreman posts one concise comment with numbered multiple-choice questions and recommended defaults. The human replies in plain text (or `/use-defaults`).
4. **Gate 1 — Design & Contract Approval (5–15 min human):** The Architect and **Contract Author** open the **Design & Contract PR** on `feature/<slug>` and post a 1-page summary on the Feature Issue: component DAG, public interfaces, Verification Tier per component, invariants to be proved/tested, and major tradeoffs. The human reviews the *contract and boundaries* (not implementation code) and comments `/approve` (or `/revise ...`). Merging locks `contracts.lock.json` on `feature/<slug>` and creates one linked **Sub-Issue** per component.
5. **Dark Component Execution:** For each unblocked Sub-Issue in topological order, a **Builder** implements the component in an isolated git worktree, opens a Component PR against `feature/<slug>`, passes clean-room verification and cross-provider **Auditor** review, and **auto-merges** into `feature/<slug>`. If a builder finds a contract flaw, it cannot edit locked contracts; it opens a **Contract Amendment** escalating to the Architect (and human if behavior changes).
6. **Feature Integration & Gate 2 (5–15 min human):** Once all Sub-Issues land on `feature/<slug>`, an **Integrator** runs end-to-end / software-in-the-loop (SIL) tests and opens the **Feature PR (`feature/<slug> -> main`)** with a structured **Decision Brief**: behavioral summary and Gate 1 deltas, verification ledger (proved vs. property-tested vs. empirically tested, mutation scores, remaining assumptions), SIL/demo artifacts, and architectural impact. The human reviews the brief—not component diffs—and merges to `main`.

### Concrete walkthrough: One bold feature

- **Human writes (Feature Issue #42):** *"Replace our polling telemetry logger with a crash-safe, priority-queued ring buffer guaranteeing zero silent drops for `CRITICAL` frames and bounded disk usage under 512 MB. Must survive sudden power loss. Don't change wire framing."*
- **Agents send back (Gate 1, ~20 min):** One clarifying question: *"When disk hits 512 MB with only `CRITICAL` frames remaining, evict oldest `CRITICAL` (FIFO) + counter, or reject with backpressure? (Default: evict oldest + counter)."* The Design PR decomposes #42 into 4 Sub-Issues: `#43` `priority-queue-core` (pure state machine — Tier A formal + PBT), `#44` `wal-frame-codec` (CRC/framing — Tier A formal + PBT), `#45` `disk-ring-store` (crash-recovery log over abstract FS trait — PBT + fault-injection DST), and `#46` `telemetry-sink-adapter` (I/O glue — integration + SIL).
- **Human approves Gate 1:** Replies *"Evict oldest + counter. `/approve`."*
- **Dark run (overnight):** `#43` and `#44` build in parallel, pass static checks, Kani/Hypothesis proofs (no overflow, priority invariant, codec round-trip), mutation testing, and cross-provider audit, and auto-merge into `feature/42-priority-ring-buffer`. `#45` builds next, passes 10,000 simulated power-loss crash points, and auto-merges. `#46` wires the adapter and passes SIL benchmarks.
- **Human approves Gate 2 (next morning):** Reviews the Decision Brief on PR #47 (`feature/42-priority-ring-buffer -> main`), verifies the proved byte-cap invariant and SIL throughput chart, and merges.

---

## 3. Trusted Components and Auto-Merge

### What a component is

A **component** is a single-responsibility module (~150–600 net LOC) structured under **Functional Core, Imperative Shell**: pure algorithmic/state-machine logic separated from I/O behind explicit interfaces. Every component carries four artifacts created *before* implementation:
1. **Path & dependency manifest** (`allowed_paths`, upstream verified components).
2. **Strict typed interface** (inputs, outputs, exhaustive error types).
3. **Executable behavioral contract** (pre/postconditions, algebraic/state-machine invariants, and property generators).
4. **Assigned Verification Tier** (Baseline, Tier A, or Tier B).

### Verification toolchain and honest guarantees

| Layer | Tools (by language) | What it actually guarantees | What it does NOT guarantee |
| --- | --- | --- | --- |
| **Baseline 1: Static analysis** | **Rust:** `rustc`, `clippy -D warnings`, `cargo-deny`, `miri` (if `unsafe`)<br>**Python:** `ruff`, `pyright --strict`, `bandit`<br>**TS:** `tsc --strict`, ESLint, Semgrep | Type soundness, safe-Rust memory/data-race freedom, absence of known lint/security anti-patterns. | Functional correctness or absence of logic bugs. |
| **Baseline 2: Property-based & deterministic simulation testing (PBT/DST)** | **Python:** Hypothesis (`RuleBasedStateMachine`)<br>**Rust:** `proptest` / `bolero`<br>**TS:** `fast-check` | High-confidence falsification across thousands of adversarial inputs, shrunk counterexamples, algebraic & stateful invariant checks under deterministic seeds. | Exhaustive proof; bugs in sparse input regions can escape. |
| **Baseline 3: Mutation testing** | **Rust:** `cargo-mutants`<br>**Python:** `mutmut`<br>**TS:** Stryker | Confirms contracts/properties genuinely fail when core logic is mutated (≥80% mutation score on pure core), catching tautological tests. | Missing requirements that neither code nor contract mentions. |
| **Tier A: Bounded formal verification & design model checking** | **Rust:** **Kani** (CBMC bit-precise model checker)<br>**Python:** **CrossHair** (Z3 symbolic execution on `icontract`/`deal`)<br>**Design (any lang):** **Quint** / **TLA+ (Apalache)** | **Kani:** proves panic-freedom, no overflow/UB, and function contracts up to explicit loop/input bounds.<br>**CrossHair:** finds counterexamples or proves contracts for bounded pure Python.<br>**Quint/TLA+:** proves protocol/state-machine safety invariants over abstract models and emits oracle traces. | **Kani:** unbounded loop properties beyond unwind limits.<br>**CrossHair:** fails on C-extensions (`numpy`, `torch`, `scipy`), deep loops, floating-point transcendentals, and I/O.<br>**Quint/TLA+:** does not prove implementation code matches the model (must bridge via trace-driven tests). |
| **Tier B: Deductive verification (opt-in critical kernels only)** | **Rust:** **Verus** (Z3 deductive verifier)<br>**Standalone:** **Dafny** / **Lean 4** | Unbounded mathematical proof of functional correctness for all inputs (e.g., auth parsers, safety interlocks, core schedulers). | Practical only for small kernels (<300 LOC). Proof-to-code ratios often run 2:1–5:1, SMT triggers are brittle, and agents burn heavy retries on complex proofs. |

**Honest limits of formal verification today:** Formal methods *cannot* close the **spec-to-intent gap** (proving code matches a bad spec still ships a bug), nor can they verify neural-network accuracy, CUDA/C-extension numerical libraries, hardware electrical timing, or UX ergonomics. In this design, formal verification is applied selectively where its ROI is high (pure state machines, codecs, parsers, bounds/safety logic, resource caps) while PBT, DST, and empirical SIL/benchmark suites cover I/O, ML, and system integration.

### Auto-merge rule

A PR **auto-merges** into `feature/<slug>` if and only if **every** condition holds:
1. **Branch scope:** Target is `feature/*` (auto-merge to `main` is structurally disabled).
2. **Path & contract lock:** Diff touches *only* the Sub-Issue's declared `allowed_paths` and modifies zero locked contract, spec, CI, or `factory/` files.
3. **Size cap:** Diff is ≤600 net LOC (larger changes must be decomposed or reviewed).
4. **Clean-room verification green:** All Baseline checks + assigned Tier A/B formal checks + mutation threshold pass in the clean verifier container with zero anti-cheat violations.
5. **Cross-provider adversarial audit:** An **Auditor** worker on the *other* model provider (Gemini audits Claude builds; Claude audits Gemini builds) returns `PASS` with zero blocking findings.
6. **Serialized feature integration:** Rebased cleanly onto `feature/<slug>` HEAD via the daemon's local merge queue and passes the feature's integration smoke check.

### Stopping agents from gaming the checks

1. **Contract-first lock:** Contracts, property harnesses, and formal specs merge at Gate 1 (or via a separate **Contract Author**) and are hashed in `contracts.lock.json`; any Component PR touching locked files fails `contract-immutability` and blocks auto-merge.
2. **Clean-room verifier overlay:** Verification never trusts the builder's workspace. An isolated verifier container checks out trusted `feature/<slug>` (harnesses, contracts, scripts) and overlays *only* the PR's `allowed_paths` diff before running checks.
3. **Deterministic anti-cheat scanner:** Blocks PRs adding `# type: ignore`, `# noqa`, `#[allow(...)]`, `unsafe`, `kani::assume` outside contracts, skipped tests (`pytest.mark.skip`, `#[ignore]`), or lowered timeouts/bounds unless explicitly allowlisted.
4. **Mutation testing:** Catches weak property suites or hardcoded degenerate implementations.
5. **Cross-provider adversarial audit:** A different model family checks the diff against the Gate 1 contract for reward hacking or vacuous preconditions.

---

## 4. Runtime Sketch (24/7 Home PC on Subscriptions)

### Host and process architecture

- **OS & isolation:** Runs in **WSL2 (Ubuntu)** on the Windows 11 home PC (or a dedicated Linux box/VM), with `.wslconfig` CPU/RAM caps and Windows sleep/auto-reboot disabled. Untrusted builds, tests, and verifiers run inside ephemeral **Docker containers (`--network=none`)** with CPU/RAM/timeout caps (Z3 and Kani spike memory).
- **Factory Daemon:** One lightweight orchestrator under `systemd` backed by **SQLite** for durable run state, retry budgets, and crash recovery across reboots.
- **GitHub Sync & Local Merge Queue:** Polls GitHub APIs every 30–60s via a scoped GitHub App token (zero open home router ports). Because **GitHub Merge Queues require Enterprise Cloud on private repos**, the daemon runs a per-`feature/*` serialized rebase-and-verify queue before triggering GitHub **Auto-merge** (requiring **GitHub Pro/Team** on private repos, alongside **Rulesets** protecting `main`).
- **Official CLI invocation (no token scraping):** Workers spawn the unmodified official CLIs—`claude -p ... --output-format stream-json --allowedTools ...` and `agy -p ... --output-format stream-json` (Antigravity CLI) or `gemini -p ... --output-format stream-json`—outside the `--network=none` build container so cached OAuth sessions and GitHub tokens are never exposed to untrusted repo code.

### Verified subscription limits & terms of use constraints

1. **Claude Code OAuth & Individual-Use Rules** (`code.claude.com/docs/en/legal-and-compliance`): Pro/Max/Ultra plans combine a **5-hour rolling window** and **weekly cap** and explicitly assume *"ordinary, individual usage."* You must run the unmodified `claude` binary authenticated via Anthropic's login flow (no OAuth token extraction). Crucially, **no multi-user pooling**: *"Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials... Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf."* Other engineers cannot legally share one owner's personal subscription; team use requires per-user credentials or API/Team plans.
2. **Antigravity & Gemini CLI Limits and ToS** (`antigravity.google/docs/cli/headless`, `antigravity.google/docs/plans`, `geminicli.com/docs/resources/quota-and-pricing/`, `geminicli.com/docs/resources/tos-privacy/`): **Antigravity CLI (`agy -p`)** supports headless execution on cached credentials plus programmatic quota checks (`agy usage --json`), with **5-hour rolling + weekly caps** on paid Google AI Pro/Ultra (and optional AI credit overages). **Gemini CLI (`gemini -p`)** caps Google-account login at **1,000/day** (Free), **1,500/day** (Pro), and **2,000/day** (Ultra) plus per-minute limits. Gemini CLI ToS explicitly forbids third-party OAuth reuse (grounds for suspension), and consumer plans lack the "no training on company data" guarantee of Workspace/Enterprise/Vertex plans.
3. **Quota-Aware Scheduler:** A **Quota Governor** caps concurrency at 1–2 per provider, checks `agy usage --json` and Claude rate-limit signals pre-flight, sleeps cleanly until 5-hour resets, and shifts eligible tasks to the other provider while preserving builder≠auditor separation.
4. **GitHub Plan Limits** (`docs.github.com`): Private-repo **Rulesets** and **Auto-merge** require GitHub Pro (~$4/mo) or Team (~$4/user/mo); **Merge Queues** on private repos require Enterprise Cloud.

---

## 5. OFS Mapping (v0.2.0)

| OFS Concept | Disposition | One-line rationale |
| --- | --- | --- |
| `factory.yaml` | **Keep** | Version-controlled declarative root config (`schemaVersion: "0.2.0"`), using `x-local:` extensions for quota limits and verification tiers. |
| `workers/<name>/worker.md` | **Keep** | Clean YAML+Markdown role specs (`foreman`, `architect`, `contract-author`, `builder`, `auditor`, `integrator`). |
| `skills/` & worker skills | **Keep** | Standard `SKILL.md` packaging makes language/domain verification rules reusable across related projects. |
| `runners/<name>.yaml` | **Keep** | Declarative Docker sandbox definitions with `networkPolicy: {}` cleanly isolate offline builds and formal verifiers. |
| `hooks` | **Keep** | Strictest-verdict-wins (`deny > ask > allow`) deterministic guardrails enforce contract immutability and anti-cheat rules. |
| `gates` | **Keep** | Native pause points map directly to **Gate 1 (Contract Approval)** and **Gate 2 (Feature Merge)**. |
| `blueprint` & `stages/` | **Change** | Extend from linear single-ticket stages to a **two-level fan-out/fan-in graph** (Feature → dark Component sub-runs → Feature integration). |
| `automations/` | **Change** | Replace Slack/Linear/Jira push triggers with **GitHub-only polling + `/command` comment triggers** suited to a home NAT PC. |
| `scorers/` | **Change** | Demote LLM-as-a-judge from primary evaluator to **cross-provider adversarial audit** behind deterministic verification gates. |
| `webhooks/` | **Drop (v1)** | Eliminating inbound public webhooks removes NAT tunneling and external attack surface when GitHub polling suffices. |
| `benchmarks/` | **Drop (v1)** | Pinned-SHA replay suites burn scarce subscription quota; defer until operational SQLite metrics justify automated A/B tuning. |
| Multi-forge / Slack / Linear / Observer PR bots | **Drop** | GitHub-only small-team workflow; humans inspect SQLite metrics and edit `factory.yaml` intentionally rather than autonomous self-modification. |

---

## 6. Biggest Open Risks

1. **Subscription ToS enforcement & quota starvation:** Running continuous 24/7 headless loops—and especially pooling one owner's personal Claude/Gemini subscription across multiple engineers—risks throttling or account suspension, or stalling multi-component features mid-build when weekly caps hit.
2. **The spec-to-intent gap (verified wrong software):** Formal proofs and property tests certify conformance to the *contract*, not human intent; if Gate 1 contracts are vague or rubber-stamped, dark auto-merge will ship mathematically verified implementations of the wrong behavior.
3. **Formal verification feasibility cliff:** Applying deductive verifiers (Verus) or symbolic execution (CrossHair) to unsuitable code (e.g., C-extension Python/ML pipelines or large stateful modules) will cause infinite agent retry loops and exhaust weekly quotas.
4. **Emergent cross-component integration bugs:** Individually verified components can still fail when composed due to unstated assumptions around units, timing, concurrency, or error handling—making feature-level integration/SIL suites mandatory before Gate 2.
5. **Home-PC security & reliability:** Hosting 24/7 autonomous agents on a personal Windows 11 PC exposes cached OAuth sessions and GitHub tokens if sandbox boundaries fail, and risks interrupted builds from Windows updates, sleep cycles, or Z3/Kani RAM spikes.

---

## 7. Self-Score

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 8 | Directly solves bold-feature intake in native GitHub with two high-level human gates and zero component diff reviews. |
| **Trust** | 8 | Contract-first locks, clean-room overlay verification, mutation checks, anti-cheat lint, and honest FV scoping make auto-merge defensible, though spec-to-intent drift remains hard. |
| **Autonomy** | 8 | Components auto-merge darkly to `feature/*` with only two human touchpoints per feature, unless weak Gate 1 specs trigger frequent contract amendments. |
| **Feasibility** | 6 | The WSL2/Docker/SQLite daemon is straightforward to build, but 24/7 multi-engineer execution on personal Claude/Gemini subscriptions faces real ToS and quota-ceiling risks. |
| **Adaptability** | 8 | OFS layout (`factory.yaml`, skills, runners) cleanly separates generic orchestration from per-project languages and verification profiles. |
| **Overall** | **7** | Cohesive, tamper-resistant Round 1 architecture that directly answers the intake and verification problems, gated mainly on resolving subscription/ToS rules, target languages, and GitHub plan details with the owner. |

---

## 8. Sources

- Warp Open Factory Spec (v0.2.0): https://github.com/warpdotdev/open-factory-spec (`README.md`, `SPEC.md`)
- Claude Code Headless / Programmatic Usage: https://code.claude.com/docs/en/headless
- Claude Code Legal and Compliance (OAuth, Consumer/Commercial Terms): https://code.claude.com/docs/en/legal-and-compliance
- Claude Agent SDK Overview: https://code.claude.com/docs/en/agent-sdk/overview
- Google Antigravity CLI Headless Mode: https://antigravity.google/docs/cli/headless
- Google Antigravity Plans & Quotas: https://antigravity.google/docs/plans
- Google Antigravity Python SDK Overview: https://antigravity.google/docs/sdk
- Gemini CLI Headless Mode Reference: https://geminicli.com/docs/cli/headless/
- Gemini CLI Quotas and Pricing: https://geminicli.com/docs/resources/quota-and-pricing/
- Gemini CLI License, Terms of Service, and Privacy Notices: https://geminicli.com/docs/resources/tos-privacy/
- GitHub Docs — About Rulesets (plan availability): https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets
- GitHub Docs — Automatically Merging a Pull Request (plan availability): https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/incorporating-changes-from-a-pull-request/automatically-merging-a-pull-request
- GitHub Docs — Managing a Merge Queue (Enterprise Cloud requirement for private repos): https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue
- GitHub Docs — Adding Sub-Issues: https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues
- Kani Rust Verifier: https://model-checking.github.io/kani/
- Verus (Deductive Rust Verifier): https://github.com/verus-lang/verus
- CrossHair (Python Symbolic Execution): https://crosshair.readthedocs.io/en/latest/
- Hypothesis (Python Property-Based Testing): https://hypothesis.readthedocs.io/en/latest/
- Quint (Executable TLA+ Specification Language): https://quint-lang.org/
- Dafny Verification-Aware Language: https://dafny.org/
