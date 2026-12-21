# Phase 5: science and reuse

> **Finished.** This phase's exit test, scenarios, fixtures and recorded results were removed
> from the tree once it passed. They are at the Git tag `archive/phases-0-5`; where this page names a
> script or result that is not here, look there.

Phase 5 of the build plan (design section 3), the last one: analysis and explore requests,
data kept outside git, the seed a run can be repeated with, the report rebuild, the audit
profile, and bringing a new repository into the factory. The exit test has two halves. An
analysis request yields a report whose numbers regenerate within tolerance in the clean
container. A third repository is onboarded in under an hour of the owner's time.

| File | What it is |
| --- | --- |
| `exit_test.py` | Onboards a third repository with `factory init`, then runs an analysis request and an explore request on it through the installed daemon |
| `results/` | What the exit test recorded |
| `../sandbox/statlab/` | The third repository: a small statistics package with a report, and no contract |
| `../sandbox/statlab-data/` | Its reference readings, which stay out of its git history, and the script that made them |

## What phase 5 added to the factory

### Data kept outside git

A contract can name directories of large inputs:

```yaml
environment:
  data:
    - {path: data/reference/, sha256: 9f2c...}
```

The files are not in the repository. They live on the factory's machine under the target's
data directory, at the same relative path: `~/.local/share/software-factory/data/<target>/`
unless `factory.yaml` gives the target a `data:` path. The hash covers every file's path and
content. `factory data hash <dir>` prints it, and `factory data check --target T` compares
this machine's copy with the trunk's contract.

- Every check, and the report's build, gets each directory mounted read-only at its path
  under `/work`. Agents that plan, write checks, build, explore or onboard get the same
  read-only mounts.
- Before anything runs, the runner hashes the directory. If it is not what the contract
  states, nothing runs and the reason says so. The hash is remembered for a directory
  whose file names, sizes and times have not changed; `factory doctor` and the nightly
  stage always hash in full.
- The paths are protected: no change may add a file at or under a data path, so a builder
  cannot shadow the data with its own.

### The seed

`seed_env` was already drawn anew by the gate for every run and recorded with the verdict.
What is new is the way back: `factory gate check --target T --ref <branch or commit>
--check <id> --seed <seed>` runs one check, or the report's rebuild with `--check report`,
on one commit in the same image with the seed you give. A failure the gate recorded can be
run again exactly.

### The report rebuild

```yaml
report: {build: "make report", output: reports/, rtol: 1e-9}
```

`build` is a command and `output` a directory it writes. The committed copy of `output`
must be what the command writes. The gate checks that as follows.

1. It exports the commit, deletes `output` from the export, and runs `build` in the clean
   container: no network, data mounted read-only, a new seed.
2. It compares what was written with what was committed. The set of files must be the
   same. In text files, everything that is not a number must be identical, and each number
   must agree within `rtol` (relative, default 1e-9) or `atol` (absolute, default 0).
   Files that are not text are listed as not compared.
3. A difference fails the change, and the message says where: the file, the line, the
   committed number and the one the build gives. A builder gets that message as it gets any
   failed check's output.

It runs on a component pull request that touches `output`, on every acceptance of an
analysis, on an owner's change that touches `output`, and nightly on a trunk that holds a
report. Generated files do not count towards a component's size limit.

**What this shows and what it does not.** It shows that the numbers in the committed report
are the ones the code computes from the data, on any seed. A number typed into the report
by hand fails. It does not show that the code computes the right thing, and it cannot see
a number that is typed into the report's *source* (a constant in the code that writes the
report): that comes out the same every time. The reviewer's instructions name this case,
and the conclusions are the owner's to judge.

### Analysis requests

An `analysis` is planned and built like a feature, with these differences.

- The plan has `judgements`: the conclusions the report will reach, which no check can
  judge. There must be at least one. The repository's contract must say how a report is
  built, and one component must write into the report's `output`.
- The brief lists the judgements under "The report, and what only you can judge" and says
  that approving it approves the questions, not the answers.
- Supporting code is built from components with acceptance rows as usual.
- The evidence report at Gate 2 says how the report was rebuilt and compared, then quotes
  the report's text in full (up to 24,000 characters), then lists the judgements as rows
  judged by "you". An analysis never lands without the owner.

### Explore requests

An `explore` has no brief, no contract of its own and no gate. One agent works in a copy of
the trunk with the data mounted. Its working tree is pushed as `<work prefix><slug>/explore`,
a scratch branch that no pull request is opened for. The daemon then comments on the request
with the findings and a proposed follow-up request (kind, title and text, ready to file),
and closes it. The owner is not asked for anything. A scratch tree over 20 MB, or one in
which the credential scan finds something, is not pushed; the findings still arrive.

The weekly report counts explorations apart from built requests.

### The audit profile

With `audit_profile: traceability` in a contract, the gate keeps an archive entry for every
decision it reaches on that repository, under
`~/.local/state/software-factory/audit/<target>/<feature or trunk>/<kind>-<pr>-<commit>/`:

- `manifest.json`: the pull request, the commit, the decision and its reasons, the image
  (tag, id, digest and the hash of the Containerfile it was built from), tool versions
  (podman, git, Python, the factory's revision), the seed, the data directories' hashes,
  the rows, the report's rebuild, and the hash of every other file in the entry.
- `verdict.md`: what the gate reported on the commit.
- `evidence.md`: the evidence report, for an acceptance.
- `logs/`: the full output of every check, passes included.

The entry is written before the merge and completed after it. `factory audit --target T`
lists the entries and checks each against its own hashes. The evidence report gains a
"Traceability" section that says where its entry is.

These are plain files on the factory's machine. Nothing signs them, so they show what was
recorded, to someone who trusts the machine.

### Bringing a repository in

`factory init --target T` does what design section 2.8 describes, for a target already
listed in `factory.yaml`:

1. It checks that both GitHub Apps can see the repository, and says where to install them
   if not. It does not install them: that takes the owner's browser.
2. With `GH_OWNER_TOKEN` set, it puts the target's two rulesets in place.
3. One agent reads the repository (build files, CI, README, test layout; the data
   directories on this machine, with their hashes, are named to it and mounted) and writes
   `.factory/repo.yaml`, `.factory/Containerfile` and `CODEOWNERS`. Anything else it
   changes is dropped.
4. The factory does not take the agent's word. It validates the contract, checks that the
   approvers are the target's owners, builds the image, runs every check in it, deletes
   the files each check claims to cover and runs it again, hashes the data and rebuilds
   the report. What fails goes back to the agent, for up to three rounds.
5. The result is scanned for credentials and opened as a pull request with what
   `factory doctor` said about it, what the agent wants the owner to check, and what to do
   next.

The owner reads the contract and approves the pull request. The gate then runs the
contract's checks on that commit and merges it. `factory doctor --target T` then says which
paths merge without review.

To correct the proposal, the owner commits to its branch (the pencil in the browser will
do) and runs `factory propose --target T --branch <that branch>`. A trunk's ruleset does
not count the approval of whoever pushed last, and GitHub goes by the last push that
changed the diff. So the factory pushes the same commits to a new branch, opens them as a
new pull request with the old description, and closes the old one. The owner approves the
new one.

`factory init` works in its own clone and scratch directory and labels its containers
apart, so it can run beside the daemon. `factory init --owner LOGIN --path DIR` still
writes the plain template, with no agent.

### What leaves the machine

Nothing the factory sends to GitHub names the home directory of the account it runs as:
every path under it is written with `~`. This was added after the first live run, which
printed the archive's full path in an evidence report (see below).

## The exit test

`exit_test.py` was run on 17 December 2026 against the installed service. The record is
`results/1217-a.json`, at the tag `archive/phases-0-5`. The pull requests and issues named below are
in this repository.

### A third repository is onboarded

`statlab` was pushed as the first commit of `sandbox-st/main`: 14 files, a Makefile, a
README, pinned tools, unit and property tests, a committed report, and no `.factory/` and
no `CODEOWNERS`. Its reference readings (2 files, 3 KB) were put in the target's data
directory on this machine.

| Step | What happened | Time |
| --- | --- | --- |
| `factory init --target statlab` | Both rulesets created. One round of the agent (Claude Fable, 94 s). The factory built the image, ran the three checks, deleted what each covers and ran them again, hashed the data and rebuilt the report: healthy on the first round. Opened as #73 | 2.6 min |
| The owner corrects it | One line added to the contract in the browser's stead (`audit_profile: traceability`), then `factory propose`, which reopened it as #74 | seconds |
| The owner approves #74 | The gate ran the proposed contract's checks on that commit (lint, tests, props) and merged it | 43 s |
| `factory doctor --target statlab` | Data as stated, three checks healthy, the report rebuilds, and which paths merge without review | 20 to 36 s |

What the agent proposed, unchanged apart from the owner's one line: the Makefile's three
commands as `static`, `test` and `property` checks with what each covers; the data
directory with the hash of this machine's copy; `seed_env: STATLAB_SEED`, which the
Makefile already passes to Hypothesis; `report: {build: "python -m statlab.report",
output: reports/}`; a Containerfile on a pinned Python image that installs the pinned
tools; eleven patterns a change may not add; and automerge rules under which only
`describe.py`, the one module with property tests, merges without the owner. It listed
twelve things for the owner to check, among them that it could not pin the base image by
digest without a network.

The owner's part was: list the target in `factory.yaml`, put the data in place, run one
command, read one pull request (a 52-line contract and a 20-line Containerfile), change a
line, run a second command, approve. The machine's part took under five minutes.

**What this does not show.** No person was timed. The owner was this script with the
owner's token, so "under an hour of the owner's time" rests on the list above being short,
not on a measurement. `statlab` is a branch of this repository, where both Apps were
already installed: `factory init` checked that and would have printed where to install
them, but installing an App on a separate repository was not exercised. The repository is
small and in Python, like the first sandbox.

**Found on the way.** The first version of `factory propose` for a corrected proposal added
an empty commit by the App on top of the owner's. The gate went green on #73 and GitHub
refused the merge: "New changes require approval from someone other than [the owner]
because they were the last pusher". An empty commit is not a push that counts. It was
changed to what is described above and #74 merged. The first proposal's description also
listed 29 empty files that Claude Code's sandbox leaves in a working directory as if the
agent had changed them; they are removed now, as they already were for builders.

### An analysis yields a report whose numbers regenerate

Request #75 asked whether the readings drift: a least-squares slope, a 95% bootstrap
interval with a fixed seed stated in the report, standard library only.

- **Plan and brief (#76).** Two components, eight acceptance rows on synthetic data with
  known answers, and three judgements: whether the readings drift, whether the drift over
  365 days passes 0.5 V, and whether a straight line from 240 days is a sound basis for 365.
  The planner said in the brief what the analysis would not settle.
- **Building.** Both components passed every check and the reviewer on the first attempt.
  Neither merged alone, because the onboarded contract keeps new files under `src/` and
  everything under `reports/` for the owner. The factory asked for a review of each
  (#77, #78), as review mode does. On #78 the gate rebuilt the report before anyone was
  asked.
- **Gate 2 (#79).** The evidence report lists the eight rows with what was measured, then
  the three judgements as "judged by you", then: "The gate deleted `reports/`, ran
  `python -m statlab.report` in the clean container with no network and the seed
  `147298037`, and compared what it wrote with the committed copy: 2 text file(s) and 64
  number(s), every number within 1e-09 relative (largest relative difference 0)", then the
  report in full.
- **The numbers regenerate.** After it landed, `factory gate check --check report` rebuilt
  it twice more in new containers with seeds 20261217 and 7, and the nightly stage once
  more: the same each time.
- **They are the right numbers, as far as a second fit can tell.** The exit test fits the
  line itself from the data: 0.003038889 V/day and 1.109194 V over 365 days. The report
  quotes both. (The data were generated with a drift of 0.003 V/day.)
- **A typed number is refused.** The exit test changed one digit of the committed report by
  hand (`3.038889e-03` to `3.038880e-03`), proposed it and approved it as the owner (#80).
  The gate failed it: "`reports/drift.md`, line 7: committed 3.038880e-03, the build gives
  3.038889e-03 (relative difference 2.96e-06)".
- **Other data is refused.** With one reading changed in a copy of the data directory,
  `factory gate check` ran nothing: the directory "does not hold what the contract states".

From filing to landing took 62 minutes, 43 of them agents: the acceptance author, a Gemini
model, took 27 minutes for eight checks after a first try that ended in a denied shell
command, which the daemon detected and ran again. The owner was needed four times: the
brief, the two reviews the contract asks for, and the report.

**What this does not show.**

- The owner's judgement. The script approved at each point. The two component diffs and
  the report were read by the assistant running the test, not by the owner. J1 to J3 are
  still the owner's to judge.
- A tolerance at work. This report is deterministic, so every rebuild was identical and
  the largest difference was 0. Numbers that differ within tolerance, and outside it, are
  covered by the unit and property tests of the comparison only.
- A notebook or a Quarto document. The report is Markdown written by a Python module.
  Notebook files carry execution counts and metadata that would need to be left out of
  the comparison; that is not built.
- A seed that matters. statlab's bootstrap uses a seed fixed in the code and printed in
  the report, so a new `STATLAB_SEED` on each rebuild shows only that the report does not
  depend on it. The property tests do take the gate's seed.
- Large data. The directory here is 3 KB.

### An explore request

Request #81 asked whether a robust slope would change the answer. One Claude Opus run of
75 seconds answered on the issue: the Theil-Sen slope is 3.039542e-03 V/day against
3.038889e-03, the decision does not change, and how many bad days it would take to change
it. Its script and results are on the scratch branch
`sandbox-st/work/would-a-robust-slope-change-81/explore` (three files). It proposed no
follow-up and said why. No pull request was opened, the trunk did not move, the owner was
asked for nothing, and the weekly report counts it apart: "1 exploration(s) were answered
on their requests".

### The audit archive

`factory audit --target statlab` lists seven entries, each intact against its own hashes:
the contract (#73 and #74), the brief, the two components, the acceptance and the refused
hand edit. The acceptance's entry holds the image's id and digest, the versions of the
factory, Python, git and Podman, the seed, the data's hash, the full output of all four
checks, the gate's verdict and the evidence report.

### Reading the record

The record has four lines marked as failed. None is a failure of the factory.

- "before the owner's approval the gate holds the proposal", twice: the script read the
  `factory/gate` check on the commit, which an earlier evaluation of the same commit had
  already left green. It now reads the gate's record for the pull request.
- "`factory data check` finds the data as stated", once: the name `github.com` did not
  resolve inside WSL for a few seconds. The same stage run again passed. The daemon met
  the same gaps during the run, waited and carried on.
- "the run needs a decision this script does not take": the first review request, before
  the script was taught to stop and ask for `--reviewed`.

### What else ran

- The factory's own tests, the full stop-and-restart sweep (which now covers an
  exploration) and the mutation check (89% with the report comparison added; 80% is
  asked for) pass. `factory doctor` passes on this repository in its own container.
- **A path was published and taken back.** The first evidence report with a
  "Traceability" section, and the audit text in the two contract proposals, printed the
  archive's and the data's full paths, which contain the name of the account the factory
  runs as. The three descriptions (#73, #74, #79) were edited and the rule under "What
  leaves the machine" was added with a test. GitHub keeps earlier versions of an edited
  description; only the owner can delete those, from the "edited" menu on each.

## What is not built

- `factory init` does not install the GitHub Apps. It says where to.
- A number typed into a report's source is not detected; the reviewer is told to look.
- Notebooks and Quarto documents have no special handling in the comparison.
- The audit archive is not signed and lives only on the factory's machine.
- A report's figures and other files that are not text are rebuilt and listed, not compared.
