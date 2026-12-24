"""What the factory is doing and has done lately, as one JSON object for the status page.

Read-only. It takes the queue and the runs from the daemon's database, gate runs from the
gate's records, plans from the daemon's copy of each repository, and what is going on at
this moment from the daemon's live file (`live.py`). It asks GitHub nothing, so the page
works, and says how old the news is, when the daemon does not.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

from factory import store as st
from factory.announcing import ANNOUNCEMENT
from factory.config import Config, RepoConfig, judge_job
from factory.contract import Contract, ContractError
from factory.gate import read_contract, read_plan
from factory.git import GitError, Repo
from factory.live import read_checks
from factory.plan import PlanError
from factory.planning import draft_class

FINISHED = 5  # how many finished requests are shown
STOPPED_SECONDS = 7 * 86400  # how long a stopped request stays among the open ones
QUIET_SECONDS = 15  # work that is neither a run nor a gate, such as a poll, shows after this
CLOSED = ("the request was closed", "the brief was closed without merging",
          "the acceptance pull request was closed without merging",  # by the owner
          "its design is being revised")  # a stage, which is then filed again
TOOLS_SHOWN = 4
# The argument that says what a tool was used on.
ARGUMENT = ("command", "file_path", "pattern", "path", "description")
WINDOWS = {"five_hour": "five_hour", "seven_day": "weekly", "weekly": "weekly"}
VENDORS = {"claude": "Claude", "agy": "Gemini"}


def moment(text: str | None) -> float | None:
    """A time as the store and the gate write it, in seconds."""
    try:
        return datetime.fromisoformat(text).timestamp() if text else None
    except ValueError:
        return None


class Tail:
    """The lines of a file that only grows, each read once."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._at = 0

    def lines(self) -> Iterator[dict]:
        try:
            with self.path.open("rb") as handle:
                handle.seek(self._at)
                chunk = handle.read()
        except OSError:
            return
        whole = chunk.rfind(b"\n") + 1  # the rest is still being written
        self._at += whole
        for line in chunk[:whole].splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                yield item


class Activity:
    """The tools a Claude run has used so far, from its log. A Gemini run writes its log
    when it ends, so it has none."""

    def __init__(self, path: Path) -> None:
        self._tail = Tail(path)
        self.tools: list[list[str]] = []
        self.counts: dict[str, int] = {}

    def read(self) -> dict | None:
        for item in self._tail.lines():
            message = item.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if item.get("type") != "assistant" or not isinstance(content, list):
                continue
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_use" \
                        or part.get("name") == "StructuredOutput":
                    continue
                name, given = str(part.get("name")), part.get("input")
                given = given if isinstance(given, dict) else {}
                what = next((str(given[k]) for k in ARGUMENT if given.get(k)), "")
                what = " ".join(what.replace("cd /work; ", "").replace("cd /work && ", "")
                                .replace("/work/", "").split())
                self.tools = [*self.tools, [name, what[:200]]][-TOOLS_SHOWN:]
                self.counts[name] = self.counts.get(name, 0) + 1
        return {"tools": self.tools, "counts": self.counts} if self.tools else None


class Gates:
    """Every gate run on a component, from the gate's records."""

    def __init__(self, path: Path) -> None:
        self._tail = Tail(path)
        self._found: dict[tuple, list[dict]] = {}
        self.repos: dict[str, str] = {}  # for targets no longer in the configuration

    def read(self) -> None:
        for entry in self._tail.lines():
            if entry.get("target") and entry.get("repo"):
                self.repos[entry["target"]] = entry["repo"]
            outcome = self._outcome(entry)
            if entry.get("kind") != "component" or outcome is None:
                continue
            runs = self._found.setdefault(
                (entry.get("target"), entry.get("slug"), entry.get("component")), [])
            # While the owner is awaited the gate gives the same answer again and again.
            if runs and runs[-1]["outcome"] == outcome and runs[-1]["head"] == entry.get("head"):
                continue
            ended = moment(entry.get("at")) or 0.0
            checks = entry.get("checks") or []
            runs.append({
                "head": entry.get("head"), "outcome": outcome, "ended_at": ended,
                "started_at": entry.get("started"),
                "checked": sum(c.get("seconds") or 0 for c in checks),
                "why": " ".join(c["id"] for c in checks if not c.get("passed"))
                if outcome == "refused" else ""})

    @staticmethod
    def _outcome(entry: dict) -> str | None:
        state = entry.get("state")
        if entry.get("merging"):
            return None  # the record made just before the merge; another follows it
        if state == "green":
            return "merged" if entry.get("merged") else None
        if state == "pending":
            return "passed" if entry.get("waiting") == "reviewer" else None
        return {"review": "owner", "failed": "refused"}.get(state)

    def of(self, target: str, slug: str, component: str, runs: list[dict]) -> list[dict]:
        found, after = [], 0.0
        for gate in self._found.get((target, slug, component), []):
            ended, started = gate["ended_at"], gate["started_at"]
            if started is None:
                # Records of an older gate do not say. Checks may have run side by side,
                # so their sum can reach back past what came before.
                before = [r["finished_at"] for r in runs
                          if r["finished_at"] and r["finished_at"] <= ended]
                started = min(ended, max([ended - gate["checked"], after, *before]))
            after = ended
            found.append({"started_at": started, "seconds": max(0.0, ended - started),
                          "outcome": gate["outcome"], "why": gate["why"]})
        return found


class Status:
    """Makes snapshots. One object serves every request, a snapshot at a time."""

    def __init__(self, config: Config, state_root: Path) -> None:
        self.config, self.root = config, state_root
        self._lock = threading.Lock()
        self._gates = Gates(state_root / "gate-records.jsonl")
        self._activity: dict[int, Activity] = {}
        self._plans: dict[tuple, dict] = {}
        self._repos: dict[Path, Repo] = {}
        self._last: dict | None = None

    def snapshot(self, fresh: bool = False) -> dict:
        """The state now. One made in the last second is given again, so that several
        open pages cost no more than one."""
        with self._lock:
            now = time.time()
            if fresh or self._last is None or now - self._last["now"] >= 1:
                self._last = self._make(now)
            return self._last

    def _make(self, now: float) -> dict:
        self._gates.read()
        try:
            live = json.loads((self.root / "live" / "daemon.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            live = {}
        found = {"now": now, "concurrency": self.config.concurrency,
                 "max_attempts": self.config.max_attempts, "beat": live.get("beat"),
                 "slots": [], "vendors": [], "requests": [], "nightly": None, "weekly": None}
        path = self.root / "factory.db"
        if not path.exists():
            return found
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True,
                                     timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")  # everything below is read as of one moment
            marks = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM marks")}
            parked = {r["vendor"]: r["until"] for r in db.execute(
                "SELECT vendor, until FROM parking WHERE until > ?", (now,))}
            found["beat"] = found["beat"] or float(marks.get("daemon:alive", 0)) or None
            running = [self._run(r, now) for r in db.execute(
                "SELECT * FROM runs WHERE finished_at IS NULL ORDER BY id DESC")]
            found["slots"] = self._slots(db, live, running, now)
            self._activity = {k: v for k, v in self._activity.items()
                              if k in {r["id"] for r in running}}
            found["vendors"] = [self._vendor(db, name, parked, now) for name in VENDORS]
            shown = self._shown(db, now)
            found["requests"] = [self._request(db, r, marks, parked, found, now) for r in shown]
        found["nightly"] = {"last": marks.get("nightly:last"), "failing": sum(
            key.startswith("nightly-issue:") for key in marks)}
        found["weekly"] = [
            {"issue": int(number), "url": f"https://github.com/{key.partition(':')[2]}/issues/"
             + number} for key, number in sorted(marks.items()) if key.startswith("report-issue:")]
        return found

    # -- now ---------------------------------------------------------------------------
    def _slots(self, db, live: dict, running: list[dict], now: float) -> list[dict]:
        slots = []
        for work in live.get("work") or []:
            kind, _, rest = work["key"].partition(":")
            target, _, rest = rest.partition("/") if kind != "upkeep" else ("", "", "")
            slug, _, component = rest.partition("/")
            slot = {"target": target or None, "slug": slug or None,
                    "component": component or None, "started_at": work["started_at"]}
            doing = work.get("doing")
            going = sorted((r for r in running if (r["target"], r["slug"]) == (target, slug)
                            and r["component"] == (component or "-")), key=lambda r: r["id"])
            if going:  # the planners of a council are two runs in one slot
                slot.update(kind="agent", run=going[0]["id"], runs=[r["id"] for r in going],
                            started_at=min(r["started_at"] for r in going))
            elif doing:
                slot.update(kind=doing["what"], started_at=doing["started_at"],
                            target=doing.get("target") or slot["target"], pr=doing.get("pr"),
                            checks=read_checks(self.root / "live" / doing["progress"]))
                slot["url"] = self._url(slot["target"], "pull", slot["pr"])
            elif now - work["started_at"] > QUIET_SECONDS:
                # Usually what follows a run: committing and pushing what it made.
                ended = db.execute("SELECT MAX(finished_at) FROM runs WHERE target = ? AND "
                                   "slug = ? AND component = ?",
                                   (target, slug, component or "-")).fetchone()[0]
                slot.update(kind="work", started_at=max(work["started_at"], ended or 0))
            else:
                continue
            slots.append(slot)
        return sorted(slots, key=lambda s: s["started_at"])

    def _run(self, row: sqlite3.Row, now: float) -> dict:
        run = {k: row[k] for k in ("id", "target", "slug", "component", "attempt", "harness",
                                   "model", "started_at", "finished_at", "failure", "outcome")}
        # `acceptance` and `acceptance.agy` are one stage, done for each vendor's builders.
        run["job"], run["stage"] = row["stage"], row["stage"].split(".")[0]
        run["ok"] = None if row["finished_at"] is None else bool(row["ok"])
        if row["finished_at"] is None and row["harness"] == "claude":
            if row["id"] not in self._activity:
                log = next(iter((self.root / "runs").glob(f"{row['id']:05d}-*")), None)
                if log is not None:
                    self._activity[row["id"]] = Activity(log)
            if row["id"] in self._activity:
                run["activity"] = self._activity[row["id"]].read()
        return run

    def _vendor(self, db, name: str, parked: dict, now: float) -> dict:
        """A vendor's usage windows as its latest run left them."""
        row = db.execute(
            "SELECT quota_before, quota_after FROM runs WHERE harness = ? AND (quota_after "
            "NOT IN ('null', '{}') OR quota_before NOT IN ('null', '{}')) ORDER BY id DESC "
            "LIMIT 1", (name,)).fetchone()
        windows = {}
        for text in (row["quota_before"], row["quota_after"]) if row else ():
            for key, window in (json.loads(text or "null") or {}).items():
                used = window.get("used")
                if used is None and window.get("remaining") is not None:
                    used = 1 - window["remaining"]
                if key not in WINDOWS or used is None:
                    continue
                resets = window.get("resets_at")
                over = resets is not None and resets <= now
                windows[WINDOWS[key]] = {"used": 0.0 if over else used,
                                         "resets_at": None if over else resets}
        return {"id": name, "name": VENDORS[name], "parked_until": parked.get(name),
                "windows": windows}

    # -- requests ----------------------------------------------------------------------
    @staticmethod
    def _shown(db, now: float) -> list[sqlite3.Row]:
        """The open requests, oldest first, and below them the last ones to finish. One
        the factory had to stop counts as open for a while: it needs the owner."""
        rows = db.execute("SELECT * FROM requests").fetchall()
        rows.sort(key=lambda r: moment(r["updated_at"]) or 0, reverse=True)

        def is_open(row) -> bool:
            if row["state"] == st.R_STOPPED:
                return row["note"] not in CLOSED \
                    and now - (moment(row["updated_at"]) or 0) < STOPPED_SECONDS
            return row["state"] in st.R_ACTIVE

        return sorted((r for r in rows if is_open(r)), key=lambda r: r["issue"]) \
            + [r for r in rows if not is_open(r)][:FINISHED]

    def _url(self, target: str | None, kind: str, number: int | None) -> str | None:
        repo = self.config.targets[target].repo if target in self.config.targets \
            else self._gates.repos.get(target or "")
        return f"https://github.com/{repo}/{kind}/{number}" if repo and number else None

    def _request(self, db, row, marks: dict, parked: dict, found: dict, now: float) -> dict:
        target, slug, state = row["target"], row["slug"], row["state"]
        where = (target, slug)
        events = db.execute("SELECT at, component, text FROM events WHERE target = ? AND "
                            "slug = ? ORDER BY at", where).fetchall()
        touched = {r["kind"]: r["at"] for r in db.execute(
            "SELECT kind, at FROM touches WHERE target = ? AND slug = ? ORDER BY at", where)}
        runs = [self._run(r, now) for r in db.execute(
            "SELECT * FROM runs WHERE target = ? AND slug = ? ORDER BY id", where)]
        updated = moment(row["updated_at"]) or now
        done = state in (st.R_DONE, st.R_STOPPED)
        plan = self._plan(target, slug, done)
        title = (plan or {}).get("title") or marks.get(f"title:{target}/{slug}") \
            or re.sub(r"-\d+$", "", slug).replace("-", " ").capitalize()

        def last(start: str) -> float | None:
            return next((e["at"] for e in reversed(events) if e["text"].startswith(start)), None)

        def pull(number: int | None, opened: float | None, closed: float | None) -> dict | None:
            """`opened_at` to `closed_at` is how long it waited for the owner."""
            if not number:
                return None
            return {"number": number, "url": self._url(target, "pull", number),
                    "opened_at": opened, "closed_at": closed if opened else None}

        planning = [r for r in runs if r["component"] == "-"]
        announcements = [r for r in runs if r["component"] == ANNOUNCEMENT]
        self._compared(planning, events)
        waits = state == st.R_ACCEPTANCE and str(row["note"]).startswith("every check passed")
        request = {
            "target": target, "issue": row["issue"], "slug": slug, "title": title,
            "url": self._url(target, "issues", row["issue"]), "kind": row["kind"],
            "state": state, "created_at": events[0]["at"] if events else updated,
            "finished_at": updated if done else None,
            "closed": state == st.R_STOPPED and row["note"] in CLOSED,
            "asked_at": last("the planner asked"),
            "brief": pull(row["brief_pr"], last("brief opened as"),
                          touched.get("gate1")),
            "sync": pull(row["sync_pr"], None, None),
            # Landed without the owner, as the contract's `landing` may allow: no wait.
            "acceptance": pull(row["acceptance_pr"], last("Gate 2: every check passed")
                               if waits or "gate2" in touched else None, touched.get("gate2")),
            "accepting": waits, "change": None, "planning": planning,
            "announcements": announcements, "components": [],
            "waiting": None}
        busy = {(s["slug"], s["component"]) for s in found["slots"] if s["target"] == target}
        free = len(found["slots"]) < found["concurrency"]

        def waiting(*vendors: str) -> dict:
            held = next((v for v in vendors if v in parked), None)
            if held:
                return {"on": "vendor", "label": f"{VENDORS[held]} window"}
            return {"on": "retry", "label": "Retry"} if free \
                else {"on": "slot", "label": "Slot"}

        if (slug, None) not in busy and state in st.R_ACTIVE:
            routes = self.config.routes
            request["waiting"] = waiting(*(
                {st.R_NEW: [routes["plan"].harness], st.R_DRAFTING: list(VENDORS)}
                .get(state, [])))
        if row["kind"] == "staged":
            request["stages"] = self._stages(
                target, (plan or {}).get("stages") or [],
                json.loads(marks.get(f"stages:{target}/{slug}") or "[]"))
            opened, closed = last("design opened as"), touched.get("gate1")
            request["brief"] = pull(row["brief_pr"], opened,  # approved before it was revised?
                                    closed if closed and opened and closed > opened else None)
            if state == st.R_BUILDING:
                request["waiting"] = None  # for its stage, which is a request itself
        if row["kind"] in ("explore", "staged"):
            return request

        rows = {r["component"]: r for r in db.execute(
            "SELECT * FROM components WHERE target = ? AND slug = ?", where)}
        asked: dict[str, sqlite3.Row] = {r["component"]: r for r in db.execute(
            "SELECT * FROM decisions WHERE target = ? AND slug = ? ORDER BY id", where)}
        # A change the owner asked for holds the build. It has a number once it waits for them.
        change = asked.pop("-", None)
        if change is not None and change["state"] in st.D_ACTIVE and state in st.R_ACTIVE:
            number = change["pr"] if change["state"] == st.D_OPEN else None
            request["change"] = {
                "number": number, "url": self._url(target, "pull", number),
                "since": last(f"change D{change['number']} is open") if number else None}
        gating = any(s["slug"] == slug and s["target"] == target and s["kind"] == "gate"
                     for s in found["slots"])
        for part in (plan or {}).get("components") or self._guessed(rows, runs):
            name = part["name"]
            mine = [r for r in runs if r["component"] == name]
            saved = rows.get(name)
            now_at = saved["state"] if saved else st.READY
            component = {**part, "state": now_at, "attempts": saved["attempts"] if saved else 0,
                         "pr": saved["pr"] if saved else None, "decision": None,
                         "decided": None, "waiting": None, "runs": mine,
                         "gates": self._gates.of(target, slug, name, mine)}
            component["url"] = self._url(target, "pull", component["pr"])
            component["merged_at"] = next(
                (g["started_at"] + g["seconds"] for g in reversed(component["gates"])
                 if g["outcome"] == "merged"), None)
            if now_at == st.MERGED and component["merged_at"] is None:
                component["merged_at"] = next(
                    (e["at"] for e in reversed(events) if e["component"] == name
                     and e["text"].startswith("merged")), moment(saved["updated_at"]))
            harness = self.config.routes[f"build.{part['class']}"].harness
            vendor = harness if now_at == st.READY \
                else self.config.routes[judge_job("review", harness)].harness \
                if now_at == st.REVIEW else None
            decision = asked.get(name)
            if decision is not None and decision["state"] == st.D_MERGED:
                component["decided"] = [moment(decision["created_at"]),
                                        moment(decision["updated_at"])]
            if now_at == st.DECISION and decision is not None:
                if decision["state"] in (st.D_OPEN, st.D_REVIEW, st.D_MANUAL):
                    since = next((e["at"] for e in reversed(events) if e["component"] == name
                                  and e["text"].startswith(f"decision D{decision['number']} is ")),
                                 None)
                    number = decision["pr"] or component["pr"]
                    component["decision"] = {
                        "cause": decision["cause"], "number": number,
                        "url": self._url(target, "pull", number) or request["url"],
                        "since": since or moment(decision["created_at"])}
                vendor = self.config.routes["decide"].harness
            if (slug, name) not in busy and state == st.R_BUILDING and now_at != st.MERGED:
                component["waiting"] = {"on": "gate", "label": "Gate turn"} \
                    if now_at == st.GATE and gating else waiting(*([vendor] if vendor else []))
            request["components"].append(component)
        return request

    def _stages(self, target: str, planned: list[dict], filed: list[dict]) -> list[dict]:
        """The stages of a staged request: those filed that still count, then the rest."""
        found = [{"title": e["stage"]["title"], "state": e["state"], "issue": e["issue"],
                  "url": self._url(target, "issues", e["issue"])}
                 for e in filed if e["state"] != "dropped"]
        names = {e["stage"]["name"] for e in filed if e["state"] != "dropped"}
        return found + [{"title": s["title"], "state": "planned", "issue": None, "url": None}
                        for s in planned if s["name"] not in names]

    @staticmethod
    def _compared(planning: list[dict], events: list) -> None:
        """Say on each comparison which rows it sent back. The run's own record does not:
        the daemon notes it as it ends."""
        for run in planning:
            if run["stage"] != "compare" or not run["ok"]:
                continue
            said = next((e["text"] for e in events if 0 <= e["at"] - run["finished_at"] < 10
                         and "exposed a mismatch in " in e["text"]), None)
            if said:
                run["outcome"] = "mismatch"
                run["failure"] = said.partition("mismatch in ")[2].replace(",", "")

    @staticmethod
    def _guessed(rows: dict, runs: list[dict]) -> list[dict]:
        """The components of a feature whose plan cannot be read any more."""
        order = list(dict.fromkeys(r["component"] for r in runs if r["component"] in rows))
        core = {r["component"] for r in runs if r["stage"] == "build" and r["harness"] == "agy"}
        return [{"name": name, "class": "core" if name in core else "routine",
                 "depends_on": [], "rows": []}
                for name in [*order, *(n for n in rows if n not in order)]]

    def _plan(self, target: str, slug: str, done: bool) -> dict | None:
        """The approved plan, or the draft while there is none yet."""
        config = self.config.targets.get(target)
        if config is None:
            return None
        path = self.root / "daemon" / f"{config.repo.replace('/', '--')}.git"
        repo = None
        if path.exists():
            repo = self._repos.setdefault(path, Repo(path))
            for branch in (config.trunk,) if done else (config.feature_branch(slug), config.trunk):
                if (plan := self._approved(repo, config, branch, slug)) is not None:
                    return plan
        try:
            saved = json.loads((self.root / "drafts" / target / slug / "draft.json")
                               .read_text(encoding="utf-8"))
            draft = saved.get("plan")
            design = draft or saved.get("previous") or {}
            if "stages" in design:
                return {"title": design["title"], "stages": design["stages"], "components": []}
            if not draft:
                return None
            contract = self._contract(repo, config) if repo else None
            return {"title": draft.get("title"), "components": [
                {"name": c["name"], "depends_on": list(c.get("depends_on") or []),
                 "class": draft_class(draft, c["name"], contract) if contract
                 else c.get("class") or "routine",
                 "rows": [r["id"] for r in draft["rows"] if r["component"] == c["name"]]}
                for c in draft["components"]]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _contract(repo: Repo, config: RepoConfig) -> Contract | None:
        try:
            return read_contract(repo, f"refs/heads/{config.trunk}")
        except (GitError, ContractError, OSError):
            return None

    def _approved(self, repo: Repo, config: RepoConfig, branch: str, slug: str) -> dict | None:
        try:
            tip = repo.commit(f"refs/heads/{branch}")
            key = (config.name, slug, tip)
            if key not in self._plans:
                contract = read_contract(repo, tip)
                plan = read_plan(repo, tip, slug, contract) if contract else None
                self._plans[key] = {} if plan is None else {
                    "title": plan.title, "components": [
                        {"name": c.name, "depends_on": list(c.depends_on), "rows": list(c.rows),
                         "class": plan.component_class(c.name, contract)}
                        for c in plan.components]}
                while len(self._plans) > 200:
                    self._plans.pop(next(iter(self._plans)))
            return self._plans[key] or None
        except (GitError, ContractError, PlanError, OSError):
            return None
