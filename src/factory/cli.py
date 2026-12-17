"""The `factory` command."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from factory import scaffold
from factory.config import repo_config
from factory.contract import ContractError, load_contract
from factory.doctor import audit
from factory.gate import State
from factory.git import Repo
from factory.github import state_dir
from factory.runner import PodmanRunner


def cmd_contract_check(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(Path(args.file).read_text())
    except ContractError as err:
        print("\n".join(err.problems))
        return 1
    print(f"valid: {len(contract.checks)} checks, {len(contract.automerge)} automerge rules")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    written = scaffold.write(Path(args.path), owner=args.owner)
    for path in written:
        print(f"wrote {path}")
    if not written:
        print("nothing to do: the contract files already exist")
    print("\nNext: edit .factory/repo.yaml so it lists this repository's real checks, commit\n"
          "it through a pull request the owner approves, then run `factory doctor`.")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    stages = ("component", "feature", "nightly") if args.all_stages else ("component",)
    if args.repo:
        from factory.service import GateService

        service = GateService(repo_config(args.repo))
        service.fetch()
        repo, ref = service.mirror, f"refs/heads/{args.ref or service.config.trunk}"
    else:
        repo, ref = Repo(args.path), args.ref or "HEAD"
    report = audit(repo, ref, lambda contract, trusted: PodmanRunner(repo, contract, trusted),
                   stages)
    print(report.text())
    if args.repo and not report.problems:
        path = state_dir() / "doctor" / f"{args.repo.replace('/', '--')}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"commit": repo.commit(ref), "flagged": report.flagged,
                                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
    return 0 if report.healthy else 1


def _print(number: int, target, verdict) -> None:
    if verdict is None:
        print(f"#{number}: skipped ({target.kind.value})")
        return
    print(f"#{number}: {verdict.state.value.upper()} - {verdict.title}")
    for reason in verdict.reasons + verdict.review_reasons:
        print(f"    {reason}")


def cmd_gate_run(args: argparse.Namespace) -> int:
    from factory.service import GateService

    service = GateService(repo_config(args.repo))
    target, verdict = service.handle(args.pr, merge=not args.no_merge)
    _print(args.pr, target, verdict)
    return 0 if verdict is not None and verdict.state is State.GREEN else 1


def cmd_gate_poll(args: argparse.Namespace) -> int:
    from factory.service import GateService

    service = GateService(repo_config(args.repo))
    while True:
        for number, target, verdict in service.poll_once(merge=not args.no_merge):
            _print(number, target, verdict)
        if args.once:
            return 0
        time.sleep(args.interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="write a starting contract into a repository")
    init.add_argument("--path", default=".")
    init.add_argument("--owner", required=True, help="GitHub login of the approver")
    init.set_defaults(run=cmd_init)

    doctor = commands.add_parser("doctor", help="audit what a repository's checks cover")
    doctor.add_argument("--repo", help="owner/name from factory.yaml; audits its trunk")
    doctor.add_argument("--path", default=".", help="a local clone, when --repo is not given")
    doctor.add_argument("--ref", help="branch or commit to audit")
    doctor.add_argument("--all-stages", action="store_true",
                        help="also run feature-stage and nightly checks, which can be slow")
    doctor.set_defaults(run=cmd_doctor)

    contract = commands.add_parser("contract", help="work with a repo.yaml file")
    contract_commands = contract.add_subparsers(dest="action", required=True)
    check = contract_commands.add_parser("check", help="validate a contract file")
    check.add_argument("file")
    check.set_defaults(run=cmd_contract_check)

    gate = commands.add_parser("gate", help="evaluate pull requests")
    gate_commands = gate.add_subparsers(dest="action", required=True)
    run = gate_commands.add_parser("run", help="evaluate one pull request")
    run.add_argument("--repo", required=True)
    run.add_argument("--pr", type=int, required=True)
    run.add_argument("--no-merge", action="store_true", help="report the check but never merge")
    run.set_defaults(run=cmd_gate_run)
    poll = gate_commands.add_parser("poll", help="evaluate every open pull request")
    poll.add_argument("--repo", required=True)
    poll.add_argument("--once", action="store_true")
    poll.add_argument("--interval", type=int, default=60)
    poll.add_argument("--no-merge", action="store_true")
    poll.set_defaults(run=cmd_gate_poll)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
