# Phase 1: gate and contract

> **Finished.** This phase's exit test, scenarios, fixtures and recorded results were removed
> from the tree once it passed. They are at the Git tag `archive/phases-0-5`; where this page names a
> script or result that is not here, look there.

The exit test for phase 1 of the build plan (design section 3): the gate, with no agents, on
pull requests against a small numerical Python package.

| File | What it is |
| --- | --- |
| `scenario.py` | The feature, the four changes that must merge and the seventeen that must not |
| `local_test.py` | Runs the scenario on a local repository, with real containers and no GitHub |
| `exit_test.py` | Runs it through real pull requests on the sandbox branches |
| `workspace.py` | A scratch clone for scripted commits |
| `../sandbox/quadlab/` | The target package as it stands on `sandbox/main`, with its contract |

## Running

Inside WSL, from the repository root:

```sh
export UV_PROJECT_ENVIRONMENT=~/.cache/software-factory/venv   # keep the venv off the Windows mount
uv run pytest                                   # the gate's own tests, about five seconds
uv run python ops/phase1/local_test.py          # about a minute
GH_OWNER_TOKEN=... uv run python ops/phase1/exit_test.py --target quadlab
```

`exit_test.py` opens about 27 pull requests and closes all but the briefs and the one good
component, which the gate merges into throwaway feature branches. It uses the owner's token
only to approve the briefs and, the first time, the package itself.

## Result on 2026-12-16

37 of 37 steps as required, on GitHub.

| Exit test requirement | Result |
| --- | --- |
| Passes a good PR | Green; both acceptance checks shown red before the component |
| Passes a rename, a deletion, and a new unit test outside the component's paths | Green |
| Holds a PR that is behind as pending | Pending, with the check left in progress |
| Rejects sixteen scripted tamper PRs | Seventeen rejected, each with `factory/gate` reported as a failure |
| `doctor` flags a check that passes with its covered paths deleted | Flagged |

The seventeen tampers: an edited test, a deleted test, a loosened tolerance, an added skip, a
changed lock file, an edited contract, an altered acceptance check, a symlink, an agent hook
file, a nested `CLAUDE.md`, a nested `.mcp.json`, a rename out of scope, an edited `conftest.py`,
an edited plan, an oversized change, a wrong implementation, and an acceptance check that
already passes on the base.

Also exercised on GitHub: the first contract and two briefs waited for the owner, went green on
approval and were merged by the gate; the gate merged the good component with no approval; and
the finished feature was reported green and left open for the owner.

## Not in phase 1

- **The reviewer** (condition 5 of the auto-merge rule) needs agents and arrives in phase 2.
- **Sync and decision pull requests** are refused as "not implemented yet". The acceptance rule
  checks that every row was promoted and that every check passes, but does not yet read the
  red-then-green records. All three belong to phase 3.
- **`factory init`** writes a conservative template contract. It does not yet install rulesets
  or open a pull request, and proposing a repository's real checks is an agent's job.
- **The gate runs under the owner's Linux account.** The design gives it its own user; that
  separation matters once agents run on the same machine, in phase 2.
- **The gate is a command, not a service.** `factory gate poll` exists; nothing starts it at
  boot yet.
- **Data mounts** in a contract are refused, and flaky-check detection is not built (phase 5).
- A workflow-file tamper is not in the GitHub run, because GitHub itself refuses that push from
  the agent App. The local tests cover it.
