# Critique of the Gemini 4 Neon design

Reviewer: Claude Fable 5.2, the council member whose position is `docs/council/fable/design.md`.
Date: 2026-11-23. Council phase 2 (cross-critique). Subject: `docs/council/gemini/design.md`.

How to read this. Section 1 is the verdict. Section 2 ranks the defects I found in the Gemini
design by how much each would hurt the owner. Section 3 compares the two designs on each of the
fifteen brief questions. Section 4 puts the two cost models side by side. Sections 5 and 6 list
what my side should take from Gemini and what Gemini's design exposed in mine. Section 7 is the
list of real conflicts the owner has to settle. Section 8 records every claim I checked and how.

Notation: "G 2.5" means section 2.5 of the Gemini design; "F 2.5" means the same section of the
Fable design. "Verified" means I checked the claim today against the tool itself or a primary
source; anything else is marked as my estimate or as unverified.

---

## 1. Verdict

The two designs agree on the skeleton. Both have a deterministic Python orchestrator on SQLite,
one git worktree per attempt, `claude -p --bare` builders and Devin for Gemini, a spec made of
Markdown files with YAML headers and EARS statements locked by hash, cheap deterministic checks
before a fresh-context evaluator that never sees the builder's transcript, hidden scenarios in a
second private repository, pure decision logic checked formally with assumptions pushed to
simulation and hardware, three merge lanes computed by rules, and a toy thermostat as the product
the factory is built against. The owner is not choosing between two architectures. The choice is
between two sets of mechanisms on the same architecture.

**Where the Gemini design is better.** It phases trust in (a shadow period before anything
merges unattended, G 2.10). It lets hardware arrive one interface at a time (G 2.11) and lets
unknown hardware facts sit in tagged placeholders without blocking the build (G 2.2). It locks a
reserve for hardware and safety-review fixes (G 3). Its handling of Gemini through Devin is more
accurate than mine: the export flag does give token totals and the model can be pinned, both of
which I got wrong (section 6). It is under 60% of the length of my design (about 13,000 words
against 22,000) and easier to hold in the head.

**Where the Fable design is better.** Its isolation works as described and Gemini's does not
(defect 1). It labels formal results as what they are and Gemini's calls bounded checks proofs,
then removes tests on that basis (defect 2). It says who writes the tests and hidden scenarios
that judge a builder; Gemini's does not (defect 3). It counts the owner's hours; Gemini's never
does (defect 4). Its approval rule (approved means on `main`) has fewer moving parts than
Gemini's draft directory, status field and promotion step (defect 6).

**Recommendation.** Blend, on the Fable design's mechanisms for isolation, spec approval,
evaluation and formal claims, with six things taken from Gemini (section 5, items 1 to 6). The
cost question is open in both designs and only a measured pilot settles it (section 4).

---

## 2. Defects in the Gemini design, most harmful first

### Defect 1. The builder isolation does not exist as specified (G 2.5, G 2.6, G 2.7, G 2.13). Verified.

What the design says. Three things confine a builder: `PreToolUse` hooks in
`builder-settings.json` that "enforce `write_scope` boundaries mechanically"; an operating-system
sandbox ("`bwrap` + `seccomp` via Claude Code's native sandbox") under which "holdout tests,
secrets, `policy/`, and `.factory/` are unmounted or read-denied"; and provider API keys that are
"never exposed in builder/evaluator environment variables". G 2.6 calls the first two a
"dual-layer" enforcement.

What is true.

- **The hooks do not run.** The builder command passes `--bare`. Claude Code's documentation
  says: "Hooks still don't run in bare mode when you pass them with `--settings` ... Don't use
  bare mode for a run that needs them." The help text of the Claude Code installed on the owner's
  machine (2.1.331) says the same: bare mode skips hooks "defined in settings".
- **The sandbox does not cover the file tools.** The sandboxing page: "The sandbox covers shell
  commands only. Claude's file tools, MCP servers, and hooks run outside it," and "A `denyRead`
  entry doesn't stop the Read tool." The builder command allows `Read`, `Edit` and `Write` with no
  path limit, and the design specifies no permission deny rules. The Read tool can therefore open
  anything the owner's account can: the holdout checkout (its path sits in `.factory/local.toml`
  on the same disk, G 2.14 step 4), other attempts' worktrees, and the archived builder
  transcripts under `.factory/artifacts/` (G 2.6).
- **The key is in the builder's environment.** Bare mode authenticates only from
  `ANTHROPIC_API_KEY` or an `apiKeyHelper`, and sandboxed commands inherit the environment,
  "including any secrets", unless configured otherwise.

Why it matters. Stage 0 still catches an out-of-scope write that lands in the commit. Nothing
catches a read. Hidden holdouts are this design's main defence against a builder fitting its
tests (G 2.7), and they sit readable beside the agent. A builder that lists the parent directory
finds them, fits them, and every gate stays green. The evaluator has the same exposure: its
"read-only environment" is a tool list, so "never sees the builder's transcript" holds only as
long as it does not look.

Smallest repair: drop the hook claim, add path-scoped permission deny rules and environment
scrubbing, and keep holdouts off the build host. Robust repair: one container per attempt that
holds only the worktree, which is what F 2.5 specifies. The Gemini design mentions a "rootless
Podman container" twice as an alternative but designs neither it nor its network rule.

### Defect 2. Bounded checks are called proofs, and tests are removed on that basis (G 1 choice 3, G 2.1 FRM example, G 2.7 stage 3, G 2.8). Partly verified.

- **`quint verify` is bounded by default.** Quint's documentation says Apalache "cannot check an
  arbitrary number of steps" (the bound defaults to 10) and has only partial support for temporal
  properties; TLC enumerates every state but needs a small finite state space (verified). The
  Gemini design claims "exhaustive proof" over "all arbitrary-length sequences" and sets the pass
  criterion at "zero Apalache/TLC counterexamples", which a 10-step bounded run satisfies.
- **The Z3 and SymPy scripts verify a model, not the code that flies.** They are separate Python
  files in which an agent restates the function in solver terms. The design's conformance bridge
  (replaying Quint traces against the Python core) exists only for Quint models. Nothing ties a
  Z3 script to the function it claims to describe.
- **Internal inconsistency.** Control-loop bounds are to be proved "for all inputs (including
  NaN/Inf)" with Z3 in `QF_LRA/QF_NRA`. Those are theories of real numbers; they have no NaN or
  infinity. Floating-point reasoning uses a different, much slower theory.
- **Unsupported reach.** Closed-loop Schur stability over parameter intervals and positive
  semidefiniteness of a Kalman covariance are listed as formally proved, with no source and no
  tool evidence. I could not verify that an agent can produce these, or that one person can
  review them.
- **The reduction figures have no basis.** "80 to 90%", "70%", "50 to 70%", "40 to 50%" and
  "60%" appear with no derivation or citation.
- **CrossHair is listed as establishing "zero auth-bypass paths".** Its maintainers describe it
  as an incomplete search (F source S13; not re-checked today).

Why it matters. On the strength of these results the design "formally discharges" simulation
sweeps over the hazard-related logic and files "Proof Certificates" in the NASA annex. If a
reviewer opens one certificate and finds a 10-step bounded check, the whole evidence package
loses credit, and the retired tests were retired for nothing.

Credit where due: the Gemini design names model-to-code divergence as its own first risk
(G 4.1) and keeps trace replay and assumption checks. The tools are reasonable. The defect is
the labelling and the rule for retiring tests. Repair: record each result as what it is
(exhaustive over a finite model, bounded to N steps, inductive, or search exhausted), retire a
test only for an unbounded result on the real code or one backed by conformance evidence, and
keep a few canary points inside every "proved" region (F 2.8).

### Defect 3. The hidden scenarios have no author, and the visible tests are the builder's own (G 2.4, G 2.6, G 2.7, G 3). Not a factual error; a gap.

- **Nobody is assigned to write the holdouts.** The design says where they live and how failures
  are reported, never who writes them, from what inputs, who approves them, or how they follow a
  spec change. The only trace is one budget line that lumps "DAG Planning, Holdouts & ~15
  Mid-Build SCRs" at $500, and a "holdout harness skeleton" in the copy checklist. If the owner
  writes them, that is weeks of work the plan does not count. If an agent does, its inputs and
  isolation are the design's most important missing page.
- **Every visible test is written by the agent being judged.** The builder's write scope is "product source
  modules and their mirrored unit/property tests". Mutation testing shows the tests are
  sensitive to the code. It does not show they test the requirement.
- **Two rules collide.** G 2.7 says builders cannot edit "existing regression tests outside an
  approved SCR", but a fix task's write scope includes that module's mirrored tests. "Deleting or
  weakening an assertion fails Stage 0" has no mechanism in the Stage 0 row, which lists a scan
  for skip markers only.
- **A wrong judge burns the whole ladder.** A faulty holdout or formal model fails stage 3 or 4,
  which is a rung failure with no repair pass. Only the stage 5 evaluator can say
  `ESCALATE_OWNER`, and it never runs because the funnel stops at the first failure. By the
  design's own table that is $30 spent before rung 5 may call it a spec problem.
- **The evaluator is never measured.** There is no planted-defect sample, so nobody knows
  whether stage 5 catches anything after the bootstrap drill.

Why it matters. Brief question 7 asks how an agent is stopped from gaming the checks that judge
it. The answer given depends on a check with no owner.

### Defect 4. The owner's time is never counted (G 2.2, G 2.10, G 2.15, G 3).

The design contains no estimate of owner hours for anything.

- **Review load.** Lane C takes everything safety-linked, all core algorithms (control,
  estimation, ML, preprocessing math, bus and scheduler), every public interface, flight weights,
  new dependencies, anything that reached rung 4 or was decomposed, and anything over 500 lines.
  Lane B is "initially disabled (routed to Lane C)". Lane A starts in shadow mode. Ten percent of
  automatic merges are queued for spot checks. The wave order (G 2.4) builds interfaces and pure
  cores first, so nearly every early change is Lane C. My estimate from its own rules: more than
  half of roughly 350 changes reach the owner, about 15 to 35 hours of review inside a 6 to 8
  week build at the 5 to 10 minutes it allows per packet. That may be the right starting
  posture. The design should show the number, because it is the number this owner cares about.
- **Spec drafting is given "2 to 3 weeks"** with no hours, placed after the factory is finished
  (G 2.15). The owner said drafting "will be a long process". A hazard analysis, every external
  interface and an ML acceptance definition for a flight payload will not be approved in two to
  three part-time weeks.
- **Reviewing the factory itself**, all of which is "the checks themselves", is not mentioned.
- **What happens when the owner comments on or rejects a Lane C change** is not described, and
  its cost is not in the model.

### Defect 5. The cost model's stress case does not fit, and the model omits real costs (G 3). Arithmetic verified.

- **The stress case exceeds the budget.** The stress column sums to $7,800 (950 + 700 + 5,400 +
  750) with the hardware line marked "(included in $8k cap)". The rundown table locks the last
  $640 for hardware and safety-review fixes and stops autonomous work at $7,360. In the stress
  case the build therefore halts $440 short, or spends the reserve the same section promises to
  protect. "$200 headroom" is not correct.
- **Left out of the $9.53 per task:** holdout authoring; the `REJECT_MINOR` repair pass and its
  second evaluation; rungs burned by a mistaken evaluator rejection (no validity check exists);
  merge-queue failures after rebase; owner-requested rework; preempted tasks. Subtasks from a
  decomposition are costed at $7.50 each when the model's own average task is $9.53.
- **The economy measure raises spend.** Builders get `--max-turns 40` and reaching the cap is a
  rung failure. Yellow mode cuts the cap to 30. More sessions hit the cap, and each one buys a
  dearer rung.
- **The budget states react to money spent, not to the forecast.** At $4,800 spent with most of
  the work still ahead the state is Green. If tasks cost twice the model, the factory notices at
  60% of budget. There is no measured pilot before the bulk of the money is committed.
- **Calibration.** The Devin post the design cites puts the mean Opus 5.5 task at $12.82 on a
  benchmark of real engineering tasks (verified); the model assumes $2.50 per builder session
  for tasks roughly twice the size of mine. My own model shares this optimism (section 4).

The per-session arithmetic and the $9.53 expectation are internally correct; I recomputed every
row.

### Defect 6. The spec approval mechanics add failure points (G 2.1, G 2.2 step 5, G 2.3).

- **Promotion happens after approval.** The owner approves a pull request of files under
  `spec/drafts/`. A command then moves them, rewrites `status`, computes hashes, writes the
  manifest and tags. The design does not say who runs it or how that second commit reaches a
  protected `main`. Either the orchestrator can bypass protection on spec paths, in which case
  protection is no longer a backstop, or the owner runs it by hand, an unlisted step. Either way
  the bytes recorded are not the bytes reviewed.
- **Whole-file hashing with parent hashes stored in children.** Fixing a typo in a hazard's
  rationale changes its hash, marks every dependent requirement suspect, and clearing that means
  editing each child's header (owner-only), which changes their hashes in turn. G 2.3 then
  preempts running tasks and flips matrix rows. There is no distinction between normative and
  informative text, so improving the spec is expensive for the owner.
- **GitHub prerequisites are assumed silently (verified).** "Pull request authors cannot approve
  their own pull requests." Protected branches, required reviewers and code owners on private
  repositories need a paid plan. The design gives the orchestrator "GitHub tokens" with no
  identity. If the token is the owner's, the owner cannot approve the factory's pull requests.
  F decision 13 covers both points with a GitHub App.
- `status: approved` in the header is text an agent can type. The manifest and branch rule carry
  the safety; the field adds a third thing that can disagree with the other two.

### Defect 7. The NASA package is overclaimed (G 1 choice 5, G 2.8, G 2.15 phase 5, decision D6). Partly verified.

- **The forms are real.** SSP 30599 Rev F names `ISS_OE_1298` "Standard Hazard Report" and
  `ISS_OE_851` "Unique Hazard Report Form" (verified from the document). Credit to Gemini; my
  design did not find them.
- **"Complete SDP ready for review" is not something the factory can produce.** The same
  document requires the flight safety data package to "contain all flight HRs" for the whole end
  item, submitted through the ISS Hazard System with supporting data. Structures, electrical,
  batteries and materials are outside software. The factory can supply the software hazard
  controls and their verification evidence.
- **Software class.** D6 recommends targeting NPR 7150.2D Class C because traceability is
  "nearly free". The class is determined with NASA, and a class changes far more than
  traceability fields. Unverified, and not the owner's choice alone.
- **No coverage answer if components are ruled safety-critical.** The funnel measures line and
  branch coverage only. My design read the Class D matrix: safety-critical components need 100%
  MC/DC and a complexity limit of 15. Gemini's has neither check. (Mine has both on paper and a
  thin tool behind the first; section 6.)
- Minor: the cited document names the Payload Safety Review Panel (PSRP) for research hardware.
  "ISRP" does not appear in it.

### Defect 8. Ladder mechanics waste money (G 2.5).

Any deterministic gate failure after hand-back escalates at once, with no repair pass. Every rung
restarts from an empty worktree, discarding work that passed most gates. A `REJECT_MAJOR` needs
no re-runnable evidence, so a mistaken rejection buys a rung. Gemini's own disagreement 3
concedes about $23 wasted when a task fails for structural reasons. Its proposed cure (skip to
decomposition) is good and I adopt it (section 5); the other three remain.

### Defect 9. Places the brief is not followed.

- **Routing settled silently.** The spec drafter and the planner run on Opus 5.5 at high effort
  (G 2.2, G 2.4). The owner said "opus 5.5 on medium for the vast majority of tasks". These may
  be good choices; they belong in the decisions list and are not there.
- **Thin decisions list.** Eight items. Not offered to the owner: who writes holdouts, the list
  of core algorithms that always reach the owner, the spec format, what the $8,000 must cover,
  the owner's weekly hours, the GitHub plan, and what "verification/evaluation of model
  performance" means (builder work, trained models, or both; F decision 3).
- **Question 1 asks for a worked example of each item kind.** Profiles (`PRF-*`), the
  constitution and the manifest have none.
- **The old PACT design is carried in.** The validation-profile matrix is introduced as "modern
  flight-software validation practice" with no citation; `SocketBackend`, `frame_portable`, the
  18 by 10 tiling, the VIS-only twin, `trtexec` and the co-rotating predictor all come from the
  existing repository (verified by search). The brief allows that repository for product context
  only and says not to design around devices. Most uses are labelled examples, so the harm is
  low, but the old design's choices should not become defaults nobody approved.

### Defect 10. "Signed" has no design behind it.

Proof certificates, evidence bundles, GPU artifacts, bench bundles and owner approvals are all
called signed. No key, key holder or verification step is specified. On one machine where the
orchestrator signs everything, a signature shows only that the orchestrator wrote the file.
F 2.11 puts the bench key on the bench computer so that an agent cannot fabricate a hardware
result.

---

## 3. The fifteen questions

**1. The spec.**
Agree: one Markdown file per item with a YAML header, EARS statements, typed links by ID, hazards
as first-class items, a hash lock, owner-only merge to approved paths.
Differ: Gemini has separate formal (`FRM`) and verification (`VER`) items, a constitution and
hardware profiles, and marks approval with a draft directory, a status field and a manifest.
Fable puts verification claims inside each requirement, adds needs, parameters, scenarios,
datasets and open questions as kinds, and defines approved as "in `spec/` on `main`". Fable
hashes only normative text; Gemini hashes whole files.
Better: Fable's approval rule, parameter items (Gemini's example requirement hard-codes "3
heartbeats", "15.0 s" and "20 ms") and required-control count per hazard. Gemini's `FRM` item is
better than what I have: it puts assumptions, guarantees, the test space discharged and the
residual obligations in one reviewable record, where my design refers to assumption IDs that no
item kind defines.

**2. Spec drafting.**
Agree: agents draft by area; questions reach the owner as batched multiple-choice cards with a
recommendation; a linter and a cross-model reviewer run before the owner sees a draft; readiness
is computed.
Differ: Fable adds structured interviews, two independent architecture drafts, a two-reader
ambiguity measurement, a plain-language playback and a trial plan with a cost check. Gemini adds
seed-document ingestion, bulk acceptance of defaults, and formal models that must be consistent
before any code exists.
Better: Fable's, because Gemini's readiness gate checks structure only and nothing tests that
the spec says what the owner means. Take Gemini's bulk-default answering and its staged
build-start baseline.

**3. Spec change while running.**
Agree: a change is an owner-approved pull request carrying a computed impact report with a cost
estimate; affected running tasks stop; evidence is marked stale; rework tasks are generated.
Differ: Gemini immediately re-runs existing gates on `main` to re-certify what still holds, and
fails code that cites a deprecated requirement. Fable separates informative edits (no effect),
pins each task to a baseline and re-checks at merge, and has a one-command hold.
Better: a blend. Fable's informative/normative split saves the owner rework; Gemini's automatic
re-certification and deprecated-requirement gate are additions I should have had.

**4. Work decomposition.**
Agree: an agent plans and code validates (no cycles, full coverage, disjoint write scopes);
interfaces first, logic before shells; about 400 lines per task; a Fable decomposer with failure
dossiers, subtasks restarting at rung 1, depth limit two.
Differ: Fable schedules test-writing and hidden-scenario tasks before each build task and gives
the decomposer four outcomes and a $120 lineage cap. Gemini's planner runs at high effort and
its task record carries a compute class.
Better: about equal, except that Gemini's plan contains no task that produces holdouts.

**5. Orchestration.**
Agree: code drives; SQLite with write-ahead log; worktrees; reconcile on restart; two workers;
serial merge with rebase and re-check; a fresh session per rung; infrastructure errors do not
consume rungs.
Differ: the isolation boundary (container against native sandbox plus hooks), repair rounds (one
per rung against none for gate failures), and turn caps (120 against 40).
Better: Fable's isolation (defect 1). Gemini's Devin invocation is better than mine and I say so
plainly: its flags are valid, the model name works, and the export file does carry token totals
(all verified).

**6. Building.**
Agree: the builder gets verbatim approved spec text, a write scope and, on later rungs, a
failure dossier but never a transcript; it returns commits and a schema-checked manifest; the
orchestrator re-runs everything.
Differ: Gemini narrows what the builder reads to listed interfaces and orders the prompt for
caching. Fable lets it read the repository and enforces scope only on the output.
Better: about equal on content. On enforcement Fable's is the one that works.

**7. Evaluation.**
Agree: cheapest checks first, then an independent evaluator in a fresh context; hidden scenarios
in a separate repository; sanitized failure messages; mutation testing; the evaluator can raise
risk but not lower it.
Differ: Gemini's evaluator is read-only and fills a rubric where every criterion starts failed.
Fable's has a shell, must back a rejection with a test the orchestrator re-runs, and is measured
with planted defects. Fable adds a test-integrity stage, tests written by a different agent, and
checks run from `main`'s configuration.
Better: Fable's for a flight product, at about $3 more per task. Gemini's default-fail rubric is
the better rule for acceptance and I adopt it.

**8. Formal methods and simulation.**
Agree: pure cores; Quint with trace replay, CrossHair, Hypothesis; assumptions promoted to
simulation and hardware; single-threaded seeded simulation with fault injection; the neural
network is wrapped, not proved.
Differ: Gemini leans on separate models and solver scripts and issues certificates. Fable's
main tool explores the real transition function exhaustively, so there is no model-to-code gap,
and it calls CrossHair results evidence.
Better: Fable's (defect 2). Gemini's explicit `FRM` record is worth taking.

**9. Machine-learning work.**
Agree: hashed manifests; splits by site; a sealed test split agents cannot read; remote GPU as a
routed job; several seeds with intervals; export parity; closed-loop simulation with the real
model; owner-gated promotion.
Differ: Gemini adds a dataset audit gate before training and a manual-run-then-ingest fallback.
Fable makes datasets owner-approved spec items, counts test-set accesses, pre-registers
thresholds as spec parameters, and adds slice and robustness stages.
Better: Fable's custody (Gemini's manifests sit outside the approved spec), plus both of
Gemini's additions.

**10. Risk-based merge.**
Agree: rules, not a model, pick the lane; three lanes; spec, checks, core algorithms and weights
always go to the owner; a one-page packet; automatic tightening after an escape; only the owner
loosens.
Differ: Gemini starts in shadow mode and graduates; Fable starts with lanes live and measures
trust by escape rate, cross-vendor audit, planted-defect catch rate and reverts. Fable estimates
the owner's load; Gemini does not.
Better: Gemini's start, Fable's measurements and accounting.

**11. Hardware in the loop.**
Agree: the same scenario files and evidence format at every venue; assertions tagged portable or
timing-only; proof assumptions checked on the bench; the owner present for actuators; bench runs
on release candidates.
Differ: Gemini switches each interface between simulated and real independently. Fable signs
bench records with a key held on the bench machine, pairs every bench run with its simulation
and invalidates simulation evidence when they disagree.
Better: complementary. Gemini's matrix is the better answer to hardware arriving in pieces.

**12. Observability and tuning.**
Agree: SQLite plus content-addressed artifacts, plain reports, one view per tuning lever,
first-pass rate per rung, a cost forecast.
Differ: Gemini tracks cache hit rate and where defects are caught. Fable labels every run with
the versions of prompts, rules and checks in force, and offers a replay set.
Better: Fable's, because without version labels a change to a prompt cannot be tied to a change
in results. Add Gemini's cache metric.

**13. Security.**
Agree: no web for builders or evaluators; credentials stay with the orchestrator; secret
scanning; structural defences against injection; agents never merge, edit the spec or drive
hardware.
Differ: mechanism (defect 1).
Better: Fable's.

**14. Generic versus product-specific.**
Agree: a generic engine; the product supplies spec, policy and scenarios; holdouts in a separate
repository; copy at hand-off.
Differ: as written, Gemini keeps the engine (`factory/`) and the product in one repository;
Fable uses three, and builders never see the factory.
Better: Fable's for integrity and for handing NASA a clean product repository. Gemini's
objection that copying creates a fork (G 7.2) is fair and applies to both.

**15. Bootstrapping.**
Agree: a thermostat toy, phases with pass/fail exit tests (kill and recover, planted cheats,
seeded bugs), about five weeks for the factory.
Differ: Gemini starts PACT's spec after the factory is done and plans 13 to 16 weeks in all.
Fable starts drafting once the spec tools exist (week 3), builds a thin end-to-end slice first,
re-forecasts cost after 25 to 30 tasks, and assumes about ten months.
Better: Fable's sequencing, because the spec is the long pole and the cost model needs a
measurement. Both five-week factory estimates are optimistic.

---

## 4. The two cost models side by side

| | Gemini | Fable |
|---|---|---|
| Builder session, rung 1 | $2.50 (up to 40 turns, 2.0M input, 50K output) | $2.83 (70 turns, 5.1M input, 45K output) |
| Evaluator session | $2.50, read-only | $2.12, with a shell |
| Gemini evaluation | $0.86 computed, $1.50 used | $3.50 assumed |
| Build plus evaluate, per task, across the ladder | $9.53 | $10.67 (level B) |
| Separate test author, hidden scenarios, planted defects, planning | none per task; $500 lump | $3.04 per level B task |
| Task size | 150 to 450 source lines plus tests | about 220 lines including tests |
| Task executions | 350 | 450 |
| Build subtotal | $3,336 | $5,481 |
| Total | $5,576; stress $7,800 plus the $640 reserve | $7,661; pessimistic $8,560 |
| Reserve | $640 locked for hardware and safety review | 12%, by holding back 40% of ground tooling |

What this shows.

1. **The two models agree on the core.** A build-and-evaluate cycle across the ladder costs
   $9.53 in one and $10.67 in the other. The $2,100 gap in totals comes from two choices: I plan
   100 more task executions, and I buy independent tests and hidden scenarios for every level A
   and B task.
2. **Gemini's price for a Gemini evaluation is right and mine is wrong.** Devin's own model
   list on the owner's machine shows Gemini 4 Neon at $3 input, $0.15 cached, $15 output per
   million tokens (verified). My $3.50 was a guess.
3. **Both models may be low by a large factor.** Gemini's tasks are about twice the size of mine
   at the same session price, so it assumes roughly four to six times fewer input tokens per
   landed line. Its figures imply $20 to $40 per thousand landed lines, mine $64, and the nearest
   published project (Anthropic's compiler build, older prices, no independent evaluator) about
   $200. I flagged mine as suspect for being three times below that. Gemini's is further below
   and carries no caveat.
4. **Neither model should be trusted before a pilot.** My design re-forecasts after 25 to 30
   real tasks and holds scope back until then. Gemini's commits to the plan and watches total
   spend.

---

## 5. What the Fable design should adopt from Gemini

In order of value to the owner.

1. **A shadow period before any automatic merge** (G 2.10). For the first 20 changes the rules
   say would merge automatically, the owner confirms or rejects with one click. My design turns
   the automatic lanes on at once and learns only from escapes.
2. **Hardware entering one interface at a time** (G 2.11) **and tagged hardware placeholders**
   (G 2.2). A profile says, per interface, simulated or real; unknown device facts carry a
   `TBD-HW` tag and are allowed only in hardware-binding fields. My design has one "bench" venue,
   and its rule that an open question blocks planning would stall work on deferred hardware.
3. **A default-fail rubric for acceptance** (G 2.7). Every claim starts failed and is passed
   only by citing code and a machine check. My evaluator needs evidence to reject and too little
   to accept.
4. **An explicit proof record** (G 2.1, `FRM`): assumptions, guarantees, test space discharged,
   residual obligations, in one owner-approved item. It also repairs a hole in mine (section 6,
   item 3).
5. **A locked reserve for hardware bring-up and safety-review fixes** (G 3). Mine has a bench
   line in the estimate and nothing that protects it.
6. **Going straight to decomposition when a task fails only by running out of turns**
   (G 7.3). More reasoning does not shrink an oversized task. This changes the owner's ladder, so
   it is the owner's decision (section 7, item 4).
7. **The Devin facts**: read token totals from the `--export` file, pin the model by its listed
   name, cost Gemini at list price.
8. **A dataset audit gate before training** and **manual-run evidence ingest** as the fallback
   GPU path (G 2.9, D3 option C).
9. **Automatic re-certification after a spec change** and **a gate that fails code citing a
   deprecated requirement** (G 2.3).
10. **Cache hit rate as a reported number** (G 2.12), as a metric and not as an automatic halt.
11. **A permanent gap register** (G 2.8). While checking Gemini's sources I also found that
    SSP 30599 defines a Safety Verification Tracking Log (`ISS_OE_764`) for verification still
    open after the final review. Neither design mentions it; both designs' lists of open claims
    should export to it.

---

## 6. Weaknesses in the Fable design that this exposed

1. **I was wrong about Devin.** I wrote that its command line reports no cost data and that the
   Gemini model "cannot be pinned" (F 2.5, F risk 10, F assumption 4). The export file is in a
   documented trajectory format with total prompt, completion and cached tokens, and the model
   list has fixed names such as `gemini-4-neon-medium` (both verified on the owner's machine).
   My "estimate only" accounting for Gemini and my $3.50 figure should go.
2. **No phase-in of trust.** Automatic lanes are live from the first PACT task.
3. **Assumptions are referenced but never defined.** Verification claims carry
   `assumes: [A-MODE-EVENTS-COMPLETE]`, and none of my ten item kinds is an assumption. The
   mechanism that carries proof assumptions to later venues, which is the centre of F 2.8, has
   no home in F 2.1.
4. **Hardware is one venue**, and an open hardware fact blocks planning of everything it touches.
5. **The per-task overhead is heavy and uniform.** $3 of every level B task buys independent
   tests, hidden scenarios and planted defects, and the base case uses 96% of the budget.
   Gemini's leaner funnel is a fair challenge: I should justify that spend per assurance level,
   and for level B it may be enough to sample.
6. **Too many judging roles sit on one model.** Fable 5.2 writes the level A tests and the
   hidden scenarios, critiques the spec, evaluates the change, and rules on whether a failing
   hidden scenario is itself wrong. Gemini's rule that a reviewer is always a different model
   from the drafter is cleaner.
7. **Thresholds without proven tools.** Stage 3 requires MC/DC for level A while I describe the
   tooling as thin. Mutation "on the changed lines" has no ready-made tool either (mutmut has no
   diff mode; verified by search), and "no assertion loosened" is easy to write and hard to
   build. All of this is custom code the owner must review, and $700 for a 6,000 to 9,000 line
   factory is optimistic.
8. **The evaluator's cost is probably low.** An evaluator that writes and runs tests in 25 turns
   for $2.12 is a hopeful figure next to Gemini's $2.50 for one that only reads.
9. **Running out of turns climbs the ladder** (failure code F1). Gemini's shortcut is better.
10. **Setup is heavier.** Three repositories, a GitHub App, a self-hosted runner, a container
    image and an outbound proxy. That is the price of isolation that works, but my plan gives it
    one phase and no hours.
11. **Length.** About 22,000 words for an owner whose constraint is time.

---

## 7. True conflicts the owner must settle

Each is stated with both positions and my recommendation.

1. **What isolates a builder.**
   Gemini: Claude Code's built-in sandbox and hooks on the host. Fable: one container per
   attempt holding only that task's files, with network access to the model provider only.
   Recommend: the container. The built-in mechanisms do not cover file reads (defect 1).

2. **Who writes the tests that judge a builder.**
   Gemini: the builder writes its tests; mutation testing, formal models and holdouts judge
   them. Fable: a different agent writes acceptance tests and hidden scenarios from the spec
   before the build, at about $2.50 per task.
   Recommend: Fable's for level A, sampled for level B, Gemini's for level C. In either case
   name the author of the hidden scenarios.

3. **What the evaluator may do.**
   Gemini: read only; fill a default-fail rubric. Fable: read and run; a rejection must come
   with a failing test the orchestrator re-runs; planted defects measure it.
   Recommend: Fable's evaluator with Gemini's rubric for acceptance.

4. **What counts as a failed rung.**
   Gemini: any gate failure escalates at once; propose skipping to decomposition when the
   failure is only running out of turns. Fable: one repair round per rung, then escalate; never
   reorder the ladder.
   Recommend: one repair round, plus Gemini's skip. The skip alters the ladder the owner fixed,
   so it needs the owner's explicit yes.

5. **How much reaches the owner at first, and how that shrinks.**
   Gemini: nearly all flight code, a shadow period for the rest, graduation by the owner, 10%
   owner spot checks afterwards. Fable: level A and flagged core algorithms (15 to 20% of
   changes), other lanes live at once, trust measured by escapes, a cross-vendor audit sample
   and planted defects.
   Recommend: Gemini's shadow start, Fable's lane definitions and measurements, and a Gemini
   audit sample in place of owner spot checks. Whichever is chosen, set it against the hours per
   week the owner can give.

6. **What may be called proved, and when a test may be retired.**
   Gemini: Quint, Z3 and SymPy results become proof certificates that discharge simulation
   sweeps. Fable: exhaustive exploration of the real code is primary; other results are labelled
   evidence; canary tests stay.
   Recommend: Fable's rule, with Gemini's proof record as the place it is written down.

7. **How approval of spec content is represented.**
   Gemini: a draft directory on `main`, a status field, a manifest and a promotion command;
   whole-file hashes with parent hashes in children. Fable: approved means merged to `spec/` on
   `main`; drafts are pull requests; only normative text is hashed.
   Recommend: Fable's.

8. **Where verification lives in the spec.**
   Gemini: separate `VER` and `FRM` items linked to requirements and hazards. Fable: claims
   inside each requirement.
   Recommend: claims inside the requirement, plus a separate proof record. This is close to a
   matter of taste; the owner should pick what reads better on GitHub.

9. **Repository layout.**
   Gemini: engine and product in one repository, holdouts in a second. Fable: factory, product
   and vault in three; builders never see the factory.
   Recommend: three.

10. **Budget posture.**
    Gemini: a lean funnel, 30% headroom on its baseline, states triggered by money spent, a
    locked hardware reserve, and an option to use Sonnet 5.5 for mechanical work when money is
    short (D8). Fable: a heavier funnel at 96%, ground tooling held back as elastic scope, states
    triggered by the forecast, a pilot re-forecast, no change of routing without the owner.
    Recommend: forecast-driven states and the pilot from Fable, the locked reserve from Gemini.
    Sonnet for mechanical tasks changes the owner's routing and is the owner's call; I would
    allow it only for level C.

11. **Where Gemini is used on work Opus built.**
    Gemini (D1): a second opinion on every hazard-linked change. Fable (decision 5): a random
    10% of automatically merged changes.
    Recommend: both. The first strengthens the packets the owner reads; the second measures the
    lane the owner does not read. At list price the two together cost under $300.

12. **Schedule and sequencing.**
    Gemini: factory five weeks, then spec two to three weeks, then build six to eight weeks.
    Fable: spec drafting overlaps the factory build from week 3 and takes 25 to 40 owner-hours;
    about ten months in all.
    Recommend: overlap, and plan for the spec taking months. Both designs need the owner's
    dates.

Not a conflict between the designs, but a decision both leave open: the NASA software class and
which components are safety-critical. Gemini recommends Class C, Fable plans for Class D with
some safety-critical components, and neither can decide it. Ask the payload safety engineer
before the factory's coverage checks are built.

---

## 8. What I checked

| Claim in the Gemini design | Where | Result | How |
|---|---|---|---|
| Opus 5.5 $4/$20, cache read $0.20, write $5; Fable 5.2 $8/$40, $0.20, $10; Sonnet 5.5 $2/$10 | G 3, D8 | True | Claude API reference bundled with Claude Code (cached 2026-11-03); Devin model list |
| Gemini 4 Neon $3/$15, cache read $0.15 | G 3 | True | `devin models list` on the owner's machine; secondary web sources agree |
| Per-session costs and the $9.53 per-task expectation | G 3 | Arithmetic correct | Recomputed every row |
| Stress case leaves $200 headroom | G 3 | False | $7,800 excludes the $640 reserve the same section locks |
| `claude -p --bare --model --effort --output-format json --allowedTools --settings` | G 2.5 | Flags exist; effort accepts low to max | `claude --help`, version 2.1.331. `--max-turns` is absent from the help text but present in the binary |
| `PreToolUse` hooks in the settings file enforce write scope under `--bare` | G 2.5, 2.6 | False | Claude Code headless documentation and `--help` |
| The native sandbox read-denies holdouts and `.factory/` and blocks out-of-scope writes | G 2.5, 2.6, 2.13 | False for the Read, Edit and Write tools | Claude Code sandboxing documentation |
| API keys never appear in the builder's environment | G 2.13 | False as written | Bare mode authenticates only from the environment or a key helper; sandboxed commands inherit the environment by default |
| JSON output returns token usage and cost | G 2.5 | True; the cost is a client-side estimate | Headless documentation. The phase 0 exit test "exact token USD matches API usage" may not be attainable |
| `devin -p --model gemini-4-neon --permission-mode normal --sandbox --respect-workspace-trust false --config --prompt-file --export` | G 2.5 | Flags and values valid | `devin --help` (3000.10.21) and Devin's command reference; `normal` is the documented name of the default mode |
| The Devin export yields token and cost metrics | G 2.5 | Tokens yes; cost field not present in my run | One trivial prompt on a free Devin model in an empty scratch folder; the export is `ATIF-v1.7` with total prompt, completion and cached tokens |
| The Devin config file can restrict the evaluator to read-only | G 2.5 | Not verified | The reference page does not describe the file |
| Devin has no structured output, turn cap or budget flag | (F 2.5) | True | Same sources |
| Quint checks with Apalache and TLC | G 2.8 | True; Apalache is bounded (default 10 steps), TLC needs a small finite state space | Quint model-checker documentation |
| "Exhaustive proof" over sequences of any length | G 2.1, 2.8 | Not supported by the default check | Same |
| Anthropic reports a median 84% cache hit rate and 89 to 94% for good coding loops | G 3 | Approximately true: median 84%; 89 to 93% in the charted runs; 94% for the top tenth | Anthropic cost-optimization page |
| An illustrative Opus 5.5 session of 2.2M input and 60K output costs about $2.40 | G 3 | True | claude.dev blog post, 25 Sep 2026 |
| Anthropic shows turn count drives cost "quadratically" | G 2.4 | Not stated in the source | Same post says each turn resends the context; no such word or claim |
| The Anthropic reference repository describes default-fail contracts and fresh-context evaluators | G 2.7, source 2 | True; it enforces them with a hook, which bare mode disables | Repository README |
| Devin's post: Neon $4.38 against Opus 5.5 $12.82 per task | source 6 | True | Devin blog |
| Stripe merges over 1,300 agent pull requests a week using blueprints | G 2.5, source 3 | True; those pull requests are human-reviewed | Stripe blog, part 2 |
| `ISS_OE_851` and `ISS_OE_1298` hazard report forms | G 2.1, 2.8 | True | Text of SSP 30599 Rev F |
| The review panel is the "ISS Payload Safety Review Panel (ISRP)" | G 2.8 | Not in the cited document, which names the PSRP | Same |
| The factory can export a complete safety data package | G 2.15 | Overclaimed | Same document: the package holds all flight hazard reports for the end item |
| Class C traceability is "nearly free" | D6 | Not verified | |
| Existing PACT repository has about 550 commits | G 3 | True (552) | `git rev-list --count` |
| Targeted mutation of changed lines with mutmut in 15 to 60 seconds | G 2.7 | No built-in diff mode found | Web search; needs a wrapper. My design has the same need |
| GitHub: protected branches and code owners on a private repository | G 2.1 | Needs a paid plan; authors cannot approve their own pull requests; merge queue is not available to a private personal repository | GitHub documentation |
| Z3/SymPy proofs of Schur stability and Kalman covariance properties; the percentage reductions | G 2.8 | Could not verify; no source given | |
| GPU time of 60 to 120 hours for $50 to $250 | G 3 | Not checked | |
| DO-333 "contract-parity", Spec Kit phases, StrongDM Attractor's edges | G 2.8, sources 1 and 4 | Not checked | |

Sources fetched today:
https://code.claude.com/docs/en/headless ;
https://code.claude.com/docs/en/sandboxing ;
https://docs.devin.ai/cli/reference/commands ;
https://quint.sh/docs/model-checkers ;
https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence ;
https://claude.dev/blog/what-a-task-costs-on-opus-5-5/ ;
https://github.com/anthropics/cwc-long-running-agents ;
https://devin.ai/blog/gemini-4-neon ;
https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2 ;
https://ntrs.nasa.gov/api/citations/20210009935/downloads/SSP%2030599-RevF_FINAL.pdf ;
https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/approving-a-pull-request-with-required-reviews ;
https://docs.github.com/en/get-started/learning-about-github/githubs-plans ;
https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/managing-a-branch-protection-rule

---

## 9. Assumptions and limits of this critique

1. I read G 2.14 as putting the engine and the product in one repository, because its copy
   checklist creates only `pact-factory` and `pact-holdouts`. If Gemini meant a separate product
   repository, conflict 9 narrows to whether builders can see the engine.
2. The command-line checks used the versions installed on the owner's machine today (Claude Code
   2.1.331, Devin 3000.10.21). Flags change between releases.
3. The Devin export check was one prompt ("reply OK") on a free model, run in an empty scratch
   folder outside every repository. It shows the file format and token fields. It does not show
   whether a paid model's export carries a cost figure, or how Devin bills Gemini 4 Neon; Gemini's
   decision D5 (confirm the billing path) still stands.
4. My estimate of Gemini's owner review load (defect 4) and the per-line cost comparison
   (section 4) are derived from its stated rules and task sizes. They are estimates, not
   measurements.
5. I did not re-verify my own design's sources beyond the claims that bear on this comparison.
6. A project instructions file from the set-aside factory directory was loaded into my context
   automatically. I disregarded it and did not open that directory.
7. I read the existing PACT repository only to count commits and lines and to check whether
   eight terms in the Gemini design originate there.
