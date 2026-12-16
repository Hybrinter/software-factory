# Round 2 design: Claude Fable 5.2

Date: 2026-12-16. "Verified" means I read the primary source today. "Inferred" means my reasoning
from it. Sources are in section 12.

## 0. What changed, and where to find the required answers

The owner's answers move verification out of the factory. The factory no longer ships Hypothesis,
Kani, mutation testing or assurance levels. Each target repository declares its own checks in one
file, and the factory does four things with them: finds them, runs them untampered, refuses to
auto-merge where they do not reach, and adds each feature's acceptance checks to them under the
owner's approval.

In one paragraph: the owner files a GitHub issue. Agents reply with a one-page brief whose core is
an **acceptance table** (what will be true when done, with numbers). The owner approves it as a
pull request. Agents then build components that merge without review when a deterministic **gate**
on the home PC confirms that the repository's own checks pass, unmodified. The owner returns once
to accept the feature from an evidence report.

| Required answer | Section |
| --- | --- |
| The repository contract | 4.1 |
| Respecting checks | 4.2 |
| Per-feature contracts | 3.2 |
| Scientific and engineering work | 5.2 |
| Throughput on Claude Max and Google AI Pro | 6.4 |
| The fact in dispute | 6.5 |
| Build plan | 11 |

Changes from my round 1: assurance levels, per-language tool profiles, held-out checks, the live
`/design` skill, benchmarks and the separate spot-check interruptions are removed. Agents no
longer hold any GitHub credential.

## 1. Intake

**Can a simple description be enough?** Enough to start, and enough that the owner never writes a
spec or reads a diff. Not enough to skip one approval. A repository's checks can show that nothing
existing broke; they cannot know what the new thing should do. The least the owner must provide is
the request, and one approval of a table that says what "done" means.

| Step | GitHub object | Written by | Approved by |
| --- | --- | --- | --- |
| Request | Issue from a form: `What`, `Why`, `Constraints`, `Kind` (feature, analysis, explore) | Owner | nobody |
| Brief | PR into a new `feature/<slug>` branch: `specs/<slug>/brief.md`, `plan.yaml`, `acceptance/` | Planner and acceptance author | **Owner**, as an approving review |
| Components | Sub-issues of the request, one PR each into `feature/<slug>` | Builders | **Gate**, automatically |
| Decision | Comment on the request, labelled `decision-needed`, linking a small PR for the recommended option | Planner | **Owner**, only when an approved file must change or retries run out |
| Acceptance | PR `feature/<slug>` to `main`; its body is the evidence report | Factory | **Owner** |

Rejected: Discussions (no forms, sub-issues or branch linkage); approval by `/approve` comment
(not tied to a commit, and GitHub cannot enforce who wrote it); a Projects board as the control
plane (a status view at most).

**Example.** The owner files: *"Add an implicit time integrator to the heat solver so we can take
much larger steps. Keep the explicit one. Results must match on the benchmark cases."* Within the
hour a brief PR appears. It asks two questions with defaults (second-order BDF2; "match" means
1e-6 relative), and lists four components and five acceptance rows, among them "observed temporal
order at least 1.9" and "energy conserved to 1e-10". The owner tightens one tolerance in a review
comment and approves. Overnight three components merge. The fourth stalls and raises the decision
quoted in section 5.2; the owner approves the recommended option. The acceptance PR arrives with
the measured order and error beside each row. Three touches, no diff read.

**Several engineers.** Only the owner for now. Every run records the requester, and model
credentials are looked up per requester, so a second engineer joins on their own subscriptions.
Before writing a brief the planner compares the request's likely paths with every open
`plan.yaml`. Features with disjoint paths run in parallel. On overlap the planner posts a
`decision-needed` on both requests: run them in sequence, merge them, or split the shared part
into its own request.

**A bug fix** is a feature with one component whose acceptance check reproduces the bug.

## 2. From idea to plan

1. **Read.** The planner (Claude Fable 5.2) reads the request, the repository, and
   `.factory/repo.yaml`.
2. **Ask and draft together.** It writes up to five questions, each with options and a default,
   into the brief itself, and drafts the brief on those defaults. The owner answers and approves
   in one sitting. Adopted from Gemini: if the planner cannot choose a default without guessing
   the request's purpose, it posts the questions alone and waits.
3. **Acceptance checks.** A model from the other vendor (Gemini 4 Neon) writes one executable
   check per acceptance row, in the repository's own test framework (section 3.2). The planner
   reviews them against the table before the PR opens.
4. **Gate 1.** The owner approves the brief PR, or comments and the planner revises.

The brief is at most two pages:

- **Acceptance table.** One row per thing that will be true: an ID, a plain statement, a kind
  (section 5.2), the threshold and where it comes from. This is what the owner approves.
- **Decisions and assumptions,** including the defaults taken for unanswered questions.
- **Blast radius.** What is deleted, rewritten or migrated; new dependencies; which existing
  tests will change and why.
- **Component table.** Name, paths, the acceptance rows it fulfils, dependencies.

`plan.yaml` is the machine form of the same content. The gate reads it; the owner need not.

**Opt-out.** A request may tick "skip brief approval". The gate honours it only when the plan has
at most two components and touches no protected path other than new acceptance files. The brief
is still written and shown at acceptance.

**Explore requests** have no contract. One agent works on a scratch branch that never merges and
replies with findings and a proposed follow-up request. This is for "is method X worth it", where
correct is not yet defined.

## 3. Components and per-feature contracts

### 3.1 What a component is

A component is a set of paths that one builder session can change and that the repository's
checks can judge alone. The repository says what a natural unit is (`components.roots`, for
example each directory under `src/`) and how large a change may be (`max_changed_lines`, default
400 lines outside tests). The plan gives each component its paths, its dependencies, and the
acceptance rows it must turn green. A component whose paths the repository's checks do not cover
can still be built; it simply cannot auto-merge (section 4.3).

Components compose on the feature branch in dependency order. The last component is usually the
wiring, and carries the acceptance rows that span the feature. Before acceptance the gate runs the
whole suite, including the slow feature-stage checks, on the merge of `feature/<slug>` with
current `main`.

### 3.2 Per-feature contracts

**Yes, agents still write new checks for every feature, and the owner approves them at Gate 1.**
Without them the repository's suite only protects old behaviour.

- **Who writes them.** The acceptance author is a model from the other vendor than the builder. It
  works from the acceptance table, not from any code.
- **What they are.** Ordinary tests, properties, reference comparisons or proof obligations in
  whatever framework the repository already uses, each tagged with its acceptance ID.
- **How they join the repository's checks.** They are *staged, then promoted*. At Gate 1 they
  merge under `specs/<slug>/acceptance/`, where the repository's test runner does not collect
  them, and `plan.yaml` records each file's hash, final path and owning component. The component
  PR that fulfils a row copies its files to the final path (for example `tests/acceptance/`).
  The gate checks three things: the copy is byte-identical to the approved hash; the check fails
  on the base commit; and it passes on the PR. From then on it is a protected file collected by
  the repository's normal check command, and it guards every later change.
- **When a check is wrong.** The builder cannot edit it. It reports "check A3 is wrong because
  ...", which is a normal outcome and not a failure. The acceptance author proposes an amended
  file in a small PR, and the owner sees one line: what changed and why ("A1 threshold 1.9 to
  1.5: startup step is first order"). ImpossibleBench found that giving a model a legitimate way
  to object cut one model's cheating from 92% to 1%.

Builders also write their own unit tests. Those are unprotected until merged and count for
nothing in the acceptance table.

**The limit, stated plainly.** The owner approves prose and numbers, and trusts that the test
encodes the row. The defences are that two vendors' models must agree on it, that it must fail
before and pass after, and the sampled PRs in the evidence report.

## 4. Verification and the auto-merge rule

### 4.1 The repository contract

A target repository needs one file, `.factory/repo.yaml`, plus the container recipe it points to.
The gate always reads both from the **base branch**, never from a PR.

```yaml
version: 1
environment:
  containerfile: .factory/Containerfile  # everything the checks need, dependencies included
  data:
    - {path: data/reference/, sha256: 9f2c...}   # mounted read-only, hash checked
checks:
  - {id: lint, kind: static, run: "ruff check . && mypy src"}
  - {id: tests, kind: test, run: "pytest -q tests/unit tests/acceptance", covers: ["src/**"]}
  - {id: props, kind: property, run: "pytest -q tests/properties", covers: ["src/solver/**"]}
  - {id: proofs, kind: proof, run: "make -C proofs verify", covers: ["src/mesh/index/**"]}
  - {id: convergence, kind: numeric, run: "pytest -q tests/convergence",
     stage: feature, timeout: 3h}
protected: ["tests/acceptance/**", "tests/reference/**", "proofs/**", "pyproject.toml",
            "uv.lock", "conftest.py", "Makefile"]
forbid_added: ['#\s*type:\s*ignore', '#\s*noqa', 'pytest\.mark\.(skip|xfail)']
tests: ["tests/**"]
acceptance_dir: tests/acceptance/
components: {roots: ["src/*/"], max_changed_lines: 400}
automerge:
  - {paths: ["src/solver/**", "src/mesh/**"], needs: [static, test, property]}
  - {paths: ["src/**"], needs: [static, test]}
  - {paths: ["docs/**"], needs: [static]}
approvers: [owner-login]
landing: approve
```

What each part declares:

- **`checks`**: every check the repository has. Each is a command with an exit code, or
  `status: <name>` for a check the repository's own CI already reports on GitHub. All are
  required unless marked `required: false`. `stage: feature` marks checks too slow to run per
  component. `kind` is one of `static`, `test`, `property`, `numeric`, `proof`, `mutation`.
- **`protected`**: files that define or configure the checks. `.factory/**`, `.github/**`,
  `CODEOWNERS` and `specs/**` are always protected.
- **`forbid_added`**: patterns that may not appear in added lines (suppressions, skips, proof
  escape hatches). The repository owns the list because it is language-specific.
- **`automerge`**: risk hints. Which kinds of check must cover a path before a change there may
  merge without a human. A path that matches no rule always goes to review.
- **`components`**, **`approvers`**, **`landing`**: sizing hints, who may approve, and whether
  accepted features wait for the owner (section 5.1).

**Missing or weak checks.**

- *No contract file.* The factory will not work on the repository. `factory init` runs one agent
  that reads the repository's CI, build files and test layout and opens a PR proposing the
  contract, which the owner approves like any protected change.
- *Missing coverage.* `factory doctor` prints, per path, which kinds of required check cover it.
  A path with no `automerge` rule, or whose rule names a kind no check provides, is in **review
  mode**: components there are built the same way, but their PRs wait for the owner. The factory
  says why on the PR and keeps one "strengthen checks" issue per repository listing what would
  unlock auto-merge. Auto-merge is earned path by path.
- *Weak checks* (they exist but constrain little). The factory cannot see this directly, and I
  will not pretend it can. It has four signals: every component must turn at least one
  acceptance check from red to green; a check may optionally report coverage in a standard
  format (Cobertura or LCOV) and require that changed lines are executed; the reviewer (4.3)
  looks for code the checks do not exercise; and bugs found later are labelled `escaped` and
  traced to the feature that shipped them. Repeated escapes on a path put it back in review
  mode.

### 4.2 Respecting checks: what stops an agent weakening them

| Guarantee | Enforced by |
| --- | --- |
| `main` and `feature/**` change only through a PR; no force-push or deletion | **GitHub** ruleset |
| A PR merges only when the check `factory/gate` is green, and only the gate's own GitHub App is accepted as its source | **GitHub** ruleset (required status check with an expected source app) |
| The PR must be up to date with its base when it merges | **GitHub** ruleset (strict status checks) |
| Nothing reaches `main` without the owner's approving review | **GitHub** ruleset (code-owner review; `CODEOWNERS` is `* @owner`) |
| Agents cannot push, merge, approve, comment, or edit workflows and settings | **Construction**: agents hold no GitHub credential. The daemon pushes their commits through an App that has no `workflows`, `checks` or `administration` permission |
| Checks run as the base branch defines them | **Gate**: reads the contract from base; runs in a clean container with no network and no credentials |
| No protected file changes without the owner | **Gate**: any diff under a protected path fails unless an approver's review exists on that exact commit, or the file is an acceptance check whose hash was approved |
| No suppressions, skips or escape hatches | **Gate**: `forbid_added` on added lines |
| No existing test deleted or edited | **Gate**: unless the approved blast radius lists it |
| The component stays in its declared paths and size | **Gate** |
| The repository's checks are meaningful, `covers` is truthful, tolerances are sensible | **Convention.** The repository owner's responsibility; measured by escapes, not enforced |
| The owner does not use an admin bypass | **Convention** |

Two points behind the table:

- **The gate tests the merge result, after the path policy.** Because protected files must equal
  the base version, running the base's commands on the merged tree is running untampered checks
  on new code. Dependencies are baked into the image from protected lock files, so a new
  dependency is itself an owner decision.
- **The gate is not an agent.** It is deterministic Python under its own Linux user, holding the
  only key that can report `factory/gate`.

GitHub rulesets on a private personal repository need GitHub Pro (verified). Whether every rule
above behaves as documented on a personal account is the exit test of build phase 0, not an
assumption.

### 4.3 The auto-merge rule

The gate reports green on a component PR into `feature/<slug>` if and only if:

1. The diff stays inside the component's declared paths and under the size cap.
2. No protected path changes, other than promoting this component's approved acceptance files.
3. No `forbid_added` pattern, and no change to existing tests outside the approved blast radius.
4. Every changed path matches an `automerge` rule, and a required check of each kind the rule
   needs covers it.
5. Every required per-component check passes on the merge result. The promoted acceptance checks
   failed on base and pass now.
6. The reviewer has run and raised no blocking finding.

Otherwise: failing checks go back to the builder (two attempts on Claude Opus 5.5, then one on
Fable 5.2, then the planner re-splits). Condition 2 or 4 failing sends the PR to the owner with
the reason. Exhausted retries become a `decision-needed`.

**The reviewer** is a model from the other vendor with a fresh context: the diff, the plan and
the acceptance table, not the builder's transcript. It can block and cannot approve. A block must
name a file, a line and one of five grounds: special-cased inputs, mismatch with an acceptance
row, hidden suppression, unsafe numerics, or out of scope. One block returns to the builder; a
second goes to the owner. Deterministic checks decide merges; the reviewer exists to catch what
they cannot, chiefly code written to satisfy a test and not the requirement.

### 4.4 What each kind of check guarantees

The evidence report names the kind behind every acceptance row and never says "verified" alone.

| Kind | What a pass means |
| --- | --- |
| `static` | Some classes of error are absent. Nothing about behaviour. |
| `test` | The listed examples behave as written. |
| `property` | The property held on the generated inputs. Probabilistic; as good as the generators. |
| `numeric` | Agreement within a stated tolerance on stated cases. Nothing outside them. |
| `proof` | The code meets the written specification for all inputs, or up to a stated bound, given the specification, solver and compiler. |
| `mutation` | The tests detect most seeded faults. |

**Formal verification, realistically.** It is the repository's choice and the factory treats a
proof as one more command. Proof tools suit discrete kernels: indexing, mesh topology, parsers,
unit handling, state machines. They are weak on floating point, I/O and performance, which is
most of a numerical code. Agents write proofs unreliably: AlgoVeri reports 40% success in Dafny,
25% in Verus and 8% in Lean on textbook algorithms. A repository that declares a proof check
should expect failed attempts to arrive as decisions. For scientific code the trust will come
mainly from `numeric` and `property` checks.

## 5. Human review

### 5.1 When, and what the owner sees

| Review | When | What the owner reads |
| --- | --- | --- |
| Gate 1 | Once per feature, before code | The brief: acceptance table, blast radius, components |
| Decision | Only when an approved file must change, a protected path is touched, or retries run out | Options, a recommendation, and a small PR that enacts it. Approving the PR picks the recommendation; replying picks another |
| Gate 2 | Once per feature | The evidence report |

The evidence report is assembled by code from gate records, so it cannot drift from what ran:

- each acceptance row with its kind and its **numbers** (observed error against tolerance,
  observed order against expected), not a tick;
- deviations from the brief and every decision taken;
- what was deleted or migrated;
- checks by kind, and any path that merged in review mode;
- figures and rendered reports for rows a machine cannot judge;
- two component PRs chosen at random, with a five-line summary each, as the place to look if the
  owner looks anywhere. This replaces round 1's separate spot checks and costs no extra
  interruption.

Target: two touches per feature, three when a decision arises, and no diff read.

**Landing.** Default `approve`: `main` moves only when the owner accepts. A repository may switch
to `auto` after ten consecutive accepted features with no rejection, revert or escaped defect.
The owner makes that switch by relaxing the ruleset, so the factory cannot grant it to itself.
Analysis requests never land automatically.

### 5.2 Scientific and engineering work

"Correct" is a number and a judgement here, so the acceptance table carries both. Each row has a
kind:

| Row kind | Example | What the owner approves |
| --- | --- | --- |
| `exact` | Mesh connectivity round-trips | The statement |
| `tolerance` | Agrees with the analytic solution to 1e-8 relative | The number and its reason (conditioning, discretisation order, measurement noise) |
| `convergence` | Observed order at least 1.9 over four refinements | The expected order and the margin |
| `invariant` | Energy conserved to 1e-10 for random initial fields | The quantity and bound |
| `reference` | Matches a published benchmark, with its source | The source and tolerance |
| `regression` | Existing results unchanged | Which baselines are frozen |
| `statistical` | Mean within a 99% interval over 200 seeded runs | Sample size and interval |
| `judgement` | "The boundary layer looks resolved" | Nothing in advance; shown at Gate 2 |

Rules that follow:

- **Tolerances and baselines are owner decisions.** They live in protected files. Loosening a
  tolerance or regenerating a baseline is a `decision-needed` showing before and after values.
  An agent that cannot meet 1e-8 must say so, not edit the number.
- **A failed numerical row usually becomes a decision, not a retry.** "Observed order 1.62, not
  1.9. Cause: first-order startup step. Options: second-order startup (recommended), or accept
  1.5." That is the high-level review the owner asked for.
- **Reproducibility is the repository's duty and the gate's precondition.** The contract pins the
  environment and data hashes; the repository's commands fix seeds and thread counts. A check
  that passes on re-run without a code change is recorded as flaky and listed in the weekly
  report. The gate never retries silently.
- **Slow checks run late and at night.** Convergence studies and long simulations are
  `stage: feature`. Local CPU is free; model quota is not.
- **Data.** Large inputs are declared with a hash and mounted read-only from a local cache. The
  check container has no network.
- **Analysis requests** deliver a report, not a feature. The supporting code is built from
  components as usual. The report (a notebook or Quarto document, built by a declared command)
  must execute top to bottom in the clean container and take every quoted number from generated
  results, not typed text. The gate confirms it rebuilds and that the numbers match the committed
  results within tolerance. The reviewer checks method. The conclusions are `judgement` rows, so
  the report always goes to the owner.
- **Not covered in version 1:** GPU-only checks, jobs that need a cluster, and checks longer than
  a night on this PC. The contract can point at a `status` reported from elsewhere.

## 6. Orchestration on the home server

### 6.1 Processes

- **Host.** WSL2 (Ubuntu, systemd) on the Windows 11 PC, started at boot by Task Scheduler, with
  `.wslconfig` CPU and memory caps. Native Windows is rejected: Claude Code's sandbox does not
  support it.
- **`factoryd`** (Python, one process). Deterministic code, not an agent. It polls GitHub every
  60 seconds with conditional requests (no inbound port), keeps a SQLite queue of runs keyed by
  request, stage and attempt, starts agent runs, and pushes their commits. Blueprint transitions
  are code driven by gate results.
- **The gate** (Python, separate Linux user). It builds and caches the check image, runs checks
  in rootless Podman containers with no network, reports `factory/gate`, and serialises merges
  per feature branch, since merge queues are not available for private repositories on this plan.
- **Agent runs.** One container per run with its own git worktree and network access only to
  the model endpoint. The CLI's own sandbox is on inside it. Each run ends with a structured
  result (`--json-schema`): done, blocked, or "the check is wrong".

Everything is Python except the two vendor CLIs and the containers.

### 6.2 Recovery

GitHub is the source of truth and commits are the checkpoint. Every PR and comment carries a
hidden run marker, so actions are idempotent. After a crash or a Windows reboot the daemon
reconciles SQLite against issues, PRs and check runs and requeues anything without a terminal
record. Worktrees are disposable. Builders commit work in progress with a short handoff note, so
a run cut off by a usage limit resumes in a fresh session.

### 6.3 Secrets, and what the factory can never do

- Model credentials: `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token` (one year), and
  Antigravity's cached login. Readable by the daemon user only, passed to agent containers and
  never to check containers.
- GitHub: two Apps. `factory-agent` (contents, pull requests, issues) is used by the daemon.
  `factory-gate` (checks, statuses, contents) is used by the gate.

The factory can never: let an agent touch GitHub directly; change rulesets, settings or
workflows; force-push or delete a protected branch; change a protected path without an approver;
run checks with network or credentials; spend money (usage credits and AI credit overages stay
off); or act outside allowlisted repositories.

### 6.4 Throughput on Claude Max and Google AI Pro

**What the sources say (verified).**

- Claude Max ($100 a month; the tier the owner calls Max 5x) has a five-hour limit, a weekly
  limit across all models, and a separate weekly limit for Fable. Fable may use up to 50% of the
  weekly limit and uses it faster than other models. No absolute numbers are published.
- Signed in with a plan, `claude -p` and the Agent SDK "still draw from your subscription
  limits" (help centre, 30 October 2026).
- Max includes **$100 a month of API credits**. They cover the API, the Agent SDK and `claude -p`
  run with a key from a linked Console organisation, need no payment method, and stop when used
  up: "Usage is never charged to your Claude plan." They must be claimed once in Settings.
- Google AI Pro in Antigravity gets a quota "refreshed every five hours until the weekly limit
  is reached", shared across Gemini models. No numbers are published, and limits "correlate with
  the amount of work done by the agent". `agy usage --json` reports what is left and when it
  resets.
- Claude Code's terms: plan limits "assume ordinary, individual usage". One owner running the
  unmodified CLI on their own plan is within the wording; an always-on queue is at its edge
  (inferred).

**Who does what.**

| Job | Model | Why |
| --- | --- | --- |
| Planning, brief, decisions | Claude Fable 5.2 | One or two runs per feature; this is where capability pays. Stays inside the Fable half |
| Building | Claude Opus 5.5; Sonnet 5.5 for docs and wiring | The bulk of the work, on the larger allowance |
| Third attempt on a hard component | Claude Fable 5.2 | Escalation only |
| Acceptance checks | Gemini 4 Neon (`agy -p`) | Independent vendor; one run per feature |
| Review | Gemini 4 Neon, or Carbon when quota is low | Independent vendor; small runs |
| Review fallback, `factory init` | Claude Sonnet 5.5 on the API credit (`claude --bare -p`) | Keeps merges moving when Google's window is out. Marked `same-vendor review` in the evidence |

**Estimate (inferred; none of these numbers is published).** Anthropic's only public figures are
from July 2025 for the same $100 tier: 140 to 280 hours of Sonnet 4 and 15 to 35 hours of Opus 4
a week. Models and limits have changed since. I plan on about **40 agent-hours a week** of
Opus-class building plus a few hours of Fable, and would not be surprised by half or double.

- A component costs about 1.5 Claude agent-hours all in: 45 to 90 minutes to build including
  one retry, plus its share of planning.
- That gives a ceiling near 25 components a week. Planning for failures: **12 to 20 merged
  components a week, or two to four bold features** of four to eight components each.
- One agent stream at a time on Claude, running six to eight hours a day on average.
- Google: about one hour of Neon per feature for acceptance checks and ten minutes per review,
  so roughly six agent-hours a week at that rate. Whether AI Pro covers that is unknown; the
  fallback above exists because it may not.
- The API credit buys roughly 25 to 60 Sonnet 5.5 review or wiring runs a month, at $2 and $10
  per million input and output tokens (inferred: $2 to $4 a run).
- The owner is asked for four to eight gate approvals a week at that rate. Quota and the owner's
  attention run out at about the same point.

Build phase 2 replaces these guesses with measurements: the share of a weekly window consumed per
merged component.

**When a window runs out.** The daemon checks `agy usage --json` before each Google run, and
reads Claude's `usage_limit` event (`resets_at`, and which limit) from the stream. It parks that
vendor's queue until the reset and does not retry in a loop. Meanwhile it does work that needs no
model: feature-stage checks, nightly numerical suites, image rebuilds. If Fable's weekly share is
gone, planning waits and building continues. If Google's is gone, reviews fall to the API credit.
If everything is gone, the factory waits and reports the hours lost. There is no paid fallback.

### 6.5 The fact in dispute

**Gemini CLI no longer serves Google AI Pro subscribers. Antigravity CLI is the only
subscription path.** Verified today in the Gemini CLI repository's own README:

> **No free tier or Google AI plans:** Free individual access and **Google AI Pro / Ultra**
> (Google One) moved to Antigravity CLI on June 18, 2026.

Source: https://github.com/google-gemini/gemini-cli (README, "Read before installing"). The same
README says Gemini CLI is now for Gemini Code Assist Standard and Enterprise licences and legacy
paid API keys. Antigravity's plans page lists the AI Pro quota:
https://antigravity.google/docs/plans.

The conflicting figure of 1,500 requests a day for AI Pro comes from
`docs/resources/quota-and-pricing.md` in the same repository. That page is still published and
has not been updated, so it contradicts the README above it. The factory uses `agy -p` only.

## 7. Mapping to OFS

| OFS concept | Disposition | Reason |
| --- | --- | --- |
| `factory.yaml`, directory layout, `schemaVersion` | Keep | The factory repository is a valid OFS tree; our additions sit under `x-` keys |
| `repositories` | Keep | The list of target repositories |
| Workers, harnesses, skills | Keep | planner, acceptance-author, builder, reviewer; `claude-code` and Antigravity harnesses |
| Runners | Keep | One runner per repository, defined by the repository's Containerfile |
| Hooks (deny > ask > allow) | Keep | Deterministic guardrails inside agent runs |
| Gates | Keep | Brief approval, decision, acceptance |
| Merge rights come from repository permissions | Keep | Section 4.2 is exactly this |
| Work item | Change | One request fans out to components and back in, not one ticket per PR |
| Blueprint transitions | Change | Deterministic, driven by gate results, not natural-language conditions |
| Reviewing verdict (advisory, human merges) | Change | A deterministic gate merges; the model reviewer can only block |
| Verification | Add | OFS has no place for checks the repository declares. `.factory/repo.yaml` fills it |
| Scorers | Drop | An LLM judge's score decides nothing here |
| Benchmarks | Drop in v1 | Replays spend scarce quota. Adopted from Gemini |
| Slack, Linear, Jira, webhooks, Factory API, Warp-hosted components | Drop | GitHub only, polled from behind home NAT |

OFS ships no open-source runtime, so `factoryd` implements the subset above.

## 8. Adapting to related projects

**Generic, in the factory repository:** the daemon, the gate, worker prompts, the brief and
evidence templates, the issue form, ruleset templates, the reviewer's grounds.

**Per repository:** `.factory/repo.yaml`, a Containerfile, `CODEOWNERS`, and the checks
themselves. Nothing in the factory names a language.

**Setting up a new repository:**

1. `factory init <repo>` installs the two Apps and the rulesets, and opens a PR proposing the
   contract and Containerfile.
2. The owner corrects and approves it.
3. `factory doctor` prints which paths can auto-merge and which are in review mode.

Target: under an hour of the owner's time. A repository with thin checks still works on day one;
it simply reviews more until its checks grow. A stricter project, such as one needing evidence
for outside reviewers, adds an optional `audit` block that archives the evidence report and pins
tool versions; acceptance IDs are stable either way.

## 9. Measurement

One weekly comment on a pinned issue, built from SQLite:

- **Owner touches per feature** (target: three or fewer), and how many were decisions.
- **Auto-merge share**: component PRs merged without the owner, and the reasons for the rest.
- **Escaped defects** per feature shipped. This is the trust metric.
- **First-pass gate rate** and attempts per component.
- **Quota**: share of each weekly window per merged component, and hours parked.
- **Check health**: wall time, flaky checks, paths in review mode.
- **Reviewer blocks** upheld against overturned.

Tuning follows directly: many decisions mean briefs are too vague; a low auto-merge share means
checks are thin; high quota per component means components are too large.

## 10. Risks, most serious first

1. **Weak checks pass wrong code.** The factory respects the repository's checks and so inherits
   their quality. Red-to-green acceptance, optional changed-line coverage, the reviewer and
   escape tracking reduce this. They do not remove it.
2. **The acceptance table misses the intent, or the test misreads the table.** Everything
   downstream then conforms to the wrong thing.
3. **Subscription terms and limits move.** Limits are unpublished, Anthropic paused one change to
   headless use this year, Google moved its CLI, and an always-on queue is at the edge of
   "ordinary, individual usage". With no paid fallback, a change stops the factory.
4. **Throughput is lower than estimated.** Then a bold feature takes more than a week and the
   owner loses interest in the queue.
5. **Numerical flakiness.** Non-deterministic checks block merges and create pressure to loosen
   tolerances.
6. **Enforcement is untested on a personal account** until phase 0 passes.
7. **One home PC** holds a one-year model token and repository write access, beside the owner's
   personal files, and restarts for Windows updates.

## 11. Build plan

Each phase ends with a test that either passes or does not.

| Phase | Builds | Exit test |
| --- | --- | --- |
| 0. Enforcement spike | Two GitHub Apps, rulesets on a scratch private repository, both CLIs under systemd in WSL2 | A script tries six things and all six are refused by GitHub: push to `feature/x`; merge without the gate check; report `factory/gate` from the agent App; change a workflow file; merge to `main` without the owner's review; force-push. Both CLIs complete a headless task after an unattended reboot |
| 1. Gate and contract | `repo.yaml` schema, `factory init` and `doctor`, the gate on human-opened PRs. No agents | On a small numerical Python package the gate passes a good PR and rejects twelve scripted tamper PRs: edited test, loosened tolerance, added skip, touched CI, deleted test, suppression comment, changed lock file, edited contract, oversize diff, uncovered path, out-of-scope file, altered acceptance check |
| 2. One dark component | Builder and reviewer runs, retries, daemon queue | Ten hand-planned components across two repositories in two languages merge to feature branches with no human action. Quota per component is recorded |
| 3. The full loop | Intake form, planner, acceptance author, staging and promotion, Gate 1, decisions, evidence report, Gate 2 | Three real features run end to end with three or fewer owner touches each and no diff read. One deliberately wrong acceptance check is reported by the builder and reaches the owner as a decision |
| 4. Unattended operation | Quota parking, API-credit fallback, crash recovery, nightly stage, weekly report | The daemon is killed and Windows rebooted mid-feature; work resumes with no duplicate PR and nothing lost. One week runs with no manual intervention |
| 5. Science and reuse | Analysis and explore requests, data mounts, report rebuild check, landing switch | An analysis request yields a report whose numbers regenerate within tolerance in the clean container. A third repository is onboarded in under an hour of the owner's time |

From phase 2 on, the factory's own repository carries a `repo.yaml` and is built by the factory.

## 12. Sources

Verified today:

- Gemini CLI README: https://github.com/google-gemini/gemini-cli
- Gemini CLI quota page (stale): https://github.com/google-gemini/gemini-cli/blob/main/docs/resources/quota-and-pricing.md
- Antigravity plans: https://antigravity.google/docs/plans
- Antigravity headless mode: https://antigravity.google/docs/cli/headless
- Antigravity `/usage` and `agy usage --json`: https://antigravity.google/docs/cli/commands/usage
- What is the Max plan: https://support.claude.com/en/articles/11049741-what-is-the-max-plan
- Claude Code with Pro, Max or Ultra: https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan
- Fable models on your plan: https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
- Agent SDK with your plan: https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- Monthly API credits: https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans
- Claude Code legal and compliance: https://code.claude.com/docs/en/legal-and-compliance.md
- Claude Code headless mode (`usage_limit`, `--bare`): https://code.claude.com/docs/en/headless.md
- Claude Code authentication (`setup-token`): https://code.claude.com/docs/en/authentication.md
- Claude API pricing: https://platform.claude.com/docs/en/about-claude/pricing.md
- GitHub rulesets: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets
- GitHub rules (status-check source app, code owners, restrict updates): https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets
- GitHub plans (Pro): https://docs.github.com/en/get-started/learning-about-github/githubs-plans

Secondary, dated: Anthropic's July 2025 weekly estimates, as reported at
https://techcrunch.com/2025/07/28/anthropic-unveils-new-rate-limits-to-curb-claude-code-power-users/

Carried from round 1, not re-read today: OFS (`SPEC.md`), ImpossibleBench
(https://arxiv.org/abs/2510.20270), AlgoVeri (https://arxiv.org/abs/2602.09464), GitHub merge
queue availability, and Claude Code's sandbox on Windows.

Not verified: that a GitHub App without the `workflows` permission is refused when it pushes a
workflow change, and that an app can be a ruleset bypass actor on a personal account. Both are in
the phase 0 exit test.
