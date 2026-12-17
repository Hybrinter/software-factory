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
                    "tail": "" if o.passed else o.tail[-3000:], "log": o.log}
                   for o in verdict.outcomes],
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


def cmd_gate_nightly(args: argparse.Namespace) -> int:
    from factory.service import GateService

    service = GateService(repo_config(args.target))
    found = service.nightly(args.slug or [], ref=args.ref, doctor=not args.no_doctor)
    if args.json:
        print(json.dumps(found))
        return 0
    for branch in found["branches"]:
        print(f"{branch['branch']} at {branch['commit'][:10]}"
              + (f": {branch['problem']}" if branch["problem"] else ""))
        for check in branch["checks"]:
            print(f"    {check['id']} ({check['kind']}): "
                  f"{'pass' if check['passed'] else 'FAIL'} in {check['seconds']:.0f}s")
        if not branch["checks"] and not branch["problem"]:
            print("    no nightly checks")
    doctor = found["doctor"]
    if doctor is not None:
        print("doctor: " + ("healthy" if doctor["healthy"] else "; ".join(
            doctor["problems"] + [f"{c} is flagged" for c in doctor["flagged"]])
            or "not healthy"))
    bad = any(not c["passed"] for b in found["branches"] for c in b["checks"])
    return 1 if bad or any(b["problem"] for b in found["branches"]) else 0


def cmd_propose(args: argparse.Namespace) -> int:
    """Open a pull request into a target's trunk for a change the owner made by hand.

    The pull request is opened by the factory's agent App from a copy of the branch
    that the App pushed. That is what lets the owner approve it: GitHub does not let
    the author of a pull request approve their own, and a trunk's ruleset does not
    count an approval from whoever pushed last. Once the owner approves the commit, the
    gate runs the repository's checks on it and merges it."""
    from factory.daemon import Hub, Workshop, bot_identity
    from factory.github import App, Client

    target = repo_config(args.target)
    app = App("agent")
    workshop = Workshop(target, state_dir() / "daemon" / f"{target.repo.replace('/', '--')}.git",
                        app.token, identity=bot_identity(app.record["slug"]))
    workshop.fetch()
    tip = workshop.tip(args.branch)
    if tip is None:
        print(f"`{args.branch}` is not a branch of {target.repo}. Push it first.")
        return 1
    if workshop.repo.is_ancestor(tip, workshop.tip(target.trunk)):
        print(f"`{args.branch}` holds nothing that `{target.trunk}` does not.")
        return 1
    name = args.branch.replace("/", "-")
    head = f"{target.work_prefix}owner-{name}"
    workshop.push(tip, head)
    title = args.title or workshop.repo.text("log", "-1", "--format=%s", tip).strip()
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else (
        f"A change by the owner, from `{args.branch}` at `{tip[:10]}`.")
    body += ("\n\n---\n\nOpened by the factory so that the owner can approve it. Approve "
             "this pull request and the gate runs the repository's checks on this commit "
             "and merges it.\n")
    hub = Hub(target, Client(target.repo, app.token))
    number = hub.ensure_pr(head, target.trunk, title, body)
    hub.update_pr(number, body, title)
    print(f"https://github.com/{target.repo}/pull/{number}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Print a week's report, or post it on the report issue."""
    from factory import report
    from factory.daemon import make_daemon
    from factory.store import Store
    from factory.upkeep import week_bounds, week_of

    config = load_config()
    week = args.week or week_of(time.time())
    start, end = week_bounds(week)
    so_far = end > time.time()
    if args.post:
        daemon = make_daemon(config)
        posted = daemon.post_report(week, until=time.time() if so_far else None)
        daemon.flush()
        for repo, number in posted.items():
            print(f"https://github.com/{repo}/issues/{number}")
        return 0 if posted else 1
    store = Store(state_dir() / "factory.db")
    records = report.gate_records(state_dir())
    by_repo: dict[str, list[str]] = {}
    for target in config.targets.values():
        by_repo.setdefault(target.repo, []).append(target.name)
    for names in by_repo.values():
        print(report.weekly(store, records, names, start, min(end, time.time()),
                            title=f"Week {week}" + (" so far" if so_far else "")))
    return 0


def cmd_daemon_add(args: argparse.Namespace) -> int:
    from factory.store import Store

    target = repo_config(args.target)
    Store(state_dir() / "factory.db").add_feature(target.name, args.slug)
    print(f"queued {target.name}/{args.slug} ({target.feature_branch(args.slug)})")
    return 0


def cmd_daemon_run(args: argparse.Namespace) -> int:
    import fcntl

    from factory.daemon import make_daemon

    # One daemon at a time: two would each start the other's work again.
    state_dir().mkdir(parents=True, exist_ok=True)
    lock = (state_dir() / "daemon.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("Another factory daemon is running on this machine. Stop it first: "
              "`systemctl --user stop factory-daemon`.")
        return 1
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
    waiting = store.outgoing()
    if waiting:
        print(f"{len(waiting)} message(s) for GitHub are waiting to be sent")
    alive = store.mark("daemon:alive")
    if alive:
        print("the daemon was last idle at "
              + time.strftime("%Y-%m-%d %H:%M", time.localtime(int(alive))))
    week = time.time() - 7 * 86400
    kinds = [i["kind"] for i in store.incidents(week)]
    print(f"in the last seven days: {kinds.count('start')} start(s), "
          f"{kinds.count('error')} error(s), {kinds.count('unreachable')} time(s) GitHub "
          f"could not be reached, {kinds.count('intervention')} thing(s) done by hand")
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
        store.incident("intervention", f"retry {target.name}/{args.slug}/{args.component}")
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
    store.incident("intervention", f"retry {target.name}/{args.slug}")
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
    nightly = gate_commands.add_parser(
        "nightly", help="run the nightly checks on the trunk and open feature branches")
    nightly.add_argument("--target", required=True)
    nightly.add_argument("--slug", action="append", help="a feature in progress; repeatable")
    nightly.add_argument("--ref", help="run on this branch only, and skip the audit")
    nightly.add_argument("--no-doctor", action="store_true", help="skip the audit of the trunk")
    nightly.add_argument("--json", action="store_true")
    nightly.set_defaults(run=cmd_gate_nightly)

    propose = commands.add_parser(
        "propose", help="open a pull request into a trunk for a change the owner made")
    propose.add_argument("--target", required=True)
    propose.add_argument("--branch", required=True, help="a branch already pushed to GitHub")
    propose.add_argument("--title")
    propose.add_argument("--body-file", help="a Markdown file to use as the description")
    propose.set_defaults(run=cmd_propose)

    weekly = commands.add_parser("report", help="the weekly report")
    weekly.add_argument("--week", help="an ISO week such as 2026-W51; default: this week")
    weekly.add_argument("--post", action="store_true",
                        help="post it on the report issue instead of printing it")
    weekly.set_defaults(run=cmd_report)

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
