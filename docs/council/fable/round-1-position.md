# Round 1 position: Claude Fable 5.2

Date: 2026-12-16. Light position paper, not a design. "Verified" below means I read the primary
source today; "inferred" means my reasoning from it.

## 1. Thesis

A feature is a GitHub issue that becomes a branch. The human writes a few sentences. Agents reply
with a two-page **design brief** and a set of **contracts** (interfaces plus the properties each
component must satisfy), and the human approves that once, in plain English, as a pull request.
From there the factory is dark: agents build each component against its approved contract, and a
deterministic **gate** that agents cannot edit merges every component that passes static analysis,
property tests, mutation testing and, for algorithmic kernels, a machine-checked proof. The human
returns once more to accept the assembled feature from an evidence report, not a diff. Trust comes
from three separations: the human approves what "correct" means before any code exists; the
checks and the code are written by different vendors' models; and only the gate can merge. The
factory definition follows the Open Factory Spec (OFS) file layout, run by a small daemon on the
home PC that drives the official Claude Code and Antigravity CLIs in headless mode on the owner's
subscriptions.

## 2. The intake loop

**Can a simple description be enough?** Enough to start, and enough that the human never writes a
spec. Not enough to skip one approval for a bold change, because a short description does not pin
down the contracts, and the contracts are the only thing verification can check code against. The
least the human must provide is: the request, and one approval of a brief written by agents.

| Step | GitHub object | Written by | Approved by |
| --- | --- | --- | --- |
| Request | Issue from an issue form (`What`, `Why`, optional `Constraints`), label `request` | Human | nobody |
| Questions | One comment on the issue: numbered, each with options and a default | Planner agent | Optional. Unanswered questions take the default |
| Design brief | PR that opens `feature/<slug>`, adding `specs/<slug>/brief.md`, `plan.yaml`, `contracts/*` | Planner (Claude) and contract author (Gemini) | **Human**, as an approving review |
| Components | Sub-issues of the request, one PR each into `feature/<slug>` | Builder agents | **Gate**, automatically |
| Mid-flight decision | Issue comment labelled `decision-needed`, with options and a recommendation | Foreman | **Human**, only when a contract must change or retries are exhausted |
| Acceptance | PR `feature/<slug>` to `main`; the PR body is the evidence report | Foreman | **Human** (or automatic; question 2) |
| Tracking | One GitHub Project; a status field the factory sets | Factory | nobody |

Choices and what I rejected:

- **Issues, not Discussions.** Issues have forms, sub-issues (verified: up to 100 per parent,
  eight levels) and Project fields. Discussions have none of the tracking.
- **The design lives in a PR, not in issue comments.** A PR ties the human's approval to an exact
  commit, versions the brief, and lets CODEOWNERS restrict who may approve `specs/` and
  `contracts/`. Comments do none of that.
- **Questions never block.** The planner posts its questions and opens the brief at the same time,
  built on its defaults and listing them as assumptions. This removes one round trip.
- **Two ways in.** The owner designs features in live sessions with agents today. A local
  `/design` skill ends such a session by filing the same brief PR, so interactive and written
  intake produce identical artifacts.

The brief is at most two pages: what will be true when done (plain-English acceptance properties,
each mapped to a check); decisions made and alternatives rejected; assumptions; **blast radius**
(what is deleted, rewritten or migrated, and new dependencies); a component table (name, one-line
contract, assurance level, dependencies); and the decisions the human should expect to be asked.
A reviewer agent from the other vendor translates each contract file back into English and lists
any mismatch with the brief, so the human reads prose only. That is a real limit: the human is
trusting the translation.

**Several engineers.** Each request is its own issue and branch. The planner's first step compares
the new plan with every open `plan.yaml`. A contract is the unit of locking: only one in-flight
feature may change a given contract. On overlap the planner posts a `decision-needed` comment on
both issues: stack one feature on the other, merge the requests, or split the shared component
into its own request.

**Why a feature branch.** A bold change breaks existing contracts, so it cannot land on `main`
piece by piece without breaking `main`. On the branch agents have free rein; `main` moves only by
an accepted feature, and rollback is one revert. Rejected: trunk-based merging behind feature
flags, which leaves half-built drastic changes on `main`.

**Example.** An engineer files: *"Replace the fixed-rate downlink queue with a priority
scheduler. Science products go first, housekeeping must never starve, and the queue must survive
a restart."*

1. Within the hour the planner comments three questions with defaults (starvation bound: 60 s;
   persistence: append-only journal; when full: drop oldest housekeeping) and opens the brief PR.
2. The brief lists four components: `priority_queue` (level 3, proved: ordering and the starvation
   bound), `journal` (level 2: write-crash-recover round trip under stateful property tests),
   `policy` (level 2), `downlink_wiring` (level 1, plus two end-to-end simulation properties).
   Blast radius: deletes `fixed_queue/`, changes the on-disk format, adds no dependency.
3. The human changes the bound to 30 s in a review comment and approves. **Touch 1.**
4. Overnight three components merge automatically. The proof of the starvation bound fails three
   attempts on Claude and one on Gemini. The foreman comments: *"Decision needed: accept level 2
   with a bounded model check to queue depth 8, or simplify aging to tiered round-robin, which
   proves easily but changes behaviour under load. Recommended: the second."* The human picks.
   **Touch 2.**
5. The acceptance PR appears with each acceptance property and its evidence, what was deleted, a
   simulation transcript and the retry history. The human approves. **Touch 3.**

Three touches after filing the request, and no diff read. Without the failed proof it would be
two.

## 3. Trusted components and auto-merge

**A component** is the smallest unit that has its own contract and can be verified without the
rest of the feature: one module directory, a public interface, a contract file, and dependencies
only on other contracted components or allowlisted libraries. Default size budget: one builder
session and roughly 400 changed non-test lines; larger means the planner splits it. Side effects
go into thin shell components so most logic is pure and reachable by property tests and proofs.
Each component is verified assuming its dependencies' contracts, and contract checks run at the
boundaries during integration tests.

**Assurance levels**, declared per component in the brief and so approved by the human:

| Level | Adds | What it actually guarantees |
| --- | --- | --- |
| 1 Checked | Strict types, linters, Semgrep rules, example tests | Absence of some error classes. Says nothing about functional correctness. For glue and I/O. |
| 2 Property-tested (default for logic) | Properties from the contract under Hypothesis / proptest, with a mutation-score threshold (mutmut / cargo-mutants) | The properties held on N generated inputs, and the tests detect most seeded faults. Probabilistic. Only as good as the properties and generators. |
| 3 Proved (algorithmic kernels) | Machine-checked proof: Dafny or Verus (all inputs), or Kani (all inputs within a stated bound) | The code meets the written spec, assuming the spec, the solver and the compiler are right. Kani is sound only up to its bound. |

Python has no mature deductive verifier. CrossHair searches symbolically for counterexamples to
Python contracts; that is bounded checking, not proof, and I would count it as level 2. A level 3
kernel for a Python project is therefore written in Dafny and compiled, or in Rust. TLA+ can
model-check a protocol or state machine design, but verifies the model, not the code.

**Honest limits of formal verification today.** Proof shows conformance to a spec, never that the
spec matches intent. It is weak on floating point, I/O, concurrency and performance. Agents can
write proofs for textbook-sized problems but not reliably: one benchmark reports 82% success in
Dafny, 44% in Verus and 27% in Lean (2025); AlgoVeri, on 77 classical algorithms with identical
contracts, reports 40%, 25% and 8% for its headline model (2026) and notes such numbers are not
comparable across benchmarks. My inference: level 3 will cover a small share of lines, proof attempts will often
fail and become human decisions, and most of the trust in auto-merged code will come from
approved contracts, property tests and mutation testing. Verified parts also do not make a
correct whole, which is why feature-level properties and acceptance exist.

**The auto-merge rule.** The gate merges a component PR into its feature branch if and only if:

1. The diff touches only that component's declared paths and no protected path.
2. The contract files are byte-identical to the human-approved version.
3. Every check for the declared level passes, run by the gate from definitions on the base
   branch, in a clean container with no network and no agent credentials.
4. The checks on every dependent component still pass on the merge result.
5. The reviewer agent from the other vendor has not vetoed. A veto escalates; an approval adds
   nothing. No model's opinion can merge code.

Otherwise the builder retries up to a fixed count, then the other vendor's model tries, then the
planner splits the component, then the human gets a `decision-needed`. Human review is triggered
only by: the brief, a contract change after approval, a change to a protected path, exhausted
retries, acceptance, and a sampled spot check.

**Stopping agents from gaming the checks.**

- **Different author.** Contracts and property tests are written by one vendor's model, code by
  the other's. The builder cannot edit them (rule 2).
- **Protected paths.** Contracts, property suites, verification configuration, CI files, the
  dependency allowlist and the factory definition can change only through a human-approved PR.
- **Only the gate merges.** A ruleset restricts updates to `main` and `feature/**` to the gate's
  own GitHub App identity. Builder agents can open PRs and nothing more.
- **Held-out checks.** The gate adds properties and fresh random seeds the builder never saw.
  ImpossibleBench found that models pass impossible tasks by editing tests, special-casing
  inputs and overloading operators; that hiding tests cut this to near zero; and that read-only
  tests stop test edits but not special-casing.
- **A legitimate way out.** The same paper found that a prompt telling the model to stop and
  explain when tests look wrong cut GPT-5's cheating from 92% to 1% (o3's only to 33%). So "the
  contract contradicts itself" is a first-class builder outcome, routed to the contract author.
- **Mutation testing** catches tests that pass without constraining anything.
- **Proof escape hatches are banned** by a deterministic linter: `assume`, axioms, `{:verify
  false}`, `external_body`, new `unsafe`, trivially true postconditions.
- **Diff policy.** No deleted tests, lowered thresholds, added skips or suppression comments.
- **Spot checks.** A sample of auto-merged PRs (start at 10%) goes to the human as a two-minute
  evidence review. The failure rate tunes the sample and is the main trust metric.

## 4. Runtime sketch

**Host.** WSL2 (Ubuntu, systemd) on the current Windows 11 PC, started at boot by Task Scheduler.
Claude Code's documentation says its Bash sandbox does not support native Windows and that
unattended runs belong inside a container, VM or sandbox runtime, so native Windows is rejected.

**Process model.** One daemon, `factoryd`, in Python: deterministic code, not an agent. It polls
GitHub with conditional requests (no inbound port into the home network), keeps a SQLite queue of
runs keyed by issue, stage and attempt, and starts each agent run in a rootless container with
its own git worktree and an egress allowlist. The gate is a separate process under a separate
Linux user, holding the only credential that can merge. GitHub is the source of truth: after a
crash the daemon reconciles SQLite against issues, PRs and check runs and requeues anything
without a terminal record. Commits are the checkpoint; worktrees are disposable.

**Agents.** `claude -p` with `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`, and `agy -p
--output-format json` with cached credentials. Claude plans and builds; Gemini writes contracts
and held-out properties and reviews; roles swap on escalation.

**Scheduling.** Model quota is scarce and local CPU is free, so verification (property tests,
mutation runs, solvers) runs deep and at night, while agent runs are rationed: one to three at a
time, a per-provider budget, and a share of each weekly window reserved for the owner's own use.
Claude Code's stream output reports a `usage_limit` event with `resets_at`; the daemon parks that
provider's queue until then. "24/7" in practice means the PC is always on and the agents are
rationed by subscription windows.

**The factory can never:** merge (only the gate), change a protected path without human approval,
force-push, change repository settings, spend money (overage credits stay off), or reach hosts
off the allowlist.

**Limits and terms found (all verified today unless marked):**

- Anthropic's help centre (30 Oct 2026): signed in with a plan, the Agent SDK and `claude -p`
  "still draw from your subscription limits". A move to a separate credit was announced and then
  paused on 15 June 2026. Headless use on a subscription works today; the policy has already
  shifted once.
- Claude Code legal page: "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary,
  individual usage of Claude Code and the Agent SDK", and nobody may "route requests through Free,
  Pro, Max, or Ultra plan credentials on behalf of their users". Inferred: one owner running the
  unmodified CLI on their own plan is within the wording; a 24/7 queue is at the edge of
  "ordinary"; a handful of engineers sharing one person's plan is not clearly covered.
- `--bare` mode does not use the subscription login and "will become the default for `-p` in a
  future release". The factory must pin the CLI version and test upgrades.
- Limits are a session window and a weekly window, shared across models, with separate per-model
  limits. Amounts depend on the plan, which I do not know.
- Gemini CLI stopped serving Google AI Pro and Ultra subscribers on 18 June 2026; they moved to
  Antigravity CLI (`agy`). Its headless mode is documented for scripts and CI; actions needing
  approval are soft-denied and the run still exits 0, so the daemon must read stderr.
- Antigravity plans page: Google AI Pro gets a quota "refreshed every five hours until the weekly
  limit is reached", including Gemini 4 Neon; no numbers are published and limits "are subject to
  modification".
- Gemini CLI terms: reaching the service "using third-party software, tools, or services" is a
  violation. The factory calls the official binaries only.
- GitHub: merge queues are not available on private repositories outside Enterprise Cloud, so the
  gate serialises merges itself. Rulesets and auto-merge on private repositories need GitHub Pro
  or Team. `Hybrinter` is a personal account and this repository is private; I could not see its
  plan.

## 5. OFS mapping

**Keep**
- `factory.yaml` and the directory layout, valid against schema 0.2.0, with additions under `x-`.
- Workers, harness selection and runners as declared files.
- Hooks as deterministic guardrails with deny > ask > allow.
- Gates as named human pause points: brief approval, decision, acceptance.
- Scorers and benchmarks for measuring factory changes; scorers stay advisory.
- The principle that merge rights come from repository permissions, not workflow policy.

**Change**
- Work item: a feature request that fans out into a tree of components, not one ticket per PR.
- Blueprint transitions: OFS uses natural-language `when` conditions judged by an agent. Ours are
  deterministic, driven by gate results. The foreman worker plans; a daemon orchestrates.
- Review: OFS's verdict is advisory and a human merges. Ours is a deterministic gate that merges.
- New `x-trust` block: assurance levels, protected paths, verification profile per language.

**Drop**
- Slack, Teams, Linear and Jira intake, custom webhooks, the Factory API and MCP.
- Warp-hosted shared components (`extends: warp/...`) and the Warp runtime. OFS ships no
  open-source runtime, so we build a small one for the subset we use.
- Cloud `instanceShape`, computer use, organisation adoption metrics.

Per project: a verification profile (the commands behind each level), protected paths, CODEOWNERS
and the issue form. Everything else is the shared factory repository.

## 6. Biggest open risks

1. **Verified against the wrong contract.** Every check proves conformance to the contract. If
   the brief misses the intent, the factory builds the wrong thing with high confidence.
2. **Subscription terms and limits move.** Two policy shifts in six months (Anthropic's paused
   credit change, Google's CLI migration), unpublished quotas, and unclear cover for several
   engineers on one plan. The primary path could narrow with little notice.
3. **Verification theatre.** Weak properties pass, agents find a hole the linter does not know,
   and the owner trusts a green gate more than it deserves. Spot checks are the only detector.
4. **Bold changes that do not decompose.** UI, ML, exploratory work and cross-cutting refactors
   resist small contracted components, and bugs live between verified parts.
5. **Enforcement and the single machine.** The rule that agents cannot merge depends on ruleset
   behaviour on a personal account that I have not tested, and the whole factory sits on one home
   PC with Windows updates, a one-year model token and repository write access.

## 7. Self-score

| Criterion | Score | Reason |
| --- | --- | --- |
| Fit | 7 | Answers the intake question concretely and keeps the owner's live design habit, but the two-approval loop is untested against how they actually work. |
| Trust | 6 | Honest about what each check guarantees and has layered anti-gaming, but contract quality and the human reading a back-translation are weak links. |
| Autonomy | 7 | Two to three touches per feature and none on diffs; the acceptance gate and failed proofs will add touches in practice. |
| Feasibility | 6 | Uses only documented headless modes and one daemon, but quotas are unknown, ruleset mechanics are unverified, and a custom runtime must be built. |
| Adaptability | 6 | Per-project surface is small on paper; verification profiles for each new language are real work. |
| Overall | 6 | A coherent position with the right separations, not yet a design, resting on several owner answers and unverified mechanics. |

## 8. Sources

OFS
- https://github.com/warpdotdev/open-factory-spec (`README.md`, `SPEC.md`)

Claude
- https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- https://code.claude.com/docs/en/legal-and-compliance.md
- https://code.claude.com/docs/en/headless.md
- https://code.claude.com/docs/en/authentication.md
- https://code.claude.com/docs/en/errors.md
- https://code.claude.com/docs/en/costs.md
- https://code.claude.com/docs/en/sandbox-environments.md

Google
- https://github.com/google-gemini/gemini-cli (`README.md`, `docs/resources/tos-privacy.md`, `docs/resources/quota-and-pricing.md`)
- https://antigravity.google/docs/cli/headless/
- https://antigravity.google/docs/plans/
- https://antigravity.google/docs/learn/permissions-and-unattended-runs/
- https://antigravity.google/docs/sandbox/

GitHub
- https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue
- https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets
- https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/incorporating-changes-from-a-pull-request/automatically-merging-a-pull-request
- https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues
- https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms
- https://github.blog/changelog/2025-12-16-coming-soon-simpler-pricing-and-a-better-experience-for-GitHub-Actions/

Verification
- https://arxiv.org/abs/2509.22908 (vericoding benchmark)
- https://arxiv.org/abs/2602.09464 (AlgoVeri)
- https://arxiv.org/abs/2510.20270 (ImpossibleBench)
- https://hypothesis.readthedocs.io/en/latest/
- https://crosshair.readthedocs.io/en/latest/
- https://model-checking.github.io/kani/
- https://verus-lang.github.io/verus/guide/
- https://dafny.org/latest/DafnyRef/DafnyRef
- https://mutants.rs/ and https://mutmut.readthedocs.io/en/latest/
- https://semgrep.dev/docs/
- https://lamport.azurewebsites.net/tla/tla.html

Not verified today: what each verification tool can do. Those statements are from my prior
knowledge of the tools' documentation; I only confirmed the pages exist. The benchmark and
ImpossibleBench figures are from the papers themselves.
