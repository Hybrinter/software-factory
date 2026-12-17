"""The daemon's queue and its records, in SQLite (design section 2.6.1).

GitHub is the source of truth for what has merged. This file holds what GitHub does
not: which features the daemon was asked to build, where each component stands, every
agent run keyed by feature, component, stage and attempt, and which vendor's queue is
parked until its usage window resets.
"""

from __future__ import annotations

import json
import sqlite3
import time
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
    stage TEXT NOT NULL,                  -- build, review
    attempt INTEGER NOT NULL, harness TEXT NOT NULL, model TEXT NOT NULL,
    started_at REAL NOT NULL, finished_at REAL,
    ok INTEGER, outcome TEXT, failure TEXT, summary TEXT,
    seconds REAL, cost_usd REAL, usage TEXT, quota_before TEXT, quota_after TEXT, log TEXT);
CREATE TABLE IF NOT EXISTS parking (
    vendor TEXT PRIMARY KEY, until REAL NOT NULL, reason TEXT NOT NULL, since REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    at REAL NOT NULL, target TEXT, slug TEXT, component TEXT, text TEXT NOT NULL);
"""

READY, GATE, REVIEW, MERGED, DECISION = "ready", "gate", "review", "merged", "decision"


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


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # -- features ----------------------------------------------------------------
    def add_feature(self, target: str, slug: str) -> None:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO features VALUES (?, ?, ?)",
                            (target, slug, time.strftime("%Y-%m-%dT%H:%M:%S%z")))

    def features(self) -> list[tuple[str, str]]:
        rows = self.db.execute("SELECT target, slug FROM features ORDER BY added_at, slug")
        return [(r["target"], r["slug"]) for r in rows]

    # -- components --------------------------------------------------------------
    def component(self, target: str, slug: str, component: str) -> ComponentState:
        row = self.db.execute(
            "SELECT * FROM components WHERE target = ? AND slug = ? AND component = ?",
            (target, slug, component)).fetchone()
        if row is None:
            return ComponentState(target, slug, component)
        fields = {k: row[k] for k in row.keys() if k != "updated_at"}
        return ComponentState(**fields)

    def save(self, state: ComponentState) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO components (target, slug, component, state, attempts, "
                "blocks, review_failures, pr, head, note, feedback, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (state.target, state.slug, state.component, state.state, state.attempts,
                 state.blocks, state.review_failures, state.pr, state.head, state.note,
                 state.feedback, time.strftime("%Y-%m-%dT%H:%M:%S%z")))

    def components(self, target: str | None = None, slug: str | None = None
                   ) -> list[ComponentState]:
        rows = self.db.execute("SELECT * FROM components ORDER BY target, slug, component")
        states = [ComponentState(**{k: r[k] for k in r.keys() if k != "updated_at"})
                  for r in rows]
        return [s for s in states if (target is None or s.target == target)
                and (slug is None or s.slug == slug)]

    # -- runs ----------------------------------------------------------------------
    def start_run(self, target: str, slug: str, component: str, stage: str, attempt: int,
                  harness: str, model: str) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO runs (target, slug, component, stage, attempt, harness, model, "
                "started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (target, slug, component, stage, attempt, harness, model, time.time()))
        return cursor.lastrowid

    def finish_run(self, run_id: int, *, ok: bool, outcome: str | None, failure: str | None,
                   summary: str, seconds: float, cost_usd: float | None, usage: dict,
                   quota_before: dict | None, quota_after: dict | None, log: str | None) -> None:
        with self.db:
            self.db.execute(
                "UPDATE runs SET finished_at = ?, ok = ?, outcome = ?, failure = ?, summary = ?, "
                "seconds = ?, cost_usd = ?, usage = ?, quota_before = ?, quota_after = ?, log = ? "
                "WHERE id = ?",
                (time.time(), int(ok), outcome, failure, summary[:4000], seconds, cost_usd,
                 json.dumps(usage), json.dumps(quota_before), json.dumps(quota_after), log,
                 run_id))

    def runs(self, target: str | None = None, slug: str | None = None) -> list[dict]:
        rows = [dict(r) for r in self.db.execute("SELECT * FROM runs ORDER BY id")]
        for row in rows:
            for key in ("usage", "quota_before", "quota_after"):
                row[key] = json.loads(row[key]) if row[key] else None
        return [r for r in rows if (target is None or r["target"] == target)
                and (slug is None or r["slug"] == slug)]

    def unfinished_runs(self) -> list[dict]:
        return [r for r in self.runs() if r["finished_at"] is None]

    # -- parking -------------------------------------------------------------------
    def park(self, vendor: str, until: float, reason: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO parking VALUES (?, ?, ?, ?)",
                            (vendor, until, reason, time.time()))
        self.event(None, None, None, f"{vendor} queue parked until "
                   f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}: {reason}")

    def parked(self, vendor: str, now: float | None = None) -> tuple[float, str] | None:
        """(until, reason) while the vendor's queue is parked; None once the window reset."""
        row = self.db.execute("SELECT until, reason FROM parking WHERE vendor = ?",
                              (vendor,)).fetchone()
        if row is None or row["until"] <= (now if now is not None else time.time()):
            return None
        return row["until"], row["reason"]

    # -- log ---------------------------------------------------------------------
    def event(self, target: str | None, slug: str | None, component: str | None,
              text: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                            (time.time(), target, slug, component, text))

    def events(self, limit: int = 200) -> list[dict]:
        rows = self.db.execute("SELECT * FROM events ORDER BY at DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows][::-1]
