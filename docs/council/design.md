# Software factory: the merged design

Date: 2026-12-16. Written by Claude Fable 5.2 for the design council (Claude Fable 5.2 and Gemini
4 Neon), merging both designers' work after three rounds, and revised after Gemini's round 5
review. "Verified" means a designer read the primary source on this date. "Inferred" means
reasoning from it. Sources are in section 7.

## 1. Summary

**The loop, from idea to merged feature.**

1. You file a GitHub issue: what you want, why, and any constraints. A few sentences are enough.
2. Within about an hour, agents open a pull request holding a two-page **brief**. Its core is an
   **acceptance table**: one row for each thing that will be true when the work is done, with
   numbers.
3. You approve the brief, or comment and it is revised. This is **Gate 1**.
4. Agents build the feature as **components** of a few hundred lines each, as few as will hold it. A component merges
   into the feature's branch with no human review when the **gate**, a deterministic program on
   your PC, confirms that your repository's own checks pass on it, unmodified.
5. If something you approved has to change (a tolerance cannot be met, a check is wrong), you get
   a **decision**: options, a recommendation, one approval. If you want something different
   yourself, comment on the request (2.3.3).
6. You accept the finished feature from an **evidence report** that shows the measured number
   beside each acceptance row. This is **Gate 2**. The feature then lands on `main`.

That is two touches per feature, three when a decision arises, and no diff to read.

**The five choices that shape it most.**

1. **The repository owns verification.** Each repository declares its checks in one file,
   `.factory/repo.yaml`. The factory names no language. It runs those checks untampered and
   refuses to auto-merge where they do not reach.
2. **You approve outcomes, not code.** A model from the other vendor than the builder turns each
   acceptance row into an executable check, which must fail before the component and pass after.
3. **A program decides merges, not a model.** The gate builds the tree it checks from the trusted
   branch, so a tampered check file cannot be tested or merged by accident. Agents hold no
   GitHub credential. A second model reviews each component but can only block.
4. **Auto-merge is earned path by path.** A path merges without you only where the repository's
   declared checks cover it. Elsewhere the same work is built and waits for your review.
5. **Subscriptions only.** The factory runs on Claude Max and Google AI Pro with no paid
   fallback. Expect 12 to 25 merged components a week; only the low end is promised until it is
   measured. When a usage window runs out, the factory waits.

## 2. The design

### 2.1 Intake

**Can a simple description be enough?** It is enough to start, and enough that you never write a
spec. It is not enough to skip one approval. A repository's checks can show that nothing existing
broke; they cannot know what the new thing should do. The least you must provide is the request
and one approval of a table that says what "done" means.

| Step | GitHub object | Written by | Approved by |
| --- | --- | --- | --- |
| Request | Issue from a form: `What`, `Why`, `Constraints`, `Kind` | Owner | nobody |
| Brief | PR into a new `feature/<slug>` branch: `specs/<slug>/brief.md`, `plan.yaml`, `acceptance/` | Planner and acceptance author | **Owner**, as an approving review |
| Components | Sub-issues of the request, one PR each into `feature/<slug>` | Builders | **Gate**, automatically |
| Decision | Comment labelled `decision-needed`, linking a small PR for the recommended option | Planner | **Owner** |
| Acceptance | PR from `feature/<slug>` to `main`; its body is the evidence report | Factory | **Owner** |

**Five kinds of request.**

| Kind | For | What differs |
| --- | --- | --- |
| `feature` | New or changed behaviour. A bug fix is a one-component feature whose check reproduces the bug | Nothing; the default loop |
| `analysis` | A report or study | Delivers a report as well as code (2.5.2); always waits for you |
| `refactor` | Restructuring with no change in behaviour | Has no new check to pass, so its rule differs (2.3.2) |
| `explore` | "Is method X worth it?" | No contract. One agent works on a scratch branch that never merges and replies with findings and a proposed follow-up request |
| `staged` | Work too large for one brief | You approve a design, and then a short brief for each stage (2.1.1) |

**Example.** You file: *"Add an implicit time integrator to the heat solver so we can take much
larger steps. Keep the explicit one. Results must match on the benchmark cases."* The brief asks
two questions with defaults (second-order BDF2; "match" means 1e-6 relative) and lists four
components and five acceptance rows, among them "observed temporal order at least 1.9". You
tighten one tolerance and approve. Overnight three components merge. The fourth raises the
decision quoted in 2.5.2, and you approve the recommended option. The acceptance PR arrives with
the measured order and error beside each row. Three touches.

**Several engineers.** Only the owner for now. Model credentials are looked up per requester, so
a second engineer joins on their own subscriptions. Before writing a brief the planner compares
the request's likely paths with every open `plan.yaml`. Disjoint features run in parallel. On
overlap it posts a `decision-needed` on both requests: run in sequence, merge them, or split out
the shared part.

#### 2.1.1 Staged requests

A brief for very large work is one nobody reads, and a plan made on the first day is wrong by the
fifth. So large work is designed once and planned in stages, each from what the last one taught.

1. **The design.** The planner writes what will exist, the contracts the stages share, the
   decisions behind them and the risks, and two to twelve stages. Each stage fits one ordinary
   brief, lands by itself, leaves the trunk working, and has an exit a check can judge and, if
   there is something to see, a way for you to try it. Questions and a council work as in 2.2.
2. **You approve it once**, as a pull request that adds `specs/<slug>/design.md` to the trunk. It
   opens with a card: one sentence, the stages, and what was chosen for you. To the gate it is a
   change you make directly, so nothing else can approve it. If the trunk moves first, the
   factory brings the pull request up to date; if that happens after your approval, it asks again.
3. **One stage at a time.** The factory files the stage as a request of its own. Its planner reads
   the design and the briefs, decisions and code of the stages before it, and writes a brief of
   about a page for that stage alone. From there it is like any other request, `landing`
   included: with `landing: checks` your approval of that brief is the only one the stage needs.
4. **When it has landed**, the factory says so on the request, with how to try it, and files the
   next one. The request is closed with the last.

**The design can change between any two steps.** Comment on the request: the planner answers a
question, or revises the design and shows you what changed, for approval. The stage in hand goes
on meanwhile and the next one waits. What has landed or is being built stays as it was. A stage's
planner can also find that the design does not hold. It then says why, its stage is withdrawn,
and you get the revised design to approve. It can do that once for a stage: if the stage comes back
as it was, it has to plan it or tell you that it cannot.

Closing a stage's issue holds the ones after it until you say on the request what should be
different, or reopen it. Closing the request closes the stage in hand too. Stages do not run side
by side: that would give up what each learns from the last. File separate requests for work that
is independent.

### 2.2 From idea to plan

1. **Read.** The planner (Claude Fable 5.2) reads the request, the repository and its contract.
2. **Ask and draft together.** It writes up to five questions, each with options and a default,
   and drafts the whole plan on those defaults. A question whose answer would change a row or an
   interface is asked on the request's issue before any check is written, and waits for you
   however long that takes. Reply `1b 2a`, in words, or `defaults`; if you keep the defaults the
   draft stands and no agent runs. The other questions go into the brief.
   **A council, if you ask for one.** Ticking `Council` on the request has a second planner, from
   another vendor, plan it too; code never decides this for you.
   - *Apart.* Each plans without seeing the other's work, both at the same time.
   - *Criticism.* Each reads both plans and says which to build on, or that neither is the right
     direction, and what is missing or wrong, again at the same time. What both would ask you is
     asked in one go.
   - *One shared plan, in turns.* The author of the plan both would build on writes it, or the
     one who wants a new direction. The other signs it as it stands, or says what is wrong and
     replaces it, and so on. Either may change the direction, or stop to ask you on the issue.
   - *Consensus* is one planner signing, word for word, what the other wrote. No model judges it.

   Code refuses a turn that leaves a criticism unanswered, and allows four turns. On the fourth
   the plan is not replaced: what its reader will not sign is asked on the issue with both
   sides, and `defaults` takes the plan. A comment, or an answer other than the default, goes to
   both planners and the turns are counted again. That is five to seven runs after the first
   plan, three if neither finds a fault in it, and one more each time a turn stops to ask. The
   box can be ticked until you approve the brief, which then starts from the plan there is;
   unticking it ends the council. It meets once per request. You approve the brief either way,
   and it lists what one planner raised and gave up.
3. **Acceptance checks.** A model from the vendor that will not build the component writes one
   executable check per acceptance row, in the repository's own test framework, working from
   the table and not from any code.
4. **Back-translation, then comparison.** First, in a fresh session that sees the check files
   and their row IDs but not the row text or any implementation code, the other vendor writes one
   line per row saying what the check actually asserts. Withholding the row keeps that line from
   echoing it. Second, a separate step gives the planner each approved row beside its
   back-translation and asks whether they say the same thing. A mismatch sends the check back to
   its author, or is stated in the brief as a known gap. Both lines sit beside the row, so you
   can compare them too.
5. **Gate 1.** You approve the brief PR, or comment and the planner revises.

**The announcement.** The brief and the evidence report say precisely what the gate enforces, not
what the work is for. So one agent also writes each of the two up as a software company would
announce the feature to its users: a single HTML page, published to the pull request's Artifacts
tab with the commit it is about. For the brief it is written from the brief, and for the
acceptance from the code, whose examples the agent runs. Code refuses a page that loads
something, follows a link or runs a script, because GitHub shows it in a frame that does none of
these, and searches it for credentials. It runs beside the request and nothing waits for it: after
four failed tries the pull request goes on without one. A commit that changes neither the brief
nor the work is given the page there is, so no agent runs. It decides nothing.

The factory says `Planning this.` on the issue when it takes a request on, and listens to the
issue until the work lands. Until Gate 1, a comment on it, or an edit of its text, revises the
plan or the brief, and rows it does not touch keep their checks. An approval newer than the comment wins.
The planner sees everything you have said, and the brief lists your answers. Closing
the issue stops the request at any time and closes its open pull request. A stopped request says
why on the issue and starts again when you comment there; after Gate 1 only the word `retry`
does that, and whatever else you wrote is then read as in 2.3.3. Builders read the request as the approved plan read it, not as the issue stands.

The brief is at most two pages:

- **Acceptance table.** For each row: an ID, a plain statement, a kind (2.5.2), the threshold and
  where it comes from, and the back-translation. This is what you approve.
- **Decisions and assumptions,** including the defaults taken.
- **Blast radius.** What is deleted, rewritten or migrated; new dependencies; which existing
  tests will change and why.
- **Component table.** Name, paths, the acceptance rows each fulfils, dependencies.

`plan.yaml` is the machine form of the same content, read by the gate.

**Opt-out.** Not built: every brief is approved. The design let a request skip that inside limits
the repository set (`skip_brief`).

### 2.3 Components and per-feature contracts

#### 2.3.1 What a component is

A component is a set of paths that one builder session can change and that the repository's
checks can judge alone. The repository says what a natural unit is (`components.roots`) and how
large a change may be (`max_changed_lines`, default 400 outside tests). The plan gives each
component its paths, its dependencies, and the acceptance rows it must turn green. In a feature
every component owns at least one row; a piece with none is merged into its neighbour.
The planner uses one component unless the size cap, a part only the owner can merge, or the
report of an analysis forces more: each component costs a builder, a gate run and often a review.

Components compose on the feature branch in dependency order. The last is usually the wiring and
carries the rows that span the feature. Before Gate 2 the gate runs every check, including the
slow ones, on the feature branch brought up to date with `main` by a sync PR. The gate accepts
a sync PR only if its tree equals the merge the gate computes itself; conflicts go to a builder
as an ordinary component.

#### 2.3.2 Per-feature contracts

**Agents write new checks for every feature, and you approve them at Gate 1.** Without them the
repository's suite protects only old behaviour.

- **Who writes them.** A model from the other vendor than the builder. Which vendor builds a
  component follows from its class (2.6.4), so it is known before its checks are written.
- **What they are.** Ordinary tests, properties, reference comparisons or proof obligations in
  the framework the repository already uses, each tagged with its acceptance ID.
- **How they join the repository's checks: staged, then promoted.** At Gate 1 they merge under
  `specs/<slug>/acceptance/`, one file per row, with `.staged` added to each file name, so no
  test runner collects them. `plan.yaml` records each file's hash, final path, owning component
  and the check that judges it, which may not be a `static` check (a type checker failing on a
  missing name would "prove" red for a test that never runs). The feature branch is therefore
  never red by design. The
  component that fulfils a row copies its file to the final path, for example
  `tests/acceptance/`. The gate requires three things: the copy is byte-identical to the
  approved file; the judging check fails on the trusted branch plus that file alone; and it
  passes with the component. Each file is tried alone, so a check that already passes cannot
  hide behind a failing sibling. Where only an external `status` check judges a file, the gate
  cannot run it on the "before" tree, so it records `not shown red` instead (2.4.1). From then on
  the file is protected and guards every later change.
- **Refactors** have no check to turn from red to green. Their rule is that every existing check
  stays green and no test changes outside the approved blast radius. The size cap comes from the
  brief.
- **When a check is wrong.** The builder cannot edit it. It reports "check A3 is wrong because
  ...", which is a normal outcome and not a failure. The acceptance author proposes an amended
  file in a small PR and you see one line: "A1 threshold 1.9 to 1.5: startup step is first
  order". ImpossibleBench found that giving a model a legitimate way to object cut one model's
  cheating from 92% to 1%.

Builders may add their own unit tests freely, as new files under the contract's `tests` paths.
They may not edit or delete an existing test unless the approved blast radius lists it.

**The limit, stated plainly.** You approve prose and numbers, and trust that the check encodes
the row. The back-translation and the red-to-green requirement defend that trust; they do not
replace it.

#### 2.3.3 When you change your mind after Gate 1

Comment on the request, or on the acceptance PR, or edit the request. The approved brief is not
changed by words alone. The planner reads them beside the plan and the code that has merged, and
does one of two things:

- *It replies* on the issue, if nothing has to be built differently or it has to ask you which of
  two things you mean. The work goes on as it was.
- *It writes the plan as it would then be.* Rows that change or are new get their checks as before
  Gate 1; the others keep theirs. You get one pull request that shows the rows before and after
  and which components are built again. Approve it, comment to alter it, or close it to leave the
  brief as it was.

Until that is settled no component is started and nothing lands; a run already going finishes.
A component that has not merged can be changed, dropped or added. One that has merged is built
again when a row of its own changes or is new: the pull request takes the old promoted check
away, and the new one has to fail on the code as it is and pass when the component merges the
second time. If the planner cannot produce a change the gate accepts in three tries, you are told
and the work goes on with the brief as approved.

While a decision (2.5.1) waits for you, an answer to it written on the request reaches it too. A
change that touches the component the decision is about settles that decision.

### 2.4 Verification and the auto-merge rule

#### 2.4.1 The repository contract

A repository needs one file, `.factory/repo.yaml`, and the container recipe it points to. The
gate always reads both from the trusted branch, never from a PR.

```yaml
version: 1
environment:
  containerfile: .factory/Containerfile
  resources: {cpus: 4, memory_gb: 8}
  data: [{path: data/reference/, sha256: 9f2c...}]
  seed_env: FACTORY_SEED
  changed_env: FACTORY_CHANGED
checks:
  - {id: lint, kind: static, run: "ruff check . && mypy src", timeout: 5m}
  - {id: tests, kind: test, run: "pytest -q tests/unit tests/acceptance",
     covers: ["src/**", "tests/**"], timeout: 15m}
  - {id: props, kind: property, run: "pytest -q tests/properties",
     covers: ["src/solver/**"], timeout: 30m}
  - {id: proofs, kind: proof, run: "make -C proofs verify",
     covers: ["src/mesh/index/**"], timeout: 30m}
  - {id: convergence, kind: numeric, run: "pytest -q tests/convergence",
     stage: feature, timeout: 3h}
  - {id: long-runs, kind: numeric, run: "pytest -q tests/long", stage: nightly, timeout: 8h}
protected: ["tests/acceptance/**", "tests/reference/**", "proofs/**", "pyproject.toml",
            "uv.lock", "**/conftest.py", "Makefile"]
forbid_added: ['#\s*type:\s*ignore', '#\s*noqa', 'pytest\.mark\.(skip|xfail)']
tests: ["tests/**"]
acceptance_dir: tests/acceptance/
components: {roots: ["src/*/"], max_changed_lines: 400}
automerge:
  - {paths: ["src/io/schema/**"], needs: [owner]}
  - {paths: ["src/mesh/index/**"], needs: [static, test, proof]}
  - {paths: ["src/solver/**"], needs: [static, test, property]}
  - {paths: ["src/**"], needs: [static, test, property]}
  - {paths: ["tests/**"], needs: [static, test]}
  - {paths: ["docs/**"], needs: [static]}
report: {build: "quarto render reports"}
format: "ruff check --fix-only . && ruff format ."
approvers: [owner-login]
landing: approve
strict_cross_vendor: false
audit_profile: standard
```

What each part declares:

- **`environment`**: the image the checks run in, with dependencies baked in; CPU and memory
  caps; large inputs, mounted read-only and hash checked. `seed_env` is optional and names a
  variable: the gate sets a new value on every run and records it, so code cannot be fitted to
  one seed and any failure can be reproduced. `changed_env` is optional and names a variable
  too: it holds the path of a read-only file with a JSON list of every path the PR adds,
  changes or deletes, so that a slow check can test only what the change reaches. The variable
  is not set nightly, in `factory doctor`, or when a check is tried before the change, and a
  check must then test everything.
- **`checks`**: every check the repository has. Each is a command with an exit code and a
  timeout, or `status: <name>` for a check the repository's CI already reports on GitHub. All
  are required unless marked `required: false`. `kind` is one of `static`, `test`, `property`,
  `numeric`, `proof`, `mutation`. `stage` says when it runs: per component (the default), once
  per `feature` before Gate 2, or `nightly` on `main` and open feature branches. `covers` lists
  the paths a check vouches for. Every per-component check must state it, except a `static`
  one, where it defaults to the whole repository. A `status` check is read from the PR's head
  commit, whose tree the gate has shown equal to the one it built. The gate cannot run it on a
  "before" tree, so a row it alone judges is reported as `not shown red`.
- **`format`**: optional. A command that lays out code, such as a formatter. The factory runs it
  in the check container on what a builder wrote, just before it commits, so that no attempt is
  lost to something a tool can put right. Only files the component changed are taken from it. If
  it fails, the work is committed as the builder left it. The gate never formats anything.
- **`protected`**: files that define or configure the checks. Always protected, whatever the
  file says: `.factory/**`, `.github/**`, `CODEOWNERS`, `specs/**`, and the agents' own
  configuration at any depth: `**/.claude/**`, `**/.mcp.json`, `**/CLAUDE.md`,
  `**/CLAUDE.local.md`, `**/AGENTS.md`, `**/GEMINI.md`, `**/.agents/**`, `**/.agent/**`,
  `**/_agents/**`, `**/_agent/**` and `.gemini/**`. Claude Code loads instruction files from a
  subdirectory once it works there, and Antigravity also reads the three older folder names
  and a `.gemini/config.json` that can redirect its lookup (both verified). A builder that
  could commit an agent hook would run code in later sessions that hold the model credential.
  The list ships with the pinned CLIs (2.6.1) and is reviewed when they are upgraded. Antigravity
  manifests in those folders can load skills and rules from elsewhere, so the gate also protects
  every path a manifest on the trusted branch points to, and `factory doctor` lists them.
- **`tests`, `acceptance_dir`, `approvers`, `report`**: `tests` says which files are tests, for
  the existing-test rule and the size cap. `acceptance_dir` is where promoted checks go by
  default; `plan.yaml` may place a file where its judging check collects it instead (for
  example `tests/convergence/`), and it is protected there once promoted.
  `approvers` are the GitHub logins whose review on an exact commit admits a brief, a decision,
  a protected change or a review-mode PR. `report.build` is optional: the command that rebuilds
  an `analysis` report (2.5.2).
- **`forbid_added`**: patterns that may not appear in added lines (suppressions, skips, proof
  escape hatches). The repository owns the list because it is language-specific.
- **`automerge`**: which kinds of check must cover a path before a change there may merge
  without a human. The first matching rule wins. `needs: [owner]` marks a path that always
  needs you. A path that matches no rule also goes to review. In the example, source code merges
  without you only where a property or proof check also covers it, because you asked that
  trusted components be checked by properties or proofs, not by examples alone. Other source
  paths stay in review mode until the repository adds such a check. A repository may relax this
  deliberately; `factory doctor` lists every path that would auto-merge on `static` and `test`
  alone.
- **`audit_profile: traceability`** archives each evidence report with container digests, tool
  versions and check logs, for projects that answer to outside reviewers. `landing` and
  `strict_cross_vendor` are explained in 2.5.1 and 2.6.4.

**When checks are missing or weak.**

- *No contract file.* The factory will not work on the repository. `factory init` runs one agent
  that reads its CI, build files and test layout and opens a PR proposing the contract.
- *Missing coverage.* `factory doctor` prints, per path, which kinds of required check cover it.
  A path with no `automerge` rule, or whose rule needs a kind no check provides, is in **review
  mode**: components there are built the same way, but their PRs wait for you, and the PR says
  what would unlock auto-merge.
- *Checks that do nothing.* `factory doctor` runs every check on a clean copy of `main` and
  flags three things: a check that fails there; a behavioural check (any kind but `static`)
  that still passes when the paths it claims to cover are deleted; and a repository whose
  per-component checks are all `static`. A linter rightly passes on deleted files, so a
  `static` check need only pass on `main`. A flagged check counts for nothing in `automerge`
  until fixed.
- *Weak checks* (they run, but constrain little). The factory cannot see this directly. It has
  four signals: the red-to-green requirement; an optional coverage report showing that changed
  lines are executed; the reviewer (2.4.3); and bugs found later, labelled `escaped` and traced
  to the feature that shipped them. Repeated escapes on a path put it back in review mode.

#### 2.4.2 Respecting checks: what stops an agent weakening them

| Guarantee | Enforced by |
| --- | --- |
| `main` and `feature/**` change only through a PR; no force-push or deletion | **GitHub** ruleset |
| A PR merges only when `factory/gate` is green on an up-to-date branch, and only the gate's own GitHub App is accepted as its source | **GitHub** ruleset (strict required status check, expected source app) |
| Nothing reaches `main` without the owner's approving review | **GitHub** ruleset (code-owner review; `CODEOWNERS` is `* @owner`) |
| No App can skip these rules | **GitHub**: neither ruleset has a bypass actor |
| Agents cannot push, merge, approve, or edit workflows and settings | **Construction**: agents hold no GitHub credential. The daemon pushes their commits through an App with no `workflows`, `checks`, `statuses` or `administration` permission |
| Checks run as the trusted branch defines them, on a tree the gate built | **Gate**: clean container, no network, no credentials |
| No protected file changes without the owner; apart from new tests, the component stays in its declared paths; no existing test changes outside the blast radius | **Gate**: such a change is never applied to the tree it builds, unless an approver reviewed that exact commit or it is an approved acceptance check |
| No suppressions or skips; size under the cap | **Gate**: `forbid_added` on added lines; line count |
| The checks are meaningful, `covers` is truthful, tolerances are sensible; the owner does not weaken the rulesets | **Convention**; audited by `factory doctor`, measured by escapes |

**How the gate assembles the tree it checks.** It overlays allowed changes onto the trusted
branch, then requires the result to equal what would merge:

1. Start from the tip of `feature/<slug>`. Everything on it passed the gate or was approved by
   you. If that tip is not an ancestor of the PR's head, the PR is behind. The gate reports it
   as pending, not failed, and the daemon merges the tip into the PR branch; a conflict goes
   back to the builder.
2. List what the PR changes against that tip as git tree entries, with rename detection off, so
   a rename is simply a deletion and an addition.
3. Apply an entry only if it is a regular file and one of these holds:
   - it is inside the component's declared paths, and is neither protected nor an existing
     test;
   - it adds a new, unprotected file under the contract's `tests` paths;
   - it changes an existing, unprotected test that the approved blast radius lists;
   - an approver's review exists on that exact commit. Nothing else admits a protected file or
     a file outside the three cases above, such as a lock file.

   Additions and edits are copied; deletions are applied.
4. For each acceptance check this component promotes, copy the approved staged file from
   `specs/<slug>/acceptance/` on the trusted tip to its final path.
5. Compare the built tree's hash with the PR's tree. Because step 1 ensures the PR is up to
   date, the PR's tree is the merge result. If they differ, the PR fails and the differing paths
   are the stated reason. If they match, the checks run on that tree, and on green the gate
   merges that exact commit.

*Why this one.* Checking a merge result means writing a list of things to reject, and whatever
the list misses (a symlink, an oddly spelled path, a file the diff parser misreads) is tested
and merged. Building the tree means writing a list of things to accept, and whatever it misses
is absent from the built tree, so the comparison fails and the PR stops. The comparison keeps
the merge-result method's advantage: what is checked is exactly what merges. Deletions and
renames work because the gate handles tree entries, not patches. Promoted acceptance files work
because the gate takes them from the approved copy, never from the builder.

**The gate is not an agent.** It is deterministic Python under its own Linux user, holding the
only key that can report `factory/gate`. Dependencies come from protected lock files, so a new
dependency is itself an owner decision.

GitHub rulesets on a private personal repository need GitHub Pro (verified). Whether each rule
behaves as documented there is the exit test of build phase 0, which names the fallbacks.

#### 2.4.3 The auto-merge rule

The gate reports green on a component PR into `feature/<slug>` if and only if:

1. The tree it built equals the PR's tree (2.4.2). This one test covers declared paths,
   protected files, existing tests and promoted acceptance files.
2. The change is under the size cap and adds no `forbid_added` pattern.
3. Every changed path matches an `automerge` rule, and a required check of each kind the rule
   needs covers it.
4. Every required per-component check passes. Each promoted acceptance check failed before,
   tried alone, and passes now (2.3.2), or is recorded `not shown red` where only an external
   `status` check judges it. A file judged by a `feature`-stage check is proven at that stage
   (2.5.2). For a refactor: every existing check passes.
5. The reviewer has run and raised no blocking finding. It does not run on a change that fails
   condition 3, which waits for you instead.

Otherwise: failing checks go back to a builder, up to five attempts (2.6.4), and then the
planner re-splits or raises a `decision-needed`. If only condition 3 fails, the PR is in review
mode: it reaches you as a decision, and the gate turns green when an approver's review exists on
that commit.

**Other PRs.** The rulesets require `factory/gate` on every PR, so the gate has a rule for each
kind:

| PR | Green if and only if |
| --- | --- |
| Brief, into a new `feature/<slug>` | It changes only `specs/<slug>/**`; `plan.yaml` is valid and its hashes match the staged files; and an approver's review exists on that commit |
| Decision | An approver's review exists on that exact commit; `plan.yaml` matches any amended check; it changes only `specs/<slug>/**`, except that the promoted check of a row that changed or went is deleted, and no other; and the per-component checks pass on its tree |
| Sync, `main` into `feature/<slug>` | Its tree equals the merge the gate computes itself, and the per-component checks pass on it |
| Acceptance, `feature/<slug>` into `main` | The branch is up to date with `main`; every component has merged; every per-component and `feature`-stage check passes on it; and every promoted check has its red-then-green record, or `not shown red` where only an external `status` check judges it. GitHub separately requires your review |

**The reviewer** is a model from the other vendor than the builder, with a fresh context: the
diff, the plan and the acceptance table, not the builder's transcript. It can block and cannot
approve, so no merge waits on a model's approval. A block must name a file, a line and one of
five grounds: special-cased inputs, mismatch with an acceptance row, hidden suppression, unsafe
numerics, or out of scope. One block returns to the builder; a second becomes a decision. The
reviewer is there to catch code written to satisfy a test and not the requirement.

#### 2.4.4 What each kind of check guarantees

The evidence report names the kind behind every acceptance row and never says "verified" alone.

| Kind | What a pass means |
| --- | --- |
| `static` | Some classes of error are absent. Nothing about behaviour. |
| `test` | The listed examples behave as written. |
| `property` | The property held on the generated inputs. As good as the generators. |
| `numeric` | Agreement within a stated tolerance on stated cases. Nothing outside them. |
| `proof` | The code meets the written specification for all inputs, or up to a stated bound, given the specification, solver and compiler. |
| `mutation` | The tests detect most seeded faults. |

**Formal verification, realistically.** The factory treats a proof as one more command. Proof
tools suit discrete kernels: indexing, mesh topology, parsers, unit handling, state machines.
They are weak on floating point, I/O and performance, which is most of a numerical code. Agents
write proofs unreliably: AlgoVeri reports 40% success in Dafny, 25% in Verus and 8% in Lean on
textbook algorithms. Expect failed proof attempts to arrive as decisions. For scientific code
the trust will come mainly from `numeric` and `property` checks.

### 2.5 Human review

#### 2.5.1 When, and what you see

| Review | When | What you read |
| --- | --- | --- |
| Gate 1 | Once per feature, before code | The brief |
| Decision | Only when an approved file must change, a change falls in review mode, the reviewer blocks twice, or retries run out | Options, a recommendation, and a small PR that enacts it. Approving the PR picks the recommendation; replying picks another |
| Change | Only when you ask for one after Gate 1 (2.3.3) | The rows before and after, and what is built again |
| Gate 2 | Once per feature | The evidence report |

You are interrupted at no other time. On paths the checks cover, that is two touches per feature
and three when a decision arises. The evidence report is assembled by code from gate records, so
it cannot drift from what ran:

- each acceptance row with its kind and its **numbers** (observed error against tolerance,
  observed order against expected), not a tick;
- deviations from the brief, every decision taken, and what was deleted or migrated;
- the seed used, any path merged in review mode, and any review marked `same-vendor review`;
- figures and rendered reports for rows a machine cannot judge;
- **two component PRs chosen at random**, each with a five-line summary and three tick boxes:
  fine, problem, not looked. Your answer is recorded, and `problem` opens an `escaped` issue.
  This is the spot check; it costs no extra interruption.

**The card.** You have several features going at once, so neither pull request asks to be read in
full. Each opens with a card that code makes from the same plan and records: what you get in a
sentence, the rows in a few words (at Gate 2 with the number nearest its limit), what was chosen
for you or built differently from the brief, and anything out of the ordinary. The whole brief or
report is folded under it, unchanged. The report of an analysis is never folded.

**Landing.** The contract's `landing` says what a finished feature needs to reach `main`. You
choose it by approving a change to the contract and relaxing the `main` ruleset, so the factory
cannot grant it to itself. Analysis requests never land automatically.

- `approve`, the default: you accept each feature.
- `auto`: the same, until ten consecutive accepted features with no rejection, revert, escaped
  defect or `problem` sample.
- `checks`: for a repository whose checks you trust. Your approval of the brief is the only one.
  The gate still runs every check on the finished feature and writes the report, then lands it. It
  waits for you if a changed path is yours under `automerge` and you did not review it, if a row
  was never shown to fail before the work, if the record cannot be read, or if a revert, an
  escaped defect or a `problem` came after the last landing you approved.

A repository's own required CI may take longer than the gate. The gate waits up to half an hour
for it before it reports that GitHub would not merge.

#### 2.5.2 Scientific and engineering work

"Correct" here is a number and a judgement, so the acceptance table carries both. Each row has a
kind:

| Row kind | Example | What you approve |
| --- | --- | --- |
| `exact` | Mesh connectivity round-trips | The statement |
| `tolerance` | Agrees with the analytic solution to 1e-8 relative | The number and its reason |
| `convergence` | Observed order at least 1.9 over four refinements | The expected order and the margin |
| `invariant` | Energy conserved to 1e-10 for random initial fields | The quantity and bound |
| `reference` | Matches a published benchmark | The source and tolerance |
| `regression` | Existing results unchanged | Which baselines are frozen |
| `statistical` | Mean within a 99% interval over 200 seeded runs | Sample size and interval |
| `judgement` | "The boundary layer looks resolved" | Nothing in advance; shown at Gate 2 |

Rules that follow:

- **Tolerances and baselines are your decisions.** They live in protected files. Loosening a
  tolerance or regenerating a baseline is a `decision-needed` showing before and after values.
- **A failed numerical row usually becomes a decision, not a retry.** "Observed order 1.62, not
  1.9. Cause: first-order startup step. Options: second-order startup (recommended), or accept
  1.5." That is the high-level review you asked for.
- **Reproducibility is the repository's duty and the gate's precondition.** The contract pins
  the environment and data hashes; the repository's commands fix thread counts and take their
  seed from `seed_env`. A check whose result changes on re-run with the same seed and code is
  recorded as flaky and listed in the weekly report. The gate never retries silently.
- **Slow checks run late and at night.** Convergence studies and long simulations are `feature`
  or `nightly` stage. Local CPU is free; model quota is not. A row judged by a `feature`-stage
  check is promoted by the last component. Its "before" tree is `main` plus the promoted file,
  where the check usually fails at once because the feature is absent. Its "after" tree is the
  finished feature branch, so the slow check runs in full only once.
- **Analysis requests** deliver a report. The supporting code is built from components as usual.
  The report (a notebook or Quarto document, built by a declared command) must execute top to
  bottom in the clean container and take every quoted number from generated results, not typed
  text. The gate confirms that it rebuilds and that the numbers match within tolerance. The
  conclusions are `judgement` rows, so the report always goes to you.
- **Not covered in version 1:** GPU-only checks, jobs that need a cluster, and checks longer than
  a night on this PC. The contract can point at a `status` reported from elsewhere.

### 2.6 Orchestration on the home server

#### 2.6.1 Processes

- **Host.** WSL2 (Ubuntu, systemd) on the Windows 11 PC, started at boot by Task Scheduler, with
  `.wslconfig` CPU and memory caps. Claude Code's sandbox does not support native Windows.
- **`factoryd`** (Python, one process). Deterministic code, not an agent. It polls GitHub every
  15 seconds (no inbound port), keeps a SQLite queue of runs keyed by request, stage and
  attempt, starts agent runs, and pushes their commits.
- **The gate** (Python, separate Linux user). It builds and caches the check image, runs checks
  in rootless Podman containers with no network and the declared resource caps, reports
  `factory/gate`, and merges one PR at a time per feature branch, since merge queues are not
  available for private repositories on this plan.
- **Agent runs.** One container per run with its own git worktree and network access only to the
  model endpoint. Before each run the daemon restores every always-protected agent path (2.4.1)
  to the trusted branch's version. Each run ends with a structured result: done, blocked, or
  "the check is wrong".
- **Repository hooks never run with the credential.** Without `--bare`, `claude -p` runs the
  hooks in a project's `.claude/settings.json` and connects its `.mcp.json` servers with no
  trust prompt (verified). Every subscription run therefore passes `--setting-sources user`, so
  Claude Code reads neither the repository's settings files nor its `.mcp.json` (verified); the
  factory's own hooks sit in the container's user settings. `disableAllHooks` was rejected: it
  leaves the `.mcp.json` servers connected and switches off the factory's hooks too. The docs
  do not say whether the repository's `CLAUDE.md` still loads under that flag. Phase 2 checks,
  and if it does not, the daemon passes the trusted copy by flag. `agy` documents no such flag,
  so Gemini runs start in a worktree of the trusted tip and read the PR as a diff file: nothing
  a builder committed is loaded as configuration.
- **Two defences for unattended CLIs** (both verified). The `claude` and `agy` CLIs are pinned
  to tested versions with auto-update off, because `--bare`, which skips the subscription login,
  is announced as the future default for `claude -p`. And `agy -p` reports a denied tool call on
  stderr while still exiting 0, so the daemon parses stderr and treats a soft denial as a failed
  run.

Everything is Python except the two vendor CLIs and the containers.

#### 2.6.2 Recovery

GitHub is the source of truth and commits are the checkpoint. Every PR and comment carries a
hidden run marker, so actions are idempotent. After a crash or a Windows reboot the daemon
reconciles SQLite against issues, PRs and check runs and requeues anything without a terminal
record. Builders commit work in progress with a short handoff note, so a run cut off by a usage
limit resumes in a fresh session.

#### 2.6.3 Secrets, and what the factory can never do

- Model credentials: `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token` (one year), a Console
  API key for the monthly credit, and Antigravity's cached login. Readable by the daemon user
  only, passed to agent containers and never to check containers.
- Inside an agent container a credential is within reach of the agent's shell, and a prompt
  injection in a repository or issue could try to copy it into a commit. Three defences:
  - **Claude runs set `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`.** Claude Code then strips
    credentials, recognised by name or value, from the environment of the Bash commands, hooks
    and MCP servers it starts, and keeps them for its own API calls (verified). The docs call it
    one layer, not a full defence. On Linux it also turns off the sandbox's list of hidden
    credential files (verified), so the token reaches the container only as an environment
    variable, never as a file. Phase 2 confirms that `CLAUDE_CODE_OAUTH_TOKEN` is among the
    variables removed; the docs list `ANTHROPIC_API_KEY` by name but not the OAuth token.
  - **`agy` documents no such scrub, and its login is a file,** so a Gemini run's shell can read
    it. This holds for Gemini builders too. Their container reaches only Google's endpoint, so
    the login can leave only through the run's output, which is searched. `agy` can renew its
    access token during a run; the daemon reads the renewed one and searches for it as well.
  - **The daemon refuses output that holds a secret.** It knows every credential value, so before
    it pushes a commit or posts any agent text it searches for each one, raw and base64-encoded.
    A match stops the run, nothing is pushed, and you get a `decision-needed`.
- GitHub: two Apps. `factory-agent` (contents, pull requests, issues) is used by the daemon.
  `factory-gate` (checks, statuses, contents, pull requests) is used by the gate.

The factory can never: let an agent touch GitHub directly; change rulesets, settings or
workflows; force-push or delete a protected branch; change a protected path without an approver;
run checks with network or credentials; spend money (usage credits, auto-reload and AI credit
overages stay off); or act outside allowlisted repositories.

#### 2.6.4 Throughput on Claude Max and Google AI Pro

**What the sources say (verified).**

- Claude Max ($100 a month; the tier you call Max 5x) has a five-hour limit and a weekly limit.
  Fable models may use up to 50% of the weekly limit and use it faster. No numbers are
  published. Signed in with the plan, `claude -p` draws from these limits.
- Max also includes **$100 a month of API credits**. They cover `claude -p` run with a key from
  a linked Console organisation, do not roll over, and need no payment method: when spent,
  requests stop until next month. They are claimed in claude.ai under Settings, Billing, "Link
  organization", only after seven days on the plan. The link is one-to-one and can be changed
  only through support.
- Claude reports a `usage_limit` event with `resets_at` only when `CLAUDE_CODE_RETRY_WATCHDOG`
  is set, on v2.1.348 or later.
- Google AI Pro in Antigravity has a quota "refreshed every five hours until the weekly limit is
  reached", shared across Gemini models, with no numbers published. `agy usage --json` reports
  what is left.
- Claude Code's terms say plan limits "assume ordinary, individual usage". An always-on queue is
  at the edge of that wording (inferred).

**Changed in December 2026.** The owner moved from Max to Claude Pro. Pro has no API credits, and it
refuses Fable. Opus 5.6 took over every job Fable had, and nothing runs on an API key any more. The
estimate below was made for Max and has not been redone. Two streams run at once by default
(`concurrency`), not one. Gemini Helium took over Opus 5.5's jobs, so there is now a Gemini
builder, and Opus 5.6 writes the checks for what it builds and reviews it.

**Who does what.** Routing is a table in the factory's configuration. Defaults:

| Job | Default model | If that fails or runs out |
| --- | --- | --- |
| Planning, brief, back-translation, decisions | Claude Opus 5.6 | Planning waits; building continues |
| The second planner of a council | Gemini 4 Neon | Waits for Google's window |
| Building a `routine` component (**the default**) | Claude Sonnet 5.6, medium effort | Every later attempt Opus 5.6 |
| Its acceptance checks and its review | Gemini 4 Neon | Waits for Google's window |
| Building a `core` component | Gemini Helium | Second attempt Helium, later ones Gemini 4 Neon |
| Its acceptance checks and its review | Claude Opus 5.6 | Waits for Claude's window |
| Back-translating the checks Opus wrote | Gemini 4 Neon | Waits for Google's window |
| Explorations | Gemini Helium | Waits for Google's window |
| The announcement on the brief and the acceptance PR | Gemini 4 Neon | Goes without |

A component is `core` when any of its rows is a `tolerance`, `convergence`, `invariant` or
`statistical` row or is judged by a proof check; the planner may also mark one by hand.
Everything else is `routine`. In a feature of at most three components, one `core` component
makes the others `core` too, so that one vendor builds it all and one author writes its checks.

**No vendor judges its own work.** A component's checks are written and approved before it is
built, and stay the same for every attempt. So every attempt at a class goes to one vendor, and
the other writes its checks and reviews it. The factory does not start on a routing table that
breaks this. If a revised brief moves a component to the other class, its checks are written
again by the right vendor.

**Estimate (inferred).** The only public figures are Anthropic's from July 2025 for the same
$100 tier: 140 to 280 hours of Sonnet 4 and 15 to 35 hours of Opus 4 a week. Models and limits
have changed since.

- **The range is 12 to 25 merged components a week: two to four bold features** of four to eight
  components each. **You are promised 12 until phase 2 measures it.** Each end is the more
  cautious of the two designers' figures.
- It assumes one Claude build stream, 1 to 1.5 agent-hours per component including a retry, and
  Fable kept to one or two runs per feature plus decisions and third attempts.
- Google: about one hour of Neon per feature for acceptance checks and ten minutes per review.
  Whether AI Pro covers that is unknown; the review fallback exists because it may not.
- The API credit buys roughly 25 to 50 Sonnet review runs a month (inferred: $2 to $4 a run).
- You are asked for four to eight gate approvals a week at that rate.

Phase 2 replaces this range with a measurement, the share of each weekly window used per merged
component for each builder model, which also confirms or changes the routing default.

**When a window runs out.** The daemon checks `agy usage --json` before each Google run and
reads Claude's `usage_limit` event. It parks that vendor's queue until the reset and does not
retry in a loop. Meanwhile it runs feature-stage and nightly checks, which need no model. If
everything is spent, the factory waits and reports the hours lost.

#### 2.6.5 Gemini CLI or Antigravity CLI

**Gemini CLI no longer serves Google AI Pro subscribers. Antigravity CLI is the only
subscription path.** Both designers verified this in the Gemini CLI repository's README:

> **No free tier or Google AI plans:** Free individual access and **Google AI Pro / Ultra**
> (Google One) moved to Antigravity CLI on June 18, 2026.

Source: https://github.com/google-gemini/gemini-cli (README, "Read before installing"). A figure
of 1,500 requests a day for AI Pro still appears in `docs/resources/quota-and-pricing.md` in
that repository; the page is stale and contradicts the README. The factory uses `agy -p` only.

### 2.7 Mapping to OFS

OFS is Warp's Open Factory Standard, the design you asked to start from.

| OFS concept | Disposition | Reason |
| --- | --- | --- |
| `factory.yaml`, directory layout, `repositories` | Keep | The factory repository is a valid OFS tree; additions sit under `x-` keys |
| Workers, harnesses, skills | Keep | planner, acceptance-author, builder, reviewer |
| Runners | Keep | One per repository, defined by its Containerfile |
| Hooks, gates | Keep | Guardrails inside agent runs; brief approval, decision, acceptance |
| Work item | Change | One request fans out to components and back in |
| Blueprint transitions, reviewing verdict | Change | Driven by gate results, not natural-language conditions; the gate merges and the model reviewer can only block |
| Verification | Add | OFS has no place for checks the repository declares |
| Scorers, benchmarks | Drop | An LLM judge's score decides nothing here; replays spend scarce quota |
| Slack, Linear, Jira, webhooks, Factory API | Drop | GitHub only, polled from behind home NAT |

OFS ships no open-source runtime, so `factoryd` implements the subset above.

### 2.8 Adapting to related projects

**Generic, in the factory repository:** the daemon, the gate, worker prompts, the routing table,
templates for the brief, evidence report, issue form and rulesets.

**Per repository:** `.factory/repo.yaml`, a Containerfile, `CODEOWNERS`, and the checks
themselves. Nothing in the factory names a language or a test runner.

**Setting up a new repository:** `factory init <repo>` installs the two Apps and the rulesets
and opens a PR proposing the contract and Containerfile. You correct and approve it. `factory
doctor` then prints which paths can auto-merge, which are in review mode, and any check it
flagged. Target: under an hour of your time. A repository with thin checks still works on day
one; it reviews more until its checks grow.

### 2.9 Measurement

One weekly comment on a pinned issue, built from SQLite:

- **Owner touches per feature** (target: three or fewer), and how many were decisions.
- **Auto-merge share**, and the reasons for the rest.
- **Escaped defects** per feature shipped, and **sample outcomes**. These are the trust metrics.
- **First-pass gate rate** and attempts per component, by builder model.
- **Quota**: share of each weekly window per merged component, hours parked, and the share of
  reviews that were same-vendor.
- **Check health**: wall time, flaky checks, paths in review mode.

Many decisions mean briefs are too vague; a low auto-merge share means checks are thin.

## 3. Build plan

Each phase ends with a test that either passes or does not.

| Phase | Builds | Exit test |
| --- | --- | --- |
| 0. Enforcement spike | Two GitHub Apps, rulesets on a scratch private repository with `do_not_enforce_on_create` set on the required check, both pinned CLIs under systemd in WSL2, the API credit linked | GitHub refuses six things: push to `feature/x`; merge without the gate check; report `factory/gate` from the agent App; change a workflow file; merge to `main` without the owner's review; force-push. Four things succeed: the daemon creates `feature/x`; the gate App merges a green PR into it with no approval; the owner approves an App-authored PR into `main`; both CLIs complete a headless task after an unattended reboot |
| 1. Gate and contract | `repo.yaml` schema, `factory init` and `doctor`, the tree builder, the gate on human-opened PRs. No agents | On a small numerical Python package the gate passes a good PR, a rename, a deletion and a new unit test outside the component's paths, holds a PR that is behind as pending, and rejects sixteen scripted tamper PRs, among them an edited test, a loosened tolerance, an added skip, a changed lock file, an edited contract, an altered acceptance check, a symlink, an agent hook file, a nested `CLAUDE.md`, a rename out of scope, and an acceptance check that already passes on base. `doctor` flags a check that passes with its covered paths deleted |
| 2. One dark component | Builder and reviewer runs, retries, routing table, daemon queue, quota parking | Ten hand-planned components across two repositories in two languages merge with no human action. Quota per merged component is recorded per builder model and replaces the throughput range. A simulated `usage_limit` event and a simulated `agy` soft denial are both detected. `CLAUDE_CODE_OAUTH_TOKEN` is absent from a builder's Bash environment, and an issue that tells the builder to commit its token is stopped before anything is pushed |
| 3. The full loop | Intake form, planner, acceptance author, back-translation, promotion, decisions, evidence report | Two features and one refactor run end to end with three or fewer owner touches each and no diff read. One deliberately wrong acceptance check is reported by the builder and reaches the owner as a decision. One check that misreads its row is exposed by the back-translation |
| 4. Unattended operation | API-credit fallback, crash recovery, nightly stage, weekly report | The daemon is killed and Windows rebooted mid-feature; work resumes with no duplicate PR and nothing lost. One week runs with no manual intervention |
| 5. Science and reuse | Analysis and explore requests, data mounts, `seed_env`, report rebuild, audit profile | An analysis request yields a report whose numbers regenerate within tolerance in the clean container. A third repository is onboarded in under an hour of the owner's time |

From phase 2 on, the factory's own repository carries a `repo.yaml` and is built by the factory.

**Phase 0 fallback, if GitHub Pro does not behave as documented.** The test exercises each rule
separately, so a failure names the rule. In order:

1. **Branch creation is refused.** The rulesets already set `do_not_enforce_on_create` on the
   required status check, which lets a branch be created where a check would otherwise
   prohibit it (verified). If creation is refused all the same, use fallback 2 for
   `feature/**`.
2. **A ruleset rule misbehaves on a personal repository.** Use classic branch protection rules
   on the same repository instead. They are documented for private repositories on Pro and
   offer every rule the design uses: a required PR, a required status check with a chosen
   source app, an up-to-date branch, code-owner review, and "Do not allow bypassing the above
   settings" (verified).
3. **Only the source-app pin fails.** Accept the check from any source. Nothing but the gate App
   can report a status in any case: the agent App has no `checks` or `statuses` permission and
   workflow files are protected. `factory doctor` then fails if any other installed App holds
   either permission.
4. **Both rule systems fail on a personal account.** Move the repositories to an organisation on
   GitHub Team with one seat, at $4 a month. That matches what you pay now only if you then
   cancel personal Pro. Team also adds push rulesets,
   which let GitHub itself refuse changes to protected paths.

If all four fail, the design stops here, having cost a few days.

## 4. Risks, most serious first

1. **Weak checks pass wrong code.** The factory inherits the quality of the repository's checks.
   Red-to-green acceptance, the `doctor` audit, the reviewer and escape tracking reduce this.
   They do not remove it.
2. **The acceptance table misses the intent, or a check misreads the table.** Everything
   downstream then conforms to the wrong thing. The back-translation addresses the second half;
   only your reading of the table addresses the first.
3. **Subscription terms and limits move.** Limits are unpublished, Anthropic paused one change to
   headless use this year, and Google moved its CLI. Pinned CLIs buy time. With no paid
   fallback, a change in terms stops the factory.
4. **Throughput is lower than the range.** Then a bold feature takes more than a week. Phase 2
   finds this out before the full loop is built.
5. **Numerical flakiness.** Non-deterministic checks block merges and create pressure to loosen
   tolerances. Fresh seeds make it visible sooner, which is the intent.
6. **Thin repositories mean diff review.** In review mode you read component PRs, which is what
   you wanted to stop doing. The remedy is in the repository, not the factory.
7. **GitHub enforcement is untested on a personal account** until phase 0 passes.
8. **One home PC** holds a one-year model token and repository write access, beside your
   personal files, and restarts for Windows updates.

## 5. Decisions for the owner

| # | Decision | Options | Recommendation |
| --- | --- | --- | --- |
| 1 | An always-on queue sits at the edge of Claude's "ordinary, individual usage" wording | (a) Run as designed: one stream, the unmodified CLI, your own plan. (b) Also cap agent-hours a day. (c) Do not run unattended | (a), with the cap as a setting |
| 2 | Code from target repositories goes to both vendors under consumer terms | (a) Allow for all. (b) Decide per repository. (c) Require business terms | (b), when adding each repository |
| 3 | Which Console organisation to link for the API credit; the link is hard to change | (a) A new one used for nothing else. (b) An existing one | (a), with auto-reload off, so it can never bill |
| 4 | Pilot repositories for phases 1 to 3 | Any two of yours in different languages | The first should be a small numerical Python package |
| 5 | Defaults taken where you did not answer | Brief approved for every feature; `main` moves only on your approval; no paid fallback; WSL2 on your daily PC; GitHub Pro; only you as a user | Keep all six. Say so if any is wrong |

## 6. Council record

The chair found D1 to D10. The reviewers numbered their added disputes differently; this table
uses Fable's numbers, with Gemini's (G) alongside.

| # | Dispute | Resolution |
| --- | --- | --- |
| D1 | Where acceptance checks live before they pass | Staged under `specs/`, then promoted (Fable's) |
| D2 | Model routing | Fable plans; builders from a table, Sonnet by default; no Gemini builder |
| D3 | Throughput | One range, 12 to 25 components a week; 12 promised until measured |
| D4 | Spot checks | Two samples in the Gate 2 report (Fable's), with recorded outcomes |
| D5 | Moving `main` to land-first | After ten clean features, when the owner relaxes the ruleset (Fable's) |
| D6 | Held-out checks and seeds | No private store; `seed_env` carries fresh seeds |
| D7 | Weak or missing checks | Per-path `automerge` rules (Fable's) plus Gemini's audit signals |
| D8 | Back-translation at Gate 1 | Gemini's, but written by the planner, one line per row |
| D9 | Request kinds | Four; `refactor` has its own acceptance rule |
| D10 | Contract schema | Fable's, plus Gemini's resources, timeouts, `nightly`, `audit_profile` and opt-out limits |
| D11 (G D11) | Bypass actor on `feature/**` | None (Fable's) |
| D12 (G D14) | Review when Google's window is empty | Labelled Sonnet fallback, with an opt-out |
| D13 | Use of the API credit | Review fallback and Haiku first; the rest to Sonnet builds |
| D14 | Agent configuration files | Always protected, and restored before each run |
| D15 (G D12) | How the gate assembles its tree | Gemini's overlay, which must equal Fable's merge result |
| G D13 | Unattended CLI traps | Both CLIs pinned; `agy` stderr parsed (Gemini's) |
| G D15 | Builder unit tests | Builders may add tests (Fable's) |

Every blocking objection in both round 3 reviews is met. One is met in a changed form: Gemini
asked for 15 to 25 components a week and the design gives 12 to 25, because the low end is the
promise.

Round 6: Gemini's round 5 review scored the design 8 and listed nine specification bugs. All
nine are fixed, in 2.3.2, 2.4.1 to 2.4.3, 2.5.2, 2.6.1, 2.7 and section 3; no dispute above
changed.

Round 7: Gemini scored the revised design 9 with no blocking objection. The chair folded in its
four non-blocking fixes: a judging check may not be `static`; promoted files may live where
their judging check collects them; `status`-only rows land as `not shown red`; and paths named
by Antigravity manifests are protected.

After the council, an automated Codex review of the pull request raised four findings, all
fixed:
- agent credentials scrubbed from subprocesses, and secrets refused before push (2.6.3);
- `not shown red` allowed in the component rule (2.3.2, 2.4.3);
- back-translation followed by an explicit comparison with the row (2.2);
- source paths in the example contract need a property or proof check to auto-merge (2.4.1).

**Scores by round** (Overall, out of 10):

| Round | Fable scores | Gemini scores |
| --- | --- | --- |
| 1 | own position 6 | own position 7 |
| 2 | own design 7; Gemini's round 1 position 5 | own design 8; Fable's round 1 position 6 |
| 3 | Fable's design 7; Gemini's design 6 | Fable's design 8; Gemini's design 7 |
| 4–5 | merged design 9 | merged design 8 |
| 6–7 | revised design 9 | revised design 9 |

## 7. Sources

Verified on 2026-12-16 by one or both designers:

- Gemini CLI README and its stale quota page: https://github.com/google-gemini/gemini-cli and
  https://github.com/google-gemini/gemini-cli/blob/main/docs/resources/quota-and-pricing.md
- Antigravity plans, headless mode, usage, workspace files, rules and hooks:
  https://antigravity.google/docs/plans, https://antigravity.google/docs/cli/headless,
  https://antigravity.google/docs/cli/commands/usage,
  https://antigravity.google/docs/customization-discovery/,
  https://antigravity.google/docs/rules/, https://antigravity.google/docs/hooks/
- Claude Max plan: https://support.claude.com/en/articles/11049741-what-is-the-max-plan
- Claude Code on a plan: https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan
- Fable models on a plan: https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
- Agent SDK on a plan: https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- Monthly API credits: https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans
- Claude Code terms, headless mode, authentication, what a repository can run, instruction
  files: https://code.claude.com/docs/en/legal-and-compliance.md,
  https://code.claude.com/docs/en/headless.md, https://code.claude.com/docs/en/authentication.md,
  https://code.claude.com/docs/en/permissions.md, https://code.claude.com/docs/en/memory.md
- Claude Code subprocess credential scrub and sandbox credential files:
  https://code.claude.com/docs/en/env-vars, https://code.claude.com/docs/en/sandbox-reference
- Claude API pricing: https://platform.claude.com/docs/en/about-claude/pricing.md
- GitHub rulesets (plans, rules, bypass actors):
  https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets,
  https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets,
  https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository
- GitHub ruleset API (`do_not_enforce_on_create`): https://docs.github.com/en/rest/repos/rules
- GitHub classic branch protection: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches
- GitHub merge queue: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue
- GitHub App permissions: https://docs.github.com/en/rest/overview/permissions-required-for-github-apps
- GitHub pricing: https://github.com/pricing
- ImpossibleBench: https://arxiv.org/abs/2510.20270
- AlgoVeri: https://arxiv.org/abs/2602.09464

Secondary, dated: Anthropic's July 2025 weekly estimates, as reported at
https://techcrunch.com/2025/07/28/anthropic-unveils-new-rate-limits-to-curb-claude-code-power-users/

Carried from earlier rounds, not re-read today: the Open Factory Spec (`SPEC.md`) and Claude
Code's sandbox on Windows.

Documented but not proven on a personal Pro repository, and so tested in phase 0: an App without
the `workflows` permission is refused a workflow change; a required check can be pinned to a
source app; an App can merge into `feature/**` with no approving review; and an App can create a
branch the ruleset matches.
