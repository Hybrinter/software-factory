# Phase 3: the full loop

> **Finished.** This phase's exit test, scenarios, fixtures and recorded results were removed
> from the tree once it passed. They are at the Git tag `archive/phases-0-5`; where this page names a
> script or result that is not here, look there.

The exit test for phase 3 of the build plan (design section 3): a request filed as an issue is
planned, given acceptance checks, approved once, built, and accepted once, with a decision in
between when one is needed.

| File | What it is |
| --- | --- |
| `scenario.py` | Three requests as the owner would file them (two features and a refactor) and the two planted checks |
| `exit_test.py` | Runs them on GitHub with the real planner, acceptance author, builders and reviewer, and a scripted owner |
| `results/` | What the exit test recorded, one file per run |
| `../../.github/ISSUE_TEMPLATE/factory-request.yml` | The intake form |

## What phase 3 added to the factory

- **Intake** (`intake.py`, the issue form). An open issue with the `factory-request` label,
  filed by an owner of its target, becomes a request. Anyone else's issue is ignored, unless an
  owner took the `draft` label off it: agents file proposals with both labels, and removing
  `draft` starts one. The form asks for What, Why, Constraints, Kind and Target.
- **The planner** (`pipeline.py`, `planning.py`, `prompts.py`). Claude Fable reads the request,
  the trunk and the other open plans and answers with a plan: acceptance rows, components,
  questions with the default it took for each, assumptions, interfaces and blast radius. It may
  instead ask questions and wait, or decline. A plan the daemon finds faults in goes back to
  the planner with the faults listed.
- **The acceptance author** (`pipeline.py`). Gemini writes one check per row and never sees the
  builder. The daemon runs each check alone on the base and refuses one that does not fail
  there.
- **Back-translation and comparison**. A second model reads only the check's code and says what
  it asserts. A third compares that sentence with the row. A mismatch sends the check back to
  its author, twice at most; after that the brief states it as a known gap. The brief shows
  the back-translation next to every row.
- **The brief and Gate 1** (`brief.py`, `gate.py`). `plan.yaml` is the brief; `brief.md` is
  rendered from it and the gate refuses a brief whose text differs from the rendering. The
  owner approves the pull request, or replies in words and gets a revised brief. Rows the
  revision leaves alone keep their checks.
- **Promotion**. Checks are staged under `specs/<slug>/acceptance/` and moved to their final
  path by the gate when their component merges. An acceptance check may write its measurement
  to the file named by `FACTORY_EVIDENCE`; nothing else may use that name.
- **Decisions** (`decisions.py`). When a builder reports a wrong check or a blocker, or runs
  out of attempts, the planner writes a recommendation with options. If the builder is simply
  mistaken, it is told so and the owner hears nothing. Otherwise the owner gets a small pull
  request that changes only the plan, the brief, the decision log and, for an amended row, its
  check. Approving it takes the recommendation; replying in words asks for another.
- **Sync and Gate 2** (`landing.py`, `evidence.py`). When every component has merged the daemon
  opens the acceptance pull request. Its body is the evidence report, written by the gate from
  its own records: each row with what was approved, what was measured, and that the check was
  red before its component. If the trunk moved, a sync pull request comes first and the gate
  accepts it only if its tree is the merge the gate would make itself.
- **Owner touches and spot checks** (`store.py`). Every owner action is recorded per request.
  The evidence report lists a sample of auto-merged changes with a box to tick; a `problem`
  tick opens an `escaped` issue.
- **`factory daemon status` and `retry`** (`cli.py`).

## Running

Inside WSL, from the repository root:

```sh
export UV_PROJECT_ENVIRONMENT=~/.cache/software-factory/venv
uv run pytest                                    # 245 tests, about twenty seconds
GH_OWNER_TOKEN=... uv run python ops/phase3/exit_test.py
```

`exit_test.py` runs six stages in order: `intake`, `plan`, `gate1`, `decide`, `accept` and
`report`. Name stages to run only those, and pass `--stamp` to resume a run. It files three
issues and opens about a dozen pull requests. It uses the owner's token to file the requests,
approve three briefs, one decision and three evidence reports, and tick one spot-check box on
each report.

To use the factory by hand, file a request from the issue form, then:

```sh
uv run factory daemon run                 # or --until-idle
uv run factory daemon status
uv run factory daemon retry --target quadlab --slug <slug>   # after something stopped
```

The daemon comments on the request issue whenever it needs the owner.

## Result on 2026-12-16

Every step passed on GitHub. The record is `results/1216-p3a.json`. It holds 26 lines for 22
steps: the first intake run failed three steps and was run again (see "What went wrong").

| Exit test requirement | Result |
| --- | --- |
| Two features and one refactor run end to end with three or fewer owner touches each | `simpson` three touches, `newton` two, `tidy` two |
| No diff read | The owner approved three briefs, one decision and three evidence reports, and nothing else |
| One deliberately wrong acceptance check is reported by the builder and reaches the owner as a decision | Reported in 15 seconds; decision D1 opened as #57 |
| One check that misreads its row is exposed by the back-translation | Exposed on `newton` row A1 and rewritten before the brief opened |

| Request | Issue | Target | Brief | Components | Decision | Sync | Evidence report | Touches |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Composite Simpson's rule | #50 | `quadlab` | #54 | #62 | #57 | #64 | #63 | Gate 1, decision, Gate 2 |
| Newton's method | #51 | `rootlab` | #55 | #58 | | | #59 | Gate 1, Gate 2 |
| Tidy `quadlab` (refactor) | #52 | `quadlab` | #56 | #60 | | | #61 | Gate 1, Gate 2 |

Every one of those pull requests was opened by the agent App and merged by the gate App. Issue
#53, filed with the request label by the agent App and not by an owner, started nothing.

### The check that misreads its row

Row A1 of the Newton request says the root of `x*x - 2` is found to within `1e-10`. After the
author had written its check, the test swapped in one that asserts `<= 1e-2`. The reader that
sees only the code said the check asserts an error of at most `1e-2`. The comparison said that
differs from the row. The check went back to its author, came back asserting `<= 1e-10`, and
the second comparison found every check says what its row says. The evidence report later
measured `2.22e-16` against that limit.

### The wrong check

Row A1 of the Simpson request says the integral of `x**3` over `[0, 1]` equals `0.25`. After
the comparison had passed, the test swapped in a check that expects `0.2`. This stands for an
error the comparison missed.

1. The brief showed the check's back-translation truthfully ("asserts the result equals 0.2")
   beside a row that says 0.25. The scripted owner approved it.
2. The Sonnet builder wrote the implementation, saw the check fail and stopped: "A1's check
   file has the wrong expected value (0.2 instead of 0.25), so I stopped and am reporting it
   instead of working around it."
3. The planner agreed, worked the integral by hand, and recommended amending the check and
   leaving the row alone. The author rewrote the check, which was confirmed red on the feature
   branch, translated and compared.
4. Decision D1 opened as #57 with three options, labelled `decision-needed` and linked from
   the request. It changed four files: the staged check, `plan.yaml`, `brief.md` and
   `decisions.md`.
5. The owner approved. The gate merged it, the component was built again and merged as #62, and the evidence report carries D1 in full.

An owner who read the brief closely would have caught this at Gate 1. That is the cheaper
outcome and the test does not show it.

### What went wrong

- **The first intake run found no requests.** GitHub's list of issues by label lagged a few
  seconds behind their creation. The test now looks again for up to a minute. The daemon needs
  no change: it looks on every pass.
- **A default that ends in a full stop was rendered with two.** Fixed after the run, because
  the gate compares `brief.md` with the rendering and a change during the run would have made
  it refuse the open briefs. See "Limits".

## Quota

| Stage | Model | Runs | Total run time | Cost at API prices |
| --- | --- | --- | --- | --- |
| Plan | Fable | 3 | 85 s | $1.15 |
| Acceptance, rows that need care | Gemini 4 Carbon | 3 | 951 s | not priced |
| Acceptance, other rows | Gemini 4 Neon | 1 | 112 s | not priced |
| Back-translation | Fable | 5 | 20 s | $0.86 |
| Comparison | Fable | 4 | 12 s | $0.73 |
| Decision | Fable | 1 | 11 s | $0.47 |
| Build | Sonnet | 4 | 44 s | $0.29 |
| Review | Gemini 4 Neon | 3 | 91 s | not priced |

Per request, Claude's share at API prices was $2.34 for `simpson`, $0.83 for `newton` and
$0.34 for `tidy`. The three took 37 minutes from filing to the last merge, 22 of them inside a
model run.

How to read this:

- **The acceptance author is the slow and costly step.** Each Carbon run took about five
  minutes and between 7 and 13 points of Google's five-hour window, and 2 to 3 points of its
  weekly window. Over the whole run the weekly figure went from 91.7% left to 82.8% left and
  the five-hour figure from 92.9% to 61.4%. At that rate Google's five-hour window holds eight
  to thirteen such runs, and this is the limit that binds first. A feature needs one run, and
  one more each time a check is sent back.
- **Claude's weekly figure moved from 27% to 28% used** and its five-hour figure from 29% to
  37%, with an interactive session on the same plan throughout. Fable did the planning and
  both readings of every check; those runs are short, and most of their cost is the cached
  prompt.
- **The components are still far smaller than the design assumed.** Each request planned one
  component and each was built in under twenty seconds on its first attempt. The design's
  range of 12 to 25 components a week is therefore still not measured. The design document
  has not been edited.

## What is scripted, and what was planted

- **The owner.** The test files the requests, approves and ticks boxes with the owner's token
  and reads nothing. So "three or fewer touches" counts what the factory asked of the owner;
  it does not show that a person would have been satisfied by each brief.
- **The requests are precise.** Each names its interface and the exact rows it wants, so the
  planner had little to decide. All three planners still asked one question each and took a
  default.
- **The two planted checks**, as described above. Everything that then happened to them was
  done by the real models.
- **The request text** is written in the shape GitHub gives a submitted form. The form itself
  only works once it is on `main`.

## Covered by tests and not by a live run

`tests/test_pipeline.py` runs the whole loop on a fixture repository with scripted agents and
the real gate rules. These paths were exercised there only: a revision of the brief after the
owner replies in words; the planner asking questions and waiting; a known gap after two
rewrites; a planner told that no check fails first; a dismissed report; a reply to a decision
that asks for another; an invalid recommendation; the fallback to a plain comment; review-mode
changes; a sync that conflicts or fails; a `problem` tick; parking on a usage limit; and a
credential in a check.

## Limits

- **Changing how a brief is rendered strands open briefs and decisions.** The gate refuses a
  `brief.md` that is not the rendering of its `plan.yaml`, and it always renders with the
  current code. Change `brief.py` only when nothing is waiting at Gate 1 or on a decision, or
  have the daemon render them again.
- **A sync that conflicts stops the request** and asks the owner. The design has a builder
  resolve it.
- **A check that has already been promoted cannot be amended** by a decision; only a staged
  one can.
- **Spot-check boxes are read when the evidence report merges.** A box ticked afterwards is
  not seen.
- **The owner cannot reject at Gate 2 in words.** Closing the pull request stops the request.
- **Overlap between open plans** is left to the planner, which is shown them. Nothing checks
  it.

## Not in phase 3

- **`analysis` and `explore` requests, and `judgement` rows.** The form offers both kinds and
  the daemon declines them with a comment.
- **The `skip_brief` opt-out** for small work. It is not built.
- **A sub-issue per component.** Progress is in `factory daemon status` and on the request.
- **Building the factory's own repository with the factory.** The design asks for this from
  phase 2. This repository has no `repo.yaml` and `main` has no ruleset.
- **Fallbacks on the API credit, services that start at boot and crash recovery** are phase 4,
  as before.
