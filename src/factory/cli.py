"""The `factory` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from factory import scaffold
from factory.config import load_config, repo_config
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
    if args.target:
        from factory.service import GateService

        service = GateService(repo_config(args.target))
        service.fetch()
        repo, ref = service.mirror, f"refs/heads/{args.ref or service.config.trunk}"
    else:
        repo, ref = Repo(args.path), args.ref or "HEAD"
    report = audit(repo, ref, lambda contract, trusted: PodmanRunner(repo, contract, trusted),
                   stages)
    print(report.text())
    if args.target and not report.problems:
        path = state_dir() / "doctor" / f"{service.config.name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"commit": repo.commit(ref), "flagged": report.flagged,
                                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
    return 0 if report.healthy else 1


def cmd_rulesets(args: argparse.Namespace) -> int:
    from factory import rulesets

    token = os.environ.get("GH_OWNER_TOKEN")
    if not token:
        print("GH_OWNER_TOKEN is not set. Rulesets need the owner's token; the factory's "
              "Apps cannot change them.")
        return 1
    for line in rulesets.apply(repo_config(args.target), token):
        print(line)
    return 0


def _print(number: int, target, verdict) -> None:
    if verdict is None:
        print(f"#{number}: skipped ({target.kind.value})")
        return
    print(f"#{number}: {verdict.state.value.upper()} - {verdict.title}")
    for reason in verdict.reasons + verdict.review_reasons:
        print(f"    {reason}")


def verdict_json(target, verdict) -> dict:
    """What the daemon needs to know about a gate decision."""
    if verdict is None:
        return {"kind": target.kind.value, "state": None, "why": target.why}
    return {
        "kind": target.kind.value, "state": verdict.state.value, "title": verdict.title,
        "slug": target.slug, "component": target.component,
        "waiting": verdict.waiting, "merged": verdict.merged, "reasons": verdict.reasons,
        "review_reasons": verdict.review_reasons,
        "checks": [{"id": o.check_id, "passed": o.passed, "timed_out": o.timed_out,
                    "tail": "" if o.passed else o.tail[-3000:]} for o in verdict.outcomes],
    }


def cmd_gate_run(args: argparse.Namespace) -> int:
    from factory.service import GateService

    service = GateService(repo_config(args.target))
    target, verdict = service.handle(args.pr, merge=not args.no_merge)
    if args.json:
        print(json.dumps(verdict_json(target, verdict)))
        return 0
    _print(args.pr, target, verdict)
    return 0 if verdict is not None and verdict.state is State.GREEN else 1


def cmd_gate_poll(args: argparse.Namespace) -> int:
    from factory.service import GateService

    service = GateService(repo_config(args.target))
    while True:
        for number, target, verdict in service.poll_once(merge=not args.no_merge):
            _print(number, target, verdict)
        if args.once:
            return 0
        time.sleep(args.interval)


def cmd_daemon_add(args: argparse.Namespace) -> int:
    from factory.store import Store

    target = repo_config(args.target)
    Store(state_dir() / "factory.db").add_feature(target.name, args.slug)
    print(f"queued {target.name}/{args.slug} ({target.feature_branch(args.slug)})")
    return 0


def cmd_daemon_run(args: argparse.Namespace) -> int:
    from factory.daemon import make_daemon

    daemon = make_daemon(load_config())
    daemon.run(until_idle=args.until_idle, interval=args.interval)
    return 0


def cmd_daemon_status(args: argparse.Namespace) -> int:
    from factory.daemon import quota_report
    from factory.store import Store

    store = Store(state_dir() / "factory.db")
    if args.report:
        print(json.dumps(quota_report(store), indent=2))
        return 0
    for vendor in ("claude", "agy"):
        parked = store.parked(vendor)
        if parked:
            until = time.strftime("%Y-%m-%d %H:%M", time.localtime(parked[0]))
            print(f"{vendor}: parked until {until} ({parked[1]})")
    for request in store.requests():
        pulls = ", ".join(f"{name} #{number}" for name, number in (
            ("brief", request.brief_pr), ("sync", request.sync_pr),
            ("acceptance", request.acceptance_pr)) if number)
        touches = len(store.touches(request.target, request.slug))
        print(f"{request.target}/{request.slug} (request #{request.issue}, {request.kind}): "
              f"{request.state}; {touches} owner touch(es){'; ' + pulls if pulls else ''}. "
              f"{request.note or ''}")
    for state in store.components():
        pr = f"#{state.pr}" if state.pr else "-"
        print(f"{state.target}/{state.slug}/{state.component}: {state.state} "
              f"(attempts {state.attempts}, blocks {state.blocks}, {pr}) {state.note or ''}")
    for decision in store.decisions():
        summary = (decision.proposal or {}).get("summary", "")
        pr = f" #{decision.pr}" if decision.pr else ""
        print(f"{decision.target}/{decision.slug}/{decision.component} decision "
              f"D{decision.number}: {decision.state} ({decision.cause}){pr} {summary}")
    return 0


def cmd_daemon_retry(args: argparse.Namespace) -> int:
    """Put stopped work back in the queue. This is the owner's own decision, made at
    the command line instead of on GitHub."""
    from factory import store as st

    target = repo_config(args.target)
    store = st.Store(state_dir() / "factory.db")
    if args.component:
        state = store.component(target.name, args.slug, args.component)
        if state.state != st.DECISION:
            print(f"{args.component} is {state.state}, not waiting for a decision")
            return 1
        decision = store.active_decision(target.name, args.slug, args.component)
        if decision is not None:
            decision.state = st.D_REPLACED
            store.save_decision(decision)
        state.state, state.attempts, state.blocks, state.review_failures = st.READY, 0, 0, 0
        state.note = "put back in the queue by the owner"
        store.save(state)
        print(f"{target.name}/{args.slug}/{args.component}: ready")
        return 0
    request = store.request_for(target.name, args.slug)
    if request is None or request.state != st.R_STOPPED:
        print(f"{args.slug} is not a stopped request")
        return 1
    # It resumes where its pull requests show it had got to.
    request.state = st.R_BUILDING if store.components(target.name, args.slug) \
        or (target.name, args.slug) in store.features() else st.R_DRAFTING
    request.failures, request.note = 0, "put back in the queue by the owner"
    store.save_request(request)
    print(f"{target.name}/{args.slug}: {request.state}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="write a starting contract into a repository")
    init.add_argument("--path", default=".")
    init.add_argument("--owner", required=True, help="GitHub login of the approver")
    init.set_defaults(run=cmd_init)

    doctor = commands.add_parser("doctor", help="audit what a repository's checks cover")
    doctor.add_argument("--target", help="a target from factory.yaml; audits its trunk")
    doctor.add_argument("--path", default=".", help="a local clone, when --target is not given")
    doctor.add_argument("--ref", help="branch or commit to audit")
    doctor.add_argument("--all-stages", action="store_true",
                        help="also run feature-stage and nightly checks, which can be slow")
    doctor.set_defaults(run=cmd_doctor)

    contract = commands.add_parser("contract", help="work with a repo.yaml file")
    contract_commands = contract.add_subparsers(dest="action", required=True)
    check = contract_commands.add_parser("check", help="validate a contract file")
    check.add_argument("file")
    check.set_defaults(run=cmd_contract_check)

    rules = commands.add_parser("rulesets", help="create or update a target's rulesets")
    rules.add_argument("--target", required=True)
    rules.set_defaults(run=cmd_rulesets)

    gate = commands.add_parser("gate", help="evaluate pull requests")
    gate_commands = gate.add_subparsers(dest="action", required=True)
    run = gate_commands.add_parser("run", help="evaluate one pull request")
    run.add_argument("--target", required=True)
    run.add_argument("--pr", type=int, required=True)
    run.add_argument("--no-merge", action="store_true", help="report the check but never merge")
    run.add_argument("--json", action="store_true", help="print the decision as JSON")
    run.set_defaults(run=cmd_gate_run)
    poll = gate_commands.add_parser("poll", help="evaluate every open pull request")
    poll.add_argument("--target", required=True)
    poll.add_argument("--once", action="store_true")
    poll.add_argument("--interval", type=int, default=60)
    poll.add_argument("--no-merge", action="store_true")
    poll.set_defaults(run=cmd_gate_poll)

    daemon = commands.add_parser("daemon", help="take requests from intake to the trunk")
    daemon_commands = daemon.add_subparsers(dest="action", required=True)
    add = daemon_commands.add_parser("add", help="queue a feature whose brief has merged")
    add.add_argument("--target", required=True)
    add.add_argument("--slug", required=True)
    add.set_defaults(run=cmd_daemon_add)
    loop = daemon_commands.add_parser("run", help="work through the queue")
    loop.add_argument("--until-idle", action="store_true",
                      help="stop when nothing can move, instead of polling")
    loop.add_argument("--interval", type=int, default=60)
    loop.set_defaults(run=cmd_daemon_run)
    retry = daemon_commands.add_parser("retry", help="put stopped work back in the queue")
    retry.add_argument("--target", required=True)
    retry.add_argument("--slug", required=True)
    retry.add_argument("--component", help="a component waiting for a decision")
    retry.set_defaults(run=cmd_daemon_retry)
    status = daemon_commands.add_parser("status", help="where each request and component stands")
    status.add_argument("--report", action="store_true",
                        help="quota per merged component, by builder model, as JSON")
    status.set_defaults(run=cmd_daemon_status)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
