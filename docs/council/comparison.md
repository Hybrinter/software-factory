# Council comparison: Fable 5.2 and Gemini 4 Neon designs

Date: 2026-11-23. Written by the council chair for the owner.

Inputs: [brief](brief.md), [Fable design](fable/design.md) (about 21,900 words),
[Gemini design](gemini/design.md) (about 12,800 words),
[Fable's critique of Gemini](fable/critique-of-gemini.md),
[Gemini's critique of Fable](gemini/critique-of-fable.md).

How far to trust this page: I read both critiques in full and the decisions, assumptions and
disagreements sections of the Fable design. I did not read either design end to end, and I did
not re-check the factual claims myself. "Verified" below means the reviewing designer reported
checking it against documentation or the installed tool. Where only one side checked a claim, I
say so.

## 1. Bottom line

The two designs are the same architecture with different mechanisms. After the cross-critique the
two designers agree on most of the mechanisms too: each conceded the other's main points. Neither
design should be built as written, because each has verified defects. The right outcome is one
merged design, built mostly on Fable's mechanisms with a specific list of repairs and additions
from Gemini.

What is left for you is short: seven choices where the designers still differ (section 5) and
eight facts only you or NASA can supply (section 6).

One caution before anything else. **Both cost models are probably too low, and $8,000 is the
binding constraint.** Fable's base case uses 96% of the budget before Gemini's corrections push it
over. Gemini's shows 30% headroom but assumed a smaller product without measuring the existing
one. Both imply a cost per thousand lines several times below the nearest published project. Both
designers agree that only a measured pilot of 25 to 30 real tasks settles it.

## 2. What both designs agree on

This is the settled skeleton. You can treat it as the council's joint recommendation.

- **Orchestration is code.** A deterministic Python program with a SQLite journal drives the
  pipeline. Models fill bounded steps only. Builders run as headless Claude Code sessions, one git
  worktree per attempt; Gemini runs through the Devin command line.
- **The spec** (your direct question): a directory of Markdown files, one item per file, each
  with a YAML header for the machine-readable fields and a body for the statement and rationale.
  Requirements are written in EARS (a constrained sentence pattern such as "When X, the system
  shall Y"). Items link to each other by ID. Hazards are first-class items. A lock file of hashes
  marks the approved baseline, and only you can merge to the approved paths.
- **Spec drafting:** agents draft area by area. Questions reach you as batches of multiple-choice
  cards with a recommended default. A linter and a reviewer from a different model run before you
  see a draft. A computed readiness report says when the spec is complete enough to build from.
- **Spec change:** a change is a pull request you approve, carrying a computed impact report
  (affected items, tasks, merged code, stale evidence, cost of rework).
- **Building:** a builder gets the approved spec text verbatim, a write scope, and on later
  rungs a summary of earlier failures, never an earlier transcript.
- **Evaluation:** cheap deterministic checks first, then an independent evaluator in a fresh
  context that never sees the builder's transcript. Hidden scenarios live in a separate private
  repository the builder cannot reach.
- **Your routing ladder**, as you stated it, including Gemini evaluating whenever Fable builds.
- **Formal methods:** decision logic is written as pure functions so it can be checked formally;
  every assumption a proof relies on becomes a simulation or hardware test. The neural network is
  wrapped by a safety monitor, not proved.
- **Merge lanes:** rules, not a model, decide the lane. The spec, the checks, core algorithms and
  flight model weights always come to you. The factory may tighten a lane after an escaped defect;
  only you can loosen one.
- **Hardware:** the same scenario files and evidence format are used in simulation and on the
  bench.
- **Bootstrapping:** the factory is built and tested against a toy product (a thermostat with a
  latched safe mode) before it touches PACT.

Note on the blank slate. This skeleton overlaps the set-aside design in several places: a coded
controller, hidden scenarios, an evaluator without the builder's transcript, risk tiers. I found
none of the old design's distinctive names in either document, and these ideas are common in the
published sources both designers cite. But the old `AGENTS.md` did load into both designers'
contexts, so I cannot rule out influence. The parts that differ most from the old design are the
spec process, assurance levels, isolation, cost accounting, and the list of decisions put to you.

## 3. Where each design is stronger

Both critiques reached nearly the same split.

**Fable's design is stronger on:**

- **Isolation that works.** One container per attempt, holding only that task's files, with
  network access to the model provider only. Three repositories (factory, product, sealed vault),
  so builders never see the factory's prompts or rules.
- **Spec approval.** "Approved" means merged to `spec/` on `main`; there is no status field an
  agent could type. Only normative text is hashed, so fixing a typo in a rationale does not
  invalidate evidence. Numbers live in parameter items, not in requirement prose.
- **Spec drafting.** A plain-language playback of each bundle, and a check where two models read
  each item independently to expose ambiguity.
- **The evaluator.** It writes its expectations before seeing the diff, runs its own probe tests,
  must back a rejection with a test the orchestrator re-runs, and is itself measured with planted
  defects.
- **Honest formal claims.** Its main tool explores the real Python transition logic
  exhaustively, so there is no gap between a model and the code. Other results are labelled
  evidence, not proof, and a few test points are kept inside every "proved" region.
- **Counting your time and the product's size.** It measured the existing PACT repository
  (about 125,000 lines with tests) and estimated your review hours.
- **Sequencing.** Spec drafting starts while the factory is still being built, and a pilot
  re-forecasts cost before the bulk of the money is committed.

**Gemini's design is stronger on:**

- **Phasing trust in.** For the first 20 changes that would merge automatically, you confirm or
  reject with one click before the automatic lane goes live.
- **Hardware arriving in pieces.** Each interface (sensor, gimbal, compute, link, clock) switches
  between simulated and real independently. Unknown device facts carry a placeholder tag instead
  of blocking the build.
- **A default-fail acceptance rubric.** Every claim starts failed and passes only by citing code
  and a machine check.
- **An explicit proof record.** One reviewable item listing assumptions, guarantees, the tests it
  retires and what remains open. Fable's design refers to assumption IDs that none of its item
  kinds defines.
- **A locked reserve** for hardware bring-up and safety-review fixes.
- **Gemini through Devin.** Its invocation, token accounting and price are right where Fable's
  were wrong.
- **Length.** It is 60% of the size and easier to hold in the head.

## 4. Defects that must be fixed in any merged design

### In Gemini's design

1. **Builder isolation does not work as specified.** Verified by both designers; Gemini concedes
   it. The Claude Code flag it uses disables the hooks that were meant to enforce write scope, and
   the built-in sandbox does not cover the file-reading tools. A builder could read the hidden
   scenarios and pass every check.
2. **Bounded checks are called proofs, and tests are retired on that basis.** The model checker's
   default run is bounded to 10 steps (verified by Fable); Gemini concedes it overstated tool
   soundness. Some claimed proofs (control-loop stability, estimator covariance) have no tool
   evidence behind them.
3. **Nobody is assigned to write the hidden scenarios**, and the evaluator is never measured.
4. **Your time is never estimated.** Fable estimates Gemini's own lane rules send more than half
   of about 350 changes to you.
5. **The stress-case budget does not fit** once the reserve it locks is counted (arithmetic
   verified by Fable).
6. **"Complete safety data package" is overclaimed.** The factory can supply the software hazard
   controls and their evidence, not the package for the whole payload.

### In Fable's design

1. **The GitHub protection scheme does not work on a personal account as written.** Verified by
   Gemini; Fable's own check agrees on the underlying facts. You cannot approve your own pull
   requests, a personal account cannot grant the orchestrator a bypass, and required pull requests
   block the direct push the orchestrator was meant to do. Gemini's design has the same blind
   spot.
2. **The cost model omits the subtasks created by decomposition** and prices repair rounds
   inconsistently. Gemini puts the pessimistic case near $9,400 (Gemini's arithmetic; not
   re-checked by me).
3. **The 100% MC/DC coverage gate has no proven Python tool.** MC/DC is the strict
   condition-coverage measure NASA requires for safety-critical software. Gemini reports that the
   commercial tool Fable names does not support Python (checked by Gemini only). Fable concedes
   the tooling is thin.
4. **The Devin command would fail in a fresh container** without two extra flags (checked by
   Gemini only). Fable concedes its other Devin claims were wrong.
5. **A wrong acceptance test burns the whole ladder.** Tests written before the build cannot be
   edited by the builder, and the step that audits them runs only after they pass. Gemini's design
   has the same flaw for a wrong hidden scenario.
6. **Too much custom tooling for one reviewer**, including a compiler from a temporal-logic
   notation into monitors and model-checker invariants. Fable concedes the setup is heavier than
   its plan admits.

### In both

- Both five-week estimates for building the factory are optimistic (each says so of the other;
  Fable says so of both).
- Both leave the NASA software class open. It decides how much evidence the most critical code
  needs.

## 5. Choices where the designers still differ

For each, both positions and my recommendation. Items where the critiques converged are in
section 7 instead.

1. **Who writes the tests that judge a builder.**
   Gemini: the builder writes its own tests; mutation testing, formal checks and hidden scenarios
   judge them. Fable: a different agent writes acceptance tests from the spec before the build,
   at about $2.50 per task.
   Both critiques: independent tests for level A (the most critical code). They differ on level B:
   Fable would sample it, Gemini would not.
   **Recommend:** independent tests for level A only at first. Extend to a sample of level B if
   the pilot shows the budget allows it.

2. **How strict the lane is for hard builds.**
   Gemini: anything that reached Fable as builder, was decomposed, failed a hidden scenario, or
   exceeds 500 lines goes to you. Fable: these merge automatically with a notification.
   **Recommend:** Gemini's, at the start. A task that defeated Opus at three effort levels is
   evidence of risk. Loosen it later with data.

3. **Repair in place or restart fresh.**
   Gemini: a failed check escalates to the next rung in an empty worktree. Fable: one repair round
   per rung in the same session.
   **Recommend:** the hybrid both critiques arrived at. One repair round when a fast check fails
   or the evaluator's finding is minor; a fresh start at the next rung otherwise.

4. **A change to your ladder: skip to decomposition when a task only ran out of turns.**
   Gemini proposes it; Fable now agrees. More reasoning effort does not shrink an oversized task.
   This alters the ladder you fixed, so it needs your explicit yes.
   **Recommend:** yes.

5. **Is MC/DC coverage a hard gate from day one?**
   Fable: yes for level A. Gemini: no hard gate until NASA confirms it applies and a tool is
   proven.
   **Recommend:** Gemini's. Keep the complexity limit of 15, which is cheap to check now.

6. **What gives when money runs short.**
   Gemini: keep full scope, cut turn limits, optionally use Sonnet 5.5 for mechanical work.
   Fable: commit flight and verification work plus 60% of ground tooling, hold the rest back, and
   never change routing without you.
   **Recommend:** Fable's elastic scope and pilot re-forecast, plus Gemini's locked reserve.
   Whether Sonnet may be used for the lowest-risk tasks changes your routing and is your call.

7. **Where Gemini checks work that Opus built.**
   Gemini: a second opinion on every hazard-linked change. Fable: a random 10% of automatic
   merges.
   **Recommend:** both. Fable prices the pair at under $300. This also answers the concern both
   designers raised independently: with Opus building and Fable evaluating, builder and evaluator
   come from one vendor for about 90% of tasks.

## 6. Facts only you or NASA can supply

1. **NASA software class, and which components are safety-critical.** Both designers say to ask
   the payload safety engineer before the coverage checks are built. Gemini assumed Class C; Fable
   assumed Class D with some safety-critical components.
2. **Dates.** Software freeze, hardware arrival, safety reviews. Gemini planned 13 to 16 weeks in
   all; Fable assumed about ten months.
3. **Hours per week you can give to reviews.** This sets how conservative the first lane rules
   can be.
4. **How the $8,000 is billed and what it covers.** Fable's builder isolation assumes an API key,
   not a subscription. Does the $8,000 also pay for building the factory, for Gemini through
   Devin, and for GPU rental?
5. **Your GitHub plan.** Protecting branches on a private repository needs a paid plan, and the
   approval problem in section 4 may be simpler under an organization than a personal account.
6. **What "verification/evaluation of model performance" means.** I read it as judging the
   builder's work. Fable designed for both that and auditing trained vision models. Confirm which.
7. **Who writes the hidden scenarios.** Fable recommends agents write them and you approve a
   one-line intent for each in batches, writing a handful yourself for the behaviours you care
   most about.
8. **Where model training runs.** A GPU machine you can reach over SSH, or a rented cloud GPU.

## 7. Settled by the cross-critique

Both critiques recommend the same answer on these. I would put them in the merged design without
asking you again unless you object.

- One container per builder attempt; three repositories (factory, product, sealed vault).
- Fable's spec approval rule, normative-only hashing and parameter items, plus Gemini's proof
  record as a new item kind and its hardware placeholder tags.
- Fable's spec drafting process, plus Gemini's bulk acceptance of defaults.
- Fable's evaluator (runs probes, measured with planted defects) with Gemini's default-fail
  rubric, for levels A and B; Gemini's read-only evaluator for level C.
- Fable's rule for what may be called proved: exhaustive exploration of the real code is primary,
  everything else is labelled evidence, and canary tests stay. No custom temporal-logic compiler.
- Gemini's 20-change shadow period before any automatic merge; Fable's lane definitions and trust
  measurements.
- Gemini's per-interface hardware matrix; Fable's signed bench records and paired
  bench-and-simulation runs.
- Fable's run labelling (prompt, rule and check versions on every run) plus Gemini's cache hit
  rate as a reported number.
- Fable's sequencing: spec drafting overlaps the factory build, and a 25 to 30 task pilot
  re-forecasts cost before full commitment.
- Gemini's Devin invocation and token accounting.
- A redesigned GitHub merge path. Neither design has a working one yet.

## 8. Suggested next step

Answer sections 5 and 6. Then one designer writes a single merged design from section 7 and your
answers, and the other reviews it. The merged design should be shorter than either original and
should state your expected review hours and a cost forecast with the pilot as its first
checkpoint.
