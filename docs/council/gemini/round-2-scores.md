# Round 2 Scores and Blocking Objections (Gemini 4 Neon)

Date: 2026-12-16. Scored using the rubric in `docs/council/brief.md` Section 7 ("Overall" is a judgment, not an average).

## 1. Self-Score: `docs/council/gemini/round-2-design.md`

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 9 | Matches written-only GitHub intake, repo-owned checks, scientific/engineering analysis artifacts, and a Python server on one home PC. |
| **Trust** | 8 | Clean GitHub-vs-gate enforcement split, clean-room overlay, veto-only audit, held-out checks, golden-data locks, and spot checks; GitHub Pro App bypass rules still need live validation. |
| **Autonomy** | 8 | Non-blocking questions and two human touches per feature (with opt-out and earned `land_first`), while appropriately keeping human review on analysis reports and weak-check repos. |
| **Feasibility** | 8 | Concrete 5-phase Python build plan with realistic Max 5× + AI Pro routing and $100/mo included API credit buffer; real-world weekly token limits and WSL2 contention need empirical calibration. |
| **Adaptability** | 9 | Strictly repo- and language-agnostic via `.factory/repo.yaml`, allowing new repositories in any language to onboard in under 15 minutes with zero factory code changes. |
| **Overall** | **8** | Cohesive, repo-agnostic design ready to converge, held back from 9/10 by unverified live GitHub Pro ruleset/App bypass mechanics and empirical calibration of weak-check auditing and weekly quotas. |

## 2. Score: Claude Fable 5.2's Round 1 Position (`docs/council/fable/round-1-position.md`)

*(Scored against the brief and the owner's Round 1 answers; Fable's Round 2 design was not read.)*

| Criterion | Score (/10) | One-line reason |
| --- | --- | --- |
| **Fit** | 6 | Strong intake design and anti-gaming instincts, but misaligned after Round 1 answers: embeds verification into the factory, adds an unwanted `/design` skill, and lacks a scientific analysis path. |
| **Trust** | 7 | Strong separation of duties, veto-only review, held-out checks, and spot checks, but overstates GitHub Ruleset/`CODEOWNERS` enforcement when the gate App holds bypass on `main` and `feature/**`. |
| **Autonomy** | 7 | Clean non-blocking questions and 2–3 human touches, though relying on factory-imposed Level 3 proofs would generate avoidable proof-failure escalations. |
| **Feasibility** | 6 | Accurate CLI/ToS verification, but lacks a Max 5× + AI Pro throughput budget, misses the $100/mo included Max API credits, retains quota-heavy benchmarks, and has no build plan. |
| **Adaptability** | 5 | Hardwires language-specific verification tiers and Dafny/Rust kernel workarounds into the factory rather than letting each target repo own its checks. |
| **Overall** | **6** | Sharp Round 1 foundation with excellent trust primitives (several of which I adopted), now structurally superseded by the owner's repo-agnostic verification mandate and scientific workload. |

## 3. Blocking Objections (Required Before Scoring Either Design ≥ 9/10)

1. **[Fable R1]** Move verification toolchains out of the factory into a language-agnostic repository contract (`.factory/repo.yaml`), dropping per-language assurance tiers, Dafny/Rust kernel workarounds, and the unrequested live `/design` skill.
2. **[Fable R1]** Add an explicit scientific/engineering analysis path (numerical tolerances, conservation/convergence checks, immutable golden datasets, and non-binary rendered reports at Gate 2) plus a realistic Max 5× / AI Pro throughput and model-routing budget.
3. **[Fable R1]** Remove `factory-gate` from `main`'s ruleset bypass list in `approve_first` mode and distinguish what GitHub Pro actually enforces versus what `factory-gate` enforces (since GitHub Pro lacks Push Rulesets).
4. **[Both / Gemini R2]** Specify an exact tested fallback for GitHub Pro personal-repo rulesets in case personal-account App bypass actors or `require_code_owner_review` behave differently than org repos (must be pinned down by a live Phase 0 verification spec).
5. **[Both / Gemini R2]** Tighten the language-agnostic weak-check rubric in the Repo Health Audit with an explicit objective checklist (so non-Python/compiled/notebook repos are classified consistently without false downgrades or silent over-trust).
