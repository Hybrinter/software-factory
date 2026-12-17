# software-factory

A generic software factory: AI agents design, build and iterate a product toward a final
deliverable. The owner approves what the product must do and reviews only the changes whose risk
warrants it.

The council's merged design is [`docs/council/design.md`](docs/council/design.md), from the
brief in [`docs/council/brief.md`](docs/council/brief.md).

## Status

Build progress follows the phases in section 3 of the design.

| Phase | State | Where |
| --- | --- | --- |
| 0. Enforcement spike | Passed | [`ops/phase0/`](ops/phase0/README.md) |
| 1. Gate and contract | Passed | [`ops/phase1/`](ops/phase1/README.md) |
| 2. One dark component | Passed | [`ops/phase2/`](ops/phase2/README.md) |
| 3. The full loop | Passed | [`ops/phase3/`](ops/phase3/README.md) |

The factory is validated on branches of this repository. Two branches stand in for the `main`
of two target repositories, and neither shares history with this one:

| Target | Trunk | What it holds |
| --- | --- | --- |
| `quadlab` | `sandbox/main` | A small numerical package in Python |
| `rootlab` | `sandbox-rs/main` | A small numerical crate in Rust |

## Layout

| Path | What it is |
| --- | --- |
| `src/factory/` | The gate (contract and plan schemas, tree builder, auto-merge rule, check runner, `doctor`, the service that reports `factory/gate`) and the daemon (intake, planner and acceptance author, back-translation, builder and reviewer runs, decisions, sync and acceptance, agent sandbox, credential scan, quota records) |
| `tests/` | The factory's own tests, on a fixture repository with scripted agents |
| `.github/ISSUE_TEMPLATE/` | The form a request is filed with |
| `factory.yaml` | The targets the factory may act on, and which model does which work |
| `ops/` | Per-phase setup and exit tests, and the two sandbox packages |
| `docs/council/` | The design and how it was reached |

Nothing in `src/factory/` is an agent. It is deterministic code that runs inside WSL and starts
the vendors' own command-line tools in containers.

## Using it

File an issue with the "Factory request" form and run `factory daemon run` inside WSL. The
planner answers with a brief, a pull request to approve or reply to. Once it is approved the
work is built and merged without you, and comes back as an evidence report to approve. If a
decision is needed in between, it arrives as a small pull request with a recommendation. See
[`ops/phase3/README.md`](ops/phase3/README.md) for the commands and
[`ops/phase2/README.md`](ops/phase2/README.md) for the sandbox the agents run in.
