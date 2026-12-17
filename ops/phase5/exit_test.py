"""Phase 5 exit test, on GitHub with real agents and the installed daemon (design section 3).

    GH_OWNER_TOKEN=... python ops/phase5/exit_test.py --stamp MMDD-HHMM [stage ...]

Stages, in order: seed, data, init, correct, contract, doctor, analysis, verify, tamper,
explore, audit, upkeep. Each can be run again with the same stamp; what is done is not
redone. A component that the contract keeps for the owner stops the `analysis` stage until
it is run again with `--reviewed <pull request>`, which is how whoever runs this says that
the diff was read.

The two halves of the phase's exit test:

1. *A third repository is onboarded.* `seed` pushes the `statlab` package (kept in
   `ops/sandbox/statlab/`, with no contract, no Containerfile and no CODEOWNERS) as the
   first commit of a new branch that stands in for another repository's `main`, and
   `data` puts its reference readings on this machine, outside git. `init` runs
   `factory init --target statlab`. `correct` has the owner change one line of the
   proposal. `contract` approves it and waits for the gate to merge it. `doctor` runs
   `factory doctor` and the data check.
2. *An analysis yields a report whose numbers regenerate.* `analysis` files an analysis
   request and follows it through both gates. `verify` checks the report, rebuilds it
   again with new seeds, and fits the same line itself from the data. `tamper` changes
   one digit of the committed report by hand and asks for that to be merged.

`explore` files an explore request. `audit` reads the audit archive. `upkeep` runs the
nightly stage once and prints the week's report.

The daemon and the gate under test are the systemd service `ops/phase4/install.sh`
installs. This script never runs an agent or the gate itself, except through the
commands an owner would type (`factory init`, `factory propose`, `factory doctor`,
`factory data check`, `factory gate check`, `factory audit`). As the owner, with the
owner's token, it files two requests, edits two files in the browser's stead, and
approves the contract, the brief, each component named with `--reviewed`, the evidence
report and the hand-edited report.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from factory import data as datadirs
from factory import store as st
from factory.config import load_config
from factory.contract import ContractError, load_contract
from factory.daemon import Workshop, bot_identity
from factory.github import App, Client, call, state_dir
from factory.intake import REQUEST_LABEL
from factory.onboard import BRANCH_NAME
from factory.report import gate_records

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
PACKAGE = HERE.parent / "sandbox" / "statlab"
DATA = HERE.parent / "sandbox" / "statlab-data" / "data"
UNIT = "factory-daemon.service"
TARGET = "statlab"
SKIP = {"__pycache__", ".pytest_cache", ".hypothesis", ".ruff_cache", "data"}
NUMBER = re.compile(r"[-+]?\d+\.\d+(?:[eE][-+]?\d+)?")

ANALYSIS_TITLE = "Do the calibration readings drift?"
ANALYSIS_BODY = """### What

A report that says whether the bench's reference readings drift over time, and by how much.

### Why

The bench is recalibrated when the drift over a year would pass 0.5 V. We need to know how close that is.

### Constraints

- Fit a straight line to reading against day by ordinary least squares. Report the slope in volts per day, and what it comes to over 365 days.
- Give a 95% bootstrap interval for the slope: resample the (day, reading) pairs 2000 times with a fixed seed that the report states, and take the 2.5th and 97.5th percentiles of the slopes.
- Standard library only.
- The new code goes in `src/statlab/trend.py`. `python -m statlab.report` writes the report as `reports/drift.md`, beside the summary it already writes.
- The report says in one sentence whether the interval excludes zero, and in one sentence whether the drift over 365 days passes 0.5 V.

### Kind

analysis

### Target

statlab
"""

EXPLORE_TITLE = "Would a robust slope change the drift answer?"
EXPLORE_BODY = """### What

Find out whether a robust estimate of the slope of reading against day (Theil-Sen: the median of the slopes of all pairs) differs from the least-squares slope on the reference readings by enough to matter.

### Why

A few bad days on the bench should not decide when it is recalibrated. If the two slopes agree, we keep least squares.

### Constraints

- Change nothing that would merge. Scratch code is fine.
- Say what the two slopes are, and whether it is worth a request to add the robust one.

### Kind

explore

### Target

statlab
"""


def sh(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def least_squares(pairs: list[tuple[float, float]]) -> float:
    """The slope of the straight line through the pairs. This script's own fit, so that
    the report's number is compared with one the factory's agents did not write."""
    n = len(pairs)
    mean_x = sum(x for x, _y in pairs) / n
    mean_y = sum(y for _x, y in pairs) / n
    return sum((x - mean_x) * (y - mean_y) for x, y in pairs) \
        / sum((x - mean_x) ** 2 for x, _y in pairs)


class Patient(Client):
    """The owner's client. A read that fails because GitHub could not be reached is
    asked again; anything that changes something is sent once."""

    def request(self, method: str, path: str, body=None):
        for attempt in range(8):
            try:
                return super().request(method, path, body)
            except OSError:
                if method != "GET" or attempt == 7:
                    raise
                time.sleep(15)


class Live:
    def __init__(self, stamp: str) -> None:
        self.stamp = stamp
        self.config = load_config()
        self.target = self.config.target(TARGET)
        self.store = st.Store(state_dir() / "factory.db")
        self.token = os.environ["GH_OWNER_TOKEN"]
        self.owner = Patient(self.target.repo, self.token)
        self.agent_bot, self.gate_bot = App("agent").bot_login, App("gate").bot_login
        self.failed = 0
        self.reviewed: set[int] = set()
        RESULTS.mkdir(exist_ok=True)
        self.path = RESULTS / f"{stamp}.json"
        self.record = json.loads(self.path.read_text()) if self.path.exists() else {
            "stamp": stamp, "started": time.time(), "steps": [], "owner": [], "seconds": {}}

    # -- helpers -----------------------------------------------------------------------
    def save(self) -> None:
        # Nothing recorded here names the account this ran as.
        text = json.dumps(self.record, indent=2).replace(str(Path.home()), "~")
        self.path.write_text(text + "\n")

    def note(self, ok: bool, name: str, detail: str = "") -> bool:
        detail = detail.replace(str(Path.home()), "~")
        self.failed += not ok
        self.record["steps"].append({"ok": ok, "name": name, "detail": detail,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()
        print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {detail[:900]}", flush=True)
        return ok

    def say(self, text: str) -> None:
        print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)

    def as_owner(self, what: str, number: int | None = None, head: str | None = None) -> None:
        self.record["owner"].append({"what": what, "number": number, "head": head,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()

    def factory(self, *args: str, env: dict | None = None, timeout: int = 3600
                ) -> tuple[int, str]:
        """One of the factory's commands, as the owner would type it."""
        self.say("$ factory " + " ".join(args))
        for attempt in range(6):
            done = subprocess.run([sys.executable, "-m", "factory.cli", *args], text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  env={**os.environ, **(env or {})}, timeout=timeout)
            away = any(text in done.stdout for text in (
                "Could not resolve host", "name resolution", "UNEXPECTED_EOF", "read operation timed out"))
            if done.returncode == 0 or not away or attempt == 5:
                break
            self.say("GitHub could not be reached; the command is run again")
            time.sleep(20)
        return done.returncode, done.stdout.strip()

    def workshop(self) -> Workshop:
        app = App("agent")
        return Workshop(self.target, state_dir() / "init"
                        / f"{self.target.repo.replace('/', '--')}.git", app.token,
                        identity=bot_identity(app.record["slug"]))

    def content(self, path: str, ref: str) -> tuple[str | None, str | None]:
        """A file's text and blob at a branch, read from GitHub."""
        status, data = self.owner.request("GET", f"/contents/{path}?ref={ref}")
        if status != 200 or not isinstance(data, dict):
            return None, None
        return base64.b64decode(data["content"]).decode("utf-8"), data["sha"]

    def owner_edits(self, path: str, branch: str, text: str, blob: str, message: str) -> bool:
        """Commit one file as the owner, the way the pencil in the browser does. The
        commit carries the account's public no-reply address, never a private one."""
        _status, me = call("GET", "/user", token=self.token)
        who = {"name": me["login"],
               "email": f"{me['id']}+{me['login']}@users.noreply.github.com"}
        status, data = self.owner.request("PUT", f"/contents/{path}", {
            "message": message, "branch": branch, "sha": blob, "author": who, "committer": who,
            "content": base64.b64encode(text.encode("utf-8")).decode()})
        if status not in (200, 201):
            return self.note(False, f"the owner could not edit {path}", str(data)[:300])
        self.as_owner(f"edited {path} on {branch}", head=data["commit"]["sha"])
        return True

    def approve(self, number: int, what: str) -> str | None:
        pull = self.owner.pull(number)
        head = pull["head"]["sha"]
        status, data = self.owner.request("POST", f"/pulls/{number}/reviews",
                                          {"event": "APPROVE"})
        self.as_owner(f"approved {what}", number, head)
        self.note(status == 200, f"the owner approved {what}", f"#{number} at {head[:10]}"
                  + ("" if status == 200 else f": {str(data)[:200]}"))
        return head if status == 200 else None

    def gate_said(self, sha: str) -> dict | None:
        """The gate's finished `factory/gate` check on a commit, if there is one."""
        status, data = self.owner.request("GET", f"/commits/{sha}/check-runs?per_page=100")
        runs = [r for r in (data or {}).get("check_runs", []) if r["name"] == "factory/gate"
                and r["status"] == "completed"] if status == 200 else []
        runs.sort(key=lambda r: r["completed_at"] or "")
        return runs[-1] if runs else None

    def wait(self, what: str, done, minutes: float, every: float = 10):
        deadline = time.time() + minutes * 60
        while time.time() < deadline:
            try:
                found = done()
            except OSError as err:  # GitHub could not be reached; ask again
                self.say(f"waiting for {what}: {err}")
                found = None
            if found:
                return found
            time.sleep(every)
        self.note(False, f"{what} did not happen in time", f"{minutes:g} minutes")
        return None

    # -- stage: seed -------------------------------------------------------------------
    def seed(self) -> None:
        active = sh("systemctl", "--user", "is-active", UNIT)
        revision = sh("systemctl", "--user", "show", UNIT, "--property=Environment")
        self.note(active == "active", "the installed daemon is running as a service",
                  f"{UNIT} is {active}; " + " ".join(
                      part for part in revision.split() if "FACTORY_REVISION" in part))
        workshop = self.workshop()
        workshop.fetch()
        trunk = self.target.trunk
        if workshop.tip(trunk) is not None:
            self.note(True, f"{trunk} exists", workshop.tip(trunk)[:10])
            return
        repo, changes = workshop.repo, []
        for path in sorted(PACKAGE.rglob("*")):
            if not path.is_file() or SKIP & set(path.relative_to(PACKAGE).parts) \
                    or path.suffix == ".pyc":
                continue
            content = path.read_bytes()
            if b"\r" in content:
                self.note(False, "the package has a file with Windows line ends", str(path))
                return
            blob = repo.run("hash-object", "-w", "--stdin", stdin=content).stdout.decode().strip()
            changes.append(("100644", blob, path.relative_to(PACKAGE).as_posix()))
        empty = repo.run("hash-object", "-w", "-t", "tree", "--stdin", stdin=b""
                         ).stdout.decode().strip()
        name, email = workshop.identity
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
        root = repo.run("commit-tree", repo.build_tree(empty, changes), env=env,
                        stdin=b"statlab: summary statistics for the calibration bench\n"
                        ).stdout.decode().strip()
        workshop.push(root, trunk, force=False)
        names = [path for _mode, _blob, path in changes]
        self.note(not any(p.startswith(".factory/") or p == "CODEOWNERS" for p in names),
                  f"{trunk} starts as a repository the factory has never seen",
                  f"{root[:10]}: {len(names)} files, no .factory/, no CODEOWNERS: "
                  + ", ".join(names))

    # -- stage: data -------------------------------------------------------------------
    def data(self) -> None:
        where = self.target.data_dir() / "data"
        wanted = datadirs.tree_digest(DATA / "reference")
        if not (where / "reference").is_dir() \
                or datadirs.tree_digest(where / "reference") != wanted:
            if any(b"\r" in p.read_bytes() for p in DATA.rglob("*") if p.is_file()):
                self.note(False, "the data has a file with Windows line ends", str(DATA))
                return
            where.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(where, ignore_errors=True)
            shutil.copytree(DATA, where)
        files = [p for p in (where / "reference").rglob("*") if p.is_file()]
        self.note(datadirs.tree_digest(where / "reference") == wanted,
                  "the reference data is on this machine, outside git",
                  f"{where}/reference: {len(files)} files, "
                  f"{sum(p.stat().st_size for p in files)} bytes, sha256 {wanted}")
        self.record["data_sha256"] = wanted
        self.save()

    # -- stage: init -------------------------------------------------------------------
    def proposal(self) -> tuple[str, int] | None:
        """The branch and number of the open contract proposal."""
        branch = f"{self.target.work_prefix}{BRANCH_NAME}"
        pulls = [p for p in self.owner.pages("/pulls?state=open")
                 if p["head"]["ref"] == branch and p["base"]["ref"] == self.target.trunk]
        return (branch, pulls[0]["number"]) if pulls else None

    def init(self) -> None:
        if self.record.get("contract_pr"):
            if not any(s["name"] == "the proposed contract is valid"
                       for s in self.record["steps"]):
                self.read_proposal()
            return
        text, _blob = self.content(".factory/repo.yaml", self.target.trunk)
        if text is not None:
            self.note(False, "the trunk already has a contract", "nothing to onboard")
            return
        started = time.time()
        self.note(True, "the code under test", " ".join(
            part for part in sh("systemctl", "--user", "show", UNIT, "--property=Environment"
                                ).split() if "FACTORY_REVISION" in part))
        code, out = self.factory("init", "--target", TARGET)
        seconds = time.time() - started
        print(out, flush=True)
        found = re.search(r"/pull/(\d+)", out)
        self.record["seconds"]["factory init"] = round(seconds)
        if not self.note(code == 0 and bool(found), "`factory init` proposed a contract",
                         f"{seconds / 60:.1f} minutes; "
                         + (out.splitlines()[-4] if code == 0 and found else out[-600:])):
            return
        self.record["contract_pr"] = int(found.group(1))
        self.save()
        rounds = len(re.findall(r"^round \d+", out, re.M))
        runs = [r for r in self.store.runs(TARGET) if r["stage"] == "onboard"
                and r["started_at"] >= started - 5]
        self.note(True, "what the proposal cost",
                  f"{rounds} round(s) of the agent; "
                  + "; ".join(f"{r['model']} {r['seconds']:.0f}s" for r in runs))
        rules = {r["name"] for r in self.owner.get("/rulesets")}
        self.note({f"{TARGET}-trunk", f"{TARGET}-feature"} <= rules,
                  "`factory init` put the target's rulesets in place",
                  ", ".join(line for line in out.splitlines() if line.startswith("ruleset:")))
        self.read_proposal()

    def read_proposal(self) -> None:
        branch = f"{self.target.work_prefix}{BRANCH_NAME}"
        text, _blob = self.content(".factory/repo.yaml", branch)
        try:
            contract = load_contract((text or "").encode())
        except ContractError as err:
            self.note(False, "the proposed contract is valid", "; ".join(err.problems))
            return
        self.note(True, "the proposed contract is valid",
                  "checks: " + ", ".join(f"{c.id} ({c.kind}, {c.stage}): `{c.run}`"
                                         for c in contract.checks))
        mounts = contract.environment.data
        self.note(len(mounts) == 1 and mounts[0].path == "data/reference/"
                  and mounts[0].sha256 == self.record.get("data_sha256"),
                  "it names the data directory with the hash of this machine's copy",
                  "; ".join(f"{m.path} {m.sha256}" for m in mounts) or "no data")
        self.note(contract.report is not None and contract.report.output == "reports/",
                  "it says how the report is built",
                  f"build `{contract.report.build}`, output `{contract.report.output}`, "
                  f"rtol {contract.report.rtol:g}" if contract.report else "no report")
        self.note(bool(contract.environment.seed_env), "it names the seed variable",
                  str(contract.environment.seed_env))
        self.note([a.lower() for a in contract.approvers]
                  == [o.lower() for o in self.target.owners],
                  "only the target's owner approves", ", ".join(contract.approvers))
        pull = self.owner.pull(self.record["contract_pr"])
        body = pull.get("body") or ""
        self.note("What `factory doctor` says" in body and "What to do" in body,
                  "the pull request carries the audit and what to do next",
                  f"#{pull['number']} \"{pull['title']}\", {len(body)} characters, changes "
                  f"{pull['changed_files']} file(s): "
                  + ", ".join(f["filename"] for f in
                              self.owner.pages(f"/pulls/{pull['number']}/files")))

    # -- stage: correct ----------------------------------------------------------------
    def correct(self) -> None:
        """The owner corrects the proposal: this repository answers to outside
        reviewers, which no agent could know."""
        number = self.record.get("contract_pr")
        if not number or self.record.get("corrected"):
            return
        branch = f"{self.target.work_prefix}{BRANCH_NAME}"
        text, blob = self.content(".factory/repo.yaml", branch)
        if text is None:
            self.note(False, "the proposal can be read", branch)
            return
        if load_contract(text.encode()).audit_profile != "traceability":
            wanted = text.rstrip("\n") + "\n\n# Kept for the bench's outside reviewers.\n" \
                                         "audit_profile: traceability\n"
            load_contract(wanted.encode())
            if not self.owner_edits(".factory/repo.yaml", branch, wanted, blob,
                                    "Keep an audit archive"):
                return
        tip = self.owner.pull(number)["head"]["sha"]
        code, out = self.factory("propose", "--target", TARGET, "--branch", branch)
        found = re.search(r"/pull/(\d+)\s*$", out)
        if not self.note(code == 0 and bool(found) and int(found.group(1)) != number,
                         "`factory propose` opened the corrected proposal again", out[-300:]):
            return
        again = self.owner.pull(int(found.group(1)))
        old = self.owner.pull(number)
        self.note(again["head"]["sha"] == tip and again["user"]["login"] == self.agent_bot
                  and old["state"] == "closed" and again["body"].startswith(old["body"][:200]),
                  "the new pull request holds the same commits, the owner's included, and "
                  "the first is closed",
                  f"#{again['number']} from {again['head']['ref']} at {tip[:10]}, opened by "
                  f"{again['user']['login']}; #{number} is {old['state']}")
        self.record["first_pr"], self.record["contract_pr"] = number, again["number"]
        self.record["corrected"] = True
        self.save()

    # -- stage: contract ---------------------------------------------------------------
    def contract(self) -> None:
        number = self.record.get("contract_pr")
        if not number:
            return
        pull = self.owner.pull(number)
        if not pull.get("merged"):
            started = time.time()
            head = pull["head"]["sha"]
            if not any(o["number"] == number and o.get("head") == head
                       for o in self.record["owner"]):
                # The gate's own record for this pull request: a check on the commit
                # could have been left by another pull request that held the same commit.
                said = self.wait("the gate's first answer on the proposal", lambda: next(
                    (r for r in reversed(gate_records(state_dir())) if r.get("pr") == number
                     and r.get("target") == TARGET and r.get("head") == head), None), 10)
                if said:
                    self.note(said["state"] == "review" and not said["approved"],
                              "before the owner's approval the gate holds the proposal",
                              f"{said['state']}: " + "; ".join(said["review_reasons"]))
                if not self.approve(number, "the contract"):
                    return
            merged = self.wait("the merge of the contract",
                               lambda: self.owner.pull(number).get("merged"), 30)
            self.record["seconds"]["contract: approval to merge"] = round(time.time() - started)
            if not merged:
                said = self.gate_said(pull["head"]["sha"])
                self.note(False, "the gate merged the contract",
                          json.dumps(said["output"])[:600] if said else "no answer")
                return
        pull = self.owner.pull(number)
        said = self.gate_said(pull["head"]["sha"])
        records = [r for r in gate_records(state_dir()) if r.get("target") == TARGET
                   and r.get("pr") == number and r.get("merged")]
        checks = records[-1]["checks"] if records else []
        self.note(pull["merged_by"]["login"] == self.gate_bot and bool(checks)
                  and all(c["passed"] for c in checks),
                  "the gate ran the proposed contract's checks and merged it",
                  f"#{number} merged by {pull['merged_by']['login']}; "
                  + ", ".join(f"{c['id']} {'passed' if c['passed'] else 'FAILED'} "
                              f"({c['seconds']:.0f}s)" for c in checks)
                  + (f"; {said['output']['title']}" if said else ""))
        text, _blob = self.content(".factory/repo.yaml", self.target.trunk)
        self.note(text is not None and "audit_profile: traceability" in text,
                  "the trunk holds the contract, with the owner's correction",
                  f"{self.target.trunk}: {len((text or '').splitlines())} lines")

    # -- stage: doctor -----------------------------------------------------------------
    def doctor(self) -> None:
        started = time.time()
        code, out = self.factory("doctor", "--target", TARGET)
        self.record["seconds"]["factory doctor"] = round(time.time() - started)
        self.record["doctor"] = out.replace(str(Path.home()), "~")
        print(out, flush=True)
        self.note(code == 0, "`factory doctor` finds the onboarded repository healthy",
                  f"{time.time() - started:.0f}s; exit {code}; "
                  + " | ".join(line.strip() for line in out.splitlines()
                               if "merge" in line.lower() or "review" in line.lower())[:700])
        code, out = self.factory("data", "check", "--target", TARGET)
        self.note(code == 0 and "ok" in out, "`factory data check` finds the data as stated",
                  out.splitlines()[-1].strip())

        # The same check with one reading changed: nothing may run on other data.
        with tempfile.TemporaryDirectory(prefix="factory-p5-data-") as tmp:
            copy = Path(tmp) / TARGET / "data"
            shutil.copytree(self.target.data_dir() / "data", copy)
            readings = copy / "reference" / "calibration.csv"
            lines = readings.read_text().splitlines()
            lines[120] = lines[120][:-1] + str((int(lines[120][-1]) + 1) % 10)
            readings.write_text("\n".join(lines) + "\n")
            code, out = self.factory("gate", "check", "--target", TARGET, "--ref",
                                     self.target.trunk, "--check", "tests",
                                     env={"FACTORY_DATA_DIR": tmp})
            self.note(code != 0 and "does not hold what the contract states" in out,
                      "with one reading changed on this machine, no check runs",
                      f"exit {code}: " + " ".join(out.split())[-500:])

    # -- stages: analysis and explore ---------------------------------------------------
    def request(self, key: str) -> st.RequestState | None:
        issue = self.record.get(key)
        return self.store.request(TARGET, issue) if issue else None

    def file(self, key: str, title: str, body: str) -> None:
        if self.record.get(key):
            return
        status, data = self.owner.request("POST", "/issues", {
            "title": title, "body": body, "labels": [REQUEST_LABEL]})
        if status != 201:
            self.note(False, "the request could not be filed", str(data)[:200])
            return
        self.record[key] = data["number"]
        self.record.setdefault("filed", {})[key] = time.time()
        self.as_owner(f"filed the {key} request", data["number"])
        self.note(True, f"the {key} request is filed", f"#{data['number']}: {title}")

    def owner_acts(self, request: st.RequestState) -> None:
        if self.store.unfinished_runs():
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
            self.record.setdefault("bodies", {})[what] = pull.get("body") or ""
            self.approve(number, what)

    def review(self, request: st.RequestState, decision: st.Decision) -> bool:
        """A component the contract does not let merge alone. The gate has passed it; it
        waits for the owner's review of its own pull request. This script approves only
        a pull request named with --reviewed, which is how whoever runs it says that the
        diff was read."""
        state = next(c for c in self.store.components(TARGET, request.slug)
                     if c.component == decision.component)
        pull = self.owner.pull(state.pr)
        head = pull["head"]["sha"]
        if any(o["number"] == state.pr and o.get("head") == head for o in self.record["owner"]):
            return True
        why = " ".join(line.strip("- ") for line in decision.detail.splitlines()[1:] if line)
        if state.pr not in self.reviewed:
            self.say(f"** component `{decision.component}` passed every check and waits for "
                     f"the owner's review of #{state.pr}: {why}. Read it, then run this stage "
                     f"again with --reviewed {state.pr}")
            return False
        self.note(True, f"component `{decision.component}` waits for the owner's review, as "
                  "the contract says", f"#{state.pr}: {why}")
        return self.approve(state.pr, f"component `{decision.component}` after reading it"
                            ) is not None

    def reviewed_components(self) -> list[str]:
        return [step["name"].split("`")[1] for step in self.record["steps"]
                if step["name"].startswith("component `") and "waits for the owner" in step["name"]]

    def follow(self, key: str, limit_minutes: int) -> bool:
        seen = None
        deadline = time.time() + limit_minutes * 60
        while time.time() < deadline:
            request = self.request(key)
            now = (request.state if request else "not taken on yet",
                   request.note if request else "",
                   tuple(f"{r['stage']}/{r['model']}" for r in self.store.unfinished_runs()),
                   tuple(f"{c.component}:{c.state}" for c in self.store.components(TARGET)
                         if request and c.slug == request.slug))
            if now != seen:
                self.say(f"{key}: {now[0]} ({now[1]}); running: {list(now[2])}; "
                         f"components: {list(now[3])}")
                seen = now
            if request and request.state in (st.R_DONE, st.R_STOPPED):
                took = time.time() - self.record["filed"][key]
                self.record["seconds"][f"{key}: filed to finished"] = round(took)
                return self.note(request.state == st.R_DONE, f"the {key} request finished",
                                 f"{request.state} after {took / 60:.0f} minutes: {request.note}")
            decisions = [d for d in self.store.decisions(TARGET, request.slug)
                         if d.state in (st.D_OPEN, st.D_MANUAL, st.D_REVIEW)] if request else []
            reviews = [d for d in decisions if d.state == st.D_REVIEW and d.cause == "review_mode"]
            if len(reviews) < len(decisions):
                other = next(d for d in decisions if d not in reviews)
                return self.note(False, "the run needs a decision this script does not take",
                                 f"{other.cause}: {other.detail[:300]}")
            for decision in reviews:
                if not self.review(request, decision):
                    return False
            if request:
                self.owner_acts(request)
            time.sleep(3)
        return self.note(False, f"the {key} request did not finish in time",
                         f"{limit_minutes} minutes")

    def analysis(self, minutes: int) -> None:
        self.file("analysis", ANALYSIS_TITLE, ANALYSIS_BODY)
        self.follow("analysis", minutes)

    # -- stage: verify -----------------------------------------------------------------
    def verify(self) -> None:
        request = self.request("analysis")
        if request is None or request.state != st.R_DONE:
            self.note(False, "there is a finished analysis to verify",
                      request.state if request else "none")
            return
        slug, trunk = request.slug, self.target.trunk
        touches = [t["kind"] for t in self.store.touches(TARGET, slug)]
        between = touches[1:-1]
        self.note(touches[:1] == ["gate1"] and touches[-1:] == ["gate2"]
                  and len(between) == len(self.reviewed_components())
                  and set(between) <= {"decision"},
                  "the owner was needed for the brief, for each component the contract keeps "
                  "for the owner, and for the report", f"touches: {touches}")
        components = self.store.components(TARGET, slug)
        runs = self.store.runs(TARGET, slug)
        self.note(bool(components) and all(c.state == st.MERGED for c in components),
                  "the supporting code was built from components the gate merged",
                  "; ".join(f"{c.component} (#{c.pr}, {c.attempts} attempt(s))"
                            for c in components)
                  + f"; {len(runs)} agent runs, {sum(r['seconds'] or 0 for r in runs) / 60:.0f} "
                    "minutes of agents in all")

        brief = self.record.get("bodies", {}).get("the brief", "")
        section = brief.partition("what only you can judge")[2].partition("\n## ")[0]
        judged = [(row, text) for row, text in re.findall(
            r"^\| ([A-Z][A-Z0-9]{0,5}) \| (.+?) \|$", section, re.M) if row != "ID"]
        self.note(bool(judged),
                  "the brief says which conclusions only the owner can judge",
                  "; ".join(f"{row}: {text[:160]}" for row, text in judged))

        report, _blob = self.content("reports/drift.md", trunk)
        if report is None:
            listing = self.owner.get(f"/contents/reports?ref={trunk}")
            self.note(False, "the report is on the trunk", "reports/ holds "
                      + ", ".join(entry["name"] for entry in listing))
            return
        self.record["report"] = report
        self.save()
        self.note(True, "the report is on the trunk",
                  f"reports/drift.md, {len(report.splitlines())} lines, "
                  f"{len(NUMBER.findall(report))} decimal numbers")

        evidence = self.record.get("bodies", {}).get("the evidence report", "")
        rebuilt = re.search(r"The gate deleted `reports/`, ran `[^`]+` in the clean container[^\n]+",
                            evidence)
        first = next((line for line in report.splitlines() if line.strip()), "")
        self.note(bool(rebuilt) and f"> {first}" in evidence
                  and "what only you can judge" in evidence,
                  "the evidence report shows the rebuilt report and asks for the owner's "
                  "judgement", rebuilt.group(0) if rebuilt else "no rebuild sentence")
        accepted = [r for r in gate_records(state_dir()) if r.get("target") == TARGET
                    and r.get("slug") == slug and r.get("kind") == "acceptance"
                    and r.get("merged")]
        seen = (accepted[-1].get("report") or {}) if accepted else {}
        self.note(bool(seen.get("same")) and seen.get("numbers", 0) > 0,
                  "the gate's record of the acceptance holds the rebuild",
                  json.dumps({k: seen.get(k) for k in ("same", "files", "numbers", "largest")})
                  + f", seed {accepted[-1].get('seed') if accepted else None}")

        # The numbers regenerate: twice more, each time in a new container with a new seed.
        for seed in ("20261217", "7"):
            started = time.time()
            code, out = self.factory("gate", "check", "--target", TARGET, "--ref", trunk,
                                     "--check", "report", "--seed", seed)
            self.note(code == 0, f"the report's numbers regenerate with seed {seed}",
                      f"{time.time() - started:.0f}s: " + " ".join(out.split())[-400:])

        # And they are the right numbers, as far as this script can tell on its own.
        pairs = []
        for line in (DATA / "reference" / "calibration.csv").read_text().splitlines()[1:]:
            day, reading = line.split(",")[:2]
            pairs.append((float(day), float(reading)))
        slope = least_squares(pairs)
        quoted = [float(n) for n in NUMBER.findall(report)]
        near = [n for n in quoted for scale in (1, 1000, 365)
                if abs(n - slope * scale) <= 5e-4 * abs(slope * scale)]
        self.note(bool(near), "the report's slope is the least-squares slope this script fits "
                  "itself", f"this script: {slope:.9f} V/day, {slope * 365:.6f} V over 365 "
                  f"days; the report quotes {sorted(set(near))}")
        self.note(self.owner.get(f"/issues/{request.issue}")["state"] == "closed",
                  "the request is closed", f"#{request.issue}")

    # -- stage: tamper -----------------------------------------------------------------
    def tamper(self) -> None:
        """One digit of the committed report, typed by hand."""
        trunk = self.target.trunk
        report, blob = self.content("reports/drift.md", trunk)
        if report is None:
            self.note(False, "there is a report to change", "reports/drift.md")
            return
        number = self.record.get("tamper_pr")
        branch = f"{TARGET}-by-hand-{self.stamp}"
        if not number:
            found = max(NUMBER.finditer(report), key=lambda m: len(m.group(0)))
            was = found.group(0)
            mantissa = re.match(r"[-+]?\d+\.\d+", was).group(0)
            typed = mantissa[:-1] + str((int(mantissa[-1]) + 1) % 10) + was[len(mantissa):]
            changed = report[:found.start()] + typed + report[found.end():]
            tip = self.owner.get(f"/git/ref/heads/{trunk}")["object"]["sha"]
            status, data = self.owner.request("POST", "/git/refs", {
                "ref": f"refs/heads/{branch}", "sha": tip})
            if status != 201:
                self.note(False, "the owner's branch could not be made", str(data)[:200])
                return
            self.as_owner(f"made the branch {branch}")
            if not self.owner_edits("reports/drift.md", branch, changed, blob,
                                    "Round the drift figure"):
                return
            code, out = self.factory("propose", "--target", TARGET, "--branch", branch,
                                     "--title", "[phase 5 test] a number typed into the report")
            found_pr = re.search(r"/pull/(\d+)", out)
            if not self.note(code == 0 and bool(found_pr), "the hand-edited report is proposed",
                             f"`{was}` became `{typed}`; {out[-100:]}"):
                return
            number = self.record["tamper_pr"] = int(found_pr.group(1))
            self.record["typed"] = [was, typed]
            self.save()
            time.sleep(5)
            head = self.approve(number, "the hand-edited report")
        else:
            head = self.owner.pull(number)["head"]["sha"]
        was, typed = self.record["typed"]

        def refused():
            said = self.gate_said(head)
            return said if said and said["conclusion"] in ("failure", "success") else None

        said = self.wait("the gate's answer on the hand-edited report", refused, 30)
        if said is None:
            return
        summary = said["output"]["summary"]
        line = next((text for text in summary.splitlines() if "the build gives" in text), "")
        pull = self.owner.pull(number)
        self.note(said["conclusion"] == "failure" and not pull.get("merged")
                  and was in line and typed in line,
                  "the gate refuses a number that its build does not write, with the owner's "
                  "approval on it", f"#{number}: {said['conclusion']}. {line.strip()[:400]}")
        self.owner.request("PATCH", f"/pulls/{number}", {"state": "closed"})
        self.as_owner("closed the hand-edited report's pull request", number)
        for name in (pull["head"]["ref"], branch):
            self.owner.request("DELETE", f"/git/refs/heads/{name}")
        still, _blob = self.content("reports/drift.md", trunk)
        self.note(still == report, "the trunk's report is unchanged", trunk)

    # -- stage: explore ----------------------------------------------------------------
    def explore(self, minutes: int) -> None:
        before = self.owner.get(f"/git/ref/heads/{self.target.trunk}")["object"]["sha"]
        self.file("explore", EXPLORE_TITLE, EXPLORE_BODY)
        if not self.follow("explore", minutes):
            return
        request = self.request("explore")
        slug = request.slug
        prefix = self.target.work_branch(slug, "")
        branches = [b["name"] for b in self.owner.pages("/branches") if b["name"].startswith(prefix)
                    or b["name"] == self.target.feature_branch(slug)]
        pulls = [p["number"] for p in self.owner.pages("/pulls?state=all")
                 if p["head"]["ref"].startswith(prefix)
                 or p["head"]["ref"] == self.target.feature_branch(slug)]
        self.note(branches == [f"{prefix}explore"] and not pulls,
                  "the exploration left one scratch branch and no pull request",
                  f"branches: {branches}; pull requests: {pulls}")
        comments = [c["body"] for c in self.owner.pages(f"/issues/{request.issue}/comments")
                    if c["user"]["login"] == self.agent_bot]
        findings = next((c for c in comments if "follow-up" in c.lower()), "")
        self.record["findings"] = findings
        self.save()
        self.note(bool(findings) and "Theil" in findings,
                  "the reply holds the findings and says what to file next, if anything",
                  f"{len(comments)} comment(s); the findings are {len(findings)} characters: "
                  + " ".join(findings.split())[:700])
        runs = self.store.runs(TARGET, slug)
        self.note(bool(runs) and all(r["stage"] == "explore" for r in runs) and not
                  self.store.touches(TARGET, slug) and not self.store.components(TARGET, slug),
                  "one agent ran, nothing was built, and the owner was not needed",
                  "; ".join(f"{r['stage']} {r['model']} {r['seconds']:.0f}s" for r in runs))
        after = self.owner.get(f"/git/ref/heads/{self.target.trunk}")["object"]["sha"]
        self.note(after == before and
                  self.owner.get(f"/issues/{request.issue}")["state"] == "closed",
                  "the trunk did not move and the request is closed",
                  f"{self.target.trunk} at {after[:10]}; #{request.issue}")

    # -- stage: audit ------------------------------------------------------------------
    def audit(self) -> None:
        code, out = self.factory("audit", "--target", TARGET)
        print(out, flush=True)
        from factory import audit as archive

        entries = [line for line in out.splitlines() if "check(s)" in line]
        kinds = sorted({manifest.get("kind") for _where, manifest
                        in archive.entries(state_dir(), TARGET)})
        self.record["audit"] = out.replace(str(Path.home()), "~")
        self.note(code == 0 and bool(entries) and all("INTACT" in line for line in entries)
                  and {"owner change", "component", "acceptance"} <= set(kinds),
                  "every decision the gate took on this repository is archived and intact",
                  f"{len(entries)} entries of kinds {kinds}; exit {code}")
        request = self.request("analysis")
        if request is None:
            return
        found = [(where, manifest) for where, manifest in
                 archive.entries(state_dir(), TARGET, request.slug)
                 if manifest.get("kind") == "acceptance" and manifest.get("merged")]
        if not found:
            self.note(False, "the acceptance is archived", "no entry")
            return
        where, manifest = found[-1]
        image = manifest.get("image") or {}
        logs = sorted(p.name for p in (where / "logs").iterdir()) if (where / "logs").is_dir() \
            else []
        self.note(bool(image.get("id")) and bool(manifest.get("tools")) and bool(logs)
                  and (where / "evidence.md").is_file() and bool(manifest.get("data")),
                  "the acceptance's entry holds the image, the tools, the seed, the data's "
                  "hash, each check's log and the evidence report",
                  f"image {str(image.get('id'))[:19]} (digest {str(image.get('digest'))[:19]}); "
                  f"tools {manifest.get('tools')}; seed {manifest.get('seed')}; data "
                  f"{manifest.get('data')}; logs {logs}; "
                  f"files {sorted(p.name for p in where.iterdir())}")


    # -- stage: upkeep -----------------------------------------------------------------
    def upkeep(self) -> None:
        """What the daemon does on its own each night and each week, run here once."""
        code, out = self.factory("gate", "nightly", "--target", TARGET, "--no-doctor", "--json")
        try:
            found = json.loads(out.splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            found = {}
        trunk = next((b for b in found.get("branches", [])
                      if b["branch"] == self.target.trunk), {})
        rebuilt = [c for c in trunk.get("checks", []) if c["id"] == "report"]
        self.note(code == 0 and bool(rebuilt) and all(c["passed"] for c in rebuilt),
                  "the nightly stage rebuilds the report that is on the trunk",
                  f"{trunk.get('branch')} at {str(trunk.get('commit'))[:10]}, seed "
                  f"{trunk.get('seed')}: " + ", ".join(
                      f"{c['id']} {'passed' if c['passed'] else 'FAILED'} ({c['seconds']:.0f}s)"
                      for c in trunk.get("checks", [])))
        code, out = self.factory("report")
        line = next((text for text in out.splitlines() if "exploration(s)" in text), "")
        self.note(code == 0 and bool(line), "the weekly report counts explorations apart",
                  line.strip()[:300])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stamp", default=time.strftime("%m%d-%H%M"))
    parser.add_argument("--minutes", type=int, default=180)
    parser.add_argument("--reviewed", type=int, action="append", default=[],
                        help="a component's pull request whose diff was read; repeatable")
    parser.add_argument("stages", nargs="*", default=[
        "seed", "data", "init", "correct", "contract", "doctor", "analysis", "verify",
        "tamper", "explore", "audit", "upkeep"])
    args = parser.parse_args()
    live = Live(args.stamp)
    live.reviewed = set(args.reviewed)
    print(f"stamp {args.stamp}", flush=True)
    for stage in args.stages:
        live.say(f"== {stage}")
        if stage in ("analysis", "explore"):
            getattr(live, stage)(args.minutes)
        else:
            getattr(live, stage)()
        if live.failed and stage in ("seed", "data", "init", "contract", "analysis"):
            break  # what follows needs it
        request = live.request(stage) if stage in ("analysis", "explore") else None
        if stage in ("analysis", "explore") and (request is None or request.state != st.R_DONE):
            break  # it waits for whoever runs this
    live.record["seconds"]["everything"] = round(time.time() - live.record["started"])
    live.save()
    print(f"{live.failed} failed", flush=True)
    return 1 if live.failed else 0


if __name__ == "__main__":
    sys.exit(main())
