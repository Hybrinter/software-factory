"""Phase 4 exit test, on GitHub with real agents and the installed daemon (design section 3).

    GH_OWNER_TOKEN=... python ops/phase4/exit_test.py --stamp MMDD-HHMM [stage ...]

Stages: file, run, verify, fallback, condense. `run` exits with status 3 at the moment
WSL is to be shut down from Windows; start WSL again and run `run` with the same stamp.

The daemon under test is not started by this script. It is the systemd service that
`ops/phase4/install.sh` installs, running the installed copy. This script only watches
the daemon's records and GitHub, and does three kinds of thing:

- As the owner, with the owner's token: it files one request and approves the brief
  (Gate 1) and the evidence report (Gate 2). It reads no diff.
- It stops the daemon dead with SIGKILL, service and children, at chosen moments: while
  the planner is running, while the acceptance author is running, while the gate is
  running a component's checks, and while the reviewer is running. Once, while a builder
  is running, it freezes the daemon and asks for all of WSL to be shut down instead,
  which is what a Windows restart does to the daemon. systemd starts the daemon again
  each time.
- It parks Google's queue in the daemon's records before the review, standing in for a
  used-up window, so that the review falls back to a Claude model on the API credit.

Then it checks that nothing was lost and nothing happened twice.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from factory import store as st
from factory.config import load_config
from factory.github import App, Client, state_dir
from factory.intake import REQUEST_LABEL
from factory.report import gate_records
from factory.service import REVIEW_SAME_VENDOR

RESULTS = Path(__file__).parent / "results"
UNIT = "factory-daemon.service"
TARGET = "quadlab"
NOTE = re.compile(r"<!-- factory:note ([0-9a-f]+) -->")
SHUTDOWN = 3

TITLE = "Add the composite midpoint rule"
BODY = """### What

Add the composite midpoint rule beside the trapezoid rule and Simpson's rule.

### Why

It needs no endpoint values, so it can be used on integrands that are not defined at an end of the interval.

### Constraints

- A new module `src/quadlab/midpoint.py` with `midpoint(f, a, b, n) -> float`, taking the same arguments as `trapezoid`. `n` is the number of panels; it must be at least 1, otherwise `ValueError`.
- Do not change `src/quadlab/__init__.py` or any existing test. Callers import `quadlab.midpoint`.
- The brief should have exactly these acceptance rows, in this order:
  1. `midpoint(lambda x: 2 * x + 1, 0.0, 1.0, 1)` equals 2.0 to within 1e-12, because the midpoint rule is exact for straight lines.
  2. `midpoint(math.sin, 0.0, math.pi, 200)` is within 1e-4 of 2.
  3. An `n` below 1 raises `ValueError`.

### Kind

feature

### Target

quadlab
"""

# What must be running, and for how long, before the daemon is stopped. Each fires once.
STOPS = [
    ("plan", "the planner is running", 25),
    ("acceptance", "the acceptance author is running", 25),
    ("build", "a builder is running", 5),  # this one is the WSL shutdown
    ("gate", "the gate is running a component's checks", 3),
    ("review", "the reviewer is running", 6),
]


def sh(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


class Live:
    def __init__(self, stamp: str) -> None:
        self.config = load_config()
        self.target = self.config.target(TARGET)
        self.store = st.Store(state_dir() / "factory.db")
        self.owner = Client(self.target.repo, os.environ["GH_OWNER_TOKEN"])
        self.agent_bot, self.gate_bot = App("agent").bot_login, App("gate").bot_login
        self.failed = 0
        RESULTS.mkdir(exist_ok=True)
        self.path = RESULTS / f"{stamp}.json"
        self.record = json.loads(self.path.read_text()) if self.path.exists() else {
            "stamp": stamp, "issue": None, "started": time.time(), "steps": [], "stops": [],
            "owner": [], "parked": None}

    def save(self) -> None:
        self.path.write_text(json.dumps(self.record, indent=2) + "\n")

    def note(self, ok: bool, name: str, detail: str = "") -> bool:
        self.failed += not ok
        self.record["steps"].append({"ok": ok, "name": name, "detail": detail,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()
        print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {detail[:600]}", flush=True)
        return ok

    def say(self, text: str) -> None:
        print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)

    def as_owner(self, what: str, number: int) -> None:
        self.record["owner"].append({"what": what, "number": number,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()

    def request(self) -> st.RequestState | None:
        return self.store.request(TARGET, self.record["issue"]) if self.record["issue"] else None

    def starts(self) -> list[dict]:
        return [json.loads(i["detail"]) for i in self.store.incidents(self.record["started"])
                if i["kind"] == "start"]

    def containers(self) -> list[str]:
        return sh("podman", "ps", "--all", "--quiet", "--filter",
                  "label=factory.session=daemon").split()

    # -- stage: file -------------------------------------------------------------------
    def file(self) -> None:
        if self.record["issue"]:
            return
        active = sh("systemctl", "--user", "is-active", UNIT)
        if not self.note(active == "active", "the installed daemon is running as a service",
                         f"{UNIT} is {active}; revision "
                         + sh("systemctl", "--user", "show", UNIT, "--property=Environment")[-40:]):
            return
        status, data = self.owner.request("POST", "/issues", {
            "title": TITLE, "body": BODY, "labels": [REQUEST_LABEL]})
        if status != 201:
            self.note(False, "the request could not be filed", str(data)[:200])
            return
        self.record["issue"] = data["number"]
        self.as_owner("filed the request", data["number"])
        self.note(True, "the request is filed", f"#{data['number']}: {TITLE}")

    # -- stage: run --------------------------------------------------------------------
    def due(self) -> tuple[str, str] | None:
        """The next stop whose moment has come, and what is running."""
        done = {stop["at"] for stop in self.record["stops"]}
        running = {run["stage"].split(".")[0]: run for run in self.store.unfinished_runs()}
        for key, what, seconds in STOPS:
            if key in done:
                continue
            if key == "gate":
                component = [c for c in self.store.components(TARGET) if c.state == st.GATE
                             and c.slug == (self.request().slug if self.request() else "")]
                age = sh("pgrep", "-o", "-f", "factory.cli gate run")
                if component and age:
                    started = float(sh("ps", "-o", "etimes=", "-p", age) or 0)
                    if started >= seconds:
                        return key, f"{what} (process {age}, {started:.0f}s)"
            elif key in running and time.time() - running[key]["started_at"] >= seconds:
                run = running[key]
                return key, (f"{what} ({run['model']}, run {run['id']}, "
                             f"{time.time() - run['started_at']:.0f}s in)")
            return None  # stops happen in order
        return None

    def stop(self, key: str, what: str) -> bool:
        """Stop the daemon dead. Returns False when WSL itself is to be shut down."""
        entry = {"at": key, "what": what, "when": time.time(), "starts_before": len(self.starts()),
                 "containers_before": len(self.containers()),
                 "unfinished": [f"{r['stage']}:{r['id']}" for r in self.store.unfinished_runs()]}
        self.record["stops"].append(entry)
        self.save()
        if key == "build":
            # A build takes seconds and the shutdown is given from Windows, by hand. So
            # the daemon is frozen where it stands, and the shutdown finds it there.
            subprocess.run(["systemctl", "--user", "kill", "--signal=STOP", UNIT], check=False)
            entry["how"] = "frozen with SIGSTOP, then WSL shut down from Windows"
            self.save()
            self.say(f"** {what}: shut WSL down now (wsl.exe --shutdown), start it again, and "
                     "run this stage again with the same stamp")
            return False
        entry["how"] = "SIGKILL to the service and its children"
        self.save()
        subprocess.run(["systemctl", "--user", "kill", "--signal=KILL", UNIT], check=False)
        self.say(f"** stopped the daemon with SIGKILL while {what}")
        return True

    def owner_acts(self) -> None:
        request = self.request()
        if request is None or self.store.unfinished_runs():
            return
        for what, number, state in (("the brief", request.brief_pr, st.R_BRIEF),
                                    ("the evidence report", request.acceptance_pr,
                                     st.R_ACCEPTANCE)):
            if request.state != state or not number:
                continue
            pull = self.owner.pull(number)
            head = pull["head"]["sha"]
            if pull["state"] != "open" or any(
                    o["number"] == number and o.get("head") == head for o in self.record["owner"]):
                continue
            if what == "the evidence report" and "Every condition for acceptance holds" \
                    not in (pull.get("body") or ""):
                continue  # the gate has not written its report yet
            status, data = self.owner.request("POST", f"/pulls/{number}/reviews",
                                              {"event": "APPROVE"})
            self.record["owner"].append({"what": f"approved {what}", "number": number,
                                         "head": head,
                                         "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            self.save()
            self.note(status == 200, f"the owner approved {what}", f"#{number} at {head[:10]}"
                      + ("" if status == 200 else f": {str(data)[:200]}"))

    def park_google(self) -> None:
        """Stand in for a used-up Google window, once the checks are written."""
        request = self.request()
        if self.record["parked"] or request is None or request.state != st.R_BUILDING:
            return
        self.store.park("agy", time.time() + 2 * 3600,
                        "phase 4 exit test: standing in for a used-up window")
        self.record["parked"] = time.time()
        self.save()
        self.say("** parked Google's queue for two hours in the daemon's records")

    def run(self, limit_minutes: int) -> int:
        seen = None
        deadline = time.time() + limit_minutes * 60
        while time.time() < deadline:
            request = self.request()
            now = (request.state if request else "not taken on yet",
                   request.note if request else "",
                   tuple(f"{r['stage']}/{r['model']}" for r in self.store.unfinished_runs()),
                   tuple(f"{c.component}:{c.state}" for c in self.store.components(TARGET)
                         if request and c.slug == request.slug),
                   len(self.starts()))
            if now != seen:
                self.say(f"request: {now[0]} ({now[1]}); running: {list(now[2])}; "
                         f"components: {list(now[3])}; daemon starts: {now[4]}")
                seen = now
            if request and request.state in (st.R_DONE, st.R_STOPPED):
                self.note(request.state == st.R_DONE, "the request finished",
                          f"{request.state}: {request.note}")
                return 0
            decisions = [d for d in self.store.decisions(TARGET, request.slug)
                         if d.state in (st.D_OPEN, st.D_MANUAL, st.D_REVIEW)] if request else []
            if decisions:
                self.note(False, "the run needs a decision this script does not take",
                          f"{decisions[0].cause}: {decisions[0].detail[:300]}")
                return 1
            self.park_google()
            due = self.due()
            if due and not self.stop(*due):
                return SHUTDOWN
            self.owner_acts()
            time.sleep(2)
        self.note(False, "the run did not finish in time", f"{limit_minutes} minutes")
        return 1

    # -- stage: verify -----------------------------------------------------------------
    def comments(self, number: int) -> list[dict]:
        return [c for c in self.owner.pages(f"/issues/{number}/comments")
                if c["user"]["login"] == self.agent_bot]

    def verify(self) -> None:
        request = self.request()
        if request is None:
            self.note(False, "there is a request to verify")
            return
        slug, issue = request.slug, request.issue
        stops = self.record["stops"]
        self.note(len(stops) == len(STOPS), "the daemon was stopped at every chosen moment",
                  "; ".join(f"{s['at']}: {s['how']}" for s in stops))
        starts = self.starts()
        cut = [name for start in starts for name in start.get("interrupted") or []]
        self.note(len(starts) >= len(stops) and len(cut) >= 4,
                  "every stop was followed by a start that closed the run it cut off",
                  f"{len(starts)} starts; runs cut off: {cut}; left-overs cleared at each "
                  f"start: {[start.get('cleared') for start in starts]}")
        self.note(request.state == st.R_DONE, "the request finished", f"{request.state}")

        # Nothing twice: one pull request for each branch the factory opened.
        prefix = self.target.work_branch(slug, "")
        feature = self.target.feature_branch(slug)
        pulls = [p for p in self.owner.pages("/pulls?state=all&sort=created&direction=desc")
                 if p["head"]["ref"].startswith(prefix) or p["head"]["ref"] == feature]
        by_head: dict[str, list[int]] = {}
        for pull in pulls:
            by_head.setdefault(pull["head"]["ref"], []).append(pull["number"])
        twice = {head: numbers for head, numbers in by_head.items() if len(numbers) > 1}
        self.note(not twice and len(by_head) >= 3, "no pull request was opened twice",
                  f"{ {head.rsplit('/', 1)[-1]: n for head, n in by_head.items()} }"
                  + (f"; twice: {twice}" if twice else ""))
        unmerged = [p["number"] for p in pulls if not p.get("merged_at")]
        self.note(not unmerged, "every one of them merged", f"not merged: {unmerged}"
                  if unmerged else f"{len(pulls)} pull requests, all merged by the gate")

        # Nothing twice: each message once.
        bodies, markers = [], []
        for number in [issue, *(p["number"] for p in pulls)]:
            for comment in self.comments(number):
                markers += NOTE.findall(comment["body"])
                bodies.append((number, NOTE.sub("", comment["body"]).strip()))
        repeated = sorted({b for b in bodies if bodies.count(b) > 1})
        self.note(len(markers) == len(set(markers)) and not repeated,
                  "no comment was posted twice",
                  f"{len(bodies)} comments by the factory on the request and its pull "
                  f"requests; repeated: {[(n, text[:80]) for n, text in repeated]}")
        self.note(not self.store.outgoing(), "nothing is still waiting to be said",
                  f"{len(self.store.outgoing())} unsent")

        component_pulls = [p for p in pulls if p["head"]["ref"].startswith(prefix)
                           and p["head"]["ref"].rsplit("/", 1)[-1] not in ("brief", "sync")
                           and not p["head"]["ref"].rsplit("/", 1)[-1].startswith("decision")]
        reviews = []
        for pull in component_pulls:
            mine = [r for r in self.owner.pages(f"/pulls/{pull['number']}/reviews")
                    if r["user"]["login"] == self.agent_bot]
            commits = [r["commit_id"] for r in mine]
            reviews += mine
            self.note(len(commits) == len(set(commits)) and bool(commits),
                      f"#{pull['number']} has one review for each commit reviewed",
                      f"{len(commits)} review(s) on {len(set(commits))} commit(s)")
        same_vendor = [r for r in reviews if REVIEW_SAME_VENDOR in (r["body"] or "")]
        credit_runs = [r for r in self.store.runs(TARGET, slug) if r["harness"] == "claude-api"
                       and r["stage"] == "review" and r["ok"]]
        self.note(bool(same_vendor) and bool(credit_runs),
                  "with Google's queue parked, a Claude model reviewed on the API credit",
                  f"{len(same_vendor)} review(s) marked same-vendor; "
                  + "; ".join(f"{r['model']} ${r['cost_usd'] or 0:.4f}" for r in credit_runs))

        # Nothing lost.
        touches = [t["kind"] for t in self.store.touches(TARGET, slug)]
        self.note(touches == ["gate1", "gate2"], "the owner was needed twice, as without stops",
                  f"touches: {touches}; this script approved: "
                  f"{[o['what'] for o in self.record['owner']]}")
        runs = self.store.runs(TARGET, slug)
        builds = [r for r in runs if r["stage"] == "build"]
        counted = [r for r in builds if r["failure"] not in ("interrupted", "usage_limit")]
        states = [c for c in self.store.components(TARGET) if c.slug == slug]
        self.note(all(c.state == st.MERGED for c in states)
                  and sum(c.attempts for c in states) == len(counted),
                  "a run that was cut off cost no attempt",
                  f"{len(builds)} build run(s), {len(builds) - len(counted)} cut off or parked; "
                  f"attempts recorded: {[(c.component, c.attempts) for c in states]}")
        status, data = self.owner.request(
            "GET", f"/contents/src/quadlab/midpoint.py?ref={self.target.trunk}")
        self.note(status == 200, "the feature is on the trunk",
                  f"src/quadlab/midpoint.py on {self.target.trunk}: HTTP {status}")
        issue_state = self.owner.get(f"/issues/{issue}")["state"]
        self.note(issue_state == "closed", "the request is closed", f"#{issue} is {issue_state}")
        branches = [b["name"] for b in self.owner.pages("/branches")
                    if b["name"].startswith(prefix)]
        self.note(not branches, "no working branch is left behind", f"left: {branches}")
        merged = [r for r in gate_records(state_dir()) if r.get("slug") == slug
                  and r.get("merged") and r.get("target") == TARGET]
        self.note(len(merged) >= len(pulls), "the gate has a record of every merge",
                  f"{len(merged)} merge record(s) for {len(pulls)} pull request(s); "
                  f"{sum(1 for r in merged if r.get('settled'))} completed after a stop")
        left = self.containers() if not self.store.unfinished_runs() else []
        self.note(not left, "no container of a stopped daemon is left running", f"{len(left)}")

        parked = self.store.parked("agy")
        if parked and "phase 4 exit test" in parked[1]:
            self.store.park("agy", time.time() - 1, "phase 4 exit test over")
            self.say("Google's queue is no longer parked")

    # -- stage: condense ---------------------------------------------------------------
    def condense(self) -> None:
        """One real condensing run on the API credit, through the daemon's own code."""
        from factory.daemon import make_daemon

        daemon = make_daemon(self.config, log=lambda line: print(line, flush=True))
        lines = [f"tests/unit/test_api.py::test_case_{n} PASSED" for n in range(400)]
        lines[317] = ("tests/unit/test_midpoint.py::test_sine FAILED\nE   AssertionError: "
                      "midpoint(sin, 0, pi, 200) = 1.9999588 differs from 2 by 4.1e-05 > 1e-06")
        state = st.ComponentState(TARGET, "phase4-probe", "condense")
        text = daemon.check_output(state, {"id": "tests", "tail": "\n".join(lines)[-6000:],
                                           "log": None})
        run = self.store.runs(TARGET, "phase4-probe")[-1]
        self.note("condensed from" in text and "midpoint" in text.split("The end of")[0],
                  "a long check output is condensed by a small model",
                  f"{run['harness']} {run['model']}, ${run['cost_usd'] or 0:.4f}, "
                  f"{run['seconds']:.0f}s: " + text.split("\n\n")[1][:300].replace("\n", " "))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stamp", default=time.strftime("%m%d-%H%M"))
    parser.add_argument("--minutes", type=int, default=150)
    parser.add_argument("stages", nargs="*", default=["file", "run", "verify"])
    args = parser.parse_args()
    live = Live(args.stamp)
    print(f"stamp {args.stamp}", flush=True)
    for stage in args.stages:
        if stage == "run":
            code = live.run(args.minutes)
            if code:
                return code
        else:
            getattr(live, stage)()
    return 1 if live.failed else 0


if __name__ == "__main__":
    sys.exit(main())
