"""Running a repository's checks on a tree the gate built (design section 2.6.1).

Checks run in a rootless Podman container with no network, no credentials and the
resource caps the contract declares. The image comes from the trusted branch's
Containerfile and is built only from protected files, so nothing a builder can
change reaches the environment the checks run in.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from factory import data
from factory.contract import Check, Contract, Report
from factory.git import Repo
from factory.github import state_dir
from factory.live import FAILED, PASSED, RUNNING, note_check

TAIL_BYTES = 6000
LOG_MAX_BYTES = 2_000_000  # how much of a failed check's output is kept on disk
# An acceptance check may report what it measured by appending one JSON object per line
# to the file this variable names: {"row", "file", "name", "value", "limit",
# "relation"}, where "file" is the check's own path. The evidence report shows those
# numbers beside the row (design section 2.5.1).
EVIDENCE_ENV = "FACTORY_EVIDENCE"
EVIDENCE_FILE = "evidence.jsonl"
EVIDENCE_MAX_BYTES = 256_000
EVIDENCE_MAX_LINES = 400
RELATIONS = ("<=", ">=", "<", ">", "==")
# With `changed_env` in the contract, that variable holds the path of a file with a JSON
# list of every path the pull request adds, changes or deletes, so that a slow check can
# test only what the change reaches. It is not set where there is no change to speak of:
# nightly, in `factory doctor`, and when a check is tried before the change.
CHANGED_FILE = "/factory-changed.json"
# Podman's own exit codes: it could not run the container or the command.
INFRASTRUCTURE_EXIT_CODES = (125, 126, 127)
# The report's build is recorded beside the checks under this name and kind.
REPORT_ID, REPORT_KIND = "report", "rebuild"
FORMAT_ID, FORMAT_KIND, FORMAT_TIMEOUT_S = "format", "format", 300
COLLECT_MAX_FILES = 2000
COLLECT_MAX_BYTES = 50_000_000


@dataclass(frozen=True)
class Outcome:
    check_id: str
    kind: str
    tree: str
    exit_code: int | None
    seconds: float
    timed_out: bool = False
    error: str | None = None
    tail: str = ""
    evidence: tuple[dict, ...] = ()  # measurements the check reported, already validated
    log: str | None = None  # where the whole output of a failed check was kept

    @property
    def passed(self) -> bool:
        return self.error is None and not self.timed_out and self.exit_code == 0

    @property
    def failed_cleanly(self) -> bool:
        """The check ran and said no, as opposed to not having run at all."""
        return (self.error is None and not self.timed_out and self.exit_code not in
                (0, None, *INFRASTRUCTURE_EXIT_CODES))


class Runner(Protocol):
    seed: str
    changed: tuple[str, ...] | None

    def run(self, check: Check, tree: str) -> Outcome: ...

    def rebuild(self, report: Report, tree: str) -> tuple[Outcome, dict[str, bytes]]: ...

    def format(self, run: str, tree: str, paths: Collection[str]
               ) -> tuple[Outcome, dict[str, bytes]]: ...


def _tail(data: bytes) -> str:
    return data[-TAIL_BYTES:].decode("utf-8", "replace")


def _number(value) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def parse_evidence(raw: bytes) -> tuple[dict, ...]:
    """The measurements in an evidence file. Anything that is not a well-formed line is
    dropped: this is text written by code under test, shown later to the owner."""
    found = []
    for line in raw[:EVIDENCE_MAX_BYTES].decode("utf-8", "replace").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict) or not isinstance(item.get("row"), str):
            continue
        value = _number(item.get("value"))
        if value is None:
            continue
        relation = item.get("relation")
        found.append({"row": item["row"][:24], "file": str(item.get("file", ""))[:300],
                      "name": str(item.get("name", ""))[:120],
                      "value": value, "limit": _number(item.get("limit")),
                      "relation": relation if relation in RELATIONS else None})
        if len(found) >= EVIDENCE_MAX_LINES:
            break
    return tuple(found)


def read_evidence(folder: Path) -> tuple[dict, ...]:
    path = folder / EVIDENCE_FILE
    try:
        if path.is_symlink() or not path.is_file():
            return ()
        with path.open("rb") as handle:
            return parse_evidence(handle.read(EVIDENCE_MAX_BYTES))
    except OSError:
        return ()


def collect(root: Path, prefix: str) -> dict[str, bytes]:
    """The regular files under `root`, keyed by `prefix` and their path below it."""
    found: dict[str, bytes] = {}
    total = 0
    if root.is_symlink() or not root.is_dir():
        return found
    for folder, names, files in os.walk(root, followlinks=False):
        names.sort()
        for name in sorted(files):
            path = Path(folder) / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                content = path.read_bytes()
            except OSError:
                continue
            total += len(content)
            if len(found) >= COLLECT_MAX_FILES or total > COLLECT_MAX_BYTES:
                return found
            found[prefix + path.relative_to(root).as_posix()] = content
    return found


def read_back(root: Path, paths: Collection[str]) -> dict[str, bytes]:
    """Those of `paths` that are regular files under `root`. Agents wrote what ran there,
    so nothing is read through a link: it could lead to a file of this machine's."""
    found: dict[str, bytes] = {}
    total = 0
    for name in sorted(paths):
        path = root / name
        inside = [path, *list(path.parents)[:len(Path(name).parts) - 1]]
        try:
            if any(part.is_symlink() for part in inside) or not path.is_file():
                continue
            total += path.stat().st_size
            if total > COLLECT_MAX_BYTES:
                return {}
            found[name] = path.read_bytes()
        except OSError:
            continue
    return found


def data_problem(contract: Contract, data_root: Path | None,
                 cache: Path | None = None) -> str | None:
    """Why the contract's data directories cannot be mounted, or None. With `cache`, a
    directory whose listing has not changed is not hashed again."""
    for mount in contract.environment.data:
        if data_root is None:
            return f"the contract needs data at `{mount.path}` and no data directory is set"
        wrong = data.problem(data_root / mount.path, mount.sha256, cache)
        if wrong:
            return f"data for `{mount.path}`: {wrong}"
    return None


def keep_log(check_id: str, tree: str, output: bytes) -> str | None:
    """Keep the whole output of a failed check, so that the builder's next attempt can
    be told what failed in a long one. The newest two hundred are kept."""
    folder = state_dir() / "check-logs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{int(time.time())}-{check_id}-{tree[:12]}.log"
        path.write_bytes(output[-LOG_MAX_BYTES:])
        for old in sorted(folder.glob("*.log"))[:-200]:
            old.unlink(missing_ok=True)
        return str(path)
    except OSError:
        return None


def check_workers(contract: Contract, count: int) -> int:
    """How many checks or red-checks to run in parallel for a contract."""
    if count <= 1:
        return 1
    override = os.environ.get("FACTORY_CHECK_WORKERS")
    if override:
        try:
            return max(1, min(count, int(override)))
        except ValueError:
            pass
    cpus = os.cpu_count() or 2
    if cpus < 2:
        return 1
    by_cpu = cpus // max(1, contract.environment.cpus)
    return min(count, max(2, min(4, by_cpu)))


def run_red(runner: Runner, check: Check, tree: str) -> Outcome:
    """Run a check expecting it to fail cleanly before a change."""
    target = check.for_red()
    if getattr(runner, "cache", None) is not None or isinstance(runner, PodmanRunner):
        return runner.run(target, tree, expect_fail=True)
    return runner.run(target, tree)


def outcome_to_dict(outcome: Outcome) -> dict:
    return {
        "check_id": outcome.check_id, "kind": outcome.kind, "tree": outcome.tree,
        "exit_code": outcome.exit_code, "seconds": outcome.seconds,
        "timed_out": outcome.timed_out, "error": outcome.error, "tail": outcome.tail,
        "evidence": list(outcome.evidence), "log": outcome.log,
    }


def outcome_from_dict(data: dict, *, seconds: float | None = None) -> Outcome:
    return Outcome(
        check_id=data["check_id"], kind=data["kind"], tree=data["tree"],
        exit_code=data.get("exit_code"),
        seconds=data.get("seconds", 0.0) if seconds is None else seconds,
        timed_out=bool(data.get("timed_out")), error=data.get("error"),
        tail=data.get("tail", ""),
        evidence=tuple(dict(e) for e in data.get("evidence") or ()),
        log=data.get("log"),
    )


def cache_key(*parts) -> str:
    payload = json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


class CheckCache:
    """Verified gate check outcomes keyed by immutable tree, command, image and data."""

    def __init__(self, path: Path, max_entries: int = 500, ttl_s: int = 86400) -> None:
        self.path = path
        self.max_entries = max_entries
        self.ttl_s = ttl_s
        self._lock = threading.Lock()

    def _load(self) -> dict[str, dict]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _save(self, entries: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        beside = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.new")
        beside.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
        os.replace(beside, self.path)

    def get(self, key: str) -> dict | None:
        now = time.time()
        with self._lock:
            entries = self._load()
            entry = entries.get(key)
            if not isinstance(entry, dict):
                return None
            if now - float(entry.get("at", 0)) > self.ttl_s:
                return None
            return dict(entry)

    def put(self, key: str, payload: dict) -> None:
        now = time.time()
        with self._lock:
            entries = {
                k: v for k, v in self._load().items()
                if isinstance(v, dict) and now - float(v.get("at", 0)) <= self.ttl_s
            }
            entries[key] = {**payload, "at": now}
            if len(entries) > self.max_entries:
                ordered = sorted(entries.items(), key=lambda kv: float(kv[1].get("at", 0)))
                entries = dict(ordered[-self.max_entries:])
            self._save(entries)


_IMAGE_LOCK = threading.Lock()


class PodmanRunner:
    """Runs checks for one gate evaluation. `trusted` is the tree whose contract and
    Containerfile define the environment."""

    def __init__(self, repo: Repo, contract: Contract, trusted: str, podman: str = "podman",
                 data_root: Path | None = None, keep_logs: bool = False,
                 seed: str | None = None, cache: CheckCache | None = None) -> None:
        """`data_root` is where this machine keeps the target's data directories.
        `keep_logs` keeps the output of passing checks too, for the audit archive. `seed`
        repeats an earlier run; otherwise each runner draws a new one."""
        self.repo, self.contract, self.trusted, self.podman = repo, contract, trusted, podman
        self.data_root, self.keep_logs, self.cache = data_root, keep_logs, cache
        self.seed = seed if seed is not None else str(secrets.randbelow(2**31))
        self.changed: tuple[str, ...] | None = None  # the gate says what a change touches
        self._image: str | None = None
        self._lock = threading.Lock()
        self._data_ok = False
        self._ran_live = False
        self._adopted_seed = False

    def _check_data(self) -> str | None:
        with self._lock:
            if self._data_ok:
                return None
            wrong = data_problem(self.contract, self.data_root, state_dir() / "data-hashes.json")
            if wrong is None:
                self._data_ok = True
            return wrong

    def prepare(self) -> tuple[str | None, str | None]:
        """Verify data mounts and ensure the container image exists."""
        wrong = self._check_data()
        if wrong:
            return None, wrong
        try:
            return self.image(), None
        except RuntimeError as err:
            return None, str(err)

    # -- image ---------------------------------------------------------------
    def environment_files(self) -> dict[str, tuple[str, str]]:
        """The protected files the image may be built from."""
        return {
            path: entry
            for path, entry in self.repo.files(self.trusted).items()
            if (self.contract.is_protected(path) and not path.startswith(("specs/", ".github/")))
        }

    def image(self) -> str:
        if self._image:
            return self._image
        with _IMAGE_LOCK:
            if self._image:
                return self._image
            files = self.environment_files()
            containerfile = self.contract.environment.containerfile
            if containerfile not in files:
                raise RuntimeError(f"{containerfile} is not a protected file on the trusted branch")
            digest = hashlib.sha256()
            for path in sorted(files):
                digest.update(f"{path}\0{files[path][0]}\0{files[path][1]}\n".encode())
            tag = f"localhost/factory-check:{digest.hexdigest()[:24]}"
            exists = subprocess.run([self.podman, "image", "exists", tag],
                                    capture_output=True).returncode == 0
            if not exists:
                with tempfile.TemporaryDirectory(prefix="factory-image-") as tmp:
                    context = Path(tmp)
                    changes = [(mode, sha, path) for path, (mode, sha) in files.items()]
                    empty = self.repo.run("hash-object", "-w", "-t", "tree", "--stdin",
                                          stdin=b"").stdout.decode().strip()
                    self.repo.export(self.repo.build_tree(empty, changes), context)
                    done = subprocess.run(
                        [self.podman, "build", "--quiet", "--file", str(context / containerfile),
                         "--tag", tag, str(context)], capture_output=True)
                    if done.returncode != 0:
                        raise RuntimeError(f"image build failed: {_tail(done.stderr)}")
            self._image = tag
            return tag

    def _changed(self, expect_fail: bool = False) -> tuple[str, ...] | None:
        """What a check is told of the change, or None if it is told nothing."""
        return self.changed if self.contract.environment.changed_env and not expect_fail \
            else None

    def _key_env(self, image: str) -> tuple:
        env = self.contract.environment
        return (
            image,
            [[m.path, m.sha256] for m in env.data],
            env.cpus,
            env.memory_gb,
            env.seed_env,
        )

    def rebuild_cache_key(self, report: Report, tree: str, image: str) -> str:
        return cache_key("rebuild", report.build, report.output, report.rtol, report.atol,
                         tree, *self._key_env(image))

    # -- checks --------------------------------------------------------------
    def run(self, check: Check, tree: str, *, expect_fail: bool = False) -> Outcome:
        # A check tried before the change, which should fail, is a line of its own.
        name = f"{check.id} before" if expect_fail else check.id
        note_check(name, RUNNING)
        outcome = self._run(check, tree, expect_fail)
        fine = outcome.failed_cleanly if expect_fail else outcome.passed
        note_check(name, PASSED if fine else FAILED)
        return outcome

    def _run(self, check: Check, tree: str, expect_fail: bool) -> Outcome:
        if check.run is None:
            return Outcome(check.id, check.kind, tree, None, 0.0,
                           error="an external status check cannot be run by the gate")
        changed = self._changed(expect_fail)
        if self.cache is not None:
            image, err = self.prepare()
            if err:
                return Outcome(check.id, check.kind, tree, None, 0.0, error=err)
            assert image is not None
            key = cache_key("red" if expect_fail else "check", check.id, check.kind,
                            check.run, tree, *self._key_env(image),
                            *([changed] if changed is not None else []))
            hit = self.cache.get(key)
            if hit and isinstance(hit.get("outcome"), dict):
                cached = outcome_from_dict(hit["outcome"], seconds=0.0)
                valid = cached.failed_cleanly if expect_fail else cached.passed
                if valid and (not self.keep_logs or (cached.log and Path(cached.log).is_file())):
                    with self._lock:
                        if not self._ran_live and not self._adopted_seed and hit.get("seed"):
                            self.seed = str(hit["seed"])
                            self._adopted_seed = True
                    return cached
            outcome = self._container(check.id, check.kind, check.run, tree, check.timeout_s,
                                      changed=changed)[0]
            if outcome.failed_cleanly if expect_fail else outcome.passed:
                self.cache.put(key, {"seed": self.seed, "outcome": outcome_to_dict(outcome)})
            return outcome
        return self._container(check.id, check.kind, check.run, tree, check.timeout_s,
                               changed=changed)[0]

    def rebuild(self, report: Report, tree: str) -> tuple[Outcome, dict[str, bytes]]:
        """Run the report's build on `tree` with its committed output taken away, and
        return what the build wrote there."""
        note_check(REPORT_ID, RUNNING)
        outcome, written = self._container(REPORT_ID, REPORT_KIND, report.build, tree,
                                           report.timeout_s, empty=report.output,
                                           take=lambda work: collect(work / report.output,
                                                                     report.output))
        note_check(REPORT_ID, PASSED if outcome.passed else FAILED)
        return outcome, written

    def format(self, run: str, tree: str, paths: Collection[str]
               ) -> tuple[Outcome, dict[str, bytes]]:
        """Run the contract's formatter on `tree` and return what `paths` hold afterwards."""
        return self._container(FORMAT_ID, FORMAT_KIND, run, tree, FORMAT_TIMEOUT_S,
                               take=lambda work: read_back(work, paths))

    def _container(self, check_id: str, kind: str, run: str, tree: str, timeout_s: int,
                   empty: str | None = None,
                   take: Callable[[Path], dict[str, bytes]] | None = None,
                   changed: tuple[str, ...] | None = None) -> tuple[Outcome, dict[str, bytes]]:
        """Run one command on a tree in a fresh container. The directory `empty` is emptied
        first. After a pass, `take` reads files from the tree the command left. `changed`
        is what the command is told of the change."""
        image, err = self.prepare()
        if err or image is None:
            return Outcome(check_id, kind, tree, None, 0.0, error=err), {}
        with self._lock:
            self._ran_live = True

        env = self.contract.environment
        name = f"factory-check-{uuid.uuid4().hex[:12]}"
        work = Path(tempfile.mkdtemp(prefix="factory-tree-"))
        evidence = Path(tempfile.mkdtemp(prefix="factory-evidence-"))
        evidence.chmod(0o777)  # the image may run its checks as another user
        told = Path(tempfile.mkdtemp(prefix="factory-told-"))
        listed = told / "changed.json"
        try:
            self.repo.export(tree, work)
            if empty:
                shutil.rmtree(work / empty, ignore_errors=True)
            command = [
                self.podman, "run", "--rm", "--name", name,
                "--label", f"factory.session={os.environ.get('FACTORY_SESSION', 'manual')}",
                "--network", "none",
                "--cpus", str(env.cpus), "--memory", f"{env.memory_gb}g", "--pids-limit", "4096",
                "--security-opt", "no-new-privileges",
                "--volume", f"{work}:/work:rw", "--workdir", "/work",
                "--volume", f"{evidence}:/factory-evidence:rw",
                "--env", "HOME=/tmp", "--env", "CI=1",
                "--env", f"{EVIDENCE_ENV}=/factory-evidence/{EVIDENCE_FILE}",
            ]
            for mount in env.data:
                command += ["--volume",
                            f"{self.data_root / mount.path}:/work/{mount.path.rstrip('/')}:ro"]
            if env.seed_env:
                command += ["--env", f"{env.seed_env}={self.seed}"]
            if changed is not None:
                listed.write_text(json.dumps(changed) + "\n", encoding="utf-8")
                listed.chmod(0o644)
                command += ["--volume", f"{listed}:{CHANGED_FILE}:ro",
                            "--env", f"{env.changed_env}={CHANGED_FILE}"]
            command += [image, "sh", "-c", run]
            started = time.monotonic()
            try:
                # A clean environment: nothing of the gate's own reaches the container.
                done = subprocess.run(command, capture_output=True, timeout=timeout_s,
                                      env={key: os.environ.get(key, "")
                                           for key in ("PATH", "HOME", "XDG_RUNTIME_DIR")})
            except subprocess.TimeoutExpired as err:
                subprocess.run([self.podman, "rm", "--force", "--time", "0", name],
                               capture_output=True)
                printed = (err.stdout or b"") + (err.stderr or b"")
                return Outcome(check_id, kind, tree, None, time.monotonic() - started,
                               timed_out=True, tail=_tail(printed)), {}
            seconds = time.monotonic() - started
            tail = _tail(done.stdout + done.stderr)
            if done.returncode in INFRASTRUCTURE_EXIT_CODES:
                return Outcome(check_id, kind, tree, done.returncode, seconds,
                               error=f"the container could not run the check: {tail[-400:]}",
                               tail=tail), {}
            written = take(work) if take is not None and done.returncode == 0 else {}
            return Outcome(check_id, kind, tree, done.returncode, seconds, tail=tail,
                           evidence=read_evidence(evidence) if take is None else (),
                           log=keep_log(check_id, tree, done.stdout + done.stderr)
                           if done.returncode != 0 or self.keep_logs else None), written
        finally:
            shutil.rmtree(told, ignore_errors=True)
            # Files a check wrote belong to the container's user namespace.
            for folder in (work, evidence):
                shutil.rmtree(folder, ignore_errors=True)
            remaining = [str(folder) for folder in (work, evidence) if folder.exists()]
            if remaining:
                subprocess.run([self.podman, "unshare", "rm", "-rf", *remaining],
                               capture_output=True)
                for folder in (work, evidence):
                    shutil.rmtree(folder, ignore_errors=True)
