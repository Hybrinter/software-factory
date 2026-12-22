"""The daemon's queue and its records, in SQLite (design section 2.6.1).

GitHub is the source of truth for what has merged. This file holds what GitHub does
not: which features the daemon was asked to build, where each component stands, every
agent run keyed by feature, component, stage and attempt, and which vendor's queue is
parked until its usage window resets.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS features (
    target TEXT NOT NULL, slug TEXT NOT NULL, added_at TEXT NOT NULL,
    PRIMARY KEY (target, slug));
CREATE TABLE IF NOT EXISTS components (
    target TEXT NOT NULL, slug TEXT NOT NULL, component TEXT NOT NULL,
    state TEXT NOT NULL,                  -- ready, gate, review, merged, decision
    attempts INTEGER NOT NULL DEFAULT 0,  -- builder runs that counted
    blocks INTEGER NOT NULL DEFAULT 0,    -- times the reviewer blocked
    review_failures INTEGER NOT NULL DEFAULT 0,
    pr INTEGER, head TEXT, note TEXT, feedback TEXT, updated_at TEXT,
    PRIMARY KEY (target, slug, component));
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target TEXT NOT NULL, slug TEXT NOT NULL, component TEXT NOT NULL,
    stage TEXT NOT NULL,                  -- build, review, plan, author, translate, ...
    attempt INTEGER NOT NULL, harness TEXT NOT NULL, model TEXT NOT NULL,
    started_at REAL NOT NULL, finished_at REAL,
    ok INTEGER, outcome TEXT, failure TEXT, summary TEXT,
    seconds REAL, cost_usd REAL, usage TEXT, quota_before TEXT, quota_after TEXT, log TEXT);
CREATE TABLE IF NOT EXISTS requests (
    target TEXT NOT NULL, issue INTEGER NOT NULL, slug TEXT NOT NULL, kind TEXT NOT NULL,
    state TEXT NOT NULL,                  -- see the R_ constants below
    failures INTEGER NOT NULL DEFAULT 0,  -- agent runs in a row that gave nothing usable
    revisions INTEGER NOT NULL DEFAULT 0, -- times the owner sent the brief back
    brief_pr INTEGER, sync_pr INTEGER, acceptance_pr INTEGER,
    head TEXT,                            -- the commit of whichever pull request is open
    seen TEXT,                            -- the newest comment on it already acted on
    note TEXT, updated_at TEXT,
    PRIMARY KEY (target, issue));
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target TEXT NOT NULL, slug TEXT NOT NULL,
    component TEXT NOT NULL,              -- "-" for a change the owner asked for
    number INTEGER NOT NULL,              -- D1, D2, ... within the feature
    state TEXT NOT NULL,                  -- see the D_ constants below
    cause TEXT NOT NULL,                  -- why work stopped: a key of decisions.CAUSES
    detail TEXT NOT NULL,                 -- what the builder, the gate or the reviewer said
    proposal TEXT,                        -- the planner's recommendation, as JSON
    reply TEXT,                           -- what the owner answered to the last proposal
    failures INTEGER NOT NULL DEFAULT 0,  -- agent runs in a row that gave nothing usable
    pr INTEGER, head TEXT, seen TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS touches (
    target TEXT NOT NULL, slug TEXT NOT NULL, at REAL NOT NULL,
    kind TEXT NOT NULL,                   -- gate1, revision, answer, decision, reply, change, gate2
    ref TEXT);
CREATE TABLE IF NOT EXISTS parking (
    vendor TEXT PRIMARY KEY, until REAL NOT NULL, reason TEXT NOT NULL, since REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    at REAL NOT NULL, target TEXT, slug TEXT, component TEXT, text TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS touches_once ON touches (target, slug, kind, ref);
-- What the daemon has decided to say or do on GitHub and has not yet confirmed done. A
-- row is written in the same transaction as the change of state it reports, so a crash
-- can neither lose it nor write it twice (design section 2.6.2).
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT NOT NULL UNIQUE, target TEXT NOT NULL,
    action TEXT NOT NULL,                 -- comment, label, unlabel, close, issue
    number INTEGER, body TEXT, extra TEXT,
    attempted INTEGER NOT NULL DEFAULT 0, -- the call was started; it may have arrived
    done_at REAL, result TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS parked_log (
    vendor TEXT NOT NULL, since REAL NOT NULL, until REAL NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS samples (
    target TEXT NOT NULL, slug TEXT NOT NULL, pr INTEGER NOT NULL, answer TEXT NOT NULL,
    at REAL NOT NULL, PRIMARY KEY (target, slug, pr));
CREATE TABLE IF NOT EXISTS marks (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, at REAL NOT NULL);
-- Things that happened to the factory itself: a start, runs cut off by a crash, an
-- error in a step, an owner's command that put work back in the queue.
CREATE TABLE IF NOT EXISTS incidents (
    at REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS runs_target_slug ON runs (target, slug);
CREATE INDEX IF NOT EXISTS runs_harness_started ON runs (harness, started_at);
CREATE INDEX IF NOT EXISTS runs_unfinished ON runs (finished_at);
CREATE INDEX IF NOT EXISTS decisions_target_slug ON decisions (target, slug);
CREATE INDEX IF NOT EXISTS requests_state ON requests (state);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox (done_at);
CREATE INDEX IF NOT EXISTS events_at ON events (at);
CREATE INDEX IF NOT EXISTS incidents_at ON incidents (at);
"""

READY, GATE, REVIEW, MERGED, DECISION = "ready", "gate", "review", "merged", "decision"

# Where a request stands (design section 2.1).
R_NEW = "new"                # filed; nothing planned yet
R_QUESTIONS = "questions"    # the planner asked the owner and waits for the answer
R_DRAFTING = "drafting"      # plan, acceptance checks, back-translation, comparison
R_BRIEF = "brief"            # the brief pull request is open: Gate 1
R_BUILDING = "building"      # the brief merged; components are being built
R_SYNC = "sync"              # the trunk moved; a sync pull request is open
R_ACCEPTANCE = "acceptance"  # the acceptance pull request is open: Gate 2
R_DONE = "done"              # landed on the trunk
R_STOPPED = "stopped"        # declined, unsupported, or waiting for the owner to restart it
R_ACTIVE = (R_NEW, R_QUESTIONS, R_DRAFTING, R_BRIEF, R_BUILDING, R_SYNC, R_ACCEPTANCE)

# Where a decision stands (design section 2.5.1).
D_NEW = "new"            # work stopped; the planner has not written the decision yet
D_AMENDING = "amending"  # the recommended option changes a check, which is being rewritten
D_OPEN = "open"          # the decision pull request is open and waits for the owner
D_REVIEW = "review"      # the owner is asked to review the component's own pull request
D_MANUAL = "manual"      # the owner was told; nothing the factory can prepare
D_MERGED = "merged"      # the owner took the recommendation
D_DISMISSED = "dismissed"  # the planner found the builder's objection wrong; no owner needed
D_REPLACED = "replaced"  # closed without being taken
D_ACTIVE = (D_NEW, D_AMENDING, D_OPEN, D_REVIEW, D_MANUAL)


@dataclass
class ComponentState:
    target: str
    slug: str
    component: str
    state: str = READY
    attempts: int = 0
    blocks: int = 0
    review_failures: int = 0
    pr: int | None = None
    head: str | None = None
    note: str | None = None
    feedback: str | None = None


@dataclass
class RequestState:
    target: str
    issue: int
    slug: str
    kind: str
    state: str = R_NEW
    failures: int = 0
    revisions: int = 0
    brief_pr: int | None = None
    sync_pr: int | None = None
    acceptance_pr: int | None = None
    head: str | None = None
    seen: str | None = None
    note: str | None = None


@dataclass
class Outgoing:
    """One thing to do on GitHub that reports a change already saved."""

    id: int
    nonce: str
    target: str
    action: str
    number: int | None
    body: str
    extra: dict
    attempted: int  # times the call was started; any of them may have arrived

    @property
    def marker(self) -> str:
        return f"<!-- factory:note {self.nonce} -->"


@dataclass
class Decision:
    target: str
    slug: str
    component: str
    number: int
    cause: str
    detail: str
    state: str = D_NEW
    proposal: dict | None = None
    reply: str | None = None
    failures: int = 0
    pr: int | None = None
    head: str | None = None
    seen: str | None = None
    id: int | None = None


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if path != ":memory:":
            # A reader such as `factory daemon status` must not block the daemon.
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()
        self._lock = threading.RLock()
        self._depth = 0

    @contextmanager
    def atomic(self):
        """Everything written inside is saved together or not at all. Each method of
        the store uses this, so a single call is atomic on its own and several calls
        inside one `with store.atomic():` are one step."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1
                return
            self._depth = 1
            try:
                yield
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise
            finally:
                self._depth = 0

    # -- features ----------------------------------------------------------------
    def add_feature(self, target: str, slug: str) -> None:
        with self.atomic():
            self.db.execute("INSERT OR IGNORE INTO features VALUES (?, ?, ?)",
                            (target, slug, time.strftime("%Y-%m-%dT%H:%M:%S%z")))

    def features(self) -> list[tuple[str, str]]:
        with self._lock:
            rows = self.db.execute(
                "SELECT target, slug FROM features ORDER BY added_at, slug"
            ).fetchall()
        return [(r["target"], r["slug"]) for r in rows]

    # -- requests ----------------------------------------------------------------
    def request(self, target: str, issue: int) -> RequestState | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM requests WHERE target = ? AND issue = ?",
                                  (target, issue)).fetchone()
        return RequestState(**{k: row[k] for k in row.keys() if k != "updated_at"}) \
            if row else None

    def request_for(self, target: str, slug: str) -> RequestState | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM requests WHERE target = ? AND slug = ?",
                                  (target, slug)).fetchone()
        return RequestState(**{k: row[k] for k in row.keys() if k != "updated_at"}) \
            if row else None

    def requests(self, states: tuple[str, ...] | None = None) -> list[RequestState]:
        if states is not None and not states:
            return []
        with self._lock:
            if states is None:
                rows = self.db.execute("SELECT * FROM requests ORDER BY issue").fetchall()
            else:
                marks = ",".join("?" for _ in states)
                rows = self.db.execute(
                    f"SELECT * FROM requests WHERE state IN ({marks}) ORDER BY issue",
                    tuple(states),
                ).fetchall()
        return [RequestState(**{k: r[k] for k in r.keys() if k != "updated_at"}) for r in rows]

    def save_request(self, request: RequestState) -> None:
        with self.atomic():
            self.db.execute(
                "INSERT OR REPLACE INTO requests (target, issue, slug, kind, state, failures, "
                "revisions, brief_pr, sync_pr, acceptance_pr, head, seen, note, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (request.target, request.issue, request.slug, request.kind, request.state,
                 request.failures, request.revisions, request.brief_pr, request.sync_pr,
                 request.acceptance_pr, request.head, request.seen, request.note,
                 time.strftime("%Y-%m-%dT%H:%M:%S%z")))

    def drop_request(self, request: RequestState) -> None:
        """Forget a request that was refused as filed, so that it can be taken on."""
        with self.atomic():
            self.db.execute("DELETE FROM requests WHERE target = ? AND issue = ?",
                            (request.target, request.issue))

    def resume_state(self, request: RequestState) -> str:
        """Where a stopped request takes up again: after Gate 1 if its brief has merged."""
        built = self.components(request.target, request.slug) \
            or (request.target, request.slug) in self.features()
        return R_BUILDING if built else R_DRAFTING

    # -- decisions ---------------------------------------------------------------
    def _decision(self, row) -> Decision:
        fields = {k: row[k] for k in row.keys() if k not in ("created_at", "updated_at")}
        fields["proposal"] = json.loads(fields["proposal"]) if fields["proposal"] else None
        return Decision(**fields)

    def decisions(self, target: str | None = None, slug: str | None = None,
                  state: str | None = None) -> list[Decision]:
        clauses, params = [], []
        if target is not None:
            clauses.append("target = ?")
            params.append(target)
        if slug is not None:
            clauses.append("slug = ?")
            params.append(slug)
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self.db.execute(
                f"SELECT * FROM decisions{where} ORDER BY id", params
            ).fetchall()
        return [self._decision(r) for r in rows]

    def active_decision(self, target: str, slug: str, component: str) -> Decision | None:
        """The decision a component is waiting on, if any."""
        marks = ",".join("?" for _ in D_ACTIVE)
        with self._lock:
            row = self.db.execute(
                f"SELECT * FROM decisions WHERE target = ? AND slug = ? AND component = ? "
                f"AND state IN ({marks}) ORDER BY id DESC LIMIT 1",
                (target, slug, component, *D_ACTIVE),
            ).fetchone()
        return self._decision(row) if row else None

    def save_decision(self, decision: Decision) -> Decision:
        now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        proposal = json.dumps(decision.proposal) if decision.proposal is not None else None
        with self.atomic():
            if decision.id is None:
                cursor = self.db.execute(
                    "INSERT INTO decisions (target, slug, component, number, state, cause, "
                    "detail, proposal, reply, failures, pr, head, seen, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (decision.target, decision.slug, decision.component, decision.number,
                     decision.state, decision.cause, decision.detail, proposal, decision.reply,
                     decision.failures, decision.pr, decision.head, decision.seen, now, now))
                decision.id = cursor.lastrowid
            else:
                self.db.execute(
                    "UPDATE decisions SET state = ?, cause = ?, detail = ?, proposal = ?, "
                    "reply = ?, failures = ?, pr = ?, head = ?, seen = ?, updated_at = ? "
                    "WHERE id = ?",
                    (decision.state, decision.cause, decision.detail, proposal, decision.reply,
                     decision.failures, decision.pr, decision.head, decision.seen, now,
                     decision.id))
        return decision

    # -- owner touches -----------------------------------------------------------
    def touch(self, target: str, slug: str, kind: str, ref: str = "") -> None:
        """Record one thing the owner did for a feature (design section 2.9)."""
        with self.atomic():
            # The same action is recorded once, however often the step that saw it runs.
            self.db.execute("INSERT OR IGNORE INTO touches VALUES (?, ?, ?, ?, ?)",
                            (target, slug, time.time(), kind, ref))

    def touches(self, target: str, slug: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM touches WHERE target = ? AND slug = ? ORDER BY at",
                (target, slug),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- components --------------------------------------------------------------
    def component(self, target: str, slug: str, component: str) -> ComponentState:
        with self._lock:
            row = self.db.execute(
                "SELECT * FROM components WHERE target = ? AND slug = ? AND component = ?",
                (target, slug, component),
            ).fetchone()
        if row is None:
            return ComponentState(target, slug, component)
        fields = {k: row[k] for k in row.keys() if k != "updated_at"}
        return ComponentState(**fields)

    def save(self, state: ComponentState) -> None:
        with self.atomic():
            self.db.execute(
                "INSERT OR REPLACE INTO components (target, slug, component, state, attempts, "
                "blocks, review_failures, pr, head, note, feedback, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (state.target, state.slug, state.component, state.state, state.attempts,
                 state.blocks, state.review_failures, state.pr, state.head, state.note,
                 state.feedback, time.strftime("%Y-%m-%dT%H:%M:%S%z")))

    def drop_component(self, state: ComponentState) -> None:
        """Forget a component the plan no longer has. Its runs stay on record."""
        with self.atomic():
            self.db.execute("DELETE FROM components WHERE target = ? AND slug = ? AND "
                            "component = ?", (state.target, state.slug, state.component))

    def components(self, target: str | None = None, slug: str | None = None
                   ) -> list[ComponentState]:
        clauses, params = [], []
        if target is not None:
            clauses.append("target = ?")
            params.append(target)
        if slug is not None:
            clauses.append("slug = ?")
            params.append(slug)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self.db.execute(
                f"SELECT * FROM components{where} ORDER BY target, slug, component", params
            ).fetchall()
        return [ComponentState(**{k: r[k] for k in r.keys() if k != "updated_at"}) for r in rows]

    # -- runs ----------------------------------------------------------------------
    def start_run(self, target: str, slug: str, component: str, stage: str, attempt: int,
                  harness: str, model: str) -> int:
        with self.atomic():
            cursor = self.db.execute(
                "INSERT INTO runs (target, slug, component, stage, attempt, harness, model, "
                "started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (target, slug, component, stage, attempt, harness, model, time.time()))
        return cursor.lastrowid

    def finish_run(self, run_id: int, *, ok: bool, outcome: str | None, failure: str | None,
                   summary: str, seconds: float, cost_usd: float | None, usage: dict,
                   quota_before: dict | None, quota_after: dict | None, log: str | None) -> None:
        with self.atomic():
            self.db.execute(
                "UPDATE runs SET finished_at = ?, ok = ?, outcome = ?, failure = ?, summary = ?, "
                "seconds = ?, cost_usd = ?, usage = ?, quota_before = ?, quota_after = ?, log = ? "
                "WHERE id = ?",
                (time.time(), int(ok), outcome, failure, summary[:4000], seconds, cost_usd,
                 json.dumps(usage), json.dumps(quota_before), json.dumps(quota_after), log,
                 run_id))

    def _decode_run(self, row: sqlite3.Row) -> dict:
        item = dict(row)
        for key in ("usage", "quota_before", "quota_after"):
            item[key] = json.loads(item[key]) if item[key] else None
        return item

    def runs(self, target: str | None = None, slug: str | None = None) -> list[dict]:
        clauses, params = [], []
        if target is not None:
            clauses.append("target = ?")
            params.append(target)
        if slug is not None:
            clauses.append("slug = ?")
            params.append(slug)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self.db.execute(f"SELECT * FROM runs{where} ORDER BY id", params).fetchall()
        return [self._decode_run(r) for r in rows]

    def unfinished_runs(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM runs WHERE finished_at IS NULL ORDER BY id"
            ).fetchall()
        return [self._decode_run(r) for r in rows]

    def interrupt_runs(self) -> list[dict]:
        """Close every run that has no end: the daemon stopped while it was going. Such
        a run gave nothing and does not count as an attempt."""
        with self.atomic():
            cut = self.unfinished_runs()
            now = time.time()
            self.db.execute(
                "UPDATE runs SET finished_at = ?, ok = 0, failure = 'interrupted', "
                "summary = 'The daemon stopped while this run was going.', "
                "seconds = ? - started_at WHERE finished_at IS NULL", (now, now))
        return cut

    # -- parking -------------------------------------------------------------------
    def park(self, vendor: str, until: float, reason: str) -> None:
        with self.atomic():
            self.db.execute("INSERT OR REPLACE INTO parking VALUES (?, ?, ?, ?)",
                            (vendor, until, reason, time.time()))
            self.db.execute("INSERT INTO parked_log VALUES (?, ?, ?, ?)",
                            (vendor, time.time(), until, reason))
        self.event(None, None, None, f"{vendor} queue parked until "
                   f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}: {reason}")

    def parked(self, vendor: str, now: float | None = None) -> tuple[float, str] | None:
        """(until, reason) while the vendor's queue is parked; None once the window reset."""
        with self._lock:
            row = self.db.execute(
                "SELECT until, reason FROM parking WHERE vendor = ?", (vendor,)
            ).fetchone()
        if row is None or row["until"] <= (now if now is not None else time.time()):
            return None
        return row["until"], row["reason"]

    # -- log ---------------------------------------------------------------------
    def event(self, target: str | None, slug: str | None, component: str | None,
              text: str) -> None:
        with self.atomic():
            self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                            (time.time(), target, slug, component, text))

    def events(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM events ORDER BY at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows][::-1]

    def events_between(self, start: float, end: float) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM events WHERE at >= ? AND at < ? ORDER BY at", (start, end)
            ).fetchall()
        return [dict(r) for r in rows]

    # -- what is still to be said on GitHub -----------------------------------------
    def queue(self, target: str, action: str, number: int | None, body: str = "",
              **extra) -> str:
        """Remember something to do on GitHub. Call it inside the `atomic()` block that
        saves the change it reports. Returns the hidden marker a comment or issue made
        from it will carry."""
        nonce = secrets.token_hex(8)
        with self.atomic():
            self.db.execute(
                "INSERT INTO outbox (nonce, target, action, number, body, extra, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (nonce, target, action, number, body, json.dumps(extra), time.time()))
        return f"<!-- factory:note {nonce} -->"

    def outgoing(self) -> list[Outgoing]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM outbox WHERE done_at IS NULL ORDER BY id"
            ).fetchall()
        return [Outgoing(r["id"], r["nonce"], r["target"], r["action"], r["number"],
                         r["body"] or "", json.loads(r["extra"] or "{}"), int(r["attempted"]))
                for r in rows]

    def attempted(self, item: Outgoing) -> None:
        with self.atomic():
            self.db.execute("UPDATE outbox SET attempted = attempted + 1 WHERE id = ?",
                            (item.id,))

    def delivered(self, item: Outgoing, result: str = "") -> None:
        with self.atomic():
            self.db.execute("UPDATE outbox SET done_at = ?, result = ? WHERE id = ?",
                            (time.time(), result, item.id))

    def table(self, name: str) -> list[dict]:
        """Every row of one table as it is stored, times included, for the reports."""
        if name not in ("requests", "components", "decisions"):
            raise ValueError(name)
        with self._lock:
            rows = self.db.execute(f"SELECT * FROM {name}").fetchall()
        return [dict(r) for r in rows]

    # -- small facts ------------------------------------------------------------------
    def mark(self, key: str) -> str | None:
        with self._lock:
            row = self.db.execute("SELECT value FROM marks WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_mark(self, key: str, value: str | None) -> None:
        with self.atomic():
            if value is None:
                self.db.execute("DELETE FROM marks WHERE key = ?", (key,))
            else:
                self.db.execute("INSERT OR REPLACE INTO marks VALUES (?, ?, ?)",
                                (key, value, time.time()))

    def sample(self, target: str, slug: str, pr: int, answer: str) -> None:
        """What the owner ticked for a sampled pull request at Gate 2."""
        with self.atomic():
            self.db.execute("INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?, ?)",
                            (target, slug, pr, answer, time.time()))

    def samples(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM samples ORDER BY at").fetchall()
        return [dict(r) for r in rows]

    def incident(self, kind: str, detail: str) -> None:
        with self.atomic():
            self.db.execute("INSERT INTO incidents VALUES (?, ?, ?)",
                            (time.time(), kind, detail[:4000]))

    def incidents(self, since: float = 0.0, until: float | None = None) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM incidents WHERE at >= ? AND at < ? ORDER BY at",
                (since, until if until is not None else time.time() + 1),
            ).fetchall()
        return [dict(r) for r in rows]

    def parked_between(self, start: float, end: float) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM parked_log WHERE until > ? AND since < ? ORDER BY since",
                (start, end),
            ).fetchall()
        return [dict(r) for r in rows]

    def all_touches(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM touches ORDER BY at").fetchall()
        return [dict(r) for r in rows]
