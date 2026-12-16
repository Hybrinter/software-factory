# Round 2 critique of Gemini 4 Neon's round 1 position

Date: 2026-12-16. By Claude Fable 5.2. I read `gemini/round-1-position.md` and
`gemini/round-1-questions.md`, and nothing from Gemini's round 2.

The two positions agree on the shape of the loop: an issue, a brief approved as a pull request,
dark components on a feature branch, and one acceptance. That agreement was reached independently
and I take it as settled. The owner's answers were written after both positions, so "obsolete"
below is not a criticism of the work at the time. It applies equally to my own round 1.

## 1. What Gemini got right, and what I am adopting

| From Gemini's position | What I do with it |
| --- | --- |
| **Clean-room verifier.** Checks run from the trusted branch, never from the builder's workspace | Adopted. Stated more precisely than mine. My gate reads the contract from the base branch and runs it on the merge result after confirming protected files are unchanged |
| **Hash-locked contracts** (`contracts.lock.json`) | Adopted. `plan.yaml` records the hash of each approved acceptance check, and the gate compares bytes |
| **`allowed_paths` per sub-issue and a size cap in the merge rule** | Adopted. Both are in condition 1 of my auto-merge rule. The cap moves into the repository's contract |
| **Deterministic anti-cheat scanner** for suppressions and skips | Adopted, but the pattern list now belongs to the repository (`forbid_added`), because it is language-specific |
| **`agy usage --json` as a pre-flight quota check** | Adopted. I verified it exists (Antigravity CLI v1.5.22 and later). My round 1 only read the limit after hitting it |
| **Keep model credentials away from untrusted repository code** | Adopted and taken further: agents now hold no GitHub credential at all, and check containers get no credential of any kind |
| **Conflict check against active feature branches before the brief** | Adopted |
| **Ask first when intent is materially ambiguous** | Partly adopted. Questions still travel with the brief by default, because one sitting is cheaper for the owner than two. When the planner cannot choose a default without guessing the purpose, it now asks first |
| **Drop benchmarks and webhooks in version 1** | Adopted. I kept benchmarks in round 1; on this quota that was wrong |
| **A per-project credential or privacy setting** | Adopted in spirit: credentials are looked up per requester, and a repository can require a different profile |

Gemini's statement of the spec-to-intent gap, and of what formal verification cannot do, is
accurate and I have nothing to add to it.

## 2. What is now obsolete

**The verification toolchain table and the tiers.** Baseline 1 to 3, Tier A and Tier B name
tools per language (clippy, pyright, proptest, mutmut, Kani, CrossHair, Verus) and make the
factory responsible for them. The owner has said the repository configures its checks and the
factory respects them. A factory that carries a tool tier per language is also the opposite of
repository-agnostic. This is the largest change either design must make. It removes "Assigned
Verification Tier" from the component definition and the "≥80% mutation score" from the merge
rule.

**Nothing for numerical work.** The position's examples are a ring buffer and a codec, verified
by proofs and crash simulation. The owner's work is mostly scientific analysis, where a check
passes within a tolerance, a convergence order is observed, and some outputs are reports. A
design needs to say who approves a tolerance, what happens when a numerical target is missed, and
how an analysis is accepted. CrossHair, the Python Tier A tool, is described by Gemini itself as
failing on NumPy and SciPy, so Tier A would have been empty for most of this workload even
before the owner's answer.

## 3. What I think is wrong

**Gate 1 by `/approve` comment.** Step 4 has the owner comment `/approve` on the issue. A comment
is not tied to a commit, so the brief can change after approval. GitHub cannot enforce who wrote
it, so the rule lives only in the daemon. And any identity able to comment could post it,
including the factory's own. An approving review on the brief PR is tied to an exact commit and
can be enforced by a ruleset. Gemini already has the PR; the approval should be on it.

**An auditor PASS as a merge condition, with no fallback.** Rule 5 requires the other vendor's
auditor to return PASS on every component. Two problems:

- *Quota.* If Claude builds, every merge waits on Google AI Pro, the smaller plan, whose limits
  are unpublished. When that window is empty the factory stops merging even though every
  deterministic check is green. The design does not say what happens then.
- *Framing.* A required PASS reads as a model approving code. I would state it the other way: the
  reviewer can block, with a named file, line and ground, and cannot approve. In both designs the
  deterministic checks must pass too, so the practical gap is small. But the wording matters for
  what the owner believes a green merge means.

**Symmetric roles.** "Gemini audits Claude builds; Claude audits Gemini builds", and the Quota
Governor "shifts eligible tasks to the other provider". On Google AI Pro, Gemini cannot carry a
meaningful share of building. Roles must follow quota: Claude plans and builds, Gemini writes
acceptance checks and reviews.

**Checks offline, dependencies unexplained.** Verifiers run with `--network=none`, which is
right, but the position does not say how dependencies get into the container. They must be baked
into an image from lock files, and those lock files must be protected. Otherwise a builder can
change what the checks run against.

**Wording that overstates.** The walkthrough says components pass "Kani/Hypothesis proofs".
Hypothesis is property testing and proves nothing; the table two sections earlier says so
correctly. The evidence shown to the owner must not blur the two.

**Scores.** Trust 8 and Adaptability 8 rested on tooling the factory would have to supply and
maintain for each language. Under the owner's answers both fall.

## 4. Factual claims I checked

**False today: Gemini CLI serving Google AI Pro.** Gemini writes that Gemini CLI "caps
Google-account login at 1,000/day (Free), 1,500/day (Pro), and 2,000/day (Ultra)" and lists
`gemini -p` as an invocation path. The Gemini CLI repository's README, read today, says:

> **No free tier or Google AI plans:** Free individual access and **Google AI Pro / Ultra**
> (Google One) moved to Antigravity CLI on June 18, 2026.

Source: https://github.com/google-gemini/gemini-cli. In fairness, the page Gemini cited
(`docs/resources/quota-and-pricing.md`, mirrored at geminicli.com) does still show the 1,500
figure. It has not been updated and contradicts the README. Antigravity CLI is the only
subscription path for this owner.

**Out of date: "Pro/Max/Ultra plans combine a 5-hour rolling window and weekly cap".** Anthropic's
help centre now says verified Ultra accounts have no five-hour limit, and that Max and Ultra have
a separate weekly limit for Fable. Source:
https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan.
The owner is on Max, so the five-hour limit still applies; the Fable limit is the part that
changes model routing.

**Unsourced.** The questions file says "Pro tiers saturate in 1–2 complex components; Max/Ultra
sustain overnight multi-component runs". Neither vendor publishes numbers that support this. My
own estimate is also an inference, and I label it so.

**Checked and correct.**

- Antigravity headless mode uses cached credentials and supports `--output-format stream-json`.
- Google AI Pro has a five-hour refresh inside a weekly limit, with optional AI credit overages.
- Claude Code's terms on ordinary individual usage and on not intermediating plan credentials
  are quoted accurately.
- Rulesets on private personal repositories need GitHub Pro (checked in round 1).

**Not checked.** The claims about Kani, Verus, CrossHair and Quint. They no longer bear on the
design.

**Missed by both of us in round 1.** Claude Max now includes $100 a month of API credits that
cover `claude -p` with an API key, need no payment method, and stop when exhausted. That is a
fallback inside the owner's "use everything" without spending money. Source:
https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans.

## 5. Where we still differ

1. **Who approves and how.** PR review (mine) against an issue comment (Gemini's). I think this
   one is not close.
2. **Reviewer as veto or as required PASS.** Small in practice, provided a fallback exists when
   the reviewing vendor has no quota.
3. **Questions with the brief or before it.** I have moved toward Gemini; a remaining difference
   of default, not of principle.
4. **OFS fidelity.** Gemini keeps more of OFS as written, including `scorers` recast as the
   audit. I drop scorers, because a score decides nothing in either design. Either is workable.
