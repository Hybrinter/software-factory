# Round 3 task (both designers): cross-review

Both round 2 designs now share one architecture:

- A GitHub issue starts the work.
- A brief PR is approved (Gate 1).
- Components auto-merge into `feature/<slug>` through a deterministic gate that runs the repo's checks as `.factory/repo.yaml` declares them.
- The feature PR is accepted into `main` from an evidence report (Gate 2).
- Everything runs as Python `factoryd` plus `factory-gate` in WSL2, driving `claude -p` and `agy -p`.

Both agree Antigravity CLI is the only Google subscription path. This round finds the remaining
differences and settles them. Next round, one designer will merge the two designs into one.

## Read

1. The other designer's `round-2-design.md` and `round-2-critique.md` (the critique is of your
   round 1 position).
2. Your own `round-2-design.md` again.

## The disputes the chair found

Take a position on each one. For each, say "keep mine", "adopt theirs" or "a third option", and
give one to three sentences of reason. Add any dispute the chair missed.

| # | Topic | Fable R2 | Gemini R2 |
| --- | --- | --- | --- |
| D1 | Where per-feature acceptance checks live before they pass | Staged under `specs/<slug>/acceptance/`, not collected by the runner; each component promotes its own by copying them, and must fail on base and pass on the PR | Written straight into the repo's test directories at Gate 1 and hash-locked. If they are red on the feature branch, how do component PRs pass "all required checks green"? |
| D2 | Model routing | Planner Fable 5.2; builder Opus 5.5 (Sonnet for docs and wiring); Fable is the third attempt | Planner Opus 5.5 (Fable for the hardest); builder Sonnet 5.5, escalating to Opus then Gemini; Haiku and Hydrogen for triage |
| D3 | Throughput estimate | 12 to 20 components a week (2 to 4 features) | 20 to 40 components a week (4 to 8 features) |
| D4 | Spot checks | Two random component PRs summarised inside the Gate 2 report; no separate interruptions | 10% of auto-merged PRs flagged for a separate async 2-minute owner check |
| D5 | Graduation of `main` to land-first | After 10 consecutive accepted features with no rejection, revert or escape; owner relaxes the ruleset | After 20 consecutive clean spot checks |
| D6 | Held-out checks and seeds | Dropped | Kept: a private store in the gate user's home, injected at check time |
| D7 | Weak or missing checks | Path by path: `automerge` rules name required check kinds; uncovered paths are in review mode; optional changed-line coverage; escaped-defect tracking | Repo-level modes `manual`, `assisted` and `dark` from a Repo Health Audit with thresholds such as a defect rate above 5% over 20 PRs |
| D8 | Plain-English back-translation of tests at Gate 1 | Not in round 2; the owner approves an acceptance table with numbers | Kept: the test author appends a back-translation mapping each `AC` to what the test asserts |
| D9 | Request kinds | feature, analysis, explore (scratch branch, never merges) | software feature, analysis, cross-cutting refactor |
| D10 | Repo contract schema | `checks` with `kind` and `covers`, `automerge` rules, `forbid_added`, `acceptance_dir`, `landing` | `checks` with `scope`, `protected_paths` (including all of `tests/**`), `components`, `anti_cheat`, `risk_hints`, `policy` |

Also check each other's factual claims, especially:

- the Claude Max limits, the $100 monthly API credits and how they are claimed;
- Fable using up to 50% of the weekly limit;
- the model prices quoted;
- whether GitHub Pro supports push rulesets, apps as bypass actors and the status-check source app on a personal private repository.

Say what you checked, and give the URL.

## Write `round-3-review.md` in your own directory (at most about 2,000 words)

1. **Disputes**: one entry per item above, plus any you add.
2. **Factual checks**: claim, verdict, source.
3. **Scores**: two tables using the brief's rubric (Fit, Trust, Autonomy, Feasibility,
   Adaptability, Overall). Each criterion gets a score out of 10 and a one-line reason. Score
   your own round 2 design and the other designer's round 2 design.
4. **Blocking objections**: what must be true of the merged design for you to score it 9/10 or
   higher.

## Rules

Write only that one file. Do not edit any other file, do not commit, and do not start subagents.
Research on the web as needed.

When you finish, reply with the file path, both Overall scores, and your blocking objections,
one line each.
