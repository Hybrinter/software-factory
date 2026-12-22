"""What the daemon is doing this moment, for the status page (`status.py`).

The database and the gate's records say what has happened. This says what is happening:
that the daemon's loop is turning, which pieces of work it has going, and how far a gate
run or a trial of new checks has got. It is kept in files beside the database, replaced
whole, and nothing reads it to decide anything: losing it loses no work, so an error in
writing it is ignored.

The gate runs as a process of its own. It is given the name of a file in `PROGRESS_ENV`
and adds a line to it when a check starts and ends.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

PROGRESS_ENV = "FACTORY_PROGRESS"
BEAT_SECONDS = 5.0
QUEUED, RUNNING, PASSED, FAILED = "queued", "running", "passed", "failed"


def note_check(check: str, state: str, path: str | None = None) -> None:
    """Add one line on a check to the progress file, when there is one."""
    path = path or os.environ.get(PROGRESS_ENV)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": time.time(), "check": check, "state": state}) + "\n")
    except OSError:
        pass


def read_checks(path: str | Path) -> list[dict]:
    """Where each check in a progress file stands now, in the order they were named."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found: dict[str, dict] = {}
    for line in lines:
        try:
            item = json.loads(line)
            name, state, at = str(item["check"]), item["state"], float(item["at"])
        except (ValueError, KeyError, TypeError):
            continue  # a line still being written
        check = found.setdefault(name, {"id": name})
        if state == QUEUED and "state" in check:
            continue
        if state == RUNNING:
            check["started_at"] = at
        elif state in (PASSED, FAILED) and "started_at" in check:
            check["seconds"] = at - check["started_at"]
        check["state"] = state
    return list(found.values())


class Live:
    """The daemon's side. Without a folder it keeps nothing, as in most tests."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder
        self._lock = threading.Lock()
        self._here = threading.local()
        self._work: dict[str, dict] = {}
        self._beat = 0.0
        self._count = 0

    def begin(self) -> None:
        """The loop starts. Clears what a daemon that was stopped left."""
        if self.folder is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for old in self.folder.glob("*.jsonl"):
                old.unlink()
        except OSError:
            pass
        with self._lock:
            self._save()

    def _save(self) -> None:
        """Write everything down. The caller holds the lock."""
        if self.folder is None:
            return
        self._beat = time.time()
        beside = self.folder / "daemon.json.new"
        try:
            beside.write_text(json.dumps({"beat": self._beat, "pid": os.getpid(),
                                          "work": list(self._work.values())}), encoding="utf-8")
            os.replace(beside, self.folder / "daemon.json")
        except OSError:
            pass

    def beat(self) -> None:
        """The loop is turning. Only the loop calls this, so a stuck loop falls silent."""
        if self.folder is not None and time.time() - self._beat >= BEAT_SECONDS:
            with self._lock:
                self._save()

    def rest(self, seconds: float) -> None:
        """Sleep, without falling silent."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.beat()
            time.sleep(min(left, BEAT_SECONDS))

    def during(self, key: str, action: Callable):
        """Do one piece of work in this thread. `key` is the loop's own name for it."""
        with self._lock:
            self._work[key] = {"key": key, "started_at": time.time()}
            self._save()
        self._here.key = key
        try:
            return action()
        finally:
            self._here.key = None
            with self._lock:
                self._work.pop(key, None)
                self._save()

    @contextmanager
    def doing(self, what: str, **detail):
        """Something slow that is no agent run: a gate run, a trial of new checks, the
        nightly stage. Gives the path its checks are noted in, or None."""
        key = getattr(self._here, "key", None)
        if self.folder is None or key is None:
            yield None
            return
        with self._lock:
            self._count += 1
            path = self.folder / f"{os.getpid()}-{self._count}.jsonl"
            self._work[key]["doing"] = {"what": what, "started_at": time.time(),
                                        "progress": path.name, **detail}
            self._save()
        try:
            yield str(path)
        finally:
            with self._lock:
                self._work[key].pop("doing", None)
                self._save()
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
