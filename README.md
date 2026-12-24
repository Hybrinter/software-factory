# software-factory

A generic software factory: AI agents design, build and iterate a product toward a final
deliverable. The owner approves what the product must do and reviews only the changes whose risk
warrants it.

The council's merged design is [`docs/council/design.md`](docs/council/design.md), from the
brief in [`docs/council/brief.md`](docs/council/brief.md). The debate that led to it, and the exit
tests, fixtures and recorded results of each build phase, are at the Git tag `archive/phases-0-5`.

## Status

Build progress follows the phases in section 3 of the design.

| Phase | State | Where |
| --- | --- | --- |
| 0. Enforcement spike | Passed | [`ops/phase0/`](ops/phase0/README.md) |
| 1. Gate and contract | Passed | [`ops/phase1/`](ops/phase1/README.md) |
| 2. One dark component | Passed | [`ops/phase2/`](ops/phase2/README.md) |
| 3. The full loop | Passed | [`ops/phase3/`](ops/phase3/README.md) |
| 4. Unattended operation | Kill and restart passed; the unattended week has not been confirmed | [`ops/phase4/`](ops/phase4/README.md) |
| 5. Science and reuse | Passed on the sandbox; the hour of onboarding was not timed with a person | [`ops/phase5/`](ops/phase5/README.md) |

The factory acts on the targets listed in `factory.yaml`. The sandbox is a branch of this
repository that stands in for another repository's `main` and shares no history with this one:

| Target | Trunk | What it holds |
| --- | --- | --- |
| `quadlab` | `sandbox/main` | A small numerical package in Python |
| `factory` | `main` | This repository, under the contract in [`.factory/repo.yaml`](.factory/repo.yaml) |
| `pact-factory` | `main` of `Hybrinter/PACT-Factory` | Listed, and not yet brought in with `factory init` |

Two more sandboxes, retired from `factory.yaml`, still have their branches: `sandbox-rs/main`, a
crate in Rust, and `sandbox-st/main`, a statistics package with a report and data kept outside
git. Listing one again brings it back.

## Layout

| Path | What it is |
| --- | --- |
| `src/factory/` | The gate (contract and plan schemas, tree builder, auto-merge rule, check runner, `doctor`, the service that reports `factory/gate`) and the daemon (intake, planner and acceptance author, back-translation, builder and reviewer runs, decisions, sync and acceptance, agent sandbox, credential scan, quota records, recovery after a stop, the nightly stage and the weekly report, the announcements, explore requests and onboarding). Phase 5 added data mounts, the report rebuild and the audit archive to the gate |
| `tests/` | The factory's own tests, on a fixture repository with scripted agents, including a stop at every step of a request (`test_recovery.py`) and property tests (`properties/`) |
| `.factory/`, `CODEOWNERS` | The factory's own contract, the image its checks run in, and who must approve changes to `main` |
| `tools/` | The mutation check the nightly stage runs |
| `.github/ISSUE_TEMPLATE/` | The form a request is filed with |
| `factory.yaml` | The targets the factory may act on, and which model does which work |
| `ops/` | The installer, the GitHub App setup and a live test of the rulesets, with notes on each build phase |
| `specs/` | The approved brief and plan of each feature the factory built here. The gate reads every plan, so they stay |
| `docs/council/` | The design, the brief it answers and the owner's answers |

Nothing in `src/factory/` is an agent. It is deterministic code that runs inside WSL and starts
the vendors' own command-line tools in containers.

## Using it

Install the daemon once inside WSL with `bash ops/phase4/install.sh`; it runs as a service,
starts with the machine and picks up where it was after any stop. Then file an issue with the
"Factory request" form. The planner asks on the issue about anything that would change the plan:
reply `1b 2a`, in words, or `defaults`. Tick `Council` on the form to have
planners from two vendors criticise each other and agree on one plan first. Then it opens a
brief, a pull request to approve. To
change anything before you approve, comment on either; to call it off, close the issue. Once it is
approved the work is built and merged without you, and comes back as an evidence report to
approve. A repository whose checks are strong can say `landing: checks` in its contract: the work
then lands by itself when they all pass, and your approval of the brief is the only one. Each pull
request opens with a short card to decide from, with the whole text folded under it. Both get an announcement: a page on their Artifacts tab that says what
the work does for a user, written like a company's post about a new feature. The tab is a preview
that each person turns on for themselves, on GitHub under Feature preview, "Pull Request
Artifacts". You can still change your mind: comment on the request, and the planner answers you or
opens a pull request that changes the brief. If a decision is needed in between, it arrives as a small pull request with
a recommendation. Once a week the daemon posts a report on a pinned issue.

What it is doing at any moment is at <http://localhost:4180>, on the machine it runs on.

A request has a kind. A `feature` or `refactor` is built as above. An `analysis` also delivers
a report, which the gate rebuilds from nothing and compares with the committed copy, number by
number, before it shows it to you. An `explore` builds nothing: one agent investigates and
replies on the issue with findings and a request you could file next.

A `staged` request is for work too large for one brief. You approve a design once: what will
exist and the stages it is built in. The factory then files one stage at a time as a request of
its own, each with a short brief to approve, planned from the code as the last stage left it.
Comment on the request at any time to ask about the design or change it.

To bring another repository in: install the two GitHub Apps on it, list it in `factory.yaml`,
and run `factory init --target NAME`. An agent proposes the contract and the image the checks
run in, the factory builds the image and audits the checks, and you get one pull request to
read and approve. See [`ops/phase5/README.md`](ops/phase5/README.md).

See [`ops/phase4/README.md`](ops/phase4/README.md) for installing, updating and what runs
unattended, [`ops/phase3/README.md`](ops/phase3/README.md) for the loop and its commands, and
[`ops/phase2/README.md`](ops/phase2/README.md) for the sandbox the agents run in.

Merged code does not run until `install.sh` is run again: the daemon never updates itself.
