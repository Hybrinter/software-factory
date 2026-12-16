# Round 4 task: the merged design (Claude Fable 5.2 writes; Gemini 4 Neon reviews after)

Both designers chose Fable's round 2 design as the base. In round 3 they scored it 7 (Fable) and
8 (Gemini). Gemini's round 2 design got 6 and 7. Fable now writes **one merged design**. Gemini
then reviews and scores it, and the rounds repeat until both score it 9/10 or higher.

## Inputs

- `fable/round-2-design.md`: the base.
- `fable/round-3-review.md` and `gemini/round-3-review.md`: the disputes, factual checks and
  blocking objections. The merged design must meet **every blocking objection in both reviews**,
  or explain in one or two sentences why one should not be met.
- `gemini/round-2-design.md`: for the mechanisms the reviews adopt from it.
- `owner-answers-round-1.md` and `brief.md`: the requirements.

## Decisions already settled in round 3 (both reviews agree)

| Decision | Settled answer |
| --- | --- |
| D1 | Acceptance checks are staged and then promoted. |
| D4 | Spot samples go in the Gate 2 report, each with a recorded outcome. |
| D5 | Land-first is allowed after 10 clean features, and only when the owner relaxes the ruleset. |
| D6 | No private held-out store. A `seed_env` declared by the repo carries fresh seeds. |
| D7 | Auto-merge is decided path by path, plus the `factory doctor` audit signals. |
| D8 | The back-translation is written by the planner, not the test author, as one line per acceptance row. |
| D9 | Four request kinds, including `refactor` with its own acceptance rule. |
| D10 | Fable's repo contract schema, plus resources, timeouts, a `nightly` stage and `audit_profile`. `tests/**` is not protected wholesale. |
| `feature/**` ruleset | No bypass actor. |
| Reviewer fallback | Labelled `same-vendor review` on the API credit, with a strict opt-out. |
| Agent config files | Always protected. |
| CLI version | The `claude` CLI is pinned. |
| `agy` stderr | Parsed for soft denials. |
| API credits | Claimed by linking a Console organisation, after 7 days on the plan. The link is one-to-one. |
| `usage_limit` | Needs `CLAUDE_CODE_RETRY_WATCHDOG` on v2.1.348 or later. |

## Points still open, which the merged design must settle

- **Model routing.** Fable 5.2 plans and makes decisions; both agree. Builders come from a config
  table: Sonnet 5.5 for routine work, Opus 5.5 for numerical cores, then Opus, then Fable. State
  the default. A builder never comes from the same vendor as the acceptance-check author.
- **Throughput.** One range only. The owner is promised the low end until phase 2 measures it.
  Fable proposed 12 to 30 components a week; Gemini proposed 15 to 25.
- **How the gate assembles the tree it checks.** The reviews crossed over: Fable now prefers
  Gemini's overlay of allowed paths onto the trusted branch, and Gemini prefers Fable's
  merge-result approach. Pick one, give the reason, and make sure deletions, renames and promoted
  acceptance files all work.
- **Phase 0 fallback.** Give a concrete fallback in case GitHub Pro rulesets on a personal repo
  do not behave as documented.

## Output

Write `docs/council/design.md`, at most about 7,000 words. It is written for the owner, who has
not read any council file. Structure:

1. **Summary**, one page: the loop from idea to merged feature, and the five choices that shape
   it most.
2. The brief's section 5 questions, in order, plus the round 2 required answers: repository
   contract, respecting checks, per-feature contracts, scientific work, throughput, and the
   Antigravity fact.
3. **Build plan** with exit tests.
4. **Risks**, most serious first.
5. **Decisions for the owner**: anything still properly theirs, each with options and a
   recommendation. Keep this short.
6. **Council record**: a table listing each dispute D1 to D15 and how it was resolved, one line
   each.
7. **Sources.**

Also write `fable/round-4-scores.md`: your score for `design.md` on the rubric, and any blocking
objections you still have against it.

Fight scope creep. The merged design should be no longer than the base design plus what the
objections require.

Write only those two files. Do not edit anything else, do not commit, and do not start
subagents.
