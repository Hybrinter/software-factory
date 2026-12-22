# Phase 4: unattended operation

> **Finished.** This phase's exit test, scenarios, fixtures and recorded results were removed
> from the tree once it passed. They are at the Git tag `archive/phases-0-5`; where this page names a
> script or result that is not here, look there.

Phase 4 of the build plan (design section 3): the daemon runs as a service, picks up where
it was after being stopped,
runs a nightly stage and posts a weekly report. The exit test is that the daemon is killed
and the machine restarted in the middle of a feature and the work resumes with no duplicate
pull request and nothing lost, and that a week then passes with no manual intervention.

This phase also makes the factory one of its own targets: this repository now has a contract,
and `main` can be put under the same two rulesets as the sandboxes.

| File | What it is |
| --- | --- |
| `install.sh` | Installs the copy of the factory that runs unattended and its status page, as systemd user services |
| `exit_test.py` | Stops the installed daemon at five moments of a real request, one of them a WSL shutdown, and checks what is left |
| `results/` | What the exit test recorded |
| `../../.factory/` | The factory's own contract and the image its checks run in |
| `../../tools/mutate.py` | The mutation check the nightly stage runs |

## What phase 4 added to the factory

### Starting again after a stop

Nothing in the daemon assumes it finishes what it starts. Three rules make that safe.

- **Act, then record, in that order, and act in a way that can be repeated.** Each step first
  does what it does on GitHub in a way that gives the same result when done again: a forced
  push of the same commit, "the open pull request for this branch, or a new one", a gate run.
  Only then does it save its new state, in one SQLite transaction (`Store.atomic`). A daemon
  stopped in between comes back to the same step and repeats it.
- **Look before asking.** Before a step asks the gate about a pull request it reads the pull
  request. If it has already merged, the step records that and moves on. Before a review is
  requested, the daemon looks for a review it already posted on that commit.
- **Messages go through an outbox.** Comments, labels, new issues and closing an issue are not
  sent by the step that causes them. They are written to an `outbox` table in the same
  transaction as the state they report, and sent afterwards. Each comment and issue carries a
  hidden marker. If a send was tried before and its outcome is unknown, the daemon looks for
  the marker on GitHub before sending again. The result is that each message arrives once.

The rest follows from those:

- **Runs that were cut off.** At start the daemon closes every agent run that has no end as
  `interrupted`. An interrupted run is not an attempt. It then removes the containers the
  last daemon started (they carry the label `factory.session=daemon`) and empties its scratch
  directory.
- **The gate's records.** The gate writes its verdict, marked `merging`, before it merges. If
  it is stopped between the merge and the final record, the next look at that pull request
  completes the record from the one written before. The evidence report needs these records.
- **Owner touches** are unique by request, kind and pull request, so recording one twice
  counts once.
- **Unfinished work at a usage limit.** When a builder meets the usage limit, what it had
  written is kept as a commit in the daemon's own clone, and the next session starts from it.
- **One daemon.** `factory daemon run` takes a lock; a second one refuses to start.
- **Errors.** An error in one request's step is recorded as an incident and that request is
  held back, twice as long each time, so the others keep moving. After three in a row the
  owner is told on the request. GitHub or the network being away is not blamed on any
  request: the loop waits and tries again.

### Long check output

When a failed check printed more than 4,000 bytes, a small Gemini model reduces the output to
what failed before it goes to the builder. The end of the raw output is always attached, and is
all the builder gets when Google's window is used up. Reviews wait for that window too.

Until December 2026 both fell back to a monthly API credit that came with the owner's plan. The
results below are from that time.

### Several things at once

`concurrency` in `factory.yaml` is how many pieces of work go at the same time: components that
do not depend on each other, or separate requests. More finishes sooner and uses up the plans'
windows faster. A target taken out of `factory.yaml` keeps its records; its unfinished work
waits, and is reported once at each start.

### The nightly stage

Once a day after `unattended.nightly_hour`, for each target, `factory gate nightly` runs the
checks marked `stage: nightly` on the trunk and on each open feature branch, and audits the
trunk's checks as `factory doctor` does. A check that fails gets one issue labelled
`nightly-failed`, however many nights it fails; the issue is closed with a comment when the
check passes again. Results are also reported on the commit as `factory/nightly`, which no
ruleset requires.

### The weekly report

On the first idle moment of a new week the daemon posts the previous week's report as a
comment on a pinned issue labelled `factory-report`. `factory report` prints it for any week
and `factory report --post` posts the week so far. It is built from the daemon's database and
the gate's records, with no model. Its sections:

| Section | What it answers |
| --- | --- |
| Your attention | Features landed, owner touches for each against the target of three, decisions by cause |
| What merged without you | Components merged on the checks alone and on your review, and why the others waited |
| What got past the checks | Spot-check ticks at Gate 2 and escaped defects |
| Builders | Per model: merged, passed first time, attempts and share of Claude's weekly window per component |
| Quota | Per stage: runs, time, both vendors' weekly windows; hours parked |
| Check health | Per check: runs, failures, time, and "flaky" when one tree gave both results |
| How the factory ran | Daemon starts, runs cut off, errors, outages, and things done by hand |

### Changes the owner makes directly

A pull request into a trunk that is not a finished feature is an owner change. The daemon now
has the gate look at each one when it appears and again when an owner approves it. Unapproved,
the gate only says what is needed. Approved on its current commit, the gate runs the
repository's checks on it and merges it.

`factory propose --target T --branch B` opens such a pull request from a branch you pushed.
The factory's agent App pushes a copy and opens the pull request, which is what lets you
approve it: GitHub does not let an author approve their own pull request, and a trunk's
ruleset does not count the approval of whoever pushed last.

## The factory as its own target

`factory.yaml` has a third target, `factory`: trunk `main`, feature branches `feature/<slug>`,
working branches `work/<slug>/...`. A request filed with Target `factory` is planned, built
and accepted like any other.

### The contract: `.factory/repo.yaml`

| Check | Kind | When | What it runs |
| --- | --- | --- | --- |
| `lint` | static | every change | `ruff` on `src`, `tests`, `ops` and `tools` |
| `tests` | test | every change | The test suite, including a spread of the stop-and-restart cases |
| `props` | property | every change | Hypothesis tests in `tests/properties/`, seeded by the gate |
| `crash` | test | nightly | Every stop-and-restart case: a stop at each boundary of three whole requests, and pairs of stops |
| `mutation` | mutation | nightly | `tools/mutate.py` on the path matcher, the tree builder and the credential scan |

What merges without the owner is decided by path, first match first:

| Paths | Needs | Why |
| --- | --- | --- |
| The gate and everything it loads, the check runner, the agent sandbox and proxy, credentials, the GitHub client, rulesets, `config.py`, `cli.py` | owner | A mistake here weakens every other rule |
| `daemon.py`, `store.py`, `upkeep.py` | static, test, property | What unattended running rests on; `props` exercises them |
| The rest of `src/factory/` | static, test | It can propose but not merge; the gate judges what it proposes |
| `tests/` | static, test | New tests only; an existing test changes only if the brief lists it |
| `docs/`, `README.md` | static | |

`tests/test_selfhost.py` works out which modules the gate loads and fails if any of them is
not in the first row, so the list cannot fall behind the code.

Protected, so no builder can change them at all: `pyproject.toml` and `uv.lock` (the check
image is built from them), `factory.yaml`, `ops/`, `tools/`, `docs/council/`, any
`conftest.py`, and what is always protected (`.factory/`, `.github/`, `CODEOWNERS`, `specs/`,
agent configuration files).

### The added checks

- **Stop-and-restart tests** (`tests/test_recovery.py`). A fuse counts every place the daemon
  changes something outside its memory: each call to GitHub, push, gate run, agent run,
  database commit and draft save, before and after. A test runs a whole request, stops the
  daemon dead at one boundary, starts a new daemon on what is left and lets it finish. The end
  must equal the end of a run that was never stopped: the same trunk tree, pull requests,
  comments, reviews, labels, issues, owner touches and attempt counts. Three scenarios are
  swept: a plain feature, a wrong check that becomes a decision, and a trunk that moves.
- **Property tests** (`tests/properties/`). The path matcher is compared with a second
  implementation of the documented dialect. The tree builder's admission rule is tested for
  never letting an unapproved change reach a file that defines checks or configures agents,
  whatever a component claims. The credential scan must find a credential anywhere, in base64
  of anything longer, in hex and reversed. The outbox must deliver every message once and in
  order under any mix of lost replies and stops. A database step that stops part way must
  save nothing.
- **Mutation check** (`tools/mutate.py`). Changes one comparison, `and`/`or`, `not`, boolean
  or small integer at a time and requires that the tests fail.
- **Contract tests** (`tests/test_selfhost.py`), as above.

### The ruleset for `main`

`factory rulesets --target factory` creates `factory-trunk` on `main` and `factory-feature` on
`feature/**`. They are the rulesets the sandboxes have had since phase 0:

| Rule | `main` | `feature/**` |
| --- | --- | --- |
| Changes only by pull request | yes | yes |
| Required check `factory/gate`, accepted only from the gate App, branch up to date | yes | yes |
| A code owner's approval, on the last commit, not by whoever pushed it | yes | no |
| No deletion, no force push, no bypass for anyone | yes | yes |

`CODEOWNERS` names the owner for every path.

It is applied, so:

- Nothing reaches `main` unless the daemon is running, because only the gate can report the
  required check. If the factory is broken, disable `factory-trunk` in the repository's
  settings, fix it, and enable it again.
- You change `main` by pushing a branch and running `factory propose --target factory
  --branch <branch>`, then approving the pull request it prints.
- Merged code does not run until you install it. See below.

## Installing and running

Inside WSL:

```sh
bash ops/phase4/install.sh              # origin/main; or pass a branch, tag or commit
systemctl --user status factory-daemon
journalctl --user -u factory-daemon -f
```

The script keeps a clone at `~/.local/share/software-factory/app` checked out at the commit
asked for, with its own virtual environment, and writes `factory-daemon.service` with
`Restart=always`. Lingering was enabled in phase 0, so the service starts when WSL does, and
the scheduled task from phase 0 starts WSL when Windows does.

It also keeps the daemon's own copies of `claude` and `agy` in
`~/.local/share/software-factory/tools`, at the versions named at the top of the script. Both
tools replace themselves with a newer version when somebody runs them by hand, and the daemon
must not change with them. To move to a newer one, try it, change its number in the script
and run the script again.

**The daemon never updates the installed copy.** Code that merges to `main`, including code
the factory wrote and merged on the checks alone, starts running with the factory's
credentials only when you run `install.sh` again. The script prints the commits and files
that change before it switches.

### The status page

`install.sh` also starts `factory-page.service`, which serves <http://localhost:4180> to this
machine: what is running now, what waits for you, and the pipeline of each open request and of
the last five to finish. Windows reaches it under the same address. It changes nothing.

- `src/factory/live.py` is the daemon's side. The daemon writes a heartbeat, its work in hand
  and the checks of a gate run to `live/` in its state directory. An error there is ignored.
- `src/factory/status.py` reads those files, the database, the gate's records, the plans in the
  daemon's clone and the logs of running Claude agents, and asks GitHub nothing. Gemini agents
  write their log at the end, so their steps cannot be shown.
- "Silent" means the daemon's loop has not turned for three minutes. It says nothing about
  one slow run: those happen beside the loop.
- To use another port, run the script with `FACTORY_PAGE_PORT` set. The page answers only under
  `localhost` or an address; `factory page --allow-host NAME` adds a name.

From the installed copy (`cd ~/.local/share/software-factory/app`):

```sh
../venv/bin/factory page                 # the status page, when its service is not running
../venv/bin/factory daemon status       # requests, components, decisions, unsent messages, incidents
../venv/bin/factory report              # this week so far
../venv/bin/factory gate nightly --target factory
../venv/bin/factory propose --target factory --branch my-change
```

## Running the tests

Inside WSL, from the repository root:

```sh
export UV_PROJECT_ENVIRONMENT=~/.cache/software-factory/venv
uv run pytest                                              # 446 tests, about four minutes
FACTORY_CRASH_SWEEP=full uv run pytest tests/test_recovery.py   # every boundary, about fifteen minutes
uv run factory doctor --path .                             # the checks in their container, and what they cover
GH_OWNER_TOKEN=... uv run python ops/phase4/exit_test.py --stamp <stamp> file run verify condense
```

`exit_test.py` needs the service from `install.sh` to be running. Its `run` stage exits with
status 3 when WSL is to be shut down from Windows (`wsl.exe --shutdown`); start WSL again and
give the same stamp.

## Result on 2026-12-17

The record is `results/1217-p4a.json`, with the script's output in `results/1217-p4a.log`.

| Exit test requirement | Result |
| --- | --- |
| The daemon is killed mid-feature; work resumes with no duplicate pull request and nothing lost | Stopped five times during one real request, which landed with the usual two owner touches. All 17 checks of what was left passed |
| Windows rebooted mid-feature | **Partly.** WSL was shut down from Windows in the middle of a build and started again by the boot task; the daemon came back by itself and carried on. Windows itself was not restarted |
| One week runs with no manual intervention | **Not yet.** The service has been running since 2026-12-17. The weekly report counts starts, errors and things done by hand, so the first full week's report is the result |

The request was #66, "Add the composite midpoint rule", on `quadlab`: brief #67, component #68,
evidence report #69. Each was opened once by the agent App and merged by the gate App.

### The stops

| | Time | What was running | How it was stopped | What the next start did |
| --- | --- | --- | --- | --- |
| 1 | 01:04:06 | The planner (Fable), 25 s in | SIGKILL to the service and everything it had started | Closed the run as cut off, cleared 2 left-overs, planned again in 25 s |
| 2 | 01:05:26 | The acceptance author (Gemini Carbon), 26 s in | SIGKILL | Closed the run, cleared 3 left-overs, had the checks written again |
| 3 | 01:10:42 | A builder (Sonnet), 6 s in | Frozen with SIGSTOP; WSL shut down from Windows at 01:12:20 | WSL was started by the boot task at 01:12:34. systemd started the daemon 4 s later. It closed the run, built again in 10 s and opened #68 |
| 4 | 01:13:10 | The gate, running the component's checks | SIGKILL | Asked the gate again; the checks passed |
| 5 | 01:13:52 | The reviewer (Sonnet on the API credit), 7 s in | SIGKILL | Closed the run and started the review again, which could not reach the API (see below) |
| 6 | 01:20:30 | That review, stuck for six minutes | `install.sh`, installing the fix | Closed the run, removed the proxies, reviewed in 6 s; the gate merged #68 |

systemd restarted the daemon 20 seconds after each SIGKILL. Stop 6 was not planned.

The builder is frozen before the shutdown because a build of this size takes ten seconds and
the shutdown is given by hand from Windows. Frozen, the daemon is in the middle of the build
when WSL goes down, however long that takes.

### What was checked afterwards

- **Nothing twice.** One pull request for each of the three branches, each merged. Three
  comments by the factory on the request and its pull requests, none repeated and no marker
  seen twice. One review on #68, on the commit that merged. Nothing left in the outbox.
- **Nothing lost.** The request is closed and `src/quadlab/midpoint.py` is on `sandbox/main`.
  The owner's touches are `gate1` and `gate2`, as for a run with no stops. The gate has a
  merge record for each of the three pull requests, which the evidence report was built from.
- **A run that was cut off cost no attempt.** Five agent runs were cut off (one plan, one
  acceptance, one build, two reviews). The component merged on attempt 1 of 3.
- **Nothing left behind.** No working branch, and no container from a stopped daemon.
- **The review fell back to the API credit.** Google's queue was parked in the daemon's records
  before the review. Sonnet reviewed on the credit for $0.021 and the review on #68 begins
  "Same-vendor review".

### What went wrong

- **After a stop, agents could not reach their vendor.** This is the one fault the live test
  found that the tests had not. Killing the service with everything it had started also killed
  the process that keeps the proxy's container and reads its log (`conmon`). Podman still
  showed the proxy as running. The proxy accepted each connection and then failed writing its
  log line, so the Claude CLI retried for six minutes. Before the shutdown this could not
  happen, because the proxies had been started hours earlier from a terminal and were not the
  service's children. Fixed in two places: the proxy no longer depends on its log being read,
  and a daemon removes the proxies when it starts, so the next agent run starts new ones. The
  fix was installed during the run, which is stop 6.
- **The first thresholds were too long.** The script was to stop the daemon 60 s into a build;
  builds here take 10 s. It was restarted after stop 1 with shorter thresholds and the freeze
  described above.
- **The first install said it was an update.** Fixed in `install.sh`.
- **A test needed `podman`, which the checks' container does not have.** `tests` passed on
  the host and failed in the container, on the last audit before the pull request was to be
  approved. The test now stands in for the one command it had left real.
- **Stopping the service took 30 seconds and ended as a failure**, seen after the run when the
  final revision was installed. A proxy's container does not end on the stop signal, so
  systemd waited out its timeout and killed it. The unit now removes the proxies when the
  daemon stops. Tried on a throwaway unit with a container of the same kind: 30 s and
  `timeout` without the line, 1 s and `success` with it.

### What the new tests found before the live run

- **A working branch was left behind** when the daemon was stopped just after a merge, in
  three places. The branch is now deleted before the merge is recorded, so a stop in between
  comes back to the deletion.
- **The note for the next session was dropped** when unfinished work was kept at a usage limit.
- **A draft could be half written** if the daemon stopped during the save. It is now written
  beside and moved into place.
- **Nothing failed when `matches_any` was made to ignore case by default**, found by the
  mutation check. A test now pins the default for each way of asking.
- The full sweep also showed the stand-in GitHub adding a label twice where GitHub would not.
  The stand-in was wrong.

After those fixes the full sweep passes: a stop at each of 186, 300 and 202 boundaries of the
three scenarios, and 138 pairs of stops.

### Quota for the request

| Stage | Model | Runs that finished | Run time | Cost at API prices | Runs cut off |
| --- | --- | --- | --- | --- | --- |
| Plan | Fable | 1 | 25 s | $0.34 | 1 |
| Acceptance | Gemini 4 Carbon | 1 | 240 s | not priced | 1 |
| Back-translation | Fable | 1 | 5 s | $0.39 | |
| Comparison | Fable | 1 | 3 s | $0.38 | |
| Build | Sonnet | 1 | 10 s | $0.04 | 1 |
| Review | Sonnet on the API credit | 1 | 6 s | $0.021, charged to the credit | 2 |
| Condensing (probe) | Haiku on the API credit | 1 | 4 s | $0.0008, charged | |

A run that is cut off reports nothing, so what the five cut-off runs used is not in these
figures or in the daemon's count against `monthly_usd`. The credit's own dashboard is the
figure to trust; the daemon's count is a lower bound.

## Other things run live

- **An owner change.** A one-line change to `docs/notes.md` on `sandbox/main` was opened with
  `factory propose` as #70 by the agent App. The daemon had the gate look at it within a
  minute (`factory/gate`: action required). It was approved with the owner's token; 30 seconds
  later the gate had run the checks and merged it, and the daemon had removed the branch.
- **Condensing.** 400 lines of check output with one failure went through the daemon's own
  code to Haiku on the credit and came back as the one failing test with its message.
- **The checks in their container.** `factory doctor` on this branch built the image and ran
  `lint`, `tests` and `props` in it, and `tests` and `props` again with the code they cover
  deleted. The whole audit took five minutes.
- **The factory's nightly stage.** `factory gate nightly --target factory --ref phase-4` ran
  both nightly checks in the container on commit `7b75ade`: `crash` passed in 18 min 51 s and
  `mutation` in 5 min 1 s.
- **The daemon's own nightly stage.** At 02:00:47, with nobody asking, the installed daemon
  ran the stage for all three targets in ten seconds. The two sandboxes have no nightly
  checks, so for them it was the audit of their trunk's checks, which found nothing and opened
  no issue. `main` has no contract until this phase merges, so `factory` had nothing to run.
- **The weekly report.** `factory report --post` opened issue #71 as the agent App, labelled
  and pinned it, and posted the week so far as its one comment. Reading it showed the three
  reviews of the exit test counted where one was given, the other two having been cut off;
  that is fixed and tested.

## What was scripted

- **The owner.** The script filed the request and approved the brief and the evidence report
  with the owner's token, as soon as each appeared. Nobody read them.
- **Google's usage limit.** The script wrote the parked queue into the daemon's records so
  that the review would fall back. Google's limit was not really reached, and no vendor's
  limit has been reached in any live run so far: parking on a real limit, and keeping a
  builder's unfinished work at one, are covered only by tests.
- **The restart.** `wsl.exe --shutdown` stops everything the factory runs in and the phase 0
  boot task starts it again, which is the part of a Windows restart the factory can see.
  Windows itself was not restarted in this phase; phase 0 did that once for the boot task.
- **The stops were chosen**, not random: one in each kind of work. The stop-and-restart tests
  are what cover every other moment.

## Covered by tests and not by a live run

- A stop between two particular calls. The live test stops the daemon during the long work
  (an agent run, a check run), which is where a real stop is most likely to land. The
  boundaries between calls are covered by `tests/test_recovery.py` on the stand-in GitHub.
- A stop between the gate's merge and its final record.
- The credit running out, and the monthly limit.
- A step that keeps failing, and telling the owner after three.
- A nightly check that fails, its issue, and the issue closing when the check passes.
- GitHub or the network being away.
- A request with Target `factory`. The contract, the image and the checks were run live; no
  feature has been built on this repository by the factory yet.

## Limits

- **The week has not run.** The loop has been left running. Whether it needs anyone is what
  the first weekly report says.
- **Upkeep waits for a quiet moment.** The nightly stage, the weekly report and changes you
  make yourself are taken up only when no request can move.
- **A message that cannot be sent is given up after 20 tries** and recorded as an incident.
  The state it reported is still saved.
- **A stop during a merge is settled from the gate's records.** If the records file is lost as
  well, the merge is still on GitHub and the daemon still moves on, but that pull request is
  missing from the evidence report.
- **The database is the daemon's memory.** Losing it mid-request leaves the request's branches
  and pull requests on GitHub with nothing driving them. It is not rebuilt from GitHub.
- **The mutation check covers three modules**, the ones whose mistakes would be silent. The
  survivors it reports are changes that cannot alter behaviour, and they were read once, by
  the agent that built this phase.
- **The agent that built this phase wrote the tests and the code they test.** The live run and
  the mutation check are the two results here that do not rest on that.

## Not in phase 4

- The gate still runs as the daemon's Linux user. The design gives the gate its own user, so
  that the daemon cannot read the gate App's key. That is not built.
- Updating the installed copy automatically, by design.
- Type checking as a check on this repository.
