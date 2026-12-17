# Phase 5: science and reuse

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
contract's checks on that commit and merges it. To correct the proposal, the owner commits
to its branch and runs `factory propose --target T --branch <that branch>`: a trunk's
ruleset does not count the approval of whoever pushed last, so the factory adds an empty
commit of its own on top. `factory doctor --target T` then says which paths merge without
review.

`factory init --owner LOGIN --path DIR` still writes the plain template, with no agent.
