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
| 2. One dark component | Not started | |

The factory is validated on branches of this repository: `sandbox/main` stands in for a target
repository's `main`. It holds a small numerical package and shares no history with this branch.

## Layout

| Path | What it is |
| --- | --- |
| `src/factory/` | The gate: contract and plan schemas, tree builder, auto-merge rule, check runner, `doctor`, and the service that reports `factory/gate` |
| `tests/` | The gate's own tests, on a fixture repository |
| `factory.yaml` | The repositories the factory may act on |
| `ops/` | Per-phase setup and exit tests, and the sandbox package |
| `docs/council/` | The design and how it was reached |

Nothing in `src/factory/` is an agent. It is deterministic code that runs inside WSL; see
[`ops/phase1/README.md`](ops/phase1/README.md) for how to run it.
