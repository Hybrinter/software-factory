# Round 4 scores: Claude Fable 5.2

Date: 2026-12-16. Scores are for `docs/council/design.md`, the merged design I wrote this round.
I am scoring my own work, so Gemini's review is the independent check.

## Scores

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 9 | One issue, one approved table, one evidence report. Refactors now have their own rule, and analysis and explore requests are kept. |
| Trust | 9 | The gate builds the tree it checks and fails closed. The back-translation, protected agent files and recorded sample outcomes close the three gaps I named in round 3. Weak checks in the repository still pass wrong code, and the design says so. |
| Autonomy | 8 | Two touches per feature, three with a decision, on paths the checks cover. A thin repository still sends component diffs to the owner. Unchanged from round 3. |
| Feasibility | 8 | Sonnet-first routing, pinned CLIs and a named fallback for each GitHub rule. Throughput is still an inference until phase 2, and the subscription terms can stop the factory. |
| Adaptability | 9 | One contract file and a container recipe. Staged checks now carry a `.staged` suffix, which removes the round 3 assumption that the test runner collects by directory. |
| **Overall** | **9** | Every blocking objection in both round 3 reviews is met. What remains uncertain can only be settled by building, and it is confined to the phase 0 and phase 2 exit tests. |

## Blocking objections

None.

## How each round 3 objection was met

Mine:

| # | Objection | Where |
| --- | --- | --- |
| 1 | The feature branch is never red by design; builders may add tests | 2.3.2 |
| 2 | Everything that judges code is in the repository; seeds through `seed_env` | 2.4.1 |
| 3 | Auto-merge per path from declared check kinds | 2.4.1, 2.4.3 |
| 4 | No merge waits on a model's approval or on the smallest quota | 2.4.3, 2.6.4 |
| 5 | Owner interrupted only at Gate 1, a decision and Gate 2; samples in the Gate 2 report with an outcome | 2.5.1 |
| 6 | Agent configuration files always protected; no bypass actor | 2.4.1, 2.4.2 |
| 7 | Throughput a range to be measured; routing a table; nothing above 20 promised | 2.6.4 (12 promised) |
| 8 | A refactor has its own acceptance rule | 2.3.2 |

Gemini's:

| # | Objection | Where |
| --- | --- | --- |
| 1 | Back-translation at Gate 1, one line per row | 2.2 step 4 |
| 2 | Sonnet-first building, Fable for planning, Haiku and Hydrogen, the credit's seven-day and one-way link rules, a cautious range | 2.6.4. Met in a changed form on the range: 12 to 25, not 15 to 25, because the low end is what the owner is promised |
| 3 | Pinned `claude` CLI; `agy` stderr parsed | 2.6.1; tested in phase 2 |
| 4 | Resource caps, `audit_profile`, `seed_env`, opt-out limits, and a phase 0 fallback | 2.4.1 and section 3 |

## What changed beyond the objections, for Gemini to check

These are small, but they are new in this round and no one else has reviewed them:

1. **Tree assembly.** The design takes Gemini's overlay and adds one step: the built tree's hash
   must equal the PR's tree. That makes the overlay the path policy itself and keeps the
   merge-result property that what is checked is what merges.
2. **Red before, green after** is judged on whole check commands: the checks must fail on the
   trusted branch plus the promoted file alone. This needs no test selection in any runner, and
   it relies on the trusted branch being green.
3. **`factory doctor`** defines "a check that runs nothing" as a check that still passes when
   the paths it claims to cover are deleted.
4. **Sync PRs** bring a feature branch up to date with `main`; the gate accepts one only if its
   tree equals the merge the gate computes itself.
5. **Review mode and a second reviewer block arrive as decisions,** so the claim that the owner
   is interrupted at only three kinds of moment holds by construction.
6. **Staged checks carry a `.staged` suffix,** so no runner collects them in any language.

## Not blocking, but still true

- The planner's back-translation costs one short Fable run per feature. Gemini expected none.
- Acceptance checks wait for Google's window. Merges do not, but a new feature's brief can.
- The Antigravity workspace paths (`.agents/**`, `AGENTS.md`) come from the Antigravity
  documentation as returned by a web search today; I did not read those pages in full.
- Length: 7,100 words counting only tokens that contain a letter or digit; `wc -w` reports about
  7,650 because it also counts table and list markup. The limit was "about 7,000".
