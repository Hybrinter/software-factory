"""The archive kept for a repository with `audit_profile: traceability` (design 2.4.1).

A project that answers to outside reviewers needs more than a green check: it needs to
show, later, what ran. For such a repository the gate keeps one folder for every
decision it reaches, holding the evidence report or verdict as the owner saw it, the
whole output of every check, the identity of the container image the checks ran in,
the versions of the tools on the gate's machine, the seed, and the hash of each data
directory. The folder is written before the gate merges, so a merge never exists
without it.

The archive is files on the factory's machine. It is not signed: it shows what the
gate recorded, to someone who trusts the machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MANIFEST = "manifest.json"


def folder(state: Path, target: str, slug: str | None, kind: str, number: int,
           head: str) -> Path:
    """Where the archive for one decision lives. The same decision on the same commit
    is written to the same place, so a repeated evaluation replaces it."""
    name = f"{kind.replace(' ', '-')}-{number}-{head[:12]}"
    return state / "audit" / target / (slug or "trunk") / name


def _version(command: list[str]) -> str | None:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip().splitlines()[0][:200] if done.returncode == 0 and done.stdout \
        else None


def tools(podman: str = "podman") -> dict:
    """The versions of what the gate itself ran with."""
    return {"factory": os.environ.get("FACTORY_REVISION") or None,
            "python": sys.version.split()[0],
            "git": _version(["git", "--version"]),
            "podman": _version([podman, "--version"])}


def image(tag: str | None, podman: str = "podman") -> dict | None:
    """The image the checks ran in: its local tag and the content hash Podman gives it."""
    if not tag:
        return None
    return {"tag": tag,
            "id": _version([podman, "image", "inspect", "--format", "{{.Id}}", tag]),
            "digest": _version([podman, "image", "inspect", "--format", "{{.Digest}}", tag])}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write(where: Path, manifest: dict, documents: dict[str, str], outcomes: list) -> dict:
    """Write one archive folder and return its manifest. `documents` maps a file name to
    its text; `outcomes` are the checks that ran, each with the path of its kept log."""
    logs = where / "logs"
    if where.exists():
        shutil.rmtree(where)
    logs.mkdir(parents=True)
    checks = []
    for index, outcome in enumerate(outcomes, 1):
        entry = {"id": outcome.check_id, "kind": outcome.kind, "passed": outcome.passed,
                 "exit_code": outcome.exit_code, "timed_out": outcome.timed_out,
                 "seconds": round(outcome.seconds, 1), "tree": outcome.tree,
                 "error": outcome.error, "log": None, "log_sha256": None}
        source = Path(outcome.log) if outcome.log else None
        if source is not None and source.is_file():
            name = f"{index:02d}-{outcome.check_id}.log"
            shutil.copyfile(source, logs / name)
            entry["log"], entry["log_sha256"] = f"logs/{name}", _sha256(logs / name)
        checks.append(entry)
    files = {}
    for name, text in documents.items():
        (where / name).write_text(text, encoding="utf-8")
        files[name] = _sha256(where / name)
    manifest = {**manifest, "archived_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "checks": checks, "documents": files}
    beside = where / (MANIFEST + ".new")
    beside.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    os.replace(beside, where / MANIFEST)
    return manifest


def set_merged(where: Path, merged: bool) -> bool:
    """Update `merged` in an existing archive manifest without re-archiving logs."""
    path = where / MANIFEST
    if not path.is_file():
        return False
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["merged"] = merged
    beside = where / (MANIFEST + ".new")
    beside.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    os.replace(beside, path)
    return True


def entries(state: Path, target: str, slug: str | None = None) -> list[tuple[Path, dict]]:
    """Every archive folder for a target, oldest first."""
    root = state / "audit" / target
    found = []
    for path in sorted(root.glob(f"{slug or '*'}/*/{MANIFEST}")):
        try:
            found.append((path.parent, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError):
            found.append((path.parent, {"problem": "the manifest cannot be read"}))
    return sorted(found, key=lambda item: item[1].get("archived_at", ""))


def verify(where: Path, manifest: dict) -> list[str]:
    """What in an archive folder no longer matches its manifest."""
    problems = []
    listed = {c["log"]: c["log_sha256"] for c in manifest.get("checks", []) if c.get("log")}
    listed.update(manifest.get("documents", {}))
    for name, expected in listed.items():
        path = where / name
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif _sha256(path) != expected:
            problems.append(f"{name}: changed since it was archived")
    return problems
