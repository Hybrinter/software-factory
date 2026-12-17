"""The `factory` command."""

from __future__ import annotations

import argparse
import json
import os
import re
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
    if args.target:
        return onboard_target(args)
    if not args.owner:
        print("Give --target to have an agent propose a contract for a target in "
              "factory.yaml, or --owner to write a template into a local clone.")
        return 1
    written = scaffold.write(Path(args.path), owner=args.owner)
    for path in written:
        print(f"wrote {path}")
    if not written:
        print("nothing to do: the contract files already exist")
    print("\nNext: edit .factory/repo.yaml so it lists this repository's real checks, commit\n"
          "it through a pull request the owner approves, then run `factory doctor`.")
    return 0


def onboard_target(args: argparse.Namespace) -> int:
    """Have an agent propose a contract for a target, checked and opened as a pull
    request (design section 2.8)."""
    from factory import rulesets
    from factory.daemon import make_daemon
    from factory.github import App
    from factory.onboard import environment_notes

    started = time.monotonic()
    target = repo_config(args.target)
    token = os.environ.get("GH_OWNER_TOKEN")
    notes = environment_notes(target, App("gate"), App("agent"), token)
    if any("is not installed" in note for note in notes):
        print("\n".join(notes))
        return 1
    if token:
        for line in rulesets.apply(target, token):
            print(f"ruleset: {line}")
    daemon = make_daemon(load_config(), log=lambda text: print(text, flush=True),
                         session="init")
    address = daemon.onboard(target, say=lambda text: print(text, flush=True),
                             again=args.again)
    for note in notes:
        print(note)
    if address is None:
        return 1
    print(f"\nProposed in {(time.monotonic() - started) / 60:.0f} minute(s): {address}\n"
          "Read it, correct it if you need to, and approve it. The gate then runs the "
          f"contract's checks and merges it. After that: `factory doctor --target "
          f"{target.name}`.")
    return 0


def cmd_data(args: argparse.Namespace) -> int:
    """Work with the data directories a contract names (design section 2.4.1)."""
    from factory import data
    from factory.service import GateService

    if args.action == "hash":
        try:
            print(data.tree_digest(Path(args.directory)))
        except (data.DataError, OSError) as err:
            print(err)
            return 1
        return 0
    service = GateService(repo_config(args.target))
    service.fetch()
    ref = f"refs/heads/{args.ref or service.config.trunk}"
    try:
        contract = load_contract(service.mirror.read(ref, ".factory/repo.yaml") or b"")
    except ContractError as err:
        print("\n".join(err.problems))
        return 1
    root = service.config.data_dir()
    print(f"data directory for {service.config.name}: {root}")
    if not contract.environment.data:
        print("the contract names no data")
        return 0
    bad = 0
    for mount in contract.environment.data:
        wrong = data.problem(root / mount.path, mount.sha256)
        print(f"  {mount.path}: " + (f"WRONG: {wrong}" if wrong else "ok"))
        bad += bool(wrong)
    return 1 if bad else 0


def cmd_audit(args: argparse.Namespace) -> int:
    """List a target's audit archive and check it against its own hashes."""
    from factory import audit as archive

    target = repo_config(args.target)
    found = archive.entries(state_dir(), target.name, args.slug)
    if not found:
        print(f"no audit archive for {target.name}. A repository keeps one when its contract "
              "says `audit_profile: traceability`.")
        return 0
    bad = 0
    for where, manifest in found:
        problems = [manifest["problem"]] if "problem" in manifest \
            else archive.verify(where, manifest)
        bad += bool(problems)
        image = (manifest.get("image") or {}).get("id") or "-"
        print(f"{manifest.get('archived_at', '?')}  {manifest.get('kind', '?'):13} "
              f"#{manifest.get('pr', '?')} {str(manifest.get('head', ''))[:10]}  "
              f"{manifest.get('state', '?'):7} merged={manifest.get('merged')}  "
              f"seed={manifest.get('seed')}  image={image[:19]}  "
              f"{len(manifest.get('checks', []))} check(s)  "
              + ("INTACT" if not problems else "CHANGED: " + "; ".join(problems)))
        print(f"    {where}")
    return 1 if bad else 0


def cmd_gate_check(args: argparse.Namespace) -> int:
    """Run one check, or the report's rebuild, on a branch or commit, with a seed you
    choose. This is how a failure the gate recorded is reproduced: the same commit, the
    same image and the same seed (design section 2.4.1, `seed_env`)."""
    from factory.gate import read_contract, rebuild_report
    from factory.runner import REPORT_ID
    from factory.service import GateService

    service = GateService(repo_config(args.target))
    service.fetch()
    found = None
    for name in (f"refs/heads/{args.ref}", args.ref):
        found = service.mirror.run("rev-parse", "--verify", "-q", f"{name}^{{commit}}",
                                   check=False)
        if found.returncode == 0:
            break
    if found.returncode != 0:
        print(f"`{args.ref}` is not a branch or commit of {service.config.repo}")
        return 1
    commit = found.stdout.decode().strip()
    try:
        contract = read_contract(service.mirror, commit)
    except ContractError as err:
        print("\n".join(err.problems))
        return 1
    if contract is None:
        print("that commit has no contract")
        return 1
    runner = PodmanRunner(service.mirror, contract, commit,
                          data_root=service.config.data_dir(), seed=args.seed)
    tree = service.mirror.tree(commit)
    if args.check == REPORT_ID and contract.report is not None:
        outcome = rebuild_report(service.mirror, runner, contract, tree)[0]
    else:
        check = contract.check(args.check)
        if check is None or check.run is None:
            print(f"the contract has no check `{args.check}` that the gate runs. It has: "
                  + ", ".join(c.id for c in contract.checks if c.run))
            return 1
        outcome = runner.run(check, tree)
    result = "pass" if outcome.passed else "timed out" if outcome.timed_out else \
        f"not run: {outcome.error}" if outcome.error else f"fail (exit {outcome.exit_code})"
    print(f"{outcome.check_id} on {commit[:10]} with seed {runner.seed}: {result} in "
          f"{outcome.seconds:.0f}s")
    if outcome.tail and (args.output or not outcome.passed):
        print(outcome.tail)
    return 0 if outcome.passed else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    stages = ("component", "feature", "nightly") if args.all_stages else ("component",)
    if args.target:
        from factory.service import GateService

        service = GateService(repo_config(args.target))
        service.fetch()
        repo, ref = service.mirror, f"refs/heads/{args.ref or service.config.trunk}"
        data_root = service.config.data_dir()
    else:
        repo, ref = Repo(args.path), args.ref or "HEAD"
        data_root = Path(args.data_dir) if args.data_dir else None
    report = audit(repo, ref,
                   lambda contract, trusted: PodmanRunner(repo, contract, trusted,
                                                          data_root=data_root),
                   stages, data_root=data_root)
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
    gate runs the repository's checks on it and merges it.

    Given the branch of a pull request the factory already opened this way (the contract
    `factory init` proposed, say) to which the owner has since committed corrections,
    it proposes the same commits again from a new branch and closes the old pull
    request. GitHub goes by the last push that changed the diff, so nothing the App
    pushes on top of the owner's commit, short of changing the content, would do."""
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
    hub = Hub(target, Client(target.repo, app.token))
    if args.branch.startswith(f"{target.work_prefix}owner-"):
        committers = set(workshop.repo.text(
            "log", "--format=%ce", f"{workshop.tip(target.trunk)}..{tip}").split())
        if committers <= {workshop.identity[1]}:
            print(f"Every commit on `{args.branch}` is the factory's. Approve its pull request.")
            return 0
        again = re.fullmatch(r"(.*)-r(\d+)", args.branch)
        head = f"{again.group(1)}-r{int(again.group(2)) + 1}" if again else f"{args.branch}-r2"
        old = next((p["number"] for p in hub.open_pulls()
                    if p["head"] == args.branch and p["base"] == target.trunk), None)
        before = hub.client.get(f"/pulls/{old}") if old else {}
        workshop.push(tip, head)
        body = (before.get("body") or f"A change by the owner, from `{args.branch}`.").rstrip()
        body += ("\n\n---\n\n" + (f"This replaces #{old}. " if old else "")
                 + "It holds the same commits with the owner's corrections, on a branch only "
                 "the factory has pushed, so that the owner's approval counts. Approve this "
                 "pull request and the gate runs the repository's checks on this commit and "
                 "merges it.\n")
        number = hub.ensure_pr(head, target.trunk, args.title or before.get("title")
                               or f"Owner change from {args.branch}", body)
        if old:
            hub.comment(old, f"Replaced by #{number}, which holds this branch with your "
                        "corrections. Approve that one. GitHub does not count your approval "
                        "here, because the last push that changed this pull request was yours.")
            hub.client.request("PATCH", f"/pulls/{old}", {"state": "closed"})
            workshop.delete(args.branch)
        print(f"https://github.com/{target.repo}/pull/{number}")
        return 0
    name = args.branch.replace("/", "-")
    head = f"{target.work_prefix}owner-{name}"
    workshop.push(tip, head)
    title = args.title or workshop.repo.text("log", "-1", "--format=%s", tip).strip()
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else (
        f"A change by the owner, from `{args.branch}` at `{tip[:10]}`.")
    body += ("\n\n---\n\nOpened by the factory so that the owner can approve it. Approve "
             "this pull request and the gate runs the repository's checks on this commit "
             "and merges it.\n")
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

    init = commands.add_parser(
        "init", help="bring a repository into the factory: propose its contract")
    init.add_argument("--target", help="a target from factory.yaml: an agent reads the "
                      "repository and opens a pull request proposing the contract")
    init.add_argument("--again", action="store_true",
                      help="with --target: propose again although the trunk has a contract")
    init.add_argument("--path", default=".", help="without --target: a local clone to write "
                      "a template contract into")
    init.add_argument("--owner", help="without --target: GitHub login of the approver")
    init.set_defaults(run=cmd_init)

    data = commands.add_parser("data", help="the data directories a contract names")
    data_commands = data.add_subparsers(dest="action", required=True)
    hashed = data_commands.add_parser("hash", help="print the hash a contract states for a "
                                      "directory")
    hashed.add_argument("directory")
    hashed.set_defaults(run=cmd_data)
    checked = data_commands.add_parser("check", help="compare this machine's data with a "
                                       "target's contract")
    checked.add_argument("--target", required=True)
    checked.add_argument("--ref", help="a branch; default: the trunk")
    checked.set_defaults(run=cmd_data)

    archive = commands.add_parser("audit", help="list a target's audit archive and verify it")
    archive.add_argument("--target", required=True)
    archive.add_argument("--slug", help="one feature only")
    archive.set_defaults(run=cmd_audit)

    doctor = commands.add_parser("doctor", help="audit what a repository's checks cover")
    doctor.add_argument("--target", help="a target from factory.yaml; audits its trunk")
    doctor.add_argument("--path", default=".", help="a local clone, when --target is not given")
    doctor.add_argument("--ref", help="branch or commit to audit")
    doctor.add_argument("--data-dir", help="with --path: where the repository's data "
                        "directories are kept on this machine")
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
    one = gate_commands.add_parser(
        "check", help="run one check on a commit with a given seed, to reproduce a result")
    one.add_argument("--target", required=True)
    one.add_argument("--ref", required=True, help="a branch or a commit")
    one.add_argument("--check", required=True, help="a check's id, or `report`")
    one.add_argument("--seed", help="the seed to run with; default: a new one")
    one.add_argument("--output", action="store_true", help="print the output of a pass too")
    one.set_defaults(run=cmd_gate_check)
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
