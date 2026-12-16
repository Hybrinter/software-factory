# Round 2 scores: Claude Fable 5.2

Date: 2026-12-16. Rubric from `docs/council/brief.md` section 7. "Overall" is a judgement, not an
average. Both designs are scored against the owner's answers of 2026-12-16.

## 1. My own `round-2-design.md`

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 8 | Answers the intake question with one approved table per feature and treats numerical correctness and analysis reports as first-class. Still untested against how the owner actually works. |
| Trust | 7 | States which guarantees GitHub enforces, which the gate enforces and which are convention, and makes no claim the repository's checks cannot back. But trust is now capped by check quality the factory does not own, and the owner approves prose, not tests. |
| Autonomy | 8 | Two touches per feature, three with a decision, no diff read, and spot checks folded into acceptance. Repositories with thin checks will start in review mode and need more. |
| Feasibility | 6 | One Python daemon, one gate, two official CLIs, and a build plan with pass-or-fail exits. But the throughput figures are inferred from unpublished limits, the ruleset mechanics on a personal account are unproven until phase 0, and an always-on queue sits at the edge of the subscription terms. |
| Adaptability | 8 | A new repository needs one contract file and a container recipe, and nothing in the factory names a language. Writing a good contract for a repository with weak checks is real work. |
| **Overall** | **7** | A complete design built around the owner's answer on verification, with honest limits. Not yet 9 because its two load-bearing assumptions, enforcement and throughput, are measured only in build phases 0 and 2. |

## 2. Gemini 4 Neon's round 1 position

Scored as written, against the owner's answers that arrived after it. I have not read Gemini's
round 2.

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 6 | The intake loop is right and close to mine. The verification half assumes the factory supplies the tools, and nothing addresses tolerances, convergence or analysis outputs. |
| Trust | 6 | Clean-room verification, hash-locked contracts and the anti-cheat scanner are sound. Gate 1 by issue comment is not tied to a commit or enforceable by GitHub, and "Kani/Hypothesis proofs" overstates. |
| Autonomy | 7 | Two gates and no diff review. A required auditor PASS on the smaller plan can stall every merge. |
| Feasibility | 5 | Lists Gemini CLI as a subscription path, which is false since 18 June 2026; assumes symmetric builder and auditor roles that Google AI Pro cannot carry; needs a toolchain per language. |
| Adaptability | 4 | Per-language tiers and runner images contradict "point the factory at a repository that declares its checks". |
| **Overall** | **5** | Good loop and good anti-tamper ideas, several of which I adopted, on a verification model the owner has since replaced. |

## 3. Blocking objections

Things that must change before I would score the design 9 or higher.

### On Gemini's design (as of round 1)

1. **Remove the factory-owned verification tiers.** Replace the per-language toolchain with a
   contract the repository declares, and say what happens when that contract is missing or thin.
2. **Drop Gemini CLI and re-plan roles around quota.** Antigravity CLI is the only subscription
   path, and Google AI Pro cannot carry building. Say which model does which job.
3. **Make Gate 1 an approving review on the brief PR,** tied to a commit and enforced by a
   ruleset, not an `/approve` comment.
4. **Give the auditor a fallback.** State what merges do when the auditing vendor's window is
   empty; a required PASS with no fallback stops the factory.
5. **Cover numerical and analysis work:** who approves a tolerance, what a missed numerical
   target becomes, and how a report is accepted.

### On my own design

1. **Enforcement is unproven on a personal account.** The expected-source status check,
   code-owner approval of app-authored PRs, and the agent App's inability to change workflows
   must pass the phase 0 test. If any fails, section 4.2 needs a different mechanism.
2. **Throughput is an inference.** "Two to four features a week" rests on limits neither vendor
   publishes. Phase 2 must measure quota per merged component before anyone relies on it.
3. **Staging and promoting acceptance checks is untried.** It assumes a repository's test runner
   ignores `specs/**` and collects a declared directory. That needs to hold in at least two
   languages in phase 3.
