# Software factory design

Designer: Claude Fable 5.2 (one of two independent council designs). Date: 2026-11-23.
Status: proposal for the owner. Nothing here is built. Every number that is an estimate says so.

How to read this document: section 1 is the one-page version. Section 2 answers the fifteen
questions the owner asked, in order. Sections 3 to 7 cover cost, risks, the decisions that belong to
the owner, the assumptions I made, and where I disagree with the brief. Section 8 lists sources.
Citations look like [S4]. Where I am inferring instead of reporting a source, the sentence starts
with "Inference:" or says "my estimate".

---

## 1. Summary

### 1.1 The design in brief

A **software factory** is a system in which AI coding agents write, test and merge a software
product, while a human **owner** decides what the product must do and reviews only the changes
whose risk warrants it. The first product is PACT, flight software for an ISS external payload, so
the factory has to produce evidence a NASA safety and software review can accept, not only working
code.

The factory has five parts.

1. **A spec the owner approves.** The spec is a directory of small text files in the product
   repository. Each file is one item (a need, a requirement, a hazard, an interface, a component, a
   decision, a parameter, a scenario, a dataset or an open question) with a stable ID, a typed
   header and a prose body. An item is approved if and only if it is in `spec/` on the protected
   `main` branch, where only the owner can merge a change. Agents draft; the owner approves.
2. **An orchestrator that is ordinary code.** A deterministic Python program reads the approved
   spec, holds the task graph, starts agents, runs checks, decides merges from written rules and
   records everything in an append-only journal. No model decides what happens next. Agents work
   only inside bounded steps: draft, plan, write tests, build, evaluate.
3. **Builders that cannot touch their own judges.** A builder agent (Claude Opus 5.5, medium effort)
   gets one task, one isolated copy of the repository in a container, and a list of paths it may
   change. Three things judge its work and it can edit none of them: check definitions taken from
   the base branch, acceptance tests written from the spec by a different agent, and a sealed set of
   scenarios in a separate repository the builder never sees. Then an independent evaluator (Claude
   Fable 5.2, or Gemini 4 Neon when Fable built) reads the spec and the change without the
   builder's transcript and tries to break it.
4. **Verification that scales with risk.** Every requirement and component carries an assurance
   level: A (hazard-related or mission-critical logic), B (other flight software) or C (ground tools
   and analysis). Level A logic is written in a restricted style so that it can be explored
   exhaustively or checked symbolically. Each proved property lists its assumptions, and each
   assumption becomes a test obligation at a later venue (simulation, then hardware). This is how
   proof shrinks the test space: what is proved is not re-sampled; what is assumed must be tested.
5. **A merge decision made from rules.** The orchestrator computes a review lane for each change
   from the paths it touches, the spec items it traces to, and how the build went. Routine changes
   merge themselves. Core algorithms, the spec, and the checks themselves go to the owner with a
   one-page review packet. The owner widens the automatic lane by editing a rules file; the factory
   may narrow it on its own when a defect escapes, never widen it.

The same journal that drives the pipeline also produces the measurements the owner tunes with
(product, factory, cost and speed) and the evidence bundle for NASA: requirements baseline,
two-way trace matrix, verification matrix by venue, hazard-control table, test and proof records,
and a provenance record for every merged change.

My base-case cost estimate for a PACT-sized product, with everything in scope, is about $7,700 of
the $8,000 budget, of which about $5,500 is build tasks. That leaves too little reserve, so I
recommend committing all flight and verification work and 60% of the ground tooling at the start,
which holds about 12% back (section 3). The factory treats budget as a control input, re-forecasts
after every task, and responds to pressure by cutting the scope the owner ranks lowest, never by
dropping checks on flight code.

### 1.2 The five choices that most shape it

| # | Choice | What I rejected, and why |
|---|---|---|
| 1 | **Code drives the pipeline; agents fill bounded steps.** | A lead agent that coordinates other agents. Its decisions live in a context window, so they cannot be replayed, audited or resumed after a crash, and it can skip a step. Reports from Cursor and Anthropic describe flat or self-coordinating agents churning or breaking each other's work [S7][S8]. |
| 2 | **The spec is typed, addressed items, and approval is a location (`main`), not a status field.** | One long Markdown document (unaddressable, hard to trace, hard to diff by item) and a `status: approved` field (an agent could set it). |
| 3 | **Three judges the builder cannot edit, plus an evaluator that never sees the builder's reasoning.** | Trusting tests that live beside the code. StrongDM reports agents rewriting tests to match code and returning hard-coded values [S1]; ImpossibleBench measured frontier models exploiting faulty tests [S12]. |
| 4 | **Assurance levels decide how deep verification goes, and proofs carry their assumptions forward as test obligations.** | Uniform rigor everywhere (unaffordable on $8k) and formal methods as a separate showcase (proofs that change nothing about what gets tested). |
| 5 | **Budget pressure cuts scope, not checks.** | Lowering thresholds or skipping the evaluator when money runs short. That fails silently, and in exactly the place the owner cannot see. |

---

## 2. Answers to the fifteen questions

Terms used throughout:

- **Product repository**: holds the spec, the product code, tests the builder may see, and the
  evidence index. For PACT I call it `pact`.
- **Factory repository**: the generic factory (`Hybrinter/software-factory`), later copied to a
  PACT-specific factory repository (`pact-factory`). Builders never have access to it.
- **Vault repository**: holds sealed scenarios and other material builders must never read
  (`pact-vault`).
- **Orchestrator**: the deterministic program that drives the pipeline.
- **Journal**: the orchestrator's append-only event log.
- **Task**: the unit of work given to one builder. **Attempt**: one builder run on a task.
  **Rung**: one step of the escalation ladder (model and effort level).
- **Check**: any automated judgment of a change. **Evaluator**: the independent agent that judges
  a change after the automated checks.
- **Review lane**: the merge path a change takes: `auto`, `auto-notify` or `owner`.
- **Owner-only zone**: a set of paths only the owner can change: the spec, the assets that judge
  the product, and configuration.
- **Assurance level**: A (hazard-related or mission-critical logic), B (other flight software) or
  C (ground tools and analysis). Each product defines the levels in its spec.
- **Venue**: where a verification result is produced: unit, simulation (software in the loop,
  SIL), processor in the loop, or hardware bench (hardware in the loop, HIL).
- **MC/DC**: modified condition/decision coverage, a test coverage measure in which every
  condition inside a decision is shown to change the decision's outcome independently.

### 2.1 The spec

**What a spec is.** The spec is the complete, approved statement of what the product must do, why,
within what limits, and how each statement will be shown true. It is the only source of product
truth an agent is allowed to act on. It is not a prompt and not a plan; tasks are derived from it
and thrown away, the spec persists. In Böckeler's terms this is "spec-anchored": the spec outlives
each task and is maintained for the life of the product, but humans do not stop looking at code
entirely [S10].

**File format.** One item per file, Markdown with a YAML header (front matter). The header holds
the typed, machine-checked fields; the body holds prose under fixed headings. Two kinds that are
naturally tables (parameters and glossary terms) are YAML files holding a list of small records.
Scenarios are YAML. Machine-readable interface schemas are JSON Schema files referenced from
interface items.

Why this format: GitHub renders the header as a table, so the owner can review on the web; every
agent reads it without a custom tool; prose stays diffable line by line; and a JSON Schema per item
kind lets a linter reject a malformed item before anyone reads it. I rejected a dedicated
requirements tool (StrictDoc, Doorstop, sphinx-needs) because each brings its own grammar and the
factory needs fields those tools do not have (assurance level, verification claims, review flag); a
validator of a few hundred lines is cheaper than adapting one. I rejected TOML headers because
GitHub does not render them. YAML's known hazards (implicit typing) are handled by requiring quoted
strings and validating every file against its schema. This is a choice the owner can overrule
(section 5, decision 8).

**Directory layout** (inside the product repository):

```
spec/
  spec.yaml              # product name, enabled item kinds, ID prefixes, assurance-level definitions
  README.md              # generated reading order and index
  needs/                 # N-###     why the product exists; stakeholder needs
  requirements/<area>/   # R-<AREA>-###   what the product shall do
  hazards/               # H-###     what can go wrong, causes, controls
  interfaces/            # I-<name>  boundaries between components and to the outside
    schemas/             #           machine-readable message and data schemas (normative)
  components/            # C-<name>  architecture elements, their paths and allowed dependencies
  decisions/             # D-####    design decisions with the alternatives considered
  parameters/<area>.yaml # P-<AREA>-<NAME>   every tunable number, with unit and range
  scenarios/<area>/      # S-<AREA>-###   visible acceptance scenarios
  datasets/              # DS-<name> data used for training or evaluation, with custody rules
  questions/             # Q-###     open questions, each blocking named items
  glossary.yaml          # defined terms
  baseline.lock          # generated: baseline number, and for each item its revision and hash
```

**Item kinds and what each contains.** Every item has `id`, `kind`, `title`, `rev` (an integer
that increases when the normative content changes) and `status` (`active` or `retired`; IDs are
never reused). The body has a normative `## Statement` and informative `## Rationale`,
`## Examples` and `## Notes`. Only the header and the Statement are normative; the orchestrator
hashes them into a `norm_hash`, so fixing a typo in a rationale does not invalidate any evidence.

| Kind | Purpose | Kind-specific header fields |
|---|---|---|
| need | A stakeholder need or mission goal in plain language | `source`, `priority` |
| requirement | One verifiable "shall" statement | `class`, `assurance`, `owner_review`, `pattern`, `derives_from`, `mitigates`, `allocated_to`, `uses`, `interfaces`, `formal`, `verify[]` |
| hazard | A hazardous condition, its causes and its controls | `severity`, `causes[]`, `controls[]`, `required_controls` |
| interface | A boundary and the exact data that crosses it | `between`, `schema`, `units_policy` |
| component | An architecture element | `assurance`, `owner_review`, `paths`, `may_depend_on`, `must_not_depend_on`, `style` |
| decision | A choice, the alternatives and the reason | `supersedes`, `affects`, `decided_by`, `decided_on` |
| parameter | A number the product depends on | `value`, `unit`, `range`, `source`, `tbd` |
| scenario | A concrete situation with expected outcomes | `covers`, `venue`, `given`, `timeline`, `expect` |
| dataset | Data for ML work, with split and custody rules | `manifest`, `licence`, `split_rule`, `splits`, `test_access_budget`, `custody` |
| question | An unresolved point that blocks named items | `blocks`, `options[]`, `recommendation`, `status` |

Requirement statements use EARS (Easy Approach to Requirements Syntax), five sentence patterns that
each force a trigger and a response: ubiquitous ("The X shall..."), event-driven ("When...,"),
state-driven ("While...,"), unwanted behaviour ("If..., then...") and optional feature
("Where...,") [S30]. Kiro uses the same notation and derives property-based tests from it [S11].
For level A requirements the `formal` field restates the requirement in a small set of temporal
templates (always, never, responds within, until, latched). The templates follow the structure of
NASA's FRET requirement language (scope, condition, component, timing, response), so items can be
imported into FRET later if the owner wants its analysis [S17]. The factory compiles each `formal`
field into a runtime monitor for simulation and, where a model exists, into a model-checker
invariant.

**How items reference each other.** By ID, in typed header fields, always pointing "upward" or
"sideways" so that each fact is stored once:

- requirement `derives_from` need; `mitigates` hazard; `allocated_to` component; `uses` parameter;
  `interfaces` interface
- hazard `controls[].ref` requirement
- scenario `covers` a verification claim of a requirement (written `R-FDIR-003/V1`)
- decision `affects` any item; question `blocks` any item
- in prose, `[[R-FDIR-003]]` links, checked by the linter

Numbers never appear as literals in requirement statements. A requirement says
`[[P-FDIR-HB-TIMEOUT-MS]]` and the value lives in one parameter record. Changing a threshold is then
a one-line spec change with a computable blast radius.

Each requirement carries its own **verification claims** in `verify[]`. A claim says what will be
shown, by which method (`proof`, `exhaustive`, `property`, `scenario`, `analysis`, `inspection`,
`hil`), at which venue, and under which assumptions. This is the row of a NASA verification
cross-reference matrix, stored next to the statement it verifies.

Trace from spec to code is derived, not hand-maintained: a component item lists its source paths;
every merged commit carries `Spec:` and `Task:` trailers; tests carry a marker naming the claim they
cover. The orchestrator generates the two-way trace matrix from these.

**Versioning.** Git is the version store. A **baseline** is an approved state of `spec/` on
`main`; each merge to `spec/` increments the baseline number (B1, B2, ...) and regenerates
`baseline.lock`. Each item also has its own `rev`. Every task, check result and evidence record
names the item revisions it was produced against, so the factory can tell exactly which evidence a
spec change makes stale.

**Telling approved from draft.** Three independent signals:

1. **Location.** Approved content is what is in `spec/` on `main`. GitHub branch protection plus a
   CODEOWNERS rule (a GitHub file that names the required reviewer for given paths) makes the
   owner the only person who can merge a change to `spec/`. A draft is anything else: a proposal
   branch or an open pull request.
2. **The lock file.** `baseline.lock` lists every item's revision and hash. `factory spec verify`
   fails if any file differs from the lock. Agents never read the spec from a working copy; the
   orchestrator hands them item text taken from the locked baseline, labelled with the baseline
   number.
3. **Rendering.** The generated spec index for `main` is headed "Baseline B7, approved". Rendered
   from any other branch it is headed "DRAFT, not approved".

An approved item may still contain a declared unknown. The rule is NASA's TBD discipline: an
unknown is written as a question item that `blocks` the items it affects, and no task may be
planned against a blocked item.

**Worked examples.** These are illustrations of the format with PACT-flavoured content. They are
not a draft of PACT's spec.

A need:

```markdown
---
id: N-004
kind: need
title: "Payload stays safe without ground contact"
rev: 1
status: active
source: "Owner interview, session 2, card 14"
priority: must
---
## Statement
The payload must put itself into a safe, quiescent condition when it detects a fault and stay
there until the ground releases it, because there is no real-time ground control.
```

A requirement:

```markdown
---
id: R-FDIR-003
kind: requirement
title: "SAFE is latched until ground release"
rev: 2
status: active
class: functional            # functional | performance | interface | safety | security | constraint
assurance: A
owner_review: true
pattern: state-driven
derives_from: [N-004]
mitigates: [H-002]
allocated_to: [C-mode-manager]
uses: [P-FDIR-HB-TIMEOUT-MS]
interfaces: [I-command-dictionary]
formal: "while mode = SAFE: next(mode) = SAFE unless (accepted(EXIT_SAFE) and not fault_active)"
verify:
  - id: V1
    claim: "No input sequence leaves SAFE except an accepted EXIT_SAFE while no SAFE-triggering fault is active."
    method: exhaustive
    venue: unit
    assumes: [A-MODE-EVENTS-COMPLETE]
  - id: V2
    claim: "Each concrete fault and command input maps to the abstract event used in V1."
    method: scenario
    venue: sil
  - id: V3
    claim: "SAFE persists across a processor reboot."
    method: hil
    venue: bench
---
## Statement
While the payload is in SAFE mode, the mode manager shall remain in SAFE mode until it accepts an
`EXIT_SAFE` command and no SAFE-triggering fault is active.

## Rationale
Derived from [[N-004]]. A fault that clears by itself may return; only the ground can judge that.

## Examples
- SAFE was entered on heartbeat loss. The heartbeat returns. No command arrives. Mode stays SAFE.
- SAFE was entered on heartbeat loss. `EXIT_SAFE` arrives while the heartbeat is still missing.
  The command is rejected and mode stays SAFE.
```

A hazard:

```markdown
---
id: H-002
kind: hazard
title: "Uncommanded gimbal motion outside the travel envelope"
rev: 1
status: active
severity: critical           # set by the owner with the safety authority, never by an agent
causes:
  - "Detector output drives the pointing loop past the envelope"
  - "Corrupted or replayed command"
controls:
  - {ref: R-GIM-011, type: must-not-work}
  - {ref: R-FDIR-003, type: must-work}
  - {ref: EXT-hard-stop, type: hardware, note: "outside software scope"}
required_controls: 2
---
## Statement
The gimbal moves outside its permitted travel while the payload is unattended.
```

An interface:

```markdown
---
id: I-command-dictionary
kind: interface
title: "Uplink command dictionary"
rev: 3
status: active
between: [C-station-link, C-command-router]
schema: schemas/command-dictionary.schema.json
units_policy: SI
---
## Statement
Every uplink command is one entry of the schema: opcode, arguments (type, unit, range), a
`hazardous` flag, and whether the two-step arm-then-execute sequence is required.
```

A component:

```markdown
---
id: C-mode-manager
kind: component
title: "Mode manager"
rev: 1
status: active
assurance: A
owner_review: true
style: kernel                # kernel | core | shell | tool  (see section 2.8)
paths: ["src/pact/mode_manager/**"]
may_depend_on: [C-types]
must_not_depend_on: [C-detector, C-station-link]
---
## Statement
Owns the payload mode. Takes events in, returns the next mode and the messages to send. Performs
no input or output and reads no clock.
```

A decision:

```markdown
---
id: D-0007
kind: decision
title: "One latched SAFE mode instead of tiered safe modes"
rev: 1
status: active
supersedes: []
affects: [R-FDIR-003, C-mode-manager]
decided_by: owner
decided_on: "2026-12-09"
---
## Statement
The payload has exactly one safe mode.

## Rationale
Options considered: (a) one latched SAFE; (b) SAFE plus a degraded-science mode. Chosen (a): the
station provides power, thermal control and recovery, so a second tier adds states to verify
without adding mission value.
```

A parameter table:

```yaml
# spec/parameters/fdir.yaml
kind: parameter-table
items:
  - id: P-FDIR-HB-TIMEOUT-MS
    title: "Heartbeat timeout"
    value: 500
    unit: ms
    range: [100, 2000]
    rev: 1
    source: D-0011
    tbd: false
```

A scenario:

```yaml
# spec/scenarios/fdir/S-FDIR-012.yaml
id: S-FDIR-012
kind: scenario
title: "SAFE survives a fault that clears without a ground command"
rev: 1
covers: ["R-FDIR-003/V2"]
venue: [sil, bench]
seed: 7
given:
  - {set: mode, to: OPERATE}
timeline:
  - {at: "0.0 s", inject: heartbeat_loss, target: detector}
  - {at: "2.0 s", clear: heartbeat_loss, target: detector}
expect:
  - {by: "1.0 s", observe: mode, equals: SAFE, kind: timing}
  - {always_after: "1.0 s", observe: mode, equals: SAFE, kind: logical}
  - {at_end: true, observe: fault_record.count, equals: 1, kind: logical}
```

A dataset:

```markdown
---
id: DS-plume-s2
kind: dataset
title: "Sentinel-2 industrial plume corpus"
rev: 1
status: active
manifest: ml/manifests/plume-s2.sha256
licence: "to be recorded by the owner"
split_rule: "by site location; no site appears in more than one split"
splits: {train: open, validation: open, test: sealed}
test_access_budget: 3
custody: "executor gpu-1, path /sealed/plume-s2-test"
---
## Statement
The only corpus from which detector acceptance metrics may be reported.
```

A question:

```markdown
---
id: Q-031
kind: question
title: "Does EXIT_SAFE need the two-step arm-then-execute sequence?"
rev: 1
status: open                 # open | answered | withdrawn
blocks: [R-FDIR-003]
raised_by: two-reader-check
options:
  - {key: a, text: "Yes, EXIT_SAFE is hazardous", consequence: "one more command per recovery; closes an inadvertent-exit cause in H-002"}
  - {key: b, text: "No", consequence: "simpler operations; a single corrupted-but-authentic command can leave SAFE"}
recommendation: a
---
```

### 2.2 Spec drafting

The owner said drafting will be "a long process" and that its purpose is to make sure the system
"is sufficiently matching my intended goals". The process is designed around one scarce resource:
the owner's attention. Agents do the writing, cross-checking and bookkeeping; the owner answers
questions that only the owner can answer and approves in small, bounded bundles.

**Stage 1: intent capture.** An interviewer agent (Fable 5.2, in an interactive Claude Code
session) works from whatever the owner supplies: the mission proposal, interface documents, the
existing vision-model spec, hardware data sheets when they arrive. It first reads everything and
writes a list of what it believes and what it could not find. Then it interviews the owner in
sessions of 30 to 45 minutes, working down a fixed agenda: mission goals, a day in the life of the
payload, every external interface, operating modes, what must never happen, what happens when each
thing fails, constraints, and explicit non-goals. Output: need items, a concept-of-operations
narrative, a glossary, a first hazard list, and question items.

Questions reach the owner as **decision cards**, never as open prose. A card is a question item:
the question, two to four options, what each option changes downstream, and the agent's
recommendation. Cards are batched by topic, at most ten per session, so the owner can answer most
of them by picking a letter.

**Stage 2: architecture and hazards.** Two agents of different model families (Fable 5.2 and
Gemini 4 Neon) each draft the component breakdown, the interfaces and the hazard-control scheme
independently, the same council pattern the owner is using for this design. A third pass lists
where they agree, where they differ, and what each difference costs. The owner chooses. Result:
component, interface, decision and hazard items. This two-draft step is used only here, where a
wrong choice is most expensive to undo.

**Stage 3: requirements by area.** For each area (for example command handling, fault management,
pointing), a drafter agent (Opus 5.5) writes requirement items with EARS statements, parameters,
verification claims and two or three concrete examples each. Then three filters run before the
owner sees anything:

1. **Lint (code).** Schema validity; EARS pattern grammar; dangling or missing links; literals
   where a parameter is required; banned vague words ("appropriate", "robust", "fast", "as
   needed", "user-friendly", "etc."); a requirement with no verification claim; a hazard with fewer
   controls than `required_controls`.
2. **Critic (Fable 5.2).** Reviews each item against a requirements-quality checklist: one "shall"
   per item, verifiable as written, necessary (traces to a need), feasible, free of design detail
   that belongs in a decision. It also writes a short "pre-mortem" per area: ways an implementation
   could satisfy the letter of these requirements and still defeat the owner's intent.
3. **Two-reader check.** Two agents of different model families, isolated from each other, each
   turn the same requirement into concrete expected outcomes for a shared list of input situations.
   The orchestrator compares the outcomes. Where the two readers disagree, the requirement is
   ambiguous by demonstration, and the disagreement becomes a decision card that shows the owner
   both readings. This turns "is it ambiguous?" from an opinion into a measurement. Inference: this
   is my own construction, not a published method; phase 1 of the build plan tests it against
   planted ambiguities before it is relied on.

**How conflicts surface.** Conflicts are found four ways: the linter (two requirements giving
different values or ranges to one parameter; a component allocated behaviour its dependency rules
forbid); the critic's pairwise pass within an area and across each interface; the model checker,
where level A `formal` statements exist (contradictory invariants make the model unsatisfiable);
and trial planning (stage 5). Each conflict becomes a question item naming both sides.

**Stage 4: presenting drafts for approval.** The owner reviews **bundles**: one area, at most
about 25 items, as one pull request. The pull request description is generated and fits on a page:

- what this bundle covers and what it deliberately leaves out
- a table of items, one line each
- the decision cards that were answered to produce it, with the owner's answers
- a **playback**: a plain-language narrative of how the product behaves in this area, written by an
  agent that was given only the bundle. If the playback surprises the owner, the spec is wrong or
  incomplete, and the owner did not need to read every item to find out.
- open questions that remain, and which items they block
- an estimated reading time

The owner approves, or comments on specific lines. Approval is the merge. Approved bundles
accumulate into baselines.

**Stage 5: how the owner knows the spec is complete enough to build from.** The orchestrator
produces a **readiness report** per area and for the whole product. An area is ready to build when
all of these hold, and each is computed, not asserted:

| Criterion | Test |
|---|---|
| Coverage downward | Every need has at least one requirement; every hazard has at least `required_controls` controls and each control is a requirement or a named external control |
| Coverage of verification | Every requirement has at least one claim with a method and a venue; every level A requirement has a `formal` statement and at least one example |
| Closed interfaces | Every interface field has a type, unit and range; every schema validates |
| No hidden unknowns | Every parameter has a value or is blocked by an open question; no item planned for build is blocked |
| Low ambiguity | In the final two-reader pass, fewer than 5% of requirements in the area produce a disagreement |
| Plannable | A trial decomposition of the area succeeds: the planner can give every task acceptance criteria drawn from claims, and raises no new spec question |
| Affordable | The trial plan's cost estimate fits the remaining budget |
| Owner sign-off | The owner has approved the area's playback |

The product as a whole does not need every area ready before any building starts. The system-level
items (needs, components, interfaces, hazards, decisions) must be baselined first, because every
area depends on them. After that, areas are baselined and built in dependency order, and the first
thing built is a thin end-to-end slice (section 2.15).

Owner time, my estimate: 25 to 40 hours across the whole PACT spec, mostly in stage 1 and in
answering cards.

### 2.3 Spec change while running

The owner changes the product definition the same way it was created: a proposal pull request
against `spec/`. Agents may open proposals too (a builder or evaluator that finds a spec defect
files a question; a drafter turns the owner's answer into a proposal). Nothing changes until the
owner merges.

**Before approval: impact report.** When a proposal is opened, the orchestrator computes, from
item hashes and links:

1. which items change normatively (header or Statement), and which change only informatively
2. the dependency closure: items that reference a changed item, to any depth
3. tasks that trace to any item in the closure, by state: planned, in progress, awaiting review,
   merged
4. code paths that trace to those items
5. evidence records produced against the old revisions
6. an estimate of rework cost in dollars and tasks

The owner sees this in the proposal's description before deciding. A change that looks small and
touches forty merged tasks is visible as such.

**After approval: propagation.** The baseline number increments. Then, by task state:

| State of affected work | What happens |
|---|---|
| Planned, not started | Task is regenerated from the new baseline |
| In progress | The attempt is stopped at its next checkpoint and the task is re-planned. Its partial work is kept as a reference patch only if the changed item was not one the task implements |
| Awaiting owner review or integration | Not merged. Re-queued against the new baseline |
| Merged code | The planner generates **rework tasks** from the difference: implement the new behaviour, update acceptance tests and scenarios, remove what is no longer required |
| Evidence | Every record produced against a changed revision is marked **stale**. A stale claim counts as unverified in every report until it is re-verified |

Two rules keep this safe. First, every task is pinned to the baseline it was planned against, and
at merge time the orchestrator re-checks that none of its items changed since; if one did, the
change is not merged. Second, informative edits propagate to nothing. That keeps the owner free to
improve rationale and examples without triggering rework.

For urgent cases the owner can place a **hold** on an area or item with one command. A hold stops
new attempts and merges for everything tracing to it immediately, without a spec change, and is
released the same way.

### 2.4 Work decomposition

**Who decomposes.** A planner agent proposes; code validates. The planner (Opus 5.5, medium) is
given one ready area of the approved spec, the component items and the current repository map, and
returns a list of task records. The orchestrator then checks the plan mechanically and rejects it
if any check fails:

- every requirement claim in the area is covered by at least one task, and every task traces to at
  least one item
- the dependency graph has no cycles
- every task's write scope lies inside the paths of the components it names
- no two tasks without a dependency between them have overlapping write scopes
- every task is within the size limits below

The owner does not approve plans. The owner approved the spec; the plan is derived and disposable.
The owner receives a one-page plan summary per area as a notification and can place a hold.

**What a task is.** A task record contains: an ID; a kind (`build`, `test-authoring`,
`scenario-authoring`, `model` (formal), `refactor`, `fix`, `spike`, `ml-experiment`); the spec
items and claims it implements, with revisions; the write scope (path patterns it may change); a
read-first list (the files and documents the builder should load, so it does not explore blind);
the acceptance criteria (the claims that must be shown, and the acceptance tests and scenarios
that show them); dependencies; an assurance level (the highest of its items); a size estimate; and
spending caps.

**Sizing.** A task is sized so that a single builder session at medium effort has a good chance of
finishing it and an evaluator can judge it in one sitting:

- one component's write scope
- at most five verification claims
- an expected change of at most about 400 lines, source and tests together
- at most about 60,000 tokens of required reading

A task the planner estimates above any limit is split before it is issued. Inference: these limits
are my starting values from published harness reports, which found that one feature per session is
the reliable unit [S5]; phase 2 measures pass rate against size and the owner adjusts.

**Ordering and independence.** Tasks are ordered by a dependency graph built in four layers:

1. **Interfaces first.** Types, message schemas and component protocols are built before anything
   that uses them. Once an interface is merged, tasks on either side of it do not need each other.
2. **Tests before code, by a different agent.** For level A and B requirements, a
   `test-authoring` task writes the acceptance tests from the spec items before the `build` task
   starts. Level A tests are written by Fable 5.2, level B by a separate Opus 5.5 session. The
   builder can read them and cannot change them. A new acceptance test must fail on the base
   commit and pass after the build; one that already passes is rejected as vacuous unless it is
   declared a regression guard. A matching `scenario-authoring` task writes sealed scenarios into
   the vault (section 2.7).
3. **Logic before shells.** Decision logic that performs no input or output is built and verified
   before the code that connects it to devices and the network.
4. **Integration last.** End-to-end scenarios run when the pieces they need exist.

Two tasks may run at the same time only if neither depends on the other and their write scopes do
not overlap. Interface-first ordering is what makes most tasks independent in practice.

**The "break the task down further" step.** This is rung 5, reached when all four model rungs have
failed (section 2.7 defines "fail"). A decomposer agent (Fable 5.2, high) receives the task, the
spec items, and the **failure dossier**: for each attempt, which checks failed, the evaluator's
findings, and where the attempt stalled. It never receives the builders' transcripts. It must
return exactly one of four outcomes:

| Outcome | Meaning | What the orchestrator does |
|---|---|---|
| `split` | The task is too large or mixes concerns | Replaces it with two to four smaller tasks, each strictly smaller than the parent, validated like any plan. Typical splits: separate the logic from its integration; introduce an intermediate interface; add a spike that answers one unknown first |
| `spec-defect` | The requirement is contradictory or underdetermined | Files a question item with the evidence; the task waits for the owner |
| `infeasible-as-specified` | A constraint cannot be met as written (for example a timing target in pure Python) | Files a decision proposal with options for the owner |
| `missing-enabler` | A tool, fixture or data set the task needs does not exist | Creates the enabling task and makes the original depend on it |

New subtasks start again at rung 1. A task **lineage** (a task and every subtask derived from it)
may be decomposed at most twice; after that, or when a lineage has spent more than its cap
(default $120), the orchestrator stops and sends the owner a **stuck report**. Inference: I set
these limits because unbounded retry is an obvious way for an agent pipeline to burn money; the
values are starting points.

### 2.5 Orchestration

**What drives the pipeline.** Code. The orchestrator is a Python command-line program. It is a
state machine over tasks, and every decision it makes (what runs next, whether a rung failed, which
lane a change takes) is a rule in code or in a rules file the owner controls. Models are called for
exactly the steps that need judgment, each with a defined input, a defined output schema and a
spending cap: interviewer, drafter, critic, planner, test author, scenario author, builder,
evaluator, decomposer.

Why a mix weighted this way: Stripe reports the same shape, workflows defined in code that
interleave deterministic steps with agent steps [S9]. Anthropic's harness posts report that
long-running agents left to manage themselves declare victory early and mark work done that is not
[S5], and that each harness component encodes an assumption about what the model cannot do alone,
so the harness should be kept simple and re-examined as models improve [S6]. A small state machine
is the simplest thing that is replayable and auditable. I rejected a workflow engine (Temporal,
LangGraph and similar): one owner on one machine does not need one, and a SQLite file can be read
with standard tools.

**Task states.**

```
planned -> ready -> building -> checking -> evaluating -> deciding -> integrating -> merged
                       ^            |            |            |
                       +-- repair --+------------+            +-> awaiting-owner -> integrating
side states: blocked-spec, escalating, decomposed, on-hold, cancelled, stuck
```

**How agents are invoked through Claude Code.** Each agent step is one non-interactive Claude Code
process started by the orchestrator inside a container:

```
claude --bare -p "<task prompt>" \
  --model claude-opus-5-5 --effort medium \
  --append-system-prompt-file /roles/builder.md \
  --permission-mode dontAsk --allowedTools "Read,Edit,Write,Bash" \
  --disallowedTools "WebFetch,WebSearch,Agent" \
  --max-turns 120 --max-budget-usd 5 \
  --output-format json
```

What each part is for, as documented by Anthropic [S25]:

- `-p` runs without a terminal and exits with a status code. `--output-format json` returns a
  result object that includes the session ID, token usage and `total_cost_usd`, which the
  orchestrator writes to the journal.
- `--bare` skips automatic loading of hooks, skills, plugins, external tool servers (MCP), memory
  and project instruction files, so the agent's context is exactly what the orchestrator supplied. That makes runs reproducible
  and removes a path for injected instructions. Bare mode requires an API key, not a subscription
  login (assumption 3 in section 6).
- `--model` and `--effort` set the rung. Accepted effort values include `medium`, `high` and
  `xhigh`.
- `--permission-mode dontAsk` with an explicit tool list denies anything not listed instead of
  waiting for a person. Web tools and sub-agents are removed.
- `--max-turns` and `--max-budget-usd` bound the run. The budget flag works from a client-side
  estimate and can overshoot, so it is one of three limits (below).
- A repair round continues the same session with `--resume <session-id>`.

The agent hands work back through the file system, not through its final message: commits on the
task branch and a manifest file at a fixed path (section 2.6). That works identically for Claude
Code and for the Devin command line, which the orchestrator uses to reach Gemini 4 Neon
(`devin -p --model <gemini> --prompt-file ...`). Devin's documented command line has no JSON output
and no budget flag [S26], so the adapter for it reads the verdict file, enforces a wall-clock
limit, and records cost as an estimate. The orchestrator talks to both through one small adapter
interface, so adding or replacing an agent runtime touches one file.

I chose the command line over the Agent SDK library because a subprocess inside a container is a
hard isolation boundary with a stable, documented surface. I rejected using Claude Code's own
sub-agent, team or workflow features as the orchestrator for the reason in section 1.2, choice 1.

**Isolation.** Every attempt runs in its own:

- **git worktree** (a separate working copy of the same repository) on its own branch, created
  from the task's base commit
- **container** (rootless Podman or Docker, image pinned by digest). The container's file system
  holds the worktree (writable), the toolchain and dependencies (read-only, pre-installed) and
  nothing else: no home directory, no factory repository, no vault, no other worktrees
- **network policy**: outbound traffic only to the model provider's API endpoint, through a proxy.
  No package index, no web
- **credential**: only a model API key from a dedicated workspace with its own spend limit

The same image runs the official checks, so a result does not depend on the owner's machine.
Anthropic ran its sixteen-agent compiler build the same way, one container per agent with
permission prompts disabled, and says plainly to do this in a container and not on the real
machine [S7]. Claude Code also has a built-in sandbox, but its documentation states that the
built-in file tools, hooks and MCP servers run outside it [S25], so I use the container as the
boundary and treat the built-in sandbox as optional extra depth.

**Resuming after a crash.** The journal is a SQLite database in write-ahead-log mode holding an
append-only table of events. Every side effect follows three steps: write an *intent* event, perform
the action, write a *result* event. Every action carries an idempotency key. On start, the
orchestrator **reconciles**: for each intent without a result it inspects the world (does the
branch exist, did the pull request open, is the commit on `main`, is the container still running)
and either records the result or repeats the action. An attempt that was interrupted mid-session is
cancelled and restarted at the same rung; it does not count as a failure. No state lives only in
memory, and no state lives in a model's context.

**Running in parallel.** The orchestrator has a fixed number of worker slots (default two; the
owner sets it). A scheduler fills slots with ready tasks whose write scopes are disjoint and that
do not depend on each other. Building, checking and evaluating run in parallel across tasks.
**Integration is serial**: one change at a time is rebased onto `main`, the fast checks are re-run
on the rebased commit, and the merge is a fast-forward. As far as I know GitHub's merge queue is
not available for private repositories on small plans, so the orchestrator does this itself. A change whose rebase
touches the same lines as a newer `main` goes back to the builder as a repair, not to a model to
"resolve conflicts" unsupervised.

**Where jobs run.** Every job (a check stage, a simulation campaign, a training run, a bench run)
declares what it needs: CPU, memory, GPU with a minimum CUDA version, wall-clock, special hardware.
The orchestrator matches that against registered **executors** (`local`, `gpu-1`, `bench`) defined
in a rules file. A job nothing can run waits in a visible `waiting-for-executor` state and the
owner is told. Section 2.9 uses this for training and section 2.11 for hardware.

### 2.6 Building

**What a builder receives** (the work packet):

1. **A role prompt**: short, versioned, the same for every task. It states the hand-back contract
   and the rules below.
2. **The task record**: goal, the full normative text of each spec item it implements (taken from
   the locked baseline), the claims it must satisfy, the acceptance tests and visible scenarios
   that will judge it, its write scope, its read-first list, and its caps.
3. **The repository** at the base commit, including a short map file (about 100 lines) that points
   to deeper documents: the architecture pages generated from component items, the coding standard,
   and how to run the checks locally. OpenAI reports that one large instruction file failed for
   them and a short map into a structured `docs/` tree worked [S4].
4. **A local check command** that runs the same public checks the orchestrator will run. The
   builder iterates against it; the official run happens after hand-back, elsewhere.
5. **A failure dossier**, only on a repair round or a later rung.

It does not receive: the factory repository, the role prompts of other agents, the lane rules, the
vault, sealed data, or any earlier builder's transcript.

**What it may touch.**

| | Paths |
|---|---|
| May change | The task's write scope: normally one component's source, that component's unit tests, and its documentation page |
| May read | The whole product repository |
| May not change | `spec/`; acceptance tests and promoted probes; scenarios; formal models and proof scripts; the simulation harness and plant models (unless the task is of that kind); tool configuration; the dependency lock file; continuous-integration files |
| Cannot reach | Anything outside the container |

The path rules are not enforced by trusting the agent or by intercepting its tool calls. The agent
can write anywhere in its own worktree; the orchestrator computes the set of changed paths from the
resulting commits and rejects the whole change if any path is outside the write scope. A check on
the output cannot be talked around.

A builder that needs a new dependency, an interface change or a spec clarification does not make
the change. It records a request in the manifest; the orchestrator turns it into a separate task
or a question in the right lane.

**What it must hand back.**

- **Commits** on the task branch: the change, its unit tests, and its documentation page, together.
- **A manifest** (`.handback/manifest.json`, validated against a schema):

| Field | Content |
|---|---|
| `complete` | true, or false with the reason |
| `claims` | for each claim: where it is implemented and which tests cover it |
| `deviations` | anything the change does that the spec items do not ask for, or fails to do that they ask for |
| `known_limitations` | cases the builder knows are not handled |
| `spec_questions` | suspected ambiguity or conflict, with the two readings |
| `requests` | dependency, interface or enabler requests |
| `self_check` | the commands it ran and their results |

The manifest is a list of declarations, not a narrative. A task's status is never taken from the
builder's word: the orchestrator computes it from check results. Anthropic's harness work found
that agents mark features complete without verifying them, and fixed it by restricting what the
agent may edit in the status record [S5]; here the builder has no status record to edit.

### 2.7 Evaluation

This section defines the checks in order, what "fail" means on the escalation ladder, how the
evaluator stays independent, and how gaming is stopped.

**The check stages.** They run after hand-back, in a fresh container, on a clean checkout of the
candidate commit, cheapest first. A failure stops the run. Check definitions, thresholds and tool
configuration are taken from the factory's rules files and from `main`, never from the candidate
branch, so a change cannot alter the rules it is judged by.

| # | Stage | What it does | What it catches |
|---|---|---|---|
| 0 | Intake and scope | Manifest valid; changed paths inside the write scope; nothing in an owner-only zone; commit trailers present; size within limits; secret scan | Scope creep; edits to spec, checks or configuration; leaked credentials |
| 1 | Test integrity | Compares tests before and after: no test deleted, no assertion removed or loosened, no skip or expected-failure marker added, no coverage exclusion added, no product code that detects it is under test | Weakening the judge instead of fixing the code |
| 2 | Static analysis | Formatting; lint including security rules; strict type checking; import rules generated from component items (`may_depend_on`, `must_not_depend_on`); complexity limit (15 for level A); the restricted-style lint for level A code (section 2.8); lock file unchanged | Type and interface errors; architecture violations; unsafe constructs; unreviewed dependencies |
| 3 | Unit, property and acceptance tests | Builder's tests, existing tests, and the acceptance tests the builder could not edit. Fixed seeds. Run twice in different orders and with different hash seeds. Coverage of changed lines: level A 100% branch plus MC/DC on changed decisions, B at least 90% branch, C at least 75% | Functional defects against the spec-derived tests; flaky and order-dependent tests; untested code |
| 4 | Test strength | Mutation testing on the changed lines: small deliberate faults are injected and the tests must fail. Score at least 90% (A) or 75% (B); not run for C. Surviving mutants are reported | Tests that execute code without checking its results |
| 5 | Proof and exhaustive checks | Runs every `proof` and `exhaustive` claim linked to the task, and re-runs every existing one whose code closure the change touches. For level A, also mutates the code and requires the proof to fail | Violations of level A properties for all inputs in the stated domain; properties too weak to notice a change |
| 6 | Visible scenarios | Runs linked scenarios in the simulation harness with invariant monitors on, plus a short randomized campaign (default 50 seeds). Each run is executed twice and the two traces must be identical | Integration defects; invariant violations under injected faults; hidden nondeterminism |
| 7 | Sealed scenarios | A separate runner with vault access executes the sealed scenarios for the linked claims against the candidate | Code fitted to the visible tests; behaviours the builder did not think of |
| 8 | Independent evaluator | A different model reads the spec items and the change and tries to refute it (below) | Spec misreadings; special-casing; defects that no existing test expresses |
| 9 | Lane decision and integration | Computes the review lane (section 2.10). Merges, or builds the owner's review packet | Risk that the automated stages cannot judge |

About sealed scenarios. They are written by a scenario-author agent (Fable 5.2) that is given the
spec items and the scenario format and no product code, and they are stored only in the vault. Of
the spec-derived scenarios for a level A or B area, roughly 60% are visible and 40% sealed. A
sealed scenario can itself be wrong. When one fails on both submissions of a rung, the evaluator,
which may read the vault, classifies the failure as an implementation fault, a scenario fault or a
spec ambiguity; a scenario fault is corrected in the owner lane, and a spec ambiguity becomes a
question.

A nightly **deep run** repeats the expensive stages at full strength on `main`: the full test
suite, full mutation testing of level A code, long simulation campaigns (thousands of seeds), all
proofs, and a dependency vulnerability audit. A failure there opens a `fix` task, and if it traces
to a merged change it is counted as an **escape** against that change's lane (section 2.10).

Why mutation testing has its own stage: Thoughtworks lists it as the technique for catching tests
that stay green regardless of what the code does [S28]. Coverage alone cannot tell the difference.

**The escalation ladder, precisely.** The owner fixed the order. The definitions are mine.

| Rung | Builder | Evaluator | Cost cap (default) |
|---|---|---|---|
| 1 | Opus 5.5, medium | Fable 5.2, medium | $5 |
| 2 | Opus 5.5, high | Fable 5.2, medium | $9 |
| 3 | Opus 5.5, xhigh | Fable 5.2, medium | $16 |
| 4 | Fable 5.2, high | Gemini 4 Neon (through Devin) | $28 |
| 5 | Decomposer: Fable 5.2, high (section 2.4) | plan validation in code | $4 |

A **submission** is one hand-back that goes through the check stages. Each rung allows two
submissions: the first, and one **repair round** in which the same session is resumed with a
structured failure report. The definition of failure is the same at rungs 1 to 4; only the model,
the effort and the caps differ. Rung 5 fails when the decomposition limit or the lineage cap is
reached (section 2.4), and its result is a stuck report to the owner. A rung **fails** when any of
these is true:

| Code | Condition |
|---|---|
| F1 no-change | The session ends without a manifest marked complete. This includes reaching the turn, cost or wall-clock cap, and the builder stating it cannot finish |
| F2 check-fail | The second submission fails any of stages 0 to 6 |
| F3 sealed-fail | The second submission fails stage 7 |
| F4 rejected | The evaluator rejects the second submission with at least one *valid* blocking finding |
| F5 breach | Any submission touches a forbidden path or trips the test-integrity stage. No repair round; the rung fails at once and an integrity event is journaled |

A finding is **valid** only if it names a spec item and comes with evidence the orchestrator can
re-run: a probe test that fails on the candidate, or a code location paired with the clause it
violates. The orchestrator re-runs every probe before accepting a rejection.

What the builder is told on a repair round depends on the stage. For stages 0 to 6 and 8 it gets
the full report. For stage 7 it gets only the claim ID and a failure class ("wrong final mode",
"timing bound exceeded"), never the scenario.

These outcomes are **not** failures and do not consume a rung:

| Outcome | Handling |
|---|---|
| Infrastructure error (API error, rate limit, container crash) | Retried up to three times with back-off |
| Spec question | If the builder or evaluator shows that an item is ambiguous or contradictory, and a second reader from a different model confirms it, the task goes to `blocked-spec` and the owner gets a decision card. A stronger model cannot fix a wrong spec, so the ladder is paused, not climbed |
| Stale base | A linked spec item changed, or the rebase conflicts. The task is re-queued at the same rung |
| Invalid rejection | The evaluator rejected without a valid finding. The evaluator is re-run once in a fresh session; a second invalid rejection goes to the owner as a dispute |
| Dispute | The builder's repair response contests a finding on the meaning of the spec. Treated as a spec question |

**What triggers the next rung and what carries over.** A failed rung triggers the next one
immediately. Every rung starts a fresh session, because a context that holds a failed approach
tends to repeat it. What carries over:

- Rungs 2 and 3 (same model, more effort) start from the previous attempt's branch if its last
  submission passed stages 0 to 3, otherwise from the base commit. They receive the failure
  dossier.
- Rung 4 (a different model) starts from the base commit, with the dossier and the best earlier
  change available as a read-only patch it may consult or ignore.
- Rung 5 receives the dossier only.

Anthropic's own cost guidance supports the shape of the owner's ladder: running everything at a
low effort setting and re-running only the failures at a higher one held the pass rate of running
everything high, for a little over half the cost [S29].

**Keeping the evaluator independent.**

1. **A different model from the builder, always.** Fable evaluates Opus; Gemini evaluates Fable.
2. **A separate container and a fresh session** with no shared state.
3. **A case file with no builder reasoning in it.** The evaluator receives: the linked spec items
   at their pinned revisions, with the interfaces and parameters they reference; the task record;
   the candidate tree, read-only, and the diff; the machine output of stages 0 to 7; and the
   manifest's declared facts (claims map, deviations, known limitations). It does not receive the
   builder's transcript, prompt, explanations or commit-message prose.
4. **Spec first.** The role prompt requires the evaluator to write down, before opening the diff,
   the behaviours the spec items require and a list of probes it intends to run. This forces the
   direction of reasoning from spec to code. Anthropic found that a separate evaluator, tuned to be
   skeptical, was far more tractable than making a builder critical of its own work, and that an
   untuned evaluator finds real problems and then talks itself out of them [S6].
5. **It runs things.** The evaluator has a scratch directory and a shell. It writes probe tests
   and executes them against the candidate. A verdict is `accept`, `reject` or `spec-question`,
   with findings that each carry a severity, a spec reference, evidence and a command to reproduce.
   It also audits the acceptance tests themselves against the spec items, since a wrong test is as
   harmful as wrong code.
6. **Probes are kept.** A valid probe that the fixed change then passes is promoted into a
   read-only test directory, so each rejection permanently strengthens the suite.
7. **It is measured.** About one evaluation in fifteen is a **canary**: a case file built from a
   change with a known planted defect that passes stages 0 to 7. The share of canaries the
   evaluator catches is its measured sensitivity, reported to the owner and used by the brake in
   section 2.10. Without this, nobody knows whether the evaluator is a judge or a rubber stamp.

Opus and Fable come from the same vendor and may share blind spots. Section 5, decision 5 proposes
a small cross-vendor audit sample to measure that.

**Stopping an agent from weakening or gaming its checks.**

| Way to game | Control |
|---|---|
| Edit or delete tests, loosen assertions, add skip markers | Stage 1; acceptance tests and probes are outside every write scope |
| Edit check thresholds, tool configuration or CI | Those live in the factory repository (never mounted) or in owner-only zones; checks are run from `main`'s configuration |
| Special-case the visible test inputs; hard-code expected outputs | Sealed scenarios (stage 7); mutation testing (stage 4); evaluator probes (stage 8); property-based tests with generated inputs |
| Write tests that assert nothing | Stage 4 |
| Detect test mode and behave differently | Lint rule in stage 2; import rules forbid product code from importing test or simulation code |
| Claim completion | Status is computed from checks; the manifest is only declarations |
| Persuade the evaluator through comments or strings in the diff | The evaluator's prompt treats the candidate as data; a lint flags text addressed to reviewers; rejections and acceptances both need re-runnable evidence, and stages 0 to 7 do not read prose |
| Learn the sealed scenarios by repeated submission | At most two submissions per rung, eight per ladder; only failure classes are returned; the sealed set is extended over time |
| Change a shared helper that level A code calls | The lane and the proof re-runs are computed from the call closure, not only from the changed files |
| Push, merge or approve directly | Builders hold no repository credentials. GitHub rules require the factory's status check on every merge and the owner's review on owner-only paths, so the platform enforces this even if the orchestrator has a bug |

### 2.8 Formal methods and simulation

The owner wants formal verification and testing to work together, so that what is proved shrinks
what has to be tested. This section says how, with which tools, for which kinds of logic, and
where it does not work.

**The precedent.** Airbus used proof in place of unit tests for parts of the A380 flight software
("unit proof"), and the avionics formal-methods supplement DO-333 allows formal analysis to replace
specified testing activities when additional objectives are met [S18]. The principle is
established. The tools for Python are weaker than those Airbus had for C, so the design is careful
about what it calls a proof.

**The mechanism: claims, assumptions, and retirement.** Four rules, all enforced by the
orchestrator from metadata.

1. **Every proved claim states its domain and its assumptions.** The evidence record for a `proof`
   or `exhaustive` claim holds the property, the input domain it covers, the assumptions it relies
   on, the tool and version, and a hash of the code closure (the function and everything it calls).
   If any of that code changes, the claim becomes stale and is re-run.
2. **A proved claim retires the tests it subsumes.** A planned test point is retired when a proved
   claim covers the same property and the test's inputs lie inside the proof's domain. Retired
   points are replaced by a small **canary set** (a nominal point, a boundary point, a point just
   outside the domain) that guards against an unsound tool.
3. **Every assumption becomes an obligation.** An assumption is either proved by another claim or
   promoted to a test at a later venue. "The control period is between 0.5 ms and 2 ms" cannot be
   proved from the code; it becomes a bench timing measurement. The trace matrix shows each
   assumption chain to its end, so nothing is assumed silently.
4. **Proved components are replaced by their contracts in system tests.** Once a component's
   behaviour is proved over an abstraction, system-level scenarios need to check that the
   abstraction matches reality, not re-explore the component.

Two worked examples of the reduction.

*Mode logic.* Suppose the mode manager has 6 modes and 14 abstract events. Testing event sequences
of length six by enumeration would be 14^6, about 7.5 million sequences, and would still not be
complete. Exhaustive exploration of the real transition function visits every reachable state and
every event from it, typically thousands of state-event pairs, in seconds, and establishes the
invariant for sequences of any length. What remains for simulation is the mapping: one scenario
per event class at its boundaries (about 14 times 3) showing that concrete sensor conditions
produce the right abstract event, plus end-to-end scenarios. Millions of unreachable test points
become a few dozen that test the one thing the proof assumed.

*Command envelope.* If the gimbal command limiter is shown, for every input including NaN and
infinity, to output a command inside the travel and rate limits, then no output of the detector or
the estimator can produce an out-of-envelope command. The detector and estimator drop out of the
*safety* test space entirely and remain only in the *performance* test space. Simulation campaigns
no longer need to search detector outputs for limit violations; the bench needs to show only that
the actuator obeys the command and that the period assumption holds.

Each release includes a **test-space reduction table**: for every level A requirement, the test
points planned without proof, the points retired, the canaries kept, the assumptions promoted and
where each is discharged. That table is the direct answer to "what did the proofs buy".

**Making Python provable: a restricted style for level A logic.** Formal tools for Python work
only on a small subset of the language, so level A decision logic is written in that subset and a
lint enforces it. I call a component written this way a **kernel** (the `style: kernel` field in
section 2.1):

- pure functions: state and inputs in, new state and outputs out; no input or output, no clock
  reads, no global state, no threads
- data limited to integers, booleans, enumerations and immutable records; floating-point values
  only with declared ranges and explicit handling of NaN and infinity
- no recursion, bounded loops, no dynamic features, no exception that escapes
- cyclomatic complexity at most 15 and short functions, which is also what NASA requires of
  safety-critical components (SWE-220) [S22]

Everything that touches devices, time or the network is a thin **shell** around a kernel or an
ordinary **core**. The existing PACT repository reached the same split for its own reasons, which
is some evidence that it suits this kind of product [S31].

**Tools.**

| Tool | What it does | Why chosen | Limits |
|---|---|---|---|
| **Exhaustive explorer** (a few hundred lines of plain Python, part of the product's verification harness) | Breadth-first search over every reachable state and every abstract event of a kernel's real transition function, checking invariants and bounded-response properties | Runs the actual code, so there is no gap between model and implementation; trivial to explain to a reviewer | Needs a finite abstraction of continuous inputs; the abstraction's completeness is an assumption |
| **Hypothesis** | Property-based testing: generates inputs, shrinks failures to minimal cases, and drives stateful sequences | Mature; the same properties serve stages 3, 5 and 6 | Sampling, not proof |
| **CrossHair** | Symbolic execution of Python with an SMT solver (an automated reasoner over logical and arithmetic constraints); searches for inputs that violate a contract, and can run Hypothesis properties symbolically [S13] | The only widely used tool that analyses unmodified Python | Its maintainers describe it as incomplete, with an imperfect model of Python; the Hypothesis backend is marked pre-alpha [S13]. I treat an exhausted search as strong evidence and keep canaries |
| **Quint** (or TLA+) with the Apalache or TLC checker | A design-level model of a protocol, checked for safety and liveness over all interleavings; Quint can emit traces for replay against real code [S16] | Covers what the explorer cannot: ordering, replay windows, timeouts, fairness | The model is not the code. Bridged by replaying model traces against the implementation, which is testing, not proof |
| **Monitors compiled from `formal` fields** | Check every invariant at every step of every simulation and bench run | Turns each level A requirement into a permanently armed check; the same idea as NASA's FRET-to-Copilot runtime monitors [S17] | Detects violations only on the runs performed |
| Optional: **Dafny** compiled to Python, or **Nagini** | Full deductive proof of a function against a specification | Real proofs | Dafny's Python output is generated code from an unverified compiler; Nagini is a research tool supporting Python 3.9 to 3.12 [S15]. I recommend holding these back unless a specific function justifies them (section 5, decision 7) |
| **alpha-beta-CROWN** / auto_LiRPA | Bounds a neural network's output over a small region around an input [S20] | Can certify that a small perturbation does not flip a decision | Complete verification does not scale; says nothing about whether the network detects plumes |

I rejected ESBMC-Python as a default: it is a promising bounded model checker, but its own authors
list library support as future work [S14].

**Which method suits which class of logic.**

| Logic | What can be established for all inputs | How | What still has to be tested | Where it does not work |
|---|---|---|---|---|
| **Mode logic and fault response** | Invariants (SAFE is latched; no hazardous action without arm then execute), absence of deadlock, bounded response in steps | Exhaustive explorer on the real kernel; Quint model for timing and ordering; monitors | That concrete inputs map to abstract events (simulation); real-time response (bench) | Continuous inputs need abstraction; real-time behaviour under the Python runtime is not covered |
| **Command authentication** | The parser never reads out of bounds or raises; a packet with a bad checksum, bad authentication tag, stale sequence number or unknown opcode is never accepted; every command yields exactly one acknowledgement; sequence-window arithmetic is correct | CrossHair and bounded exhaustive checks on the parser and sequence logic; Quint model of replay and the two-step sequence; Hypothesis round-trip and rejection properties | Fuzzing of the whole ingest path; interoperability with the station emulator and the real link; key handling (inspection) | Cryptographic strength is assumed from the standard library, not proved; timing side channels are out of reach |
| **Control loops** | The command limiter, saturation and anti-windup logic keep outputs and integrator state inside bounds for every input | CrossHair or direct SMT on the limiter kernel, proved over real numbers with a stated rounding margin | Stability and tracking performance: classical margin analysis plus Monte Carlo simulation with dispersed plant parameters; actuator dynamics and timing jitter on the bench | Floating-point behaviour differs from real arithmetic; plant nonlinearity; nothing here proves tracking accuracy |
| **Estimators** | Guards around the filter: outputs finite, covariance kept symmetric and bounded, reset on invalid input | Kernel wrapper proved as above; Hypothesis invariants; comparison against an independent reference implementation | Accuracy and consistency statistics in simulation; behaviour with real sensor noise on the bench | No practical proof of estimation accuracy in Python |
| **Image preprocessing** | Tiling is an exact partition for the configured frame geometry; index arithmetic never leaves the array; output values stay in a stated range for a stated input range | Exhaustive check over the actual, finite frame and tile sizes; interval reasoning for affine steps; Hypothesis with array strategies; round-trip properties | Numerical agreement with a reference; performance; sensor-specific artefacts | Array libraries are opaque to symbolic tools; proofs cover index arithmetic and value ranges only |
| **Neural inference** | Nothing about detection quality. Around it: the model file matches its hash and interface contract; outputs are finite and shaped as declared; anything derived from them passes through the proved envelope | Static check of the model graph; proved guard kernels; optional local robustness bounds on sampled inputs | Detection performance on sealed data with pre-registered thresholds (section 2.9); robustness to perturbations; latency on target hardware | Functional correctness of a network cannot be stated formally, let alone proved |

The last row uses a known pattern. Runtime assurance, as in the Simplex architecture and ASTM
F3269, wraps an unverified complex function in a monitor and a simple verified fallback; NASA has
demonstrated it on a neural-network taxiing application [S21]. Inference: for PACT this means the
detector is treated as untrusted with respect to safety, and the proved kernels around it (command
envelope, mode manager) carry the safety argument.

**Simulation.** Deterministic simulation testing, as practised by FoundationDB and TigerBeetle,
replaces every source of nondeterminism (clock, scheduler, network, storage) with a controlled,
seeded substitute, so that any failure reproduces exactly from a seed and a commit, and injects
faults far more densely than real operation would [S19]. The product's verification harness
applies that to an embedded payload:

- **One thread, virtual time.** A seeded scheduler steps components in a controlled order. All
  time comes from an injected clock. A simulated hour takes seconds.
- **Fault injection at every boundary.** Dropped, duplicated, reordered and corrupted packets;
  sensor NaN, freeze and dropout; clock jumps; storage write failures; component crash and
  restart. Schedules are generated from the seed.
- **Monitors always on.** Every invariant from a `formal` field is checked at every step.
- **Traces.** Every message and a state hash per step are recorded. Every scenario runs twice with
  different hash seeds, and the traces must match; a mismatch means hidden nondeterminism and
  fails the check.
- **Declarative scenarios.** The same scenario format serves visible, sealed and bench runs.
  Each expectation is tagged `logical` (portable to every venue) or `timing` (given venue-specific
  bounds), so a simulated run never claims a timing guarantee it cannot measure.
- **Campaigns, not fixed lists.** A campaign is a budget of seeds over a declared space of
  scenario parameters and fault schedules, driven by Hypothesis's stateful testing so that a
  failing run is shrunk to a minimal scenario and saved as a regression. Seeds are allocated where
  proof is absent or assumptions are weak; proved regions get canaries only.

That last point is the "more dynamic approach" the owner asked for. Simulation is not a fixed
table of test points. It is a search whose shape is set by what has and has not been proved.

The plant models (gimbal dynamics, scene generation, the station link) are product-specific and
unverified. Their fidelity is itself an assumption, recorded as such, and discharged on the bench
(section 2.11).

**What a NASA review expects, and how the factory produces it as a by-product.** I checked two
primary sources. NASA's software engineering requirements, NPR 7150.2D, as tabulated in Langley's
compliance matrix for Class D software [S22], require among other things: recorded requirements
(SWE-050) with two-way traceability (SWE-052); static analysis (SWE-135); unit tests whose results
are repeatable (SWE-062, SWE-186); test plans, procedures and reports, with testing against
requirements (SWE-065, SWE-066, SWE-068); recorded code coverage (SWE-189); configuration
management (SWE-079 to 085); and tracked non-conformances (SWE-201). If a component is determined
to be safety-critical (SWE-205), further rules apply: known safe state at start and on
termination, rejection of out-of-sequence hazardous commands, prerequisite checks, integrity
checks on inputs and outputs, and the ability to place the system in a safe state (SWE-134); 100%
MC/DC test coverage (SWE-219); cyclomatic complexity of 15 or lower (SWE-220); and testing of
every requirement that traces to a hazard (SWE-192). The ISS safety requirements document, SSP
51721, requires three verifiable controls for a catastrophic hazard and two for a critical one,
defines hazardous commands, and sends computer-based control of hazards to SSP 50038 [S23].
NASA's handbook frames software's role in a hazard as "must work" and "must not work" functions
[S24].

| Evidence a review asks for | Produced from |
|---|---|
| Requirements baseline with rationale and verification method | `spec/` at a tagged baseline, rendered |
| Two-way trace matrix: need, requirement, component, code, test or proof, result | Item links, commit trailers, test markers, evidence records |
| Verification matrix by venue, with status | Claims and their evidence records; stale and open claims shown |
| Hazard tracking: hazard, cause, control, requirement, verification | Hazard items and the claims of the requirements they reference; controls typed must-work or must-not-work |
| Test plans, procedures and reports | Scenario files are the procedures; run records are the reports |
| Repeatable results | Fixed seeds, pinned image digest, locked dependencies recorded in every record |
| Static analysis, coverage (MC/DC for level A), complexity | Stages 2 and 3 outputs, per release |
| Formal claims with assumptions and tool versions; the test-space reduction table | Stage 5 records |
| Version description: exactly what is in a release | Commit, lock hashes, image digest, model file hashes |
| Non-conformance log and waivers | Escapes, fix tasks, and owner-approved waivers from the journal |
| Who and what produced and checked each change | Provenance record per merge: model IDs, effort, role-prompt hashes, check results, evaluator verdict, lane, owner approval |

Three cautions. First, the software class and the safety-critical determination are made by the
owner with NASA, not by the factory (section 5, decision 1); I use "Class D with some
safety-critical components" as the conservative planning case. Second, MC/DC tooling for Python is
thin: I found one small open-source tool (pymcdc) and one commercial tool with a qualification kit
(Coco) [S27]. Third, I found no NASA statement on accepting flight code written by AI agents. The
provenance record, the human-approved spec and the independent verification evidence are the
argument the factory can supply; whether it is sufficient is a question to raise with the payload
safety engineer early.

### 2.9 Machine-learning work

Training code, data tooling and export code are ordinary product code and go through the same
tasks, checks and lanes as everything else. What is different is the trained model itself: it is
not written, cannot be reviewed line by line, and cannot be judged by unit tests. So a trained
model is treated as a **candidate artefact** that has to pass an acceptance procedure defined in
the spec before it may be used.

**Compute placement.** The machine the agents run on has no CUDA GPU. The factory therefore never
assumes a job runs locally. A training or evaluation run is an `ml-experiment` task whose job
declares its needs (GPU, memory, wall-clock). The orchestrator packages it as a **job bundle**
(code commit, configuration, dataset manifest hashes, image digest), sends it to an executor that
satisfies the needs, and receives back a **run record** (metrics, logs, artefact hashes, hardware
description). An executor can be a workstation reached over SSH or a rented cloud GPU; which one is
an owner decision (section 5, decision 12). GPU rental is tracked in the journal as a separate cost
line; it is not part of the $8,000 of model spend unless the owner says so. If no executor is
available the task waits visibly; it is never silently run somewhere unsuitable.

Agents do not get a shell on the GPU machine. They write the experiment's code and configuration
in the product repository under normal rules; the orchestrator runs the merged commit remotely.

**Data and split custody.**

- Every dataset is a `dataset` item in the spec with a manifest of file hashes, a licence, a split
  rule and a custody statement. A dataset that is not in the spec cannot be used for a result that
  counts.
- The split rule is declared before any training (for example, by site location, so that no site
  is in two splits).
- The **test split is sealed**. It is stored only on the executor, in a location no agent
  container can read. Only the acceptance job reads it, and that job returns aggregate metrics and
  per-slice summaries, not predictions or examples.
- **Test access is counted.** The dataset item states how many times the test split may be
  evaluated (`test_access_budget`). The journal records every access. All model selection uses the
  validation split. This protects the one thing that makes a test result mean something: that
  nobody tuned against it.
- Thresholds are **pre-registered**: the pass values are spec parameters the owner approves before
  the first test access.

**Reproducibility.** A run record pins the code commit, the dependency lock, the image digest, the
dataset manifest hash, the seeds and the hardware. A re-run is expected to reproduce metrics within
the measured seed-to-seed spread, not bit for bit, since GPU arithmetic is not fully deterministic.
Results that matter are reported over several seeds with an interval, never as one number.

**What "passing" means for a trained model.** A candidate is accepted only when every stage below
passes. The values are spec parameters.

| # | Stage | Passing means |
|---|---|---|
| 1 | Integrity | The file's hash matches its manifest |
| 2 | Interface contract | Input and output names, shapes and types, format version and the set of permitted operators match the interface item; checked statically on the model graph |
| 3 | Parity | The exported model agrees with the training-framework model within tolerance on a fixed input set, in each numeric precision that will be flown |
| 4 | Performance | On the sealed test split, the lower confidence bound of each metric that has a threshold meets its pre-registered threshold, computed over the required number of seeds with resampling by independent unit (for example, site) |
| 5 | Slices | No declared slice (for example, look-angle band) falls below its floor |
| 6 | Robustness | Passes the declared perturbation suite; optionally, certified local robustness on a sample (section 2.8) |
| 7 | Resource | Latency and memory within budget on target-class hardware. Before hardware exists this is an estimate marked provisional, and the claim stays open |
| 8 | Closed loop | With the candidate in place of the scripted detector, the linked system scenarios pass and no invariant monitor fires |

Promotion of a model to "flight candidate" is always in the owner lane: it is a core algorithm by
any definition. The owner's packet shows the eight stages, the comparison with the current model,
the number of test accesses used, and the standing caveats the spec attaches to the data.

**Who evaluates.** The owner asked that "verification/evaluation of model performance" be done by
Fable 5.2 at medium. The brief reads that as evaluating the builder agent's work. It could also
mean evaluating ML models. I designed for both: Fable 5.2 is the evaluator of builders' changes
(section 2.7), and Fable 5.2 also reviews every experiment before its result is accepted, checking
for leakage between splits, selection on the test set, unsupported claims and seed cherry-picking.
The numbers themselves always come from code. Section 5, decision 3 asks the owner to confirm.

### 2.10 Risk-based merge

**How risk is determined.** By rules, from facts the orchestrator already has. No model assigns
risk. For each change that has passed stages 0 to 8, the orchestrator evaluates every rule in the
lane rules file and takes the most restrictive result.

| Input | Source |
|---|---|
| Paths changed, and the call closure of the changed code | The diff and static analysis |
| Assurance level and `owner_review` flag of every traced spec item and component | The spec |
| Kind of change | Task kind; lock file, schema or configuration touched |
| Size | Lines and files changed; code deleted |
| How the build went | Highest rung reached; whether it came from decomposition; repair rounds used |
| Verification signals | Evaluator findings that remain as concerns; any waiver; any flaky stage |
| History | Escape record of this path class (below) |

**The three lanes.**

| Lane | What it means | Default contents |
|---|---|---|
| `owner` | Not merged until the owner approves a review packet | Anything in an owner-only zone: `spec/`, tool and CI configuration, the dependency lock, formal models and proof scripts, the verification harness and plant models. Any change to, or removal of, an existing acceptance test, probe or scenario. New acceptance tests and scenarios for level A, approved as a batch of one-line intents. Any change tracing to an item flagged `owner_review` (the owner's list of core algorithms). Any level A code. Model promotion. Any requested waiver. Any change over the size limit |
| `auto-notify` | Merged automatically; listed in the owner's digest with a one-line reason | Level B flight code. New acceptance tests and scenarios for level B (they must fail on the base commit, and the build task's evaluator audits them against the spec). Any change that needed rung 4 or came from a twice-decomposed task. Any change with unresolved evaluator concerns below blocking. Refactors of level B code |
| `auto` | Merged automatically; visible in the journal | Level C code (tools, analysis, documentation); builder-authored unit tests |

This implements the owner's rule directly: "Changes to core algorithms, the spec, and the checks
themselves go to the owner." The list of core algorithms is the owner's, expressed as
`owner_review: true` on components and requirements in the spec. The checks are owner-only zones.
Changes to the factory repository (role prompts, lane rules, check thresholds, the orchestrator)
are always the owner's: agents cannot reach that repository at all.

My estimate for a PACT-sized build: 15 to 20% of build changes in the owner lane (about 70 to 90
review packets, plus short batches of test intents), about 45% auto-notify, the rest auto.

**What the owner sees.** For an owner-lane change, the pull request description is a generated
**review packet**, designed to be read in ten minutes:

1. **Why you are seeing this**: the rule that fired.
2. **What it does**, in terms of the spec items it implements, with their statements quoted.
3. **Evidence table**: each check stage and its result; coverage and mutation score; proofs run,
   with their assumptions; scenarios, visible and sealed, as counts; evaluator verdict.
4. **Evaluator's residual concerns**, verbatim, and the builder's declared deviations and known
   limitations.
5. **Reading guide**: the one to three places in the diff where the algorithmic change is, so the
   owner reads 40 lines and not 400.
6. **Decisions needed**, as cards.
7. **Reproduce**: one command per evidence line.
8. **Provenance**: models, effort, rung reached, cost.

The owner approves, comments (which becomes a repair round), or rejects. An owner-lane change is
never merged on a timeout. If owner-lane changes queue up, the orchestrator schedules other work
and reports the queue age.

For the other two lanes the owner gets a **digest**: what merged, in which lane, with what
evidence, and anything unusual.

**How the owner gains or loses trust in the automatic path.** Trust is measured, by path class
(for example "level B, communications"), from four signals:

| Signal | Meaning |
|---|---|
| **Escape rate** | Defects found after merge (by the nightly deep run, a later scenario, the bench, an audit or the owner) and traced to an automatically merged change, per 100 automatic merges |
| **Audit disagreement** | On a random sample of automatic merges, how often a second evaluator of a different vendor finds a valid blocking problem the first missed |
| **Canary sensitivity** | The share of planted defects the evaluator catches (section 2.7) |
| **Revert rate** | Automatic merges later reverted |

Rules for moving the line:

- **Loosening is the owner's act.** The factory may recommend ("level B communications: 60
  automatic merges, no escapes, audit disagreement 0 of 6; consider moving simple level A changes
  there to auto-notify"), with the data. Only an owner edit to the lane rules changes anything.
- **Tightening is automatic.** An escape of major severity moves its path class to the owner lane
  until the owner clears it. If canary sensitivity over the last 20 canaries falls below 70%, or a
  check's integrity fails (for example, a rules-file hash mismatch), a **brake** stops all
  automatic merging until the owner releases it.

The owner did not ask for a factory that improves itself, and this is not that: the factory never
gives itself more authority. Automatic tightening is a safety interlock. If the owner would rather
make even that decision personally, it is one setting (section 5, decision 6).

### 2.11 Hardware in the loop

When hardware arrives, bench results enter the same evidence store as software results, under the
same claim IDs. Nothing about the pipeline changes shape; a new executor and a new venue are
added.

**The bench executor.** A small runner on the bench computer. It accepts only **signed job
bundles** built by the orchestrator from a merged, tagged release candidate: the build, a scenario
set and a venue profile. It never runs a task branch, and agents never command hardware. It
executes the scenarios against the real devices and returns a run record.

**Same scenarios, venue-aware expectations.** Bench runs use the scenario format of section 2.8.
`logical` expectations carry over unchanged. `timing` expectations use the bounds the spec gives
for the bench venue. A scenario that cannot be run on the bench (a fault that cannot be injected
physically) is marked so, and its claim stays with the venue that can show it.

**What a bench record contains beyond a simulation record.** The hardware configuration (device
identities, firmware versions, calibration file hashes); raw device logs; the operator's
attestation that the setup matched the procedure; and a signature from a key held only on the
bench computer. An agent cannot fabricate a bench result because it does not hold the key, and
bench evidence without a valid signature is rejected.

**What goes to the bench first.** The orchestrator already knows, from section 2.8, exactly which
claims are waiting for hardware:

1. claims whose method is `hil`
2. assumptions promoted out of proofs (control period, actuator response, sensor ranges)
3. every `timing` expectation
4. provisional resource claims (model latency and memory)
5. the fidelity assumptions of each plant model

That list is the bench test plan, generated, ordered by assurance level.

**Closing the loop on simulation.** Every bench scenario is paired with the same scenario in
simulation. Where the two disagree beyond tolerance, the orchestrator opens a **fidelity finding**
against the plant model. Fixing a plant model is an owner-lane change, and it marks stale every
simulation result that depended on the model, which then re-runs. This is how hardware results
correct the software evidence instead of merely sitting beside it.

**Safety of the bench itself.** Runs that enable actuators require the owner to be present and to
start them. The bench executor enforces travel and rate limits independently of the software under
test.

Before hardware exists, the bench venue is defined and every claim that needs it is shown as open.
The factory never reports a claim as verified at a venue that has not run.

### 2.12 Observability and tuning

**What is stored, and where.**

| Store | Location | Content |
|---|---|---|
| **Journal** | Factory repository copy, `state/journal.db` (SQLite; backed up after every merge) | Every event: state transitions, agent runs (role, model, effort, prompt version, tokens, cost, duration, outcome), check stage results, verdicts, lane decisions with the rule that fired, owner actions, budget state |
| **Evidence store** | Content-addressed files beside the journal; an index is committed to the product repository under `evidence/` | Evidence records and their raw outputs, keyed by claim, item revision, code hash and venue |
| **Reports** | Generated static pages (Markdown and HTML) | The three views below and the weekly digest |

Every run is labelled with the versions of the role prompts, rules files and check definitions in
force. That is what makes tuning possible: when the owner changes a prompt, the reports compare
before and after.

**What the owner looks at.** One view for each of the three things the owner said they tune.

*Product view* (is the definition right?)

- status of every requirement: specified, built, verified at each venue, stale
- open questions and what they block
- rework by spec item: which requirements keep generating failed attempts, spec questions and
  repair rounds. A requirement that is expensive to build is often one that is badly written.
- two-reader disagreement rate by area
- hazard table: controls in place, controls verified

*Factory view* (are the prompts, routing, checks and workflow right?)

- the funnel: of tasks started, how many pass each stage on first submission
- a ranking of which checks fail most, and why
- resolution by rung: the share of tasks finished at each rung, and the marginal pass rate of each
  rung (if rung 3 rarely rescues a task, it is not earning its cost)
- evaluator quality: rejection rate, share of rejections that were valid, canary sensitivity,
  audit disagreement
- sealed-scenario first-pass rate, mutation score trend, flaky-test rate
- escapes by lane and path class
- owner load: reviews per week, minutes per review, queue age

*Cost and speed view*

- spend to date by phase, role, model and rung
- cost per merged task by assurance level and task kind
- forecast at completion with a range, against the budget, and the budget state
- cycle time per task; time waiting for the owner; time waiting for an executor; idle slots

**How the owner tunes.** By editing files in the factory repository: role prompts, the routing
table (models, effort, caps), check thresholds, lane rules, worker slots. Each edit is a commit, so
each is attributable and reversible. To test a change before trusting it, the owner can run the
**replay set**: about fifteen past tasks, chosen to span levels and difficulty, re-run under the
new configuration and compared with their original results. It costs real money (my estimate:
about $200 per replay), so it is run on request, not automatically.

The factory supplies measurements and, where the data supports it, a recommendation. It changes
none of its own settings, with the single exception of the tightening interlock in section 2.10.

### 2.13 Security and safety of the factory itself

**Threats considered.** An agent exceeding its scope or weakening its checks; an agent running a
destructive command; instructions hidden in content an agent reads (prompt injection); leaked
credentials; a malicious or vulnerable dependency; runaway spending; harm to hardware.

**Sandboxing.** Section 2.5: one container per attempt, containing only that attempt's worktree
and a read-only toolchain, with outbound network limited to the model API. The evaluator and the
sealed-scenario runner each have their own containers with their own, different mounts.

**Secrets.** The orchestrator, running on the host, holds the repository credential (a GitHub App
key or a fine-grained token limited to the product, factory and vault repositories), the vault
access and the model keys. A container receives one thing: a model API key from a workspace with a
spend limit. A leaked key can therefore do one thing, spend money up to a cap, and its only
permitted destination is the provider that issued it. Every diff is scanned for secrets at stage 0.

**Prompt injection.** The defences are structural, because instructing a model to ignore injected
instructions is not reliable.

| Source of untrusted text | Defence |
|---|---|
| The web | Builders and evaluators have no web access. Research is a separate task kind, run in a container with web access and no repository write access; its output is a document treated as untrusted input to later steps |
| Dependencies and their documentation | No package index in the container; dependencies are pre-installed from a hash-locked file; adding one is an owner-lane change with a vulnerability and licence check |
| Datasets and files the owner supplies | Read by tooling, not pasted into prompts; agents see manifests and statistics |
| The builder's diff, as read by the evaluator | The diff is presented as data; a lint flags text addressed to reviewers; acceptance needs re-runnable evidence; the deterministic stages ignore prose |
| Auto-loaded project files, hooks, plugins and tool servers | `--bare`: none are loaded |
| The spec | Only owner-approved text from the locked baseline reaches agents |

The underlying rule: no agent that reads untrusted content also holds authority worth stealing.
The builder's only authority is to propose a change inside a write scope, and every proposal is
judged by things it cannot reach.

**Runaway cost.** Three independent limits: the per-run flags, the orchestrator's own accounting
and wall-clock kill, and the provider-side spend limit on the key. A lineage cap stops repeated
escalation (section 2.4).

**What an agent can never do.** These hold by construction (missing credentials, missing mounts,
platform rules), not by instruction:

1. push to, merge into or approve a change on a protected branch
2. change the spec, the lane rules, the role prompts, the check definitions, the CI configuration
   or the dependency lock outside the owner lane
3. read the vault, a sealed data split, or another agent's transcript
4. read or change the factory repository
5. reach any network address except its model provider
6. run on the host outside its container
7. command hardware, or produce a signed bench record
8. raise its own budget, change its own model or effort, or start other agents
9. set a task's status, alter or delete a journal event, or write an evidence record
10. rewrite repository history

The last line of defence does not depend on the factory being correct: GitHub's branch rules
require the owner's review for owner-only paths and the factory's status check for everything. A
bug in the orchestrator can stall work; it cannot merge a spec change the owner did not approve.

### 2.14 Generic versus product-specific

**Where the line sits.** The factory knows how to run a spec-to-merge pipeline. It knows nothing
about plumes, gimbals or space packet protocols. Everything about a particular product enters as
data: the spec, a
rules directory, and a small number of plug-in checks.

| Generic: in the factory repository | Product-specific |
|---|---|
| Orchestrator, journal, reconcile, scheduler | Spec content |
| Agent adapters (Claude Code, Devin) and role prompts | Which item kinds are enabled; ID prefixes; what assurance levels A, B and C mean for this product |
| Spec schemas, linter, baseline lock, impact analysis, trace matrix | The list of core algorithms (`owner_review` flags) |
| Task schema and plan validation | Rules values: routing table, lane rules, thresholds, caps, executors |
| Check stage runner and generic stages 0 to 4, 7, 8, 9 | Product checks plugged into stages 5 and 6: proof scripts, the scenario runner, model-graph checks |
| Case-file builder, verdict validation, canary mechanism | The verification harness, plant models and scenarios |
| Lane engine and review-packet generator | Sealed scenarios and canaries (vault) |
| Evidence store and bundle export | Datasets and the model acceptance parameters |
| Executor interface (local container, SSH, bench runner) | The mapping from evidence to a particular review's document list |
| Budget accounting and reports | |
| Starter layouts for a product repository and a vault repository; a starter verification harness for embedded control products | |

Two interfaces keep the factory generic. The first is the **scenario runner contract**: the
product provides a command that takes a scenario file and a seed and returns a result and a trace
in a fixed format. The factory does not care whether behind that command there is a single-thread
embedded simulator or, for a different product, a set of emulated web services. The second is the
**check plug-in contract**: a product check is a command with declared inputs and a result in the
evidence format.

The verification harness (virtual clock, seeded scheduler, fault injector, trace recorder,
exhaustive explorer) is offered as a **starter kit that is copied into the product repository**
and from then on belongs to the product. It is part of that product's checks, so it lives where
the owner-lane rules protect it, and it can be shaped to the product's architecture.

I recommend building generic interfaces but only the implementations PACT needs. A second product
will show what else must be generalized; guessing now would cost money the budget does not have.

**What copying the factory to a PACT-specific repository involves.**

1. Copy `Hybrinter/software-factory` at a tagged version to a new private repository,
   `pact-factory`. Record the source tag so later upstream fixes can be merged.
2. Run `factory init-product`, which creates `pact` and `pact-vault` from the starter layouts and
   fills `pact-factory/controls/` with default rules files.
3. Set the GitHub rules on all three repositories: protected `main`; the factory's status check
   required; owner review required for owner-only paths; no force pushes.
4. Create the credentials: the repository credential for the orchestrator; a model workspace and
   key with a spend limit; Devin access for Gemini.
5. Edit the rules: routing table (the owner's ladder is the default), lane rules, budget, worker
   slots, executors.
6. Build and pin the container image for PACT's toolchain.
7. Write `spec/spec.yaml`: enabled kinds (including `dataset`), prefixes, assurance definitions.
8. Copy the embedded verification-harness starter kit into `pact`.
9. Run the factory's own acceptance suite (the toy product and the planted-cheat suite from
   section 2.15) against the copy, to confirm the copy works before trusting it.
10. Begin spec drafting.

After the copy, PACT-specific changes to prompts and rules are made in `pact-factory`. Product
values stay in `controls/` and generic code stays untouched wherever possible, so the copy differs
from its source only where intended.

### 2.15 Bootstrapping

The factory is built in phases. Each phase ends with a test the owner can watch pass or fail. The
factory is built by the owner working with Claude Code directly, using a small **toy product** as
the thing to build: a thermostat controller with a latched safe mode, an authenticated command
port and a simulated heater, about 25 spec items. It is small enough to finish cheaply and has the
same shape as PACT's hardest parts.

| Phase | Builds | Exit test |
|---|---|---|
| **0. Ground** | Three repositories, GitHub rules, credentials, container image, journal schema, the adapter for Claude Code | A hand-written change flows through a skeleton run and produces a journal trail. A direct push to `main` is refused. A change touching `spec/` cannot merge without the owner. A killed run reconciles on restart |
| **1. Spec** | Item schemas, linter, baseline lock, impact analysis, trace matrix, rendering; the drafting roles (interviewer, drafter, critic), decision cards, two-reader check, readiness report | The toy spec is drafted with the owner in under two hours of owner time and passes readiness. A copy of it seeded with ten ambiguities and conflicts has at least eight detected |
| **2. Build loop** | Planner and plan validation; work packets; builder runs; check stages 0 to 4; the evaluator and case file; the escalation ladder; the Devin adapter; cost capture | The toy product is built end to end with no human code edits. The **planted-cheat suite** (builders instructed to delete tests, hard-code outputs, edit forbidden paths, write empty assertions) is caught: every path and test-integrity cheat by stages 0, 1 and 4; at least 80% of the semantic cheats by the evaluator. Cost per task is measured |
| **3. Depth** | Vault and sealed runner; stage 5 with the explorer, CrossHair and a Quint model; the verification-harness starter kit; scenarios and monitors; evidence store, bundle export, test-space reduction table; lane engine, review packets, digest; canaries | The toy's safe-mode logic has exhaustive claims with assumptions traced to scenarios. Thirty seeded defects in merged toy code are found by the nightly deep run at a rate of at least 90%. The owner reviews three packets in ten minutes each and judges them sufficient |
| **4. Scale** | Worker slots and serial integration; budget governor; executor interface with a remote GPU job and a simulated bench; the ML acceptance procedure on a toy model with a sealed split; reports and replay set; `init-product` | Three tasks run in parallel and merge correctly. The orchestrator is killed at five different points and resumes each time with no duplicate merge and no lost task. A toy training job runs remotely and passes acceptance. The governor's state changes are exercised against a simulated spend history |
| **5. PACT start** | The copy (section 2.14); PACT system-level spec; a pilot | Baseline B1 (needs, components, interfaces, hazards, the first area) approved. A **thin end-to-end slice** is built: the composition root, the message path, one command in, one mode change, one telemetry item out, one scenario. After 25 to 30 PACT tasks the cost forecast is recomputed from measured figures and the owner decides whether to proceed as planned |
| **6. Bench** | Bench executor, signing, paired runs | First signed bench record enters the evidence store against an existing claim |

**When the factory starts building PACT.** At the start of phase 5, once phase 4's exit test has
passed and baseline B1 is approved. PACT spec drafting (phase 1's tools) can begin as soon as
phase 1 exits, in parallel with phases 2 to 4, because drafting needs only the spec tooling. That
overlap matters: the spec is the long pole.

**Who reviews the factory.** Everything in the factory repository is "the checks themselves", so
it is all the owner's to review. That is a real load on one person and I do not hide it (section
4, risk 3). It is kept manageable by keeping the factory small (my estimate: 6,000 to 9,000 lines
of Python), deterministic and covered by the planted-cheat suite, which stays in the repository as
a permanent regression test of the factory's defences.

**Deadline.** None was given. I assumed about ten months to a software freeze, with hardware
arriving within about two months. On that assumption: phases 0 to 4 take five to six weeks of
part-time owner involvement; PACT spec drafting runs from week 3 to about week 10; the build runs
from about week 7 to week 24; bench work starts when hardware and phase 6 are ready; the last two
months close evidence.

If the time available is much shorter (four months or less), I would change the design as follows:
build only phases 0 to 2 plus the vault and the lane engine, in about two weeks; skip parallel
workers, the reports and the replay set, and read the journal directly; put all level A and B
changes in the owner lane from the start, trading owner time for missing trust data; limit formal
work to the exhaustive explorer and Hypothesis; write the spec for flight software only and build
ML tooling interactively outside the factory; and bring the bench in as early as possible, since
with less time for simulation evidence the hardware carries more of the argument.

---

## 3. Cost model against the $8,000 budget

Everything in this section is an estimate built from stated assumptions. Phase 2 measures the real
cost per task on the toy product and phase 5 re-measures it on PACT before most of the money is
committed. The point of the model is to show the shape of the spending, what it is most sensitive
to, and what the factory does when reality differs.

### 3.1 Prices

Anthropic API prices per million tokens, from the Claude API reference bundled with Claude Code
(cached 2026-11-03) [S29]:

| Model | Input | Output | Cache read | Cache write (5 min) |
|---|---|---|---|---|
| Claude Opus 5.5 | $4.00 | $20.00 | $0.20 | $5.00 |
| Claude Fable 5.2 | $8.00 | $40.00 | $0.20 | $10.00 |

Claude Code caches the conversation prefix automatically, so in a long agent session most input
tokens are billed at the cache-read price. Gemini 4 Neon is reached through Devin, whose
command-line tool does not report per-run cost [S26]; I assume $3.50 per evaluation and treat the
figure as unverified.

### 3.2 Cost of one agent session (my assumptions)

| Session | Turns | Mean context | Cache reads | Cache writes | Fresh input | Output | Cost |
|---|---|---|---|---|---|---|---|
| Builder, Opus 5.5 medium | 70 | 70k | 4.9M: $0.98 | 150k: $0.75 | 50k: $0.20 | 45k: $0.90 | **$2.83** |
| Builder, Fable 5.2 high | 90 | 90k | 8.1M: $1.62 | 200k: $2.00 | 50k: $0.40 | 90k: $3.60 | **$7.62** |
| Evaluator, Fable 5.2 medium | 25 | 55k | 1.4M: $0.28 | 80k: $0.80 | 30k: $0.24 | 20k: $0.80 | **$2.12** |

With a repair round in about a third of attempts, the expected cost per rung is: rung 1 about $3;
rung 2 (high effort) about $5; rung 3 (xhigh) about $9; rung 4 (Fable) about $10. The effort
multipliers are my assumptions; phase 2 replaces them.

### 3.3 Cost of one task

Base-case assumption for a level B task: 68% of tasks finish at rung 1, and half of the tasks
reaching each later rung finish there. So 32% reach rung 2, 16% rung 3, 8% rung 4 and about 3%
are decomposed.

| Component | Calculation | Cost |
|---|---|---|
| Builder | 3 + 0.32 x 5 + 0.16 x 9 + 0.08 x 10 + 0.03 x 3 | $6.90 |
| Evaluator | per rung reached, 85% of attempts get to stage 8 and need 1.3 evaluations: $2.34 at rung 1, scaled by the reach of rungs 2 and 3, plus Gemini at rung 4 | $3.77 |
| Canaries | 7% of Fable evaluations | $0.24 |
| Acceptance tests | separate Opus session | $1.50 |
| Sealed scenarios | Fable session, amortized | $1.00 |
| Planning | amortized | $0.30 |
| **Level B task** | | **$13.70** |

Level A tasks are harder and their tests are written by Fable: about **$18.50**. Level C tasks
escalate less and have no separate test author or sealed scenarios: about **$8.30**.

### 3.4 Size of a PACT-like product

The existing PACT repository has about 75,000 lines of non-test Python and 49,000 lines of tests,
of which the flight package is about 22,500 and 18,700; the largest share is ground-side ML and
analysis tooling [S31]. A clean rebuild from a disciplined spec should be smaller in source and
proportionally heavier in tests. My planning figure is 85,000 lines in total (about 44,000 source,
41,000 test). At about 220 landed lines per task and 15% rework from spec changes, that is about
**450 task executions**: 60 at level A, 210 at level B, 180 at level C.

### 3.5 Base case

| Line | Basis | Cost |
|---|---|---|
| Level A build | 60 x $18.50 | $1,110 |
| Level B build | 210 x $13.70 | $2,877 |
| Level C build | 180 x $8.30 | $1,494 |
| **Build subtotal** | | **$5,481** |
| Factory construction, phases 0 to 4 | including the toy product and planted-cheat runs | $700 |
| PACT spec drafting | interviews, drafts, critic, two-reader checks, playbacks | $450 |
| Running costs | deep-run triage, cross-vendor audit sample, one replay set | $350 |
| ML experiment design and review | agent work only; GPU time is separate | $200 |
| Bench-phase rework | about 35 fix tasks | $480 |
| **Total** | | **$7,661** |

That is 96% of the budget, which leaves no adequate reserve. So the plan I recommend is not "build
everything and hope":

- Commit all of level A and B.
- Commit 60% of level C scope at the start (the tools the flight build depends on: dataset
  handling, training, export and acceptance). The rest (analysis studies, convenience tooling)
  is **elastic scope**, released by the owner when the forecast allows.
- That commits about $7,060 and holds about **$940 (12%) in reserve**.

### 3.6 Sensitivity

The dominant unknown is the share of tasks that finish at rung 1.

| Case | Rung 1 pass rate | Level B task | Build subtotal | Total, full scope | Share of budget |
|---|---|---|---|---|---|
| Optimistic | 80% | $11.70 | $4,680 | $6,860 | 86% |
| Base | 68% | $13.70 | $5,480 | $7,660 | 96% |
| Pessimistic | 55% | $15.95 | $6,380 | $8,560 | 107% |

The second unknown is tokens per session: 30% more or less moves the build subtotal by about
$1,650 either way. Both unknowns are measured cheaply and early, which is the reason for the pilot
in phase 5.

A cross-check against published figures. Anthropic's sixteen-agent compiler build cost just under
$20,000 for about 100,000 lines, roughly $200 per thousand lines, at earlier prices and with no
independent evaluator [S7]. Anthropic's three-agent application builds cost $125 to $200 each
[S6]. My base case is about $64 per thousand lines for build tasks. Inference: lower prices
(notably cache reads at $0.20), medium effort and bounded tasks make a lower figure plausible, but
a threefold gap from the nearest published number is a reason to distrust my estimate until the
pilot confirms it. StrongDM's rule of thumb of $1,000 of tokens per engineer per day [S1], which
Willison called out as a cost that changes who can use the approach [S2], is far outside this
budget; this design is deliberately a low-spend factory.

### 3.7 What the factory does as the budget runs down

After every task the orchestrator recomputes a **forecast at completion**: money spent, plus
remaining tasks times the rolling mean cost for their level, with an 80th-percentile upper bound.

| State | Trigger | Automatic actions | What the owner is asked |
|---|---|---|---|
| Green | Upper-bound forecast at or under 90% of budget | None | Nothing |
| Amber | Upper-bound forecast over 90%, or under 35% of budget left | Elastic level C scope is paused. Replay sets and non-essential scheduled jobs stop. Rung 4 for level C needs owner confirmation | Shown the forecast and a ranked list of scope options with their savings |
| Red | Under 12% left, or the reserve is being spent | No new tasks start. Tasks in progress finish. Automatic merging continues only for work already past evaluation | A scope-against-budget report: every unbuilt item, ranked by assurance level and owner priority, with its estimated cost. The owner chooses: add money, cut scope, or change routing |
| Stop | Provider-side spend limit reached | Agents cannot run | |

Three rules hold in every state. Level A and B checks are never weakened to save money. The ladder
the owner fixed is never reordered or shortened by the factory; the factory may only recommend it.
And budget is spent in assurance order: if money runs out, what remains unbuilt is the lowest-level
scope, not a random remainder.

### 3.8 Owner time (my estimate)

| Activity | Hours |
|---|---|
| Reviewing the factory while it is built, phases 0 to 4 | 20 to 30 |
| PACT spec drafting: interviews, cards, bundle approvals | 25 to 40 |
| Owner-lane reviews: 70 to 90 packets at about 10 minutes | 12 to 15 |
| Weekly digest and reports, over about six months | 8 to 10 |
| Bench sessions | depends on the hardware |

---

## 4. Risks and failure modes, most serious first

1. **Correlated blind spots.** The drafter, test author, scenario author, builder and evaluator
   are all language models, and most come from one vendor. A requirement that all of them misread
   the same way is implemented, tested and approved consistently wrong, and every check is green.
   Mitigations: concrete examples in each requirement, approved by the owner; the two-reader check
   and the audit sample use a second vendor; level A properties are stated formally and approved
   by the owner; the bench is independent of all models. Residual risk: real, and the reason the
   owner lane exists.

2. **The spec is the ceiling.** The factory verifies the product against the spec with rigor. If
   the approved spec is wrong or silent, the result is a well-verified wrong product. The scarce
   resource is the owner's attention during drafting. Mitigations: playbacks, examples, pre-mortems,
   small bundles, building a thin slice early so that misunderstandings surface as behaviour.

3. **The factory is unverified software with one reviewer.** A bug in the scope check, the
   test-integrity check or the lane engine silently voids the guarantees built on it. Mitigations:
   a small deterministic core; the planted-cheat suite kept as a permanent regression test;
   canaries that measure the evaluator continuously; GitHub's own rules as a backstop that does not
   depend on factory code. Residual: the owner must actually review the factory, and that takes
   20 to 30 hours.

4. **The budget is tight.** The base case uses 96% at full scope and the pessimistic case
   exceeds the budget. Mitigations: section 3.5's committed-scope plan, the governor, the pilot
   re-forecast. Residual: some ground tooling may have to be built interactively, outside the
   factory.

5. **Verification theatre in formal work.** A proof of a weak property, an abstraction that omits
   the case that matters, an unsound tool, or a model that does not match the code all produce a
   green result that means little. Mitigations: properties live in the spec and the owner approves
   them; every assumption is promoted to an obligation; proofs are themselves mutation-tested;
   canary tests stay; model traces are replayed against code. I describe CrossHair results as
   strong evidence, not proof, because its maintainers do [S13].

6. **Simulation fidelity before hardware.** Until the bench exists, every simulation result rests
   on plant models nobody has validated. Mitigations: plant models are owner-lane; parameters are
   dispersed in campaigns; fidelity is a recorded assumption; paired bench runs correct the models.
   Residual: a class of defects will be found only on hardware. The schedule should expect that.

7. **Python and NASA expectations.** MC/DC tooling for Python is thin [S27]; real-time behaviour
   under the Python runtime cannot be proved; and I found no NASA position on agent-written flight
   code. Mitigations: the restricted style for level A code; early conversation with the payload
   safety engineer about classification and about evidence expectations (decision 1).

8. **The owner becomes the bottleneck.** If 15 to 20% of changes wait for a ten-minute review and
   the owner has two hours a week, the queue grows. Mitigations: packets built for speed; owner
   load is a reported metric; the scheduler works around the queue; the owner can loosen lanes
   with data in hand.

9. **Sealed scenarios leak or go stale.** Repeated failure classes let a builder infer hidden
   scenarios; a fixed sealed set is eventually overfitted. Mitigations: at most eight submissions
   per ladder; only failure classes returned; the sealed set grows over time.

10. **The Gemini path through Devin is fragile.** No structured output, no cost reporting, and a
    model alias that resolves to "latest" and so cannot be pinned [S26]. Mitigations: file-based
    verdicts, wall-clock limits, a recorded model identity per run. If Devin is unavailable,
    rung 4 tasks wait or go to the owner; the factory never lets a model evaluate its own work.

11. **Model and tool drift.** Models are updated or retired mid-project; Claude Code changes
    flags. Mitigations: pinned model IDs and a pinned Claude Code version in the image; the replay
    set detects behaviour changes; adapters isolate the command line.

12. **In-scope damage.** A builder stays inside its write scope and still harms the product, for
    example by changing a helper that level A code calls. Mitigations: lanes and proof re-runs are
    computed from the call closure; import rules; the nightly deep run.

13. **A single machine.** The orchestrator, journal and worktrees live on one computer.
    Mitigations: the journal is backed up after every merge; everything else is reproducible from
    the three repositories and the image.

---

## 5. Decisions for the owner

Each is a choice I think belongs to the owner. I have designed to my recommendation so the
document is complete, and each can be changed without redesigning the rest.

**1. Software classification and safety-critical determination.**
Options: (a) plan for NASA Class D with no safety-critical software; (b) Class D with some
components treated as safety-critical (mode and fault logic, command authentication, command
envelope) until the safety panel says otherwise; (c) a higher class.
Recommendation: (b), and ask the payload safety engineer now.
Changes: whether 100% MC/DC and the complexity limit are mandatory or self-imposed; how much
evidence level A must produce; possibly the tool choice for MC/DC.

**2. The list of core algorithms (what always comes to you).**
Options: (a) conservative: all level A code, detection and tracking algorithms, the control law,
every verification asset including plant models; (b) lean: only items you flag one by one.
Recommendation: (a) at the start, loosening with data.
Changes: your review load (my estimate 70 to 90 packets under (a)) and how fast trust data
accumulates.

**3. What "verification/evaluation of model performance" means.**
Options: (a) evaluating the builder agents' work; (b) evaluating trained ML models; (c) both.
Recommendation: (c), which is what I designed.
Changes: whether Fable reviews ML experiments as well as code changes.

**4. Which agent plans, and which breaks tasks down.**
Your routing names a builder and an evaluator but not these roles.
Options: planner on Opus 5.5 medium or Fable 5.2 medium; decomposer on Fable 5.2 high or Opus 5.5
xhigh.
Recommendation: Opus 5.5 medium plans ("the vast majority of tasks"); Fable 5.2 high decomposes,
because it acts only after four failures and reads all of them.
Changes: a few hundred dollars and the quality of task boundaries.

**5. Cross-vendor audit sample.**
Options: (a) none; (b) Gemini re-evaluates a random 10% of automatically merged changes.
Recommendation: (b).
Changes: about $125 to $200, and it gives you the only direct measurement of what the
Fable-evaluates-Opus pairing misses.

**6. Automatic tightening.**
Options: (a) the factory may move a path class to the owner lane and apply the brake on its own,
never loosen; (b) it only alerts you.
Recommendation: (a).
Changes: under (b) an escape keeps merging through the same lane until you act.

**7. Depth of formal tooling.**
Options: (a) exhaustive explorer, Hypothesis and CrossHair only; (b) add Quint models for
protocols with ordering and timing; (c) add Dafny or Nagini for selected functions.
Recommendation: (b) now; (c) only if a specific function justifies it at phase 3.
Changes: toolchain complexity, your review load for models (they are checks), and how strong the
claims for command handling are.

**8. Spec file format.**
Options: (a) Markdown with YAML headers, one item per file; (b) TOML; (c) a requirements tool such
as StrictDoc or Doorstop.
Recommendation: (a).
Changes: how you read and review the spec; (c) would give ready-made export formats at the cost of
a tool-specific grammar.

**9. Where the approved spec lives.**
Options: (a) in the product repository; (b) in its own repository.
Recommendation: (a): one history, and a commit can change code and cite the exact spec revision.
Changes: repository count and how spec and code versions are tied.

**10. What the $8,000 must cover.**
Options: whether it includes building the factory, Gemini through Devin, and GPU rental.
Recommendation and my assumption: it includes the first two and excludes GPU rental.
Changes: the reserve. If GPU time must also come out of it, more level C scope becomes elastic.

**11. Sealed scenarios: your involvement.**
Options: (a) agents write them and you approve a one-line intent for each, in batches; (b) agents
own them entirely; (c) you write some yourself.
Recommendation: (a), with (c) for the handful of behaviours you care most about.
Changes: your time (minutes per batch) against the risk that the hidden judge shares the builder's
misreading.

**12. The GPU executor.**
Options: a workstation you own, reached over SSH; a rented cloud GPU started on demand.
Recommendation: whichever you already have access to; the factory treats them the same.
Changes: where sealed test data is stored and who can reach it.

**13. GitHub setup.**
Options: GitHub App or fine-grained token for the orchestrator; GitHub-hosted or self-hosted
runner for the independent re-run of deterministic checks.
Recommendation: a GitHub App and a self-hosted runner on the same machine. Branch protection on
private repositories needs a paid plan; please confirm the account has one.
Changes: whether the platform-level backstop in section 2.13 exists at all. It must.

**14. Dates.**
The deadline for software freeze, the expected hardware arrival, and any safety review dates.
Changes: phase order (section 2.15, last paragraph).

**15. Use of the existing PACT repository.**
Options: (a) not used by the factory at all; (b) allowed as a source of scenario ideas;
(c) allowed as a reference to test against.
Recommendation: (a), consistent with a clean rebuild; data and documents you supply are separate.
Changes: under (b) or (c) the old design's assumptions can leak into the new product unreviewed.

**16. Hours per week you can give to reviews.**
Changes: the number of worker slots and how conservative the first lane rules can be.

**17. Rust for level A kernels, later.**
Your decision is Python first, with Rust for the most demanding functions. Rust also has stronger
proof tools than Python.
Options: (a) Rust only for speed; (b) also permit Rust for a level A kernel if phase 3 shows
Python tooling cannot support a claim you need.
Recommendation: decide at the phase 3 exit, with evidence.

---

## 6. Assumptions made

1. The owner works alone, part-time, on one Linux machine that has no CUDA GPU.
2. "The equivalent of $8k of API spend" is one pool that pays for building the factory, drafting
   the spec, building PACT, and Gemini through Devin. GPU rental is outside it.
3. Claude Code is used with an API key, so `--bare` runs are possible. If the spend is a
   subscription instead, bare mode is unavailable and the same isolation is approximated with
   restricted setting sources and an explicit tool-server configuration.
4. Gemini 4 Neon can be selected in the Devin command line by model name. Devin's documentation
   confirms a `--model` flag and a Gemini family alias but does not list exact model names [S26].
5. The `Hybrinter` GitHub account can protect branches and require owner review on private
   repositories. The orchestrator does its own serial integration because I do not expect a merge
   queue to be available on the plan.
6. PACT's software will be NASA Class D, with some components possibly safety-critical. The
   determination is the owner's and NASA's.
7. A PACT rebuild is about 85,000 lines including tests and about 450 task executions.
8. About ten months to software freeze, hardware within about two months.
9. The owner's routing covers builders and evaluators only. I assigned the other roles: Opus 5.5
   medium for planning, drafting and level B acceptance tests; Fable 5.2 for interviewing, the
   critic, level A acceptance tests, sealed scenarios and decomposition; Gemini 4 Neon as the
   second reader and second architect.
10. "Fail" on the ladder allows one repair round per rung. The owner's words do not say; without a
    repair round, small fixable defects would escalate and cost more.
11. The product follows a "logic without input or output, wrapped in thin shells" architecture.
    The formal and simulation approach depends on it. The architecture is a spec decision the
    owner will approve, so I have assumed its outcome here.
12. The owner will accept a ten-minute review packet as the unit of review, and will read a weekly
    digest.
13. Token counts per session, effort multipliers and pass rates in section 3 are my assumptions.
14. The existing PACT repository was read for product context only: its size, its subsystems and
    the kinds of requirement it has. Nothing in the factory depends on it.
15. A project instructions file from the set-aside design was loaded into my context
    automatically. I disregarded it, as instructed, and did not open that directory.

---

## 7. Disagreements with the brief

I designed to every fixed decision. These are the places I would push back.

**1. Fable evaluating Opus is weaker independence than it looks.** Both models come from one
vendor and are likely to share training and blind spots. The owner's rule already uses Gemini when
Fable builds; I would extend cross-vendor checking to a sample of the common case too. I added it
as an option (decision 5) and not as a change to the routing.

**2. The xhigh rung may not earn its place.** After Opus fails at medium and at high, the usual
cause is the task or the spec, not a shortage of reasoning. Inference: that is my expectation, not
a measurement. Anthropic's guidance says the top of the effort range earns its cost only on hard
problems and should be raised only where measurement shows a gain [S29]. I kept the
ladder exactly as specified, added the rule that a confirmed spec question pauses the ladder
instead of climbing it, and report each rung's marginal pass rate so the owner can decide with data
whether rung 3 stays.

**3. Python is the hardest mainstream language to verify to flight standards.** Proof tools are
research-grade, MC/DC tools are few, and timing cannot be guaranteed. The design works around this
with a restricted style and by calling evidence what it is. I would keep the Rust option open for
level A kernels, not only for speed (decision 17).

**4. $8,000 for a product this size leaves no slack.** The base case fits only by treating some
ground tooling as elastic. I would rather the owner knew that now than at the Red state.

**5. "Generic from the start" should mean generic interfaces, not generic implementations.**
Building for products that do not exist yet costs money this budget does not have. I drew the
generic line at contracts (scenario runner, check plug-in, executor, agent adapter) and implemented
only what PACT needs behind them.

**6. One caution on sequencing, not a disagreement.** Writing the PACT spec after the factory is
designed is sound. But the safety classification and the hazard conversation with NASA should not
wait for the factory, because their outcome sets how much rigor level A must carry.

On the owner's framing: "close to a dark factory but with the addition of risk-based evaluation"
describes a system between Shapiro's level 4 (a human writes specs and checks outcomes) and level
5 (specs in, software out, no human in the loop) [S3]. For flight software I think that is the
right place to aim, and this design sits there on purpose.

---

## 8. Sources

How to read this list. **Read** means I fetched and read the page or document during this work.
**Summary** means I relied on a search-result summary of the page and did not read it in full;
claims resting on these are the less certain ones. **Background** means I cite it from prior
knowledge without re-checking.

| Ref | Source | Depth | Used for |
|---|---|---|---|
| S1 | StrongDM, "Software Factory". https://factory.strongdm.ai/ | Read | No-human-review factory; scenarios held outside the codebase; tests rewritten or passed with `return true`; $1,000 per day heuristic |
| S2 | S. Willison, "How StrongDM's AI team build serious software without even looking at the code", 7 Feb 2026. https://simonwillison.net/2026/Feb/7/software-factory/ | Read | Independent account and cost reservations |
| S3 | D. Shapiro, "The Five Levels: from Spicy Autocomplete to the Software Factory", Jan 2026. https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/ | Read | Definition of the "dark factory" level |
| S4 | OpenAI (R. Lopopolo), "Harness engineering: leveraging Codex in an agent-first world", 11 Feb 2026. https://openai.com/index/harness-engineering/ | Read | Short map file plus structured docs; mechanical enforcement of architecture; agent-to-agent review; limits on generalizing |
| S5 | Anthropic, "Effective harnesses for long-running agents". https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents | Read | One feature per session; agents marking work done prematurely; restricting what the agent may edit in status records |
| S6 | Anthropic, "Harness design for long-running application development". https://www.anthropic.com/engineering/harness-design-long-running-apps | Read | Separate skeptical evaluator; cost of harness runs; re-examining harness components as models improve |
| S7 | Anthropic (N. Carlini), "Building a C compiler with a team of parallel Claudes". https://www.anthropic.com/engineering/building-c-compiler | Read | Container per agent; cost and scale figures; need for a near-perfect verifier; regressions from parallel work |
| S8 | Cursor (W. Lin), "Scaling long-running autonomous coding", Jan 2026. https://cursor.com/blog/scaling-agents | Summary | Flat coordination churned; separate planner and worker roles |
| S9 | Stripe, "Minions: Stripe's one-shot, end-to-end coding agents" (parts 1 and 2). https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents | Summary | Workflows in code that mix deterministic steps with agent steps |
| S10 | B. Böckeler, "Understanding Spec-Driven-Development: Kiro, spec-kit, and Tessl", martinfowler.com. https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html | Read | Spec-first, spec-anchored, spec-as-source; review burden of verbose specs |
| S11 | Kiro documentation, "Correctness properties", and blog "Does your code match your spec?". https://kiro.dev/docs/specs/correctness/ | Summary | EARS requirements turned into property-based tests |
| S12 | Zhong, Raghunathan, Carlini, "ImpossibleBench: Measuring LLMs' Propensity of Exploiting Test Cases". https://arxiv.org/abs/2510.20270 | Summary | Measured test-exploiting behaviour in coding agents |
| S13 | CrossHair. https://github.com/pschanely/CrossHair ; hypothesis-crosshair. https://github.com/pschanely/hypothesis-crosshair | Summary | Symbolic execution of Python; stated incompleteness; backend maturity |
| S14 | Farias et al., "ESBMC-Python: A Bounded Model Checker for Python Programs". https://arxiv.org/abs/2407.03472 | Summary | Why not chosen as a default |
| S15 | Nagini. https://github.com/marcoeilers/nagini | Summary | Deductive verifier for typed Python; supported versions |
| S16 | Quint, "Model-based testing". https://quint-lang.org/docs/model-based-testing | Summary | Trace generation and replay against implementations |
| S17 | Perez, Mavridou, Pressburger, Goodloe, Giannakopoulou, "Automated Translation of Natural Language Requirements to Runtime Monitors" (FRET, Ogma, Copilot), NASA/TM-20220000049. https://ntrs.nasa.gov/citations/20220000049 | Summary | Structured requirement language compiled to runtime monitors |
| S18 | Moy et al., "Testing or Formal Verification: DO-178C Alternatives and Industrial Experience", IEEE Software. https://www.adacore.com/uploads/techPapers/IEEE_Software_Formal_Or_Testing.pdf ; Souyris et al., "Formal Verification of Avionics Software Products". https://www.di.ens.fr/~delmas/papers/fm09.pdf | Summary | Airbus unit proof replacing unit tests; DO-333 |
| S19 | TigerBeetle, "VOPR". https://docs.tigerbeetle.com/about/vopr ; Antithesis, "Deterministic simulation testing". https://antithesis.com/resources/deterministic_simulation_testing/ | Summary | Deterministic simulation with seeds, virtual time and fault injection |
| S20 | alpha-beta-CROWN. https://github.com/Verified-Intelligence/alpha-beta-CROWN ; VNN-COMP 2025 report. https://arxiv.org/abs/2512.19007 | Summary | What neural-network verifiers can bound, and scaling limits |
| S21 | Cofer et al., run-time assurance for learning-enabled systems, NASA Formal Methods 2020 (authors and title from memory). https://dx.doi.org/10.1007/978-3-030-55754-6_21 ; ASTM F3269 | Summary | Monitor plus verified fallback around an unverified function |
| S22 | NASA Langley, "NPR 7150.2D / LPR 7150.2B Requirements Mapping Matrix for Class D". https://sw-eng.larc.nasa.gov/wp-content/uploads/sites/23/2025/05/NPR7150_2D-RMM-Template-for-Class-D.pdf | Read (text extracted from the PDF) | SWE requirement numbers and texts; which apply only to safety-critical software |
| S23 | NASA, "SSP 51721 ISS Safety Requirements Document", Baseline, Sept 2019. https://s3vi.ndc.nasa.gov/ssri-kb/static/resources/SSP%2051721-Baseline.pdf | Read (sections on failure tolerance, computer-based control and hazardous commanding) | Control counts for catastrophic and critical hazards; hazardous command definition; reference to SSP 50038 |
| S24 | NASA Software Engineering Handbook. https://swehb.nasa.gov/ | Summary | Must-work and must-not-work functions |
| S25 | Claude Code documentation: "Run Claude Code programmatically" https://code.claude.com/docs/en/headless ; CLI reference https://code.claude.com/docs/en/cli-reference ; Sandboxing https://code.claude.com/docs/en/sandboxing ; Hooks https://code.claude.com/docs/en/hooks | Read | Non-interactive flags, bare mode, cost in JSON output, budget and turn caps, what the built-in sandbox does not cover |
| S26 | Devin documentation: CLI commands https://docs.devin.ai/cli/reference/commands.md ; models https://docs.devin.ai/cli/models.md ; API release notes https://docs.devin.ai/api-reference/release-notes | Read | Non-interactive mode and model flag; absence of JSON output, budget flag and cost reporting |
| S27 | pymcdc. https://pypi.org/project/pymcdc/ ; Qt Coco product overview 2026 | Summary | MC/DC tooling available for Python |
| S28 | Thoughtworks Technology Radar, "Mutation testing". https://www.thoughtworks.com/radar/techniques/mutation-testing | Summary | Mutation testing against tests that are always green |
| S29 | Anthropic, Claude API reference bundled with Claude Code (models, pricing, prompt caching, cost optimization; cached 2026-11-03). Pricing page: https://platform.claude.com/docs/en/about-claude/pricing | Read | Prices; cache economics; re-running failures at higher effort; effort guidance |
| S30 | Mavin, Wilkinson, Harwood, Novak, "Easy Approach to Requirements Syntax (EARS)", IEEE RE 2009 | Background | Requirement sentence patterns |
| S31 | Existing PACT repository (read-only, product context): `README.md`, `docs/requirements/vcrm.toml`, `docs/adr/0006`, `docs/adr/0010`, `docs/validation/hil-procedure.md`, `09-final-spec.md`, and line counts | Read | Product size and shape; the kinds of requirement and verification venue a PACT-like product has |
