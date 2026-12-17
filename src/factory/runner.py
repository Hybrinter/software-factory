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
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from factory.contract import Check, Contract
from factory.git import Repo
from factory.github import state_dir

TAIL_BYTES = 6000
LOG_MAX_BYTES = 2_000_000  # how much of a failed check's output is kept on disk
# An acceptance check may report what it measured by appending one JSON object per line
# to the file this variable names: {"row", "name", "value", "limit", "relation"}. The
# evidence report shows those numbers beside the row (design section 2.5.1).
EVIDENCE_ENV = "FACTORY_EVIDENCE"
EVIDENCE_FILE = "evidence.jsonl"
EVIDENCE_MAX_BYTES = 256_000
EVIDENCE_MAX_LINES = 400
RELATIONS = ("<=", ">=", "<", ">", "==")
# Podman's own exit codes: it could not run the container or the command.
INFRASTRUCTURE_EXIT_CODES = (125, 126, 127)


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

    def run(self, check: Check, tree: str) -> Outcome: ...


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
        found.append({"row": item["row"][:24], "name": str(item.get("name", ""))[:120],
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


def keep_log(check_id: str, tree: str, output: bytes) -> str | None:
    """Keep the whole output of a failed check, so a long one can be condensed for the
    builder's next attempt. The newest two hundred are kept."""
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


class PodmanRunner:
    """Runs checks for one gate evaluation. `trusted` is the tree whose contract and
    Containerfile define the environment."""

    def __init__(self, repo: Repo, contract: Contract, trusted: str,
                 podman: str = "podman") -> None:
        self.repo, self.contract, self.trusted, self.podman = repo, contract, trusted, podman
        self.seed = str(secrets.randbelow(2**31))
        self._image: str | None = None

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
        files = self.environment_files()
        containerfile = self.contract.environment.containerfile
        if containerfile not in files:
            raise RuntimeError(f"{containerfile} is not a protected file on the trusted branch")
        digest = hashlib.sha256()
        for path in sorted(files):
            digest.update(f"{path}\0{files[path][0]}\0{files[path][1]}\n".encode())
        tag = f"localhost/factory-check:{digest.hexdigest()[:24]}"
        exists = subprocess.run([self.podman, "image", "exists", tag]).returncode == 0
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

    # -- checks --------------------------------------------------------------
    def run(self, check: Check, tree: str) -> Outcome:
        if check.run is None:
            return Outcome(check.id, check.kind, tree, None, 0.0,
                           error="an external status check cannot be run by the gate")
        if self.contract.environment.data:
            return Outcome(check.id, check.kind, tree, None, 0.0,
                           error="data mounts are not supported yet")
        try:
            image = self.image()
        except RuntimeError as err:
            return Outcome(check.id, check.kind, tree, None, 0.0, error=str(err))

        env = self.contract.environment
        name = f"factory-check-{uuid.uuid4().hex[:12]}"
        work = Path(tempfile.mkdtemp(prefix="factory-tree-"))
        evidence = Path(tempfile.mkdtemp(prefix="factory-evidence-"))
        evidence.chmod(0o777)  # the image may run its checks as another user
        try:
            self.repo.export(tree, work)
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
            if env.seed_env:
                command += ["--env", f"{env.seed_env}={self.seed}"]
            command += [image, "sh", "-c", check.run]
            started = time.monotonic()
            try:
                # A clean environment: nothing of the gate's own reaches the container.
                done = subprocess.run(command, capture_output=True, timeout=check.timeout_s,
                                      env={key: os.environ.get(key, "")
                                           for key in ("PATH", "HOME", "XDG_RUNTIME_DIR")})
            except subprocess.TimeoutExpired as err:
                subprocess.run([self.podman, "rm", "--force", "--time", "0", name],
                               capture_output=True)
                output = (err.stdout or b"") + (err.stderr or b"")
                return Outcome(check.id, check.kind, tree, None, time.monotonic() - started,
                               timed_out=True, tail=_tail(output))
            seconds = time.monotonic() - started
            tail = _tail(done.stdout + done.stderr)
            if done.returncode in INFRASTRUCTURE_EXIT_CODES:
                return Outcome(check.id, check.kind, tree, done.returncode, seconds,
                               error=f"the container could not run the check: {tail[-400:]}",
                               tail=tail)
            return Outcome(check.id, check.kind, tree, done.returncode, seconds, tail=tail,
                           evidence=read_evidence(evidence),
                           log=keep_log(check.id, tree, done.stdout + done.stderr)
                           if done.returncode != 0 else None)
        finally:
            # Files a check wrote belong to the container's user namespace.
            for folder in (work, evidence):
                subprocess.run([self.podman, "unshare", "rm", "-rf", str(folder)],
                               capture_output=True)
                shutil.rmtree(folder, ignore_errors=True)


class UnsafeLocalRunner:
    """Runs checks as plain subprocesses with no isolation.

    Only for the gate's own tests, where the "repository" is a fixture the test wrote."""

    def __init__(self, repo: Repo, seed_env: str | None = None) -> None:
        self.repo, self.seed_env = repo, seed_env
        self.seed = "12345"
        self.calls: list[tuple[str, str]] = []

    def run(self, check: Check, tree: str) -> Outcome:
        self.calls.append((check.id, tree))
        if check.run is None:
            return Outcome(check.id, check.kind, tree, None, 0.0, error="external status check")
        with tempfile.TemporaryDirectory(prefix="factory-tree-") as tmp, \
                tempfile.TemporaryDirectory(prefix="factory-evidence-") as evidence:
            self.repo.export(tree, Path(tmp))
            env = dict(os.environ)
            env[EVIDENCE_ENV] = str(Path(evidence) / EVIDENCE_FILE)
            if self.seed_env:
                env[self.seed_env] = self.seed
            started = time.monotonic()
            try:
                done = subprocess.run(["sh", "-c", check.run], cwd=tmp, capture_output=True,
                                      timeout=check.timeout_s, env=env)
            except subprocess.TimeoutExpired:
                return Outcome(check.id, check.kind, tree, None, time.monotonic() - started,
                               timed_out=True)
            return Outcome(check.id, check.kind, tree, done.returncode,
                           time.monotonic() - started, tail=_tail(done.stdout + done.stderr),
                           evidence=read_evidence(Path(evidence)))
