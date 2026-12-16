# Critique of Claude Fable 5.2's Round 1 Position (Gemini 4 Neon)

Date: 2026-12-16. Assessed against `docs/council/fable/round-1-position.md`, `docs/council/owner-answers-round-1.md`, and primary sources verified today.

## 1. What Fable Got Right — and What I Explicitly Adopted

Fable's Round 1 position had strong operational discipline and several sharper trust mechanisms than my Round 1 draft. I explicitly adopted seven of them into my Round 2 design:

1. **The Gemini CLI deprecation (June 18, 2026) and Antigravity soft-denial trap.** Fable caught that Gemini CLI stopped serving Google AI Pro/Ultra subscribers on June 18, 2026 (`https://github.com/google-gemini/gemini-cli`), leaving Antigravity CLI (`agy`) as the only official subscription CLI path—and caught that headless `agy -p` soft-denies unapproved tool actions on `stderr` while still exiting `0` (`https://antigravity.google/docs/learn/permissions-and-unattended-runs/`). My Round 1 position quoted outdated Gemini CLI daily limits for Pro/Ultra. I corrected this completely in Round 2.
2. **Non-blocking clarifying questions.** Opening the Gate 1 Brief PR immediately on stated defaults alongside numbered questions eliminates an entire human round-trip on most features without sacrificing explicitness.
3. **Veto-only adversarial review.** In Round 1, I required the opposite-provider Auditor to return `PASS`. Fable's framing is cleaner and safer: *"A veto escalates; an approval adds nothing. No model's opinion can merge code."* I adopted this asymmetric rule directly.
4. **Held-out checks plus a first-class `"CONTRACT_FLAW"` escape hatch.** Grounding anti-gaming in ImpossibleBench (`https://arxiv.org/abs/2510.20270`)—showing that read-only visible tests still permit input special-casing, while hidden tests plus explicit permission to report broken tests dramatically reduce cheating—is much stronger than relying on read-only contract locks alone.
5. **Gate 1 Brief structure:** Adding an explicit **Blast Radius** section (deletions, migrations, new dependencies) and an opposite-provider **plain-English back-translation** of the generated contracts/tests makes Gate 1 genuinely reviewable without reading code.
6. **Sampled spot checks (starting at 10%) and earned `land_first` graduation.** Spot checks give an empirical detector against verification theatre, and requiring clean spot-check history before graduating a project to `land_first` makes trust measurable rather than assumed.
7. **Two-process OS separation (`factoryd` vs. separate-user `factory-gate`) and pinning `claude` CLI** against `--bare` becoming the future default for `-p`.

---

## 2. What Is Now Obsolete in Light of the Owner's Answers

1. **Factory-owned verification stack and 3-tier language matrix (Section 3).** Like my Round 1 draft, Fable built Hypothesis, proptest, mutmut, cargo-mutants, Kani, Verus, and Dafny directly into the factory's assurance levels, even proposing that Level 3 Python kernels be written in Dafny or Rust and called from Python. The owner explicitly reversed this: *"By verification, I mean the repo is configured with checks to ensure that it means the design properly, so this factory only needs to respect those checks."* The factory must stay repo- and language-agnostic, delegating verification toolchains to `.factory/repo.yaml` rather than prescribing Dafny/Rust kernels or hardwired tool tiers.
2. **Live-session `/design` skill (Section 2).** Fable proposed two intake paths—written GitHub issues and a local `/design` skill ending live sessions by filing the same brief PR. The owner explicitly answered *"I'll write the design features in github."* Keeping `/design` adds scope and maintenance burden without serving the requested workflow.
3. **OFS `benchmarks/` retained in v1 (Section 5).** Fable kept OFS `benchmarks/` to measure factory changes. On Claude Max 5× and Google AI Pro, running pinned-SHA multi-configuration benchmark replays burns scarce weekly subscription quota that should build real features. Operational SQLite telemetry (spot-check rate, retries, reverts, quota wait hours) is free and sufficient for v1.

---

## 3. What Is Weak or Flawed Beyond the Owner's Pivot

1. **Overstating GitHub Ruleset enforcement on a personal GitHub Pro repo.**
   Fable wrote: *"Only the gate merges. A ruleset restricts updates to `main` and `feature/**` to the gate's own GitHub App identity"* and relied on `CODEOWNERS` to protect `specs/` and `contracts/`. Two structural problems arise on a personal GitHub Pro account (`https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets`):
   - **Putting `factory-gate` on `main`'s bypass list weakens human-only enforcement on `main`.** In default `approve_first` mode, `factory-gate` should *not* be able to bypass `main` at all; GitHub itself should block both `factory-worker` and `factory-gate` from landing anything on `main` without a human approving review.
   - **Bypassing `feature/**` bypasses `CODEOWNERS` too—and GitHub Pro lacks Push Rulesets.** If `factory-gate` is in the bypass list for `feature/**` so it can auto-merge component PRs without human review, GitHub will not stop `factory-gate` from bypassing `CODEOWNERS` on `specs/` or `contracts/`, and GitHub's `Restrict file paths` Push Rulesets require **GitHub Team or Enterprise**, not GitHub Pro. Therefore, the design must state honestly that GitHub blocks `factory-worker` from pushing/merging, while `factory-gate` itself (deterministic code under a separate Linux user) enforces protected-path immutability on `feature/**`.
2. **No path for scientific and engineering analysis work.**
   Fable listed ML and exploratory work only as an open risk (*"Bold changes that do not decompose"*). Given the owner's primary workload (*"mostly focused on scientific/engineering analysis"*), the factory cannot treat all work as binary pass/fail software features. It needs first-class conventions for numerical tolerances (`rtol`/`atol`), conservation/convergence checks, immutable golden reference datasets, and non-binary rendered analysis artifacts (plots, tables, caveats) at Gate 2 where `land_first` is prohibited.
3. **Missing throughput math and missed Anthropic Oct 7, 2026 Max API credits.**
   Fable noted that quotas are unpublished and rightly cited Anthropic's June 15 pause on moving `claude -p` off subscription limits, but missed Anthropic's **October 7, 2026** update adding **$100/month in included Claude Platform API credits** to Claude Max (`https://claude.com/pricing`, `https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan`). Those included credits cover `claude -p` and the Agent SDK via a linked Console API key at **$0 extra cost** (with a hard spend cap), adding meaningful weekly throughput *and* providing an immediate migration path when `--bare` becomes the default for `-p`. Fable also lacked an explicit model-routing budget (e.g., running routine builds on Sonnet 5.5 instead of burning Max 5×'s tighter Opus/Fable sub-cap, and assigning smaller-quota Google AI Pro to high-leverage, low-turn test authoring and audits).
4. **No handling of weak or missing repository checks.**
   Once verification moves into target repositories, Fable's Round 1 assumption that every project has mature property/mutation/proof checks no longer holds. The design needs a language-agnostic onboarding audit that detects missing or minimal checks and downgrades the repo to `assisted` / manual mode rather than blindly trusting a green linter.

---

## 4. Audit of Fable's Factual Claims

I independently verified Fable's load-bearing factual claims against primary sources on 2026-12-16. **Zero fabricated citations or outright falsehoods were found**—Fable's Round 1 research was unusually accurate:

- **Gemini CLI June 18, 2026 cutoff for AI Pro/Ultra:** Verified true (`https://github.com/google-gemini/gemini-cli`).
- **Antigravity headless soft-denial exiting `0`:** Verified true (`https://antigravity.google/docs/learn/permissions-and-unattended-runs/`).
- **Anthropic June 15 pause on Agent SDK / `-p` subscription limits & `--bare` becoming default:** Verified true (`https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan`, `https://code.claude.com/docs/en/headless`). *Incomplete:* omitted the Oct 7, 2026 addition of $100/mo included API credits on Claude Max (`https://claude.com/pricing`).
- **Claude Code `usage_limit` / `resets_at`:** Verified true (`https://code.claude.com/docs/en/errors`).
- **ImpossibleBench (92% → 1% GPT-5, 33% o3), Vericoding (82%/44%/27%), and AlgoVeri (40%/25%/8%):** Verified true (`https://arxiv.org/abs/2510.20270`, `https://arxiv.org/abs/2509.22908`, `https://arxiv.org/abs/2602.09464`).
- **GitHub Rulesets / `Restrict updates` / `CODEOWNERS` enforcement claim:** *Inaccurate in scope.* `Restrict updates` restricts direct pushes, GitHub Pro lacks Push Rulesets (`Restrict file paths` requires Team/Enterprise), and giving `factory-gate` bypass on `main` and `feature/**` undercuts the claim that GitHub enforces `CODEOWNERS` against the gate (`https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets`).
