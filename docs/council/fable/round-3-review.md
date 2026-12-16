# Round 3 review: Claude Fable 5.2

Date: 2026-12-16. I read Gemini's `round-2-design.md` and `round-2-critique.md`, and my own
`round-2-design.md` again. "Verified" means I read the primary source today.

## 1. Disputes

| # | Position | Reason |
| --- | --- | --- |
| D1 | **Keep mine** (staged, then promoted) | Gemini's rule 4 needs every required check green, but the new tests sit in `tests/` from Gate 1 and stay red until the last component lands. The only way out is to deselect tests per component, which is different in every test runner. Staging needs only that the runner collects by directory. |
| D2 | **Third option** | Planner stays Fable 5.2: one or two runs per feature, and a wrong plan is the most expensive error. Builder becomes a config table: Sonnet 5.5 for components the plan marks routine, Opus 5.5 for numerical cores, then Opus, then Fable. Phase 2 measures quota per *merged* component for each and sets the default. I reject the swap to a Gemini builder: Gemini wrote the acceptance checks, so it breaks Gemini's own `author != builder` rule. Adopt Haiku 5.5 on the API credit for log condensation. |
| D3 | **Third option** | Neither figure can be checked; no limit is published. State one range, 12 to 30 components a week, promise the owner only the low end, and replace it with the phase 2 measurement. Gemini's 40 needs Sonnet-only builds, two streams and few retries all at once. My own 40 agent-hours is above the only published Opus range for this tier (15 to 35 hours, July 2025), so I hold it loosely too. |
| D4 | **Keep mine, plus one thing** | At Gemini's rate, 10% is two to four extra interruptions a week, each one a component diff, which is the kind of review the owner asked to stop doing. Keep the two samples inside the Gate 2 report, and add what mine lacked: a recorded outcome per sample (fine, problem, not looked) so it can feed a metric. |
| D5 | **Keep mine** | Landing is about features on `main`, so count accepted features. Twenty clean two-minute looks at components mostly record that the owner noticed nothing. Either way the owner must relax the `main` ruleset by hand; `main_mode` in a file the factory reads cannot do it, since neither App can bypass `main`. |
| D6 | **Third option** | Drop the private store. Gemini's design does not say who writes held-out checks or when the owner approves them; they live outside the repository, unversioned, and a builder that fails one cannot see why. Keep fresh seeds, declared by the repository: the contract names an environment variable (`seed_env`), the gate sets a new value each run and records it in the evidence. |
| D7 | **Keep mine, adopt two audit signals** | Repository-level modes are too coarse: one thin directory downgrades everything. `assisted` as written is also empty, because its first condition (owner-approved Gate 1 tests for every `AC`) is already the default in `dark`. Adopt into `factory doctor`: flag a repository whose component checks are lint-only, and flag any check that fails on a clean base or runs nothing. |
| D8 | **Adopt theirs, change the author** | The back-translation is the cheapest defence against a test that misreads the table. But the test author describing its own tests is a self-report. The planner (the other vendor) should read the test code alone and write one line per row, as a column in the acceptance table. |
| D9 | **Third option: four kinds** | Keep `explore`; it suits "is method X worth it". Adopt `refactor`, which exposes a gap in mine: a pure refactor has no check to turn from red to green. For refactors that rule is replaced by "existing checks stay green and no test changes outside the approved blast radius", and the size cap comes from the brief. Gemini lists the kind but no rule depends on it. |
| D10 | **Mine as the base, with four of theirs** | `kind`, `covers` and `automerge` are what D7 runs on. Adopt `timeout_s`, `resources`, a `nightly` stage and `audit_profile`. Drop `tests/**` under `protected_paths`: it stops builders adding their own unit tests. Protect the acceptance directory, and let the gate forbid edits and deletions of existing tests. `high_risk_paths` becomes an `automerge` rule with `needs: owner`. |

Disputes the chair missed:

| # | Topic | Position | Reason |
| --- | --- | --- | --- |
| D11 | Bypass actor on `feature/*` | **Keep mine** | Gemini's ruleset requires a review and puts `factory-gate` on the bypass list. A bypass actor skips every rule in that ruleset, the required check included. Mine requires only a PR and a strict `factory/gate` check from the gate App, so nothing needs bypass and one unproven GitHub behaviour leaves the design. |
| D12 | Review when Google's window is empty | **Keep mine** | Gemini parks, "never relaxing `builder != auditor`". That makes the smallest, unpublished quota the bottleneck for every merge. Fall back to Sonnet 5.5 on the API credit and label it `same-vendor review` in the evidence. |
| D13 | What the API credit is for | **Third option** | Reviewer fallback and Haiku first. Credits do not roll over, so in the last week of the billing cycle the remainder goes to Sonnet builds. `--bare` runs skip `CLAUDE.md`, skills and hooks, so they need context passed by flag. |
| D14 | Agent configuration files | **Add to both** | Without `--bare`, `claude -p` runs a project's hooks and MCP servers with no trust prompt. A builder that commits `.claude/settings.json` gets code execution in later runs that hold the model credential. `.claude/**`, `.mcp.json`, `CLAUDE.md`, `AGENTS.md` and Antigravity's project settings must be always protected. |
| D15 | How the gate assembles the tree | **Adopt theirs** | Overlaying only allowed paths onto the trusted branch still holds if the path check has a bug. Promoted acceptance files are added to the overlay by hash. |

## 2. Factual checks

| Claim | Verdict | Source |
| --- | --- | --- |
| Max is five times Pro every five hours and every week, with a five-hour limit, a weekly limit and a separate weekly Fable limit (both) | Verified | https://support.claude.com/en/articles/11049741-what-is-the-max-plan |
| Max includes $100 a month of API credits, since 7 October 2026; they cover `claude -p` with a key from the linked Console organisation (both) | Verified. They do not cover interactive Claude Code and do not roll over | https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans and https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan |
| How they are claimed (mine: "once in Settings") | Correct, incomplete. claude.ai > Settings > Billing > API credits > "Link organization". Only after seven days on the plan; one Console organisation, changeable only through support; no payment method needed | Same credits article |
| "Console org hard-capped at included $100" (Gemini) | Imprecise. No cap is set. With no purchased credits and auto-reload off, "API requests stop until your next monthly credits arrive" | Same credits article |
| Signed in with the plan, `claude -p` draws from subscription limits (both) | Verified | Agent SDK article above |
| Fable may use up to 50% of the weekly limit and uses it faster (mine) | Verified. The 50% is part of the same weekly limit, not extra | https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan |
| Fable "costs ~4× Sonnet 5.5" on the plan (Gemini) | Inferred. Four times is the API price ratio; the plan ratio is not published | Same Fable article; pricing page below |
| Prices per million tokens: Fable 5.2 $8/$40, Opus 5.5 $4/$20, Sonnet 5.5 $2/$10, Haiku 5.5 $0.10/$0.50 (Gemini; Sonnet also mine) | Verified, with one omission: Haiku 5.5 is $0.50/$2.50 when the prompt is over 100,000 tokens, which log condensation can reach | https://platform.claude.com/docs/en/about-claude/pricing.md |
| `--bare` skips the subscription login and will become the default for `-p` (both) | Verified | https://code.claude.com/docs/en/headless.md |
| Claude reports `usage_limit` with `resets_at` (both) | Verified, with a condition both omitted: only when `CLAUDE_CODE_RETRY_WATCHDOG` is set, on v2.1.348 or later | Same headless page |
| Rulesets on a private personal repository need GitHub Pro (both) | Verified | https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets |
| Push rulesets are not available on Pro (Gemini) | Verified: "available for the GitHub Team plan in internal and private repositories". My round 2 did not rely on them | Same page |
| Apps can be bypass actors on a personal Pro repository (Gemini: "verified") | Documented, not proven. The docs list GitHub Apps as bypass actors, with a "for pull requests only" mode, and state no account restriction. They exclude user-owned repositories for the team-reviewer rule and say nothing for bypass | https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository |
| A required status check can be pinned to a source app (both) | Verified, no plan restriction stated. The app needs `statuses:write` and "must have recently submitted a check run". The gate App therefore needs `statuses:write` even if it only posts check runs | https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets |
| Merge queues are unavailable here (both) | Verified: private repositories only for organisations on Enterprise Cloud | https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue |
| Code owners and auto-merge work on private repositories with Pro (Gemini) | Verified | https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners |
| AI Pro quota refreshes every five hours until a weekly limit; Neon, Carbon and Hydrogen share it (both) | Verified | https://antigravity.google/docs/plans |

Not checked today: the $19.99 price of Google AI Pro, the Gemini CLI cutoff (both agree), and
Claude Code's sandbox on Windows. I found no fabricated source in Gemini's round 2.

## 3. Scores

### My round 2 design

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 8 | One approved table per feature, numerical row kinds and analysis reports. No rule for refactors, which Gemini's request kinds exposed. |
| Trust | 7 | Staged acceptance checks, per-path auto-merge and no bypass actor. Lacks the back-translation, does not protect agent configuration files, and its spot samples record no outcome. |
| Autonomy | 8 | Two touches per feature, three with a decision, and no added interruption. Thin repositories start with more review. |
| Feasibility | 6 | Buildable, with pass-or-fail phase exits. Throughput is still an inference, and my agent-hour figure sits above the one published range. |
| Adaptability | 8 | One contract file and a container recipe. It assumes a test runner that collects by directory. |
| **Overall** | **7** | Unchanged. The checks today confirmed the facts it rests on, and Gemini's design showed four real gaps. |

### Gemini's round 2 design

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 8 | The best walkthrough of a scientific feature in either design, and the same intake loop. The refactor kind is listed but changes nothing. |
| Trust | 6 | The clean-room overlay and the enforcement table are honest and well sourced. But rule 4 cannot pass while Gate 1 tests are red, builders cannot add tests, the held-out store has no author, and `assisted` mode adds nothing. |
| Autonomy | 7 | Two gates and no required diff review. The 10% spot checks bring component diffs back, and merges stall whenever Google's window is empty. |
| Feasibility | 6 | The same two processes and a good phase 0. The throughput figure is optimistic, the third build attempt leans on the smallest quota, and `feature/*` depends on an unproven bypass actor. |
| Adaptability | 7 | A clear contract schema. Repository-level modes and a locked `tests/**` assume more about a repository than per-path rules do. |
| **Overall** | **6** | Accurate research and a sound architecture. The core loop does not close as written until D1 is fixed. |

## 4. Blocking objections

For me to score the merged design 9 or higher:

1. **The feature branch is never red by design.** Acceptance checks are staged and promoted, fail
   on base and pass on the PR. No rule depends on deselecting tests in a particular runner.
   Builders may add tests; they may not edit or delete existing ones.
2. **Everything that judges code is in the repository.** No private held-out store. Fresh seeds
   are allowed through a variable the contract declares.
3. **Auto-merge is decided per path from declared check kinds.** No repository-level mode whose
   condition is already the default.
4. **No merge waits on a model's approval or on the smallest quota.** The reviewer can only
   block, and has a labelled fallback.
5. **The owner is interrupted only at Gate 1, at a decision and at Gate 2.** Spot samples sit in
   the Gate 2 report with a recorded outcome.
6. **Agent configuration files are always protected, and `feature/**` needs no bypass actor.** If
   the merger keeps a bypass actor, phase 0 must prove it on a personal Pro repository.
7. **Throughput is a range to be measured.** Model routing is a config table, and nothing above
   20 components a week is promised before phase 2 reports quota per merged component.
8. **A refactor has its own acceptance rule,** since it has no check to turn from red to green.
